"""Bezpieczeństwo panelu operatora (CYBER-2/3/5).

Trzy niezależne klocki, wszystkie stdlib i testowalne bez HTTP:

- SecurityLog: append-only dziennik JSONL (0600) z rotacją po rozmiarze.
  Zdarzenia: login_ok / login_fail / denied / session_revoke /
  config_change / command / update. Sekrety (tokeny, hasła, sesje,
  nagłówki Authorization) są odrzucane/redagowane przed zapisem.
  Awaria dziennika NIGDY nie rzuca wyjątku do wywołującego — w
  szczególności nie może zablokować STOP.
- SessionStore: krótkotrwałe sesje (domyślnie 15 min) wydawane w
  zamian za token roli (bootstrap). W pamięci trzymany jest tylko
  SHA-256 id sesji, więc wyciek stanu procesu nie daje używalnych
  sesji. Sesja jest wiązana z IP klienta i odciskiem (SHA-256)
  tokenu roli, z którego powstała: rotacja tokenu unieważnia sesje
  wydane na stary token, a rotacja sesji (nowy bootstrap z tokenem
  przy starej sesji) atomowo odwołuje poprzednią.
- LoginRateLimiter: limit nieudanych prób logowania per IP w oknie
  czasowym. Ta sama (błędna) próba powtarzana przez polling UI liczy
  się raz; różne zgadywane tokeny liczą się osobno.
"""
import hashlib, json, os, re, secrets, threading, time
from pathlib import Path

ALLOWED_EVENTS = frozenset({
    "login_ok", "login_fail", "denied", "session_revoke",
    "config_change", "command", "update",
})
_SECRET_KEY = re.compile(
    r"token|password|passwd|secret|authorization|cookie|session_id|api_key",
    re.IGNORECASE)
_MAX_FIELD = 200


def redact_secrets(text, secret_values=()):
    """Usuń z tekstu znane wartości sekretów i userinfo z URL-i."""
    out = str(text or "")
    for value in secret_values or ():
        if value and len(str(value)) >= 4:
            out = out.replace(str(value), "***")
    # http://user:pass@host -> http://***@host ; Basic/Bearer xxx -> ***
    out = re.sub(r"(https?://)[^/@\s]+@", r"\1***@", out)
    out = re.sub(r"(?i)\b(basic|bearer)\s+[A-Za-z0-9._~+/=-]+",
                 r"\1 ***", out)
    return out


def _sanitize(fields):
    clean = {}
    for key, value in (fields or {}).items():
        key = str(key)[:40]
        if _SECRET_KEY.search(key):
            continue  # sekretów nie zapisujemy nawet zredagowanych
        if value is None or isinstance(value, (bool, int, float)):
            clean[key] = value
        else:
            clean[key] = redact_secrets(str(value))[:_MAX_FIELD]
    return clean


def _env_int(env, name, default, lo, hi):
    try:
        return max(lo, min(hi, int(env.get(name, default))))
    except (TypeError, ValueError):
        return default


def default_state_dir(env=None):
    """Katalog stanu poza repo: UGV_STATE_DIR > XDG_STATE_HOME/ugv >
    ~/.local/state/ugv > /var/lib/ugv (gdy brak HOME)."""
    env = os.environ if env is None else env
    explicit = env.get("UGV_STATE_DIR")
    if explicit:
        return Path(explicit).expanduser()
    xdg = env.get("XDG_STATE_HOME")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg) / "ugv"
    home = env.get("HOME")
    if home and Path(home).is_absolute():
        return Path(home) / ".local" / "state" / "ugv"
    return Path("/var/lib/ugv")


class SecurityLog:
    """Append-only JSONL z rotacją (rozmiar + liczba kopii), 0600."""

    def __init__(self, path=None, max_bytes=None, backups=None, env=None):
        env = os.environ if env is None else env
        self.path = Path(path or env.get("UGV_SECURITY_LOG") or
                         default_state_dir(env) / "security.jsonl")
        self.max_bytes = max_bytes if max_bytes is not None else _env_int(
            env, "UGV_SECURITY_LOG_MAX_BYTES", 1_000_000, 1024, 100_000_000)
        self.backups = backups if backups is not None else _env_int(
            env, "UGV_SECURITY_LOG_BACKUPS", 3, 0, 20)
        self._lock = threading.Lock()
        self.failures = 0

    def _rotate_locked(self, incoming):
        try:
            size = self.path.stat().st_size
        except OSError:
            return
        if size + incoming <= self.max_bytes:
            return
        if self.backups <= 0:
            try:
                os.truncate(self.path, 0)
            except OSError:
                pass
            return
        for i in range(self.backups, 0, -1):
            src = self.path if i == 1 else \
                self.path.with_name(f"{self.path.name}.{i - 1}")
            dst = self.path.with_name(f"{self.path.name}.{i}")
            try:
                if src.exists():
                    os.replace(src, dst)
                    os.chmod(dst, 0o600)
            except OSError:
                pass

    def log(self, event, **fields):
        """Dopisz zdarzenie; zwraca True/False, nigdy nie rzuca."""
        if event not in ALLOWED_EVENTS:
            event = "denied"
        record = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "event": event, **_sanitize(fields)}
        line = (json.dumps(record, ensure_ascii=False) + "\n").encode()
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.chmod(self.path.parent, 0o700)
                except OSError:
                    pass
                self._rotate_locked(len(line))
                fd = os.open(self.path,
                             os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    try:
                        os.fchmod(fd, 0o600)
                    except OSError:
                        pass
                    os.write(fd, line)
                finally:
                    os.close(fd)
            return True
        except Exception:
            self.failures += 1
            return False


class SessionStore:
    """Sesje w pamięci: SHA-256(id) -> rola, wygaśnięcie, IP, odcisk
    tokenu bootstrapu. Odcisk pozwala unieważnić sesje po rotacji
    tokenu roli bez trzymania samego tokenu przy sesji."""

    def __init__(self, ttl_s=900):
        self.ttl_s = max(1, int(ttl_s))
        self._sessions = {}  # sha256(id) -> {role, expires, ip, fingerprint}
        self._lock = threading.Lock()

    @staticmethod
    def _digest(session_id):
        return hashlib.sha256(str(session_id).encode()).hexdigest()

    @staticmethod
    def credential_fingerprint(credential):
        """Odcisk tokenu roli do wiązania sesji (None = brak tokenu)."""
        if not credential:
            return None
        return hashlib.sha256(str(credential).encode()).hexdigest()

    def _purge_locked(self, now):
        dead = [k for k, v in self._sessions.items()
                if v["expires"] <= now]
        for k in dead:
            del self._sessions[k]
        return len(dead)

    def create(self, role, ip=None, fingerprint=None, replace_id=None):
        """Nowa sesja; replace_id = atomowa rotacja: poprzednia sesja
        jest odwoływana w tej samej operacji (brak okna, w którym
        działają obie). Zwraca (session_id, expires)."""
        if not role or not isinstance(role, str):
            raise ValueError("sesja wymaga roli")
        session_id = secrets.token_urlsafe(32)
        expires = time.time() + self.ttl_s
        with self._lock:
            self._purge_locked(time.time())
            if replace_id:
                self._sessions.pop(self._digest(replace_id), None)
            self._sessions[self._digest(session_id)] = {
                "role": role, "expires": expires, "ip": ip,
                "fingerprint": fingerprint}
        return session_id, expires

    def lookup_entry(self, session_id, ip=None):
        """Kopia wpisu aktywnej sesji albo None (brak/wygasła/odwołana
        albo inne IP niż przy bootstrapie, gdy oba znane)."""
        if not session_id:
            return None
        now = time.time()
        with self._lock:
            self._purge_locked(now)
            entry = self._sessions.get(self._digest(session_id))
            if entry is None:
                return None
            if ip is not None and entry.get("ip") is not None and \
                    str(ip) != str(entry["ip"]):
                return None
            return dict(entry)

    def lookup(self, session_id, ip=None):
        """Rola aktywnej sesji albo None."""
        entry = self.lookup_entry(session_id, ip=ip)
        return entry["role"] if entry else None

    def revoke(self, session_id, ip=None):
        if not session_id:
            return False
        with self._lock:
            self._purge_locked(time.time())
            entry = self._sessions.get(self._digest(session_id))
            if entry is None:
                return False
            if ip is not None and entry.get("ip") is not None and \
                    str(ip) != str(entry["ip"]):
                return False
            del self._sessions[self._digest(session_id)]
            return True

    def revoke_role(self, role):
        """Odwołaj wszystkie sesje roli (rotacja/usunięcie jej tokenu)."""
        with self._lock:
            self._purge_locked(time.time())
            dead = [k for k, v in self._sessions.items()
                    if v["role"] == role]
            for k in dead:
                del self._sessions[k]
            return len(dead)

    def revoke_all(self):
        with self._lock:
            self._purge_locked(time.time())
            n = len(self._sessions)
            self._sessions.clear()
            return n

    def count(self):
        with self._lock:
            self._purge_locked(time.time())
            return len(self._sessions)


class LoginRateLimiter:
    """Nieudane próby per IP w oknie; duplikat tej samej próby = 1."""

    def __init__(self, max_failures=10, window_s=300):
        self.max_failures = max(1, int(max_failures))
        self.window_s = max(1, int(window_s))
        self._failures = {}  # ip -> [(ts, fingerprint)]
        self._lock = threading.Lock()
        self.total_failures = 0

    def _recent_locked(self, ip, now):
        rows = [(ts, fp) for ts, fp in self._failures.get(ip, [])
                if now - ts < self.window_s]
        if rows:
            self._failures[ip] = rows
        else:
            self._failures.pop(ip, None)
        return rows

    def record_failure(self, ip, fingerprint=""):
        """Zarejestruj porażkę; zwraca liczbę porażek IP w oknie."""
        ip = str(ip or "unknown")
        now = time.time()
        fp = hashlib.sha256(str(fingerprint).encode()).hexdigest()[:16] \
            if fingerprint else ""
        with self._lock:
            rows = self._recent_locked(ip, now)
            if not fp or fp not in {f for _, f in rows}:
                rows.append((now, fp))
                self._failures[ip] = rows
                self.total_failures += 1
            return len(rows)

    def is_limited(self, ip):
        now = time.time()
        with self._lock:
            return len(self._recent_locked(str(ip or "unknown"),
                                           now)) >= self.max_failures

    def recent_count(self):
        now = time.time()
        with self._lock:
            return sum(len(self._recent_locked(ip, now))
                       for ip in list(self._failures))

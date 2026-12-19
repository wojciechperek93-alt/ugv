#!/usr/bin/env python3
"""Kontroler domowy POWER: działa przy wyłączonym SBC na UGV.

Osobny, mały serwer stdlib (dom / zaufana sieć / VPN), niezależny od
panelu operatora na SBC: status POWER ze świeżością, wake, kontrolowane
shutdown/restart SBC, harmonogram wake (nie arm), responsywna strona
dla telefonu/panelu domowego.

Bezpieczeństwo:
- Role osobne: view (status), wake (tylko wybudzenie), shutdown
  (wyłączenie/restart), admin (wszystko + harmonogram + odwołania).
  Wake NIE daje shutdown i odwrotnie; admin dziedziczy wszystkie.
- Tokeny ról z env (UGV_POWER_VIEW_TOKEN / _WAKE_ / _SHUTDOWN_ /
  _ADMIN_), odrębne, bez domyślnych haseł. Token wymienia się na
  krótkotrwałą sesję (operator/security.py: SessionStore wiązany z
  IP i odciskiem tokenu, LoginRateLimiter, SecurityLog JSONL 0600
  bez sekretów). Odwołanie sesji/kluczy: DELETE /api/session (własna),
  DELETE /api/sessions (admin, wszystkie), POST /api/admin/revoke
  (admin: sesje roli + opcjonalne wyłączenie jej tokenu).
- Komendy mutujące wymagają nonce (jednorazowy) + ts w oknie czasu
  oraz przyjmują idempotency_key (duplikat = zapisany wynik bez
  ponownego wykonania; replay nonce = 409).
- Tylko VPN/zaufana sieć: bind domyślnie 127.0.0.1:8091, allowlist
  CIDR (UGV_POWER_ALLOWLIST; domyślnie loopback + sieci prywatne /
  VPN). Bind 0.0.0.0/publiczny wymaga tokenów i jawnej allowlisty;
  brak publicznych portów domyślnie. Żadnych otwartych SMS/HTTP
  komend, sekretów w repo ani automatycznego uzbrajania.
- DEMO (--demo): mock adaptera, bez tokenów tylko loopback.
  REAL: nieaktywny bez jawnej konfiguracji (--real-config) i
  potwierdzonych parametrów sprzętowych; jawny błąd 503.

Uruchomienie:
  python3 power/home_controller.py --demo
  UGV_POWER_WAKE_TOKEN=... UGV_POWER_SHUTDOWN_TOKEN=... \\
  UGV_POWER_VIEW_TOKEN=... UGV_POWER_ADMIN_TOKEN=... \\
  python3 power/home_controller.py --host <IP-VPN> \\
      --allowlist <CIDR-VPN> --real-config /etc/ugv/power-real.json
"""
import argparse
import hashlib
import hmac
import importlib.util
import ipaddress
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from power.power_controller import (  # noqa: E402
    PowerController, PowerError, ReplayGuard, create_adapter,
    validate_wake_schedule)


def _load_operator_security():
    """Reużyj operator/security.py bez kolizji nazw modułów."""
    path = ROOT / "operator" / "security.py"
    spec = importlib.util.spec_from_file_location(
        "ugv_operator_security", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


sec_mod = _load_operator_security()

ROLES = ("view", "wake", "shutdown", "admin")
PERMISSIONS = {
    "view": {"view"},
    "wake": {"view", "wake"},
    "shutdown": {"view", "shutdown"},
    "admin": {"view", "wake", "shutdown", "admin"},
}
TOKEN_ENV = {"view": "UGV_POWER_VIEW_TOKEN",
             "wake": "UGV_POWER_WAKE_TOKEN",
             "shutdown": "UGV_POWER_SHUTDOWN_TOKEN",
             "admin": "UGV_POWER_ADMIN_TOKEN"}
TOKEN_HEADER = "x-ugv-power-token"
SESSION_HEADER = "x-ugv-power-session"
MAX_BODY_BYTES = 64 * 1024
_DEFAULT_NETWORKS = [ipaddress.ip_network(c) for c in (
    "127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12",
    "192.168.0.0/16", "100.64.0.0/10", "fd00::/8", "fe80::/10")]


def parse_allowlist(text):
    """CIDR-y rozdzielone przecinkami; puste = domyślne zaufane."""
    if not text:
        return list(_DEFAULT_NETWORKS)
    nets = []
    for part in str(text).split(","):
        part = part.strip()
        if part:
            nets.append(ipaddress.ip_network(part, strict=False))
    if not nets:
        raise ValueError("allowlist POWER jest pusta")
    return nets


def ip_allowed(ip, networks):
    try:
        addr = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    return any(addr in net for net in networks)


def resolve_bind(host=None, port=None, env=None, has_token=False,
                 allowlist_explicit=False, allow_public_bind=False):
    """Bind kontrolera domowego: domyślnie loopback; poza loopback
    tylko z tokenami, 0.0.0.0/publiczny tylko jawnie + allowlista."""
    env = os.environ if env is None else env
    host = host or env.get("UGV_POWER_HOST") or "127.0.0.1"
    port_raw = port if port is not None else \
        env.get("UGV_POWER_PORT") or 8091
    try:
        port = int(port_raw)
    except (TypeError, ValueError):
        raise ValueError(f"zły port POWER: {port_raw!r}") from None
    if not 0 <= port <= 65535:
        raise ValueError(f"port POWER poza zakresem: {port}")
    if host in ("localhost",):
        return host, port
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        raise ValueError(
            f"host POWER musi być adresem IP (VPN/loopback), "
            f"nie nazwą: {host!r}") from None
    if addr.is_loopback:
        return host, port
    if not has_token:
        raise ValueError(
            "bind POWER poza loopback wymaga tokenów ról "
            "(UGV_POWER_*_TOKEN); bez tokenów tylko loopback/DEMO")
    if addr.is_unspecified or addr.is_global:
        if not (allow_public_bind and allowlist_explicit):
            raise ValueError(
                "bind POWER na 0.0.0.0/adres publiczny odrzucony: "
                "użyj adresu VPN albo jawnie --allow-public-bind "
                "z --allowlist (brak publicznych portów domyślnie)")
    return host, port


class HomeControllerApp:
    """Logika kontrolera domowego niezależna od HTTP (testowalna)."""

    def __init__(self, controller=None, demo=False, tokens=None,
                 env=None, allowlist=None, state_path=None,
                 security_log_path=None, session_ttl_s=900,
                 login_max_failures=10, login_window_s=300,
                 replay_window_s=120, wall_clock=time.time):
        self._env = os.environ if env is None else env
        self.demo = bool(demo)
        self._wall = wall_clock
        tokens = tokens or {}
        self.tokens = {}
        for role in ROLES:
            value = tokens.get(role)
            if value is None:
                value = self._env.get(TOKEN_ENV[role], "")
            self.tokens[role] = str(value or "")
        self._validate_tokens()
        self.allowlist_explicit = allowlist is not None or bool(
            self._env.get("UGV_POWER_ALLOWLIST"))
        self.allowlist = parse_allowlist(
            allowlist if allowlist is not None
            else self._env.get("UGV_POWER_ALLOWLIST"))
        self.controller = controller or PowerController(
            create_adapter("demo" if self.demo else "real"))
        self.sessions = sec_mod.SessionStore(session_ttl_s)
        self.login_limiter = sec_mod.LoginRateLimiter(
            login_max_failures, login_window_s)
        self.replay = ReplayGuard(replay_window_s, clock=wall_clock)
        self.state_path = Path(state_path) if state_path else None
        if security_log_path is None and self.state_path:
            security_log_path = self.state_path.parent / \
                "power-security.jsonl"
        self.security_log = sec_mod.SecurityLog(
            security_log_path, env=self._env) \
            if security_log_path else None
        self.audit = []           # zdarzenia bez sekretów (UI/admin)
        self._lock = threading.RLock()
        self._stop_bg = threading.Event()
        self._bg_thread = None
        if self.state_path:
            self._load_state()
        self.controller._on_event = self._controller_event

    # -- konfiguracja / trwałość harmonogramu -------------------------
    def _validate_tokens(self):
        seen = {}
        for role, value in self.tokens.items():
            if not value:
                continue
            for other, other_value in seen.items():
                if hmac.compare_digest(value, other_value):
                    raise ValueError(
                        f"tokeny POWER ról {other} i {role} są "
                        "identyczne — każda rola wymaga odrębnego "
                        "tokenu")
            seen[role] = value

    def _load_state(self):
        try:
            data = json.loads(self.state_path.read_text())
            self.controller.set_schedule(data.get("schedule") or [])
        except Exception:
            pass  # brak/uszkodzony stan = brak harmonogramu, nie crash

    def _save_state(self):
        if not self.state_path:
            return
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(
            {"schedule": self.controller.schedule},
            ensure_ascii=False, indent=1))
        try:
            os.chmod(self.state_path, 0o600)
        except OSError:
            pass

    # -- dziennik -------------------------------------------------------
    def _log(self, event, **fields):
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%SZ",
                                  time.gmtime(self._wall())),
               "event": event,
               **{k: v for k, v in fields.items()
                  if v is not None}}
        self.audit.append(rec)
        del self.audit[:-200]
        if self.security_log:
            try:
                self.security_log.log(event, **fields)
            except Exception:
                pass

    def _controller_event(self, rec):
        self._log("command", kind=rec.get("kind"),
                  detail=rec.get("detail"), actor=rec.get("actor"),
                  state=rec.get("state"))

    # -- uwierzytelnienie -------------------------------------------------
    @property
    def _demo_implicit(self):
        return self.demo and not any(self.tokens.values())

    def _token_role(self, given):
        matched = None
        for role, configured in self.tokens.items():
            if configured and given and hmac.compare_digest(
                    str(given), configured):
                matched = role
        return matched

    def _fingerprint(self, role):
        configured = self.tokens.get(role)
        if configured:
            return sec_mod.SessionStore.credential_fingerprint(
                configured)
        if role == "admin" and self._demo_implicit:
            return sec_mod.SessionStore.credential_fingerprint(
                "ugv-power-demo-implicit")
        return None

    def authenticate(self, headers, client_ip=None):
        headers = {str(k).lower(): v for k, v in (headers or {}).items()}
        session_id = headers.get(SESSION_HEADER) or ""
        if session_id:
            entry = self.sessions.lookup_entry(session_id,
                                               ip=client_ip)
            if entry is not None:
                bound = entry.get("fingerprint")
                current = self._fingerprint(entry["role"])
                if bound is not None and (current is None or
                                          not hmac.compare_digest(
                                              str(bound), str(current))):
                    self.sessions.revoke(session_id)
                    entry = None
            role = entry["role"] if entry else None
            return {"role": role,
                    "method": "session" if role else "session_invalid"}
        given = headers.get(TOKEN_HEADER) or ""
        if not given:
            auth = headers.get("authorization") or ""
            given = auth[7:] if auth.lower().startswith("bearer ") \
                else ""
        if given:
            role = self._token_role(given)
            return {"role": role,
                    "method": "token" if role else "token_invalid",
                    "given": given}
        if self._demo_implicit and client_ip and ipaddress.ip_address(
                str(client_ip)).is_loopback:
            return {"role": "admin", "method": "demo"}
        return {"role": None, "method": "none"}

    def _require(self, headers, client_ip, permission, path):
        auth = self.authenticate(headers, client_ip)
        if auth["role"] and permission in PERMISSIONS[auth["role"]]:
            return auth, None
        if auth["method"] == "token_invalid":
            if self.login_limiter.is_limited(client_ip):
                self._log("denied", ip=client_ip, path=path,
                          reason="login_rate_limited")
                return None, (429, {"ok": False, "error":
                                    "za dużo nieudanych prób "
                                    "logowania — spróbuj później"})
            self.login_limiter.record_failure(client_ip,
                                              auth.get("given", ""))
            self._log("login_fail", ip=client_ip, path=path)
        else:
            self._log("denied", ip=client_ip, path=path,
                      reason=auth["method"], role=auth["role"],
                      permission=permission)
        return None, (403, {"ok": False,
                            "auth_error": auth["role"] is None,
                            "error": f"brak uprawnienia POWER "
                                     f"'{permission}' (rola: "
                                     f"{auth['role'] or 'brak'})"})

    def rotate_token(self, role, new_token):
        """Rotacja/wyłączenie klucza roli; sesje roli odwołane."""
        if role not in ROLES:
            raise ValueError(f"nieznana rola POWER: {role}")
        old = self.tokens[role]
        self.tokens[role] = str(new_token or "")
        try:
            self._validate_tokens()
        except ValueError:
            self.tokens[role] = old
            raise
        revoked = self.sessions.revoke_role(role)
        self._log("config_change", what="power_token_rotation",
                  role=role, revoked_sessions=revoked,
                  disabled=not self.tokens[role])
        return revoked

    # -- komendy z replay/idempotencją ------------------------------------
    def _command(self, auth, action, data, fn):
        actor = auth["role"]
        try:
            verdict, cached = self.replay.check(
                actor, action, data.get("nonce"), data.get("ts"),
                data.get("idempotency_key"))
        except PowerError as exc:
            self._log("denied", role=actor, command=action,
                      reason=exc.code)
            return exc.http_status, {"ok": False, "error": exc.message,
                                     "code": exc.code}
        if verdict == "duplicate":
            return 200, {**cached, "duplicate": True}
        try:
            result = {"ok": True, "power": fn(actor)}
        except ValueError as exc:
            return 400, {"ok": False, "error": str(exc)}
        except PowerError as exc:
            self._log("command", role=actor, command=action,
                      result=exc.code)
            return exc.http_status, {"ok": False, "error": exc.message,
                                     "code": exc.code,
                                     "power": self.controller.status()}
        self.replay.record_result(actor, action,
                                  data.get("idempotency_key"), result)
        self._log("command", role=actor, command=action, result="ok")
        return 200, result

    def tick(self, now_dt=None):
        return self.controller.tick(now_dt)

    def start_background(self, interval_s=1.0):
        if self._bg_thread:
            return
        def loop():
            while not self._stop_bg.wait(interval_s):
                try:
                    self.controller.tick()
                except Exception:
                    pass
        self._bg_thread = threading.Thread(target=loop, daemon=True)
        self._bg_thread.start()

    def close(self):
        self._stop_bg.set()

    # -- routing (niezależny od HTTP) --------------------------------------
    def handle(self, method, path, headers=None, data=None,
               client_ip="127.0.0.1"):
        headers = headers or {}
        data = data or {}
        path = urlparse(path).path
        with self._lock:
            if not ip_allowed(client_ip, self.allowlist):
                self._log("denied", ip=client_ip, path=path,
                          reason="ip_not_allowlisted")
                return 403, {"ok": False, "error":
                             "adres spoza allowlisty VPN/zaufanej "
                             "sieci POWER"}
            if method in ("POST", "DELETE"):
                origin = headers.get("Origin") or headers.get("origin")
                host = headers.get("Host") or headers.get("host")
                if origin and host and \
                        urlparse(origin).netloc.lower() != host.lower():
                    self._log("denied", ip=client_ip, path=path,
                              reason="foreign_origin")
                    return 403, {"ok": False,
                                 "error": "Origin niezgodny z Host "
                                          "(CSRF)"}
            if method == "GET" and path == "/api/power/status":
                auth, err = self._require(headers, client_ip,
                                          "view", path)
                if err:
                    return err
                return 200, {"ok": True, "role": auth["role"],
                             "power": self.controller.refresh()}
            if method == "GET" and path == "/api/power/schedule":
                auth, err = self._require(headers, client_ip,
                                          "view", path)
                if err:
                    return err
                return 200, {"ok": True,
                             "schedule": self.controller.schedule}
            if method == "GET" and path == "/api/power/events":
                auth, err = self._require(headers, client_ip,
                                          "view", path)
                if err:
                    return err
                return 200, {"ok": True, "events": self.audit[-100:],
                             "controller_events":
                                 self.controller.events[-100:]}
            if method == "POST" and path == "/api/session":
                return self._post_session(headers, data, client_ip)
            if method == "DELETE" and path == "/api/session":
                sid = {str(k).lower(): v for k, v in headers.items()
                       }.get(SESSION_HEADER) or ""
                role = self.sessions.lookup(sid, ip=client_ip)
                if role is None:
                    return 403, {"ok": False,
                                 "error": "brak aktywnej sesji"}
                self.sessions.revoke(sid, ip=client_ip)
                self._log("session_revoke", ip=client_ip, role=role,
                          scope="own")
                return 200, {"ok": True, "revoked": 1}
            if method == "DELETE" and path == "/api/sessions":
                auth, err = self._require(headers, client_ip,
                                          "admin", path)
                if err:
                    return err
                revoked = self.sessions.revoke_all()
                self._log("session_revoke", ip=client_ip,
                          role=auth["role"], scope="all",
                          count=revoked)
                return 200, {"ok": True, "revoked": revoked}
            if method == "POST" and path in (
                    "/api/power/wake", "/api/power/shutdown",
                    "/api/power/restart", "/api/power/reset-fault"):
                action = path.rsplit("/", 1)[1]
                # reset zatrzasku FAULT: świadoma decyzja admina,
                # kontroler i tak wymaga świeżego armed=false
                permission = "wake" if action == "wake" else (
                    "admin" if action == "reset-fault" else "shutdown")
                auth, err = self._require(headers, client_ip,
                                          permission, path)
                if err:
                    return err
                fn = {"wake": self.controller.wake,
                      "shutdown": self.controller.shutdown,
                      "restart": self.controller.restart,
                      "reset-fault": self.controller.reset_fault}[action]
                return self._command(
                    auth, action, data,
                    lambda actor, fn=fn: fn(actor=actor))
            if method == "POST" and path == "/api/power/schedule":
                auth, err = self._require(headers, client_ip,
                                          "admin", path)
                if err:
                    return err
                def set_sched(actor):
                    entries = validate_wake_schedule(
                        data.get("schedule"))
                    self.controller.set_schedule(entries)
                    self._save_state()
                    self._log("config_change", role=actor,
                              what="power_wake_schedule",
                              count=len(entries))
                    return {"schedule": entries,
                            **self.controller.status()}
                try:
                    return self._command(auth, "schedule", data,
                                         set_sched)
                except ValueError as exc:
                    return 400, {"ok": False, "error": str(exc)}
            if method == "POST" and path == "/api/admin/revoke":
                auth, err = self._require(headers, client_ip,
                                          "admin", path)
                if err:
                    return err
                role = str(data.get("role") or "")
                if role not in ROLES:
                    return 400, {"ok": False,
                                 "error": f"nieznana rola: {role!r}"}
                def revoke(actor):
                    if data.get("disable_token"):
                        n = self.rotate_token(role, "")
                    else:
                        n = self.sessions.revoke_role(role)
                        self._log("session_revoke", role=role,
                                  scope="role", count=n, actor=actor)
                    return {"revoked_sessions": n, "role": role,
                            "token_disabled":
                                bool(data.get("disable_token")),
                            **self.controller.status()}
                return self._command(auth, "admin_revoke", data, revoke)
            return 404, {"ok": False, "error": "not found"}

    def _post_session(self, headers, data, client_ip):
        if self.login_limiter.is_limited(client_ip):
            self._log("denied", ip=client_ip, path="/api/session",
                      reason="login_rate_limited")
            return 429, {"ok": False, "error":
                         "za dużo nieudanych prób logowania — "
                         "spróbuj później"}
        norm = {str(k).lower(): v for k, v in headers.items()}
        given = norm.get(TOKEN_HEADER) or str(data.get("token") or "")
        if not given:
            authz = norm.get("authorization") or ""
            given = authz[7:] if authz.lower().startswith("bearer ") \
                else ""
        role = self._token_role(given) if given else None
        if role is None and not given and self._demo_implicit and \
                ipaddress.ip_address(str(client_ip)).is_loopback:
            role = "admin"
        if role is None:
            self.login_limiter.record_failure(client_ip, given)
            self._log("login_fail", ip=client_ip, path="/api/session")
            return 403, {"ok": False,
                         "error": "brak lub zły token roli POWER"}
        old_id = norm.get(SESSION_HEADER) or ""
        old = self.sessions.lookup_entry(old_id, ip=client_ip) \
            if old_id else None
        rotated = bool(old and old["role"] == role)
        session_id, expires = self.sessions.create(
            role, client_ip, fingerprint=self._fingerprint(role),
            replace_id=old_id if rotated else None)
        self._log("login_ok", ip=client_ip, role=role, rotated=rotated)
        return 200, {"ok": True, "session_id": session_id, "role": role,
                     "expires_at": expires, "rotated": rotated,
                     "header": "X-UGV-Power-Session"}


PAGE = """<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>UGV POWER — kontroler domowy</title>
<style>body{font-family:system-ui,sans-serif;margin:0;padding:16px;
max-width:640px;margin-inline:auto;line-height:1.45}
.card{border:1px solid #8884;border-radius:12px;padding:16px;margin:12px 0}
button{font-size:1.05rem;padding:12px 16px;margin:4px;border-radius:10px;
min-height:48px}input{font-size:1rem;padding:10px;width:100%;
box-sizing:border-box;margin:4px 0}.warn{color:#b45309;font-weight:600}
#state{font-size:1.4rem;font-weight:700}</style></head><body>
<h1>UGV POWER</h1>
<p>Kontroler domowy — działa także przy wyłączonym SBC. Wake nie
uzbraja napędu; po uruchomieniu zawsze DISARMED. Wyłączenie nie jest
E-stopem.</p>
<div class="card"><label>Token roli (view/wake/shutdown/admin)
<input id="token" type="password" autocomplete="off"></label>
<button id="login">Zaloguj (sesja)</button>
<button id="logout">Wyloguj / odwołaj sesję</button>
<p id="role"></p></div>
<div class="card"><div id="state">…</div><p id="detail"></p>
<button id="wake">Wybudź SBC</button>
<button id="shutdown">Wyłącz SBC (kontrolowanie)</button>
<button id="restart">Restart SBC</button>
<button id="reset-fault">Reset FAULT po rozbrojeniu (admin)</button>
<p class="warn">Shutdown/restart tylko po potwierdzonym bezpiecznym
zatrzymaniu i rozbrojeniu.</p></div>
<div class="card"><h2>Harmonogram wake (nie arm)</h2>
<label>Godzina <input id="sched-time" type="time"></label>
<button id="sched-save">Zapisz codzienny wake (admin)</button>
<p id="sched"></p></div>
<p id="msg" role="status"></p>
<script>
"use strict";const $=s=>document.querySelector(s);
function headers(){const h={"Content-Type":"application/json"};
const s=sessionStorage.getItem("ugv_power_session");
if(s)h["X-UGV-Power-Session"]=s;return h}
async function api(p,m="GET",body){const r=await fetch(p,{method:m,
headers:headers(),body:body!==undefined?JSON.stringify(body):undefined});
const d=await r.json().catch(()=>({}));
if(!r.ok)throw new Error(d.error||("HTTP "+r.status));return d}
function cmdBody(){const id=()=>crypto.randomUUID?crypto.randomUUID():
Date.now()+"-"+Math.random().toString(36).slice(2);
return{nonce:id(),idempotency_key:id(),ts:Date.now()/1000}}
async function refresh(){try{const d=await api("/api/power/status");
const p=d.power;$("#role").textContent="Rola: "+d.role+
" · tryb: "+(p.demo?"DEMO (mock)":"REAL");
$("#state").textContent=p.state_label_pl;
$("#detail").textContent=(p.online?"online, dane sprzed "+
p.age_s+" s":"BRAK świeżego potwierdzenia (ostatni znany: "+
p.last_known_state+")")+(p.fault?" · "+p.fault:"")+
(p.inactive_reason?" · "+p.inactive_reason:"")+
(p.command?" · komenda "+p.command.action+": "+
(p.command.confirmed===true?"potwierdzona fizycznie":
p.command.confirmed===false?"NIE potwierdzona":
"oczekiwanie na sygnał zwrotny"):"");
$("#sched").textContent="Harmonogram: "+
(p.schedule.map(s=>s.time).join(", ")||"brak");
}catch(e){$("#state").textContent="Brak połączenia / brak uprawnień";
$("#detail").textContent=e.message}}
async function act(a){try{await api("/api/power/"+a,"POST",cmdBody());
$("#msg").textContent="Komenda "+a+" przyjęta — czekam na "+
"potwierdzenie fizyczne w statusie."}catch(e){
$("#msg").textContent="Odrzucono: "+e.message}refresh()}
$("#login").onclick=async()=>{try{const t=$("#token").value;
$("#token").value="";const r=await fetch("/api/session",{method:"POST",
headers:{"Content-Type":"application/json","X-UGV-Power-Token":t},
body:"{}"});const d=await r.json();if(!r.ok)throw new Error(d.error);
sessionStorage.setItem("ugv_power_session",d.session_id);
$("#msg").textContent="Zalogowano: "+d.role}catch(e){
$("#msg").textContent=e.message}refresh()};
$("#logout").onclick=async()=>{try{await api("/api/session","DELETE")}
catch(e){}sessionStorage.removeItem("ugv_power_session");refresh()};
$("#wake").onclick=()=>act("wake");
$("#shutdown").onclick=()=>act("shutdown");
$("#restart").onclick=()=>act("restart");
$("#reset-fault").onclick=()=>act("reset-fault");
$("#sched-save").onclick=async()=>{const t=$("#sched-time").value;
if(!t)return;try{await api("/api/power/schedule","POST",
{...cmdBody(),schedule:[{id:"codzienny",time:t,
days:[0,1,2,3,4,5,6],enabled:true}]});
$("#msg").textContent="Harmonogram wake zapisany (nie uzbraja)."}
catch(e){$("#msg").textContent=e.message}refresh()};
refresh();setInterval(refresh,2000);
</script></body></html>"""


def _csp_header():
    hashes = []
    for tag in ("script", "style"):
        for body in re.findall(rf"<{tag}>(.*?)</{tag}>", PAGE, re.S):
            digest = hashlib.sha256(body.encode()).digest()
            import base64
            hashes.append(f"'sha256-{base64.b64encode(digest).decode()}'")
    joined = " ".join(hashes)
    return (f"default-src 'self'; script-src {joined}; "
            f"style-src {joined}; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'none'; "
            "form-action 'self'")


CSP_HEADER = _csp_header()


def make_handler(app):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            try:
                self.connection.settimeout(15)
            except OSError:
                pass

        def log_message(self, *a):
            pass

        def _headers(self):
            self.send_header("Content-Security-Policy", CSP_HEADER)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-store")

        def send_json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type",
                             "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._headers()
            self.end_headers()
            self.wfile.write(body)

        def _handle(self, method):
            path = urlparse(self.path).path
            if method == "GET" and path in ("/", "/index.html"):
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type",
                                 "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self._headers()
                self.end_headers()
                self.wfile.write(body)
                return
            data = {}
            if method == "POST":
                ctype = (self.headers.get("Content-Type") or "") \
                    .split(";")[0].strip().lower()
                if ctype != "application/json":
                    return self.send_json(
                        {"ok": False, "error":
                         "Content-Type musi być application/json"}, 415)
                try:
                    length = int(self.headers.get("Content-Length", 0))
                except (TypeError, ValueError):
                    length = -1
                if length < 0 or length > MAX_BODY_BYTES:
                    return self.send_json(
                        {"ok": False, "error": "zły rozmiar body"},
                        413 if length > MAX_BODY_BYTES else 400)
                try:
                    raw = self.rfile.read(length) if length else b""
                    data = json.loads(raw or b"{}")
                    if not isinstance(data, dict):
                        raise ValueError
                except Exception:
                    return self.send_json(
                        {"ok": False, "error": "bad json"}, 400)
            code, obj = app.handle(
                method, path, headers=dict(self.headers.items()),
                data=data,
                client_ip=self.client_address[0]
                if self.client_address else None)
            self.send_json(obj, code)

        def do_GET(self):
            self._handle("GET")

        def do_POST(self):
            self._handle("POST")

        def do_DELETE(self):
            self._handle("DELETE")

    return Handler


def make_server(host, port, app):
    return ThreadingHTTPServer((host, port), make_handler(app))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Kontroler domowy POWER UGV (VPN/zaufana sieć)")
    ap.add_argument("--demo", action="store_true",
                    help="mock DEMO (bez tokenów tylko loopback)")
    ap.add_argument("--host", default=None,
                    help="domyślnie UGV_POWER_HOST lub 127.0.0.1; "
                         "dla telefonu podaj adres VPN")
    ap.add_argument("--port", type=int, default=None,
                    help="domyślnie UGV_POWER_PORT lub 8091")
    ap.add_argument("--allowlist", default=None,
                    help="CIDR-y VPN/zaufanej sieci, np. 10.8.0.0/24")
    ap.add_argument("--allow-public-bind", action="store_true",
                    help="jawnie zezwól na bind 0.0.0.0/publiczny "
                         "(wymaga tokenów i --allowlist)")
    ap.add_argument("--real-config", default=None,
                    help="JSON jawnej konfiguracji REAL (enabled, "
                         "interface, device_id, feedback_source, "
                         "hardware_params_confirmed)")
    ap.add_argument("--state-dir", default=None,
                    help="katalog stanu (harmonogram, dziennik); "
                         "domyślnie UGV_POWER_STATE_DIR lub "
                         "~/.local/state/ugv-power")
    args = ap.parse_args(argv)
    tokens = {role: os.environ.get(TOKEN_ENV[role], "") for role in ROLES}
    if not args.demo and not any(tokens.values()):
        ap.error("REAL wymaga tokenów ról UGV_POWER_*_TOKEN "
                 "(brak domyślnych haseł); do testów użyj --demo")
    try:
        host, port = resolve_bind(
            args.host, args.port, has_token=any(tokens.values()),
            allowlist_explicit=bool(args.allowlist or
                                    os.environ.get(
                                        "UGV_POWER_ALLOWLIST")),
            allow_public_bind=args.allow_public_bind)
    except ValueError as exc:
        ap.error(str(exc))
    if args.demo:
        controller = PowerController(create_adapter("demo"))
    else:
        config = None
        if args.real_config:
            try:
                config = json.loads(
                    Path(args.real_config).read_text())
            except Exception as exc:
                ap.error(f"nie można wczytać --real-config: {exc}")
        controller = PowerController(create_adapter("real",
                                                   config=config))
    state_dir = Path(args.state_dir or os.environ.get(
        "UGV_POWER_STATE_DIR") or
        Path.home() / ".local" / "state" / "ugv-power")
    app = HomeControllerApp(
        controller=controller, demo=args.demo, tokens=tokens,
        allowlist=args.allowlist,
        state_path=state_dir / "power-state.json",
        security_log_path=state_dir / "power-security.jsonl")
    app.start_background()
    roles = ",".join(r for r, t in tokens.items() if t) or \
        "brak (jawne DEMO, tylko loopback)"
    print(f"Kontroler domowy POWER: http://{host}:{port} "
          f"({'DEMO/mock' if args.demo else 'REAL'}, role: {roles}; "
          f"adapter aktywny: {controller.adapter.active})")
    if not controller.adapter.active:
        print("UWAGA: " + controller.adapter.inactive_reason)
    try:
        make_server(host, port, app).serve_forever()
    finally:
        app.close()


if __name__ == "__main__":
    main()

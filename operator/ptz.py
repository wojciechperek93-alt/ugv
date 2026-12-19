"""PTZ kamer (Q1) + zabezpieczenia SSRF (CYBER-3/5).

Ustawienia panelu per kamera:
  ptz1_type: "http" | "onvif" | "" (brak PTZ)
  ptz1_url:  HTTP — szablon URL z {action}/{pan}/{tilt}/{zoom};
             ONVIF — endpoint usługi PTZ, profil z ptz1_profile.

Bezpieczeństwo połączeń do kamer:
- Allowlista zarejestrowanych kamer: env UGV_CAMERA_ALLOWLIST =
  "host:port,host2:port" (port opcjonalny = port schematu). Rzeczywiste
  połączenie (bez wstrzykniętego opener-a testowego) do adresu spoza
  allowlisty jest odrzucane; pusta allowlista = brak połączeń do kamer
  (fail-closed), dopóki operator jej nie skonfiguruje.
- Walidacja po DNS: nazwa z allowlisty musi rozwiązywać się na adres
  prywatny/loopback/link-local albo adres jawnie wpisany na allowliście
  (ochrona przed DNS-rebinding na adres publiczny). Dla HTTP połączenie
  idzie na zwalidowany adres IP z nagłówkiem Host (brak drugiego
  rozwiązania nazwy między walidacją a połączeniem); dla HTTPS nazwa
  zostaje (walidacja certyfikatu).
- Redirecty są odrzucane (3xx = błąd, także przy opener-ze testowym).
- Poświadczenia wyłącznie z env, osobne per kamera:
  UGV_CAMERA1_USER/UGV_CAMERA1_PASS, UGV_CAMERA2_USER/UGV_CAMERA2_PASS
  (fallback historyczny UGV_PTZ_USER/UGV_PTZ_PASSWORD). Nigdy w URL,
  logu ani UI; komunikaty błędów są redagowane.
- Parametry ONVIF/XML walidowane (akcja z tabeli, profil o ograniczonym
  alfabecie, escape XML), limity timeoutu i rozmiaru odpowiedzi.
"""
import base64, ipaddress, os, re, socket, urllib.error, urllib.request
from urllib.parse import urlparse, urlunparse
from xml.sax.saxutils import escape as xml_escape

try:  # redakcja sekretów współdzielona z dziennikiem security
    from security import redact_secrets
except Exception:  # pragma: no cover - ptz używane samodzielnie
    def redact_secrets(text, secret_values=()):
        out = str(text or "")
        for value in secret_values or ():
            if value and len(str(value)) >= 4:
                out = out.replace(str(value), "***")
        return re.sub(r"(https?://)[^/@\s]+@", r"\1***@", out)

ACTIONS = {  # action -> (pan, tilt, zoom) prędkości względne -1..1
    "left": (-0.5, 0.0, 0.0), "right": (0.5, 0.0, 0.0),
    "up": (0.0, 0.5, 0.0), "down": (0.0, -0.5, 0.0),
    "zoom_in": (0.0, 0.0, 0.5), "zoom_out": (0.0, 0.0, -0.5),
    "stop": (0.0, 0.0, 0.0), "home": (0.0, 0.0, 0.0),
}
MAX_RESPONSE_BYTES = 64 * 1024
MAX_TIMEOUT_S = 5.0
_PROFILE_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_PLACEHOLDERS = ("{action}", "{pan}", "{tilt}", "{zoom}")


def _fill_template(url, action="stop", pan=0, tilt=0, zoom=0):
    return (url.replace("{action}", str(action))
            .replace("{pan}", str(pan)).replace("{tilt}", str(tilt))
            .replace("{zoom}", str(zoom)))


def parse_allowlist(raw=None, env=None):
    """UGV_CAMERA_ALLOWLIST -> [(host, port|None)]; błędne wpisy pomijane
    tylko po odrzuceniu całości? Nie: błędny wpis = ValueError, żeby
    literówka nie po cichu zmieniała polityki."""
    env = os.environ if env is None else env
    raw = env.get("UGV_CAMERA_ALLOWLIST", "") if raw is None else raw
    entries = []
    for part in str(raw or "").split(","):
        part = part.strip().lower()
        if not part:
            continue
        host, port = part, None
        if part.startswith("["):  # [::1]:8080
            end = part.find("]")
            if end < 0:
                raise ValueError(f"allowlista kamer: zły wpis {part!r}")
            host, rest = part[1:end], part[end + 1:]
            if rest.startswith(":"):
                port = rest[1:]
            elif rest:
                raise ValueError(f"allowlista kamer: zły wpis {part!r}")
        elif part.count(":") == 1:
            host, port = part.rsplit(":", 1)
        if not host or any(c in host for c in " /@#?"):
            raise ValueError(f"allowlista kamer: zły host {part!r}")
        if port is not None:
            try:
                port = int(port)
            except ValueError:
                raise ValueError(
                    f"allowlista kamer: zły port {part!r}") from None
            if not 1 <= port <= 65535:
                raise ValueError(f"allowlista kamer: port poza zakresem "
                                 f"{part!r}")
        entries.append((host, port))
    return entries


def _url_host_port(u):
    try:
        port = u.port
    except ValueError:
        raise ValueError("URL kamery: zły port") from None
    return (u.hostname or "").lower(), port or (443 if u.scheme == "https"
                                                else 80)


def _allowlist_match(host, port, entries):
    return any(host == h and (p is None or p == port) for h, p in entries)


def validate_url(url, what="URL", enforce_allowlist=False, env=None):
    """http(s) bez userinfo albo ValueError; pusty -> ''.

    enforce_allowlist=True dodatkowo wymaga host:port na
    UGV_CAMERA_ALLOWLIST (używane przy zapisie ustawień, gdy allowlista
    jest skonfigurowana)."""
    url = str(url or "").strip()
    if not url:
        return ""
    if len(url) > 500 or any(ord(c) < 0x20 or c == " " for c in url):
        raise ValueError(f"{what}: niedozwolone znaki/długość URL")
    filled = _fill_template(url)
    if "{" in filled or "}" in filled:
        raise ValueError(f"{what}: dozwolone tylko placeholdery "
                         "{action}/{pan}/{tilt}/{zoom}")
    u = urlparse(filled)
    if u.scheme not in ("http", "https") or not u.netloc or not u.hostname:
        raise ValueError(f"{what}: wymagany adres http(s)://…")
    if u.username or u.password:
        raise ValueError(f"{what}: poświadczenia nie mogą być w URL "
                         "(użyj UGV_CAMERA1_USER/UGV_CAMERA1_PASS itd.)")
    if u.fragment:
        raise ValueError(f"{what}: fragment # niedozwolony w URL kamery")
    host, port = _url_host_port(u)
    if enforce_allowlist:
        entries = parse_allowlist(env=env)
        if not _allowlist_match(host, port, entries):
            raise ValueError(
                f"{what}: {host}:{port} poza allowlistą kamer "
                "(UGV_CAMERA_ALLOWLIST)")
    return url


def _camera_credentials(camera, env=None):
    env = os.environ if env is None else env
    if camera in (1, 2):
        user = env.get(f"UGV_CAMERA{camera}_USER")
        pw = env.get(f"UGV_CAMERA{camera}_PASS")
        if user:
            return user, pw or ""
    return env.get("UGV_PTZ_USER"), env.get("UGV_PTZ_PASSWORD") or ""


def _headers(camera=None, env=None):
    user, pw = _camera_credentials(camera, env=env)
    if user:
        token = base64.b64encode(f"{user}:{pw}".encode()).decode()
        return {"Authorization": f"Basic {token}"}
    return {}


def _secret_values(camera=None, env=None):
    env = os.environ if env is None else env
    values = []
    for cam in ((camera,) if camera in (1, 2) else (1, 2)):
        user, pw = _camera_credentials(cam, env=env)
        values += [user, pw]
    values += [env.get("UGV_PTZ_USER"), env.get("UGV_PTZ_PASSWORD")]
    return [v for v in values if v]


def _resolve(host, port, resolver=None):
    """Adresy IP hosta; resolver wstrzykiwalny w testach."""
    if resolver is not None:
        return [str(ip) for ip in resolver(host, port)]
    infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    return sorted({info[4][0] for info in infos})


def _check_allowlist_dns(url, env=None, resolver=None):
    """Zwraca URL do połączenia (HTTP: zwalidowane IP + Host) albo
    rzuca ValueError. Wywoływane przed każdym rzeczywistym połączeniem
    oraz — gdy allowlista jest ustawiona — także przy opener-ze
    testowym, żeby testy mockowały tę samą politykę."""
    entries = parse_allowlist(env=env)
    u = urlparse(url)
    host, port = _url_host_port(u)
    if not entries:
        raise ValueError("brak allowlisty kamer (UGV_CAMERA_ALLOWLIST) — "
                         "połączenia do kamer zablokowane (fail-closed)")
    if not _allowlist_match(host, port, entries):
        raise ValueError(f"kamera {host}:{port} poza allowlistą "
                         "(UGV_CAMERA_ALLOWLIST)")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return url, None  # jawnie zarejestrowany adres IP
    resolved = _resolve(host, port, resolver=resolver)
    if not resolved:
        raise ValueError(f"kamera {host}: DNS bez adresu")
    allowed_ips = {h for h, p in entries if p is None or p == port}
    for ip_text in resolved:
        try:
            ip = ipaddress.ip_address(ip_text)
        except ValueError:
            raise ValueError(f"kamera {host}: DNS zwrócił zły adres") \
                from None
        if ip_text in allowed_ips:
            continue
        if not (ip.is_private or ip.is_loopback or ip.is_link_local):
            raise ValueError(
                f"kamera {host}: DNS rozwiązuje się na adres publiczny "
                f"{ip_text} (możliwy DNS-rebinding) — odrzucono")
    if u.scheme == "http":
        # Połączenie na zwalidowane IP; Host zachowuje nazwę kamery.
        ip0 = resolved[0]
        netloc = f"[{ip0}]:{port}" if ":" in ip0 else f"{ip0}:{port}"
        return urlunparse(u._replace(netloc=netloc)), host
    return url, None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # 3xx wraca jako HTTPError, nie podążamy za nim


def _real_opener():
    return urllib.request.build_opener(_NoRedirect).open


def _open_checked(req, timeout, opener, camera=None, env=None):
    """Wykonaj żądanie z limitami; zwraca kod HTTP albo rzuca
    RuntimeError (redirect / za duża odpowiedź / błąd kamery)."""
    timeout = max(0.1, min(MAX_TIMEOUT_S, float(timeout)))
    open_fn = opener or _real_opener()
    try:
        with open_fn(req, timeout=timeout) as r:
            code = getattr(r, "status", 200)
            final = r.geturl() if hasattr(r, "geturl") else None
            if final:
                fu, ou = urlparse(final), urlparse(req.full_url)
                if (fu.hostname or "").lower() != \
                        (ou.hostname or "").lower():
                    raise RuntimeError(
                        "kamera próbowała przekierować na inny host — "
                        "odrzucono")
            if 300 <= code < 400:
                raise RuntimeError(
                    f"kamera zwróciła redirect HTTP {code} — odrzucono")
            read = getattr(r, "read", None)
            if callable(read):
                body = read(MAX_RESPONSE_BYTES + 1)
                if body and len(body) > MAX_RESPONSE_BYTES:
                    raise RuntimeError("odpowiedź kamery przekracza limit "
                                       f"{MAX_RESPONSE_BYTES} B")
            return code
    except urllib.error.HTTPError as exc:
        if 300 <= exc.code < 400:
            raise RuntimeError(
                f"kamera zwróciła redirect HTTP {exc.code} — odrzucono") \
                from None
        raise
    except RuntimeError:
        raise
    except Exception as exc:
        raise RuntimeError(redact_secrets(
            f"{type(exc).__name__}: {exc}",
            _secret_values(camera, env=env))[:160]) from None


def probe_url(url, timeout=2.0, opener=None, camera=None, env=None,
              resolver=None):
    """Realne sprawdzenie dostępności: HEAD, przy odmowie GET.
    Zwraca {available, status?, error?}; nigdy nie udaje sukcesu.
    Adres spoza allowlisty = niedostępny z jasną przyczyną (bez
    wykonywania połączenia)."""
    if not url:
        return {"available": False, "configured": False,
                "error": "brak adresu"}
    try:
        validate_url(url, "kamera")
        entries = parse_allowlist(env=env)
        if opener is None or entries:
            target, host_header = _check_allowlist_dns(
                url, env=env, resolver=resolver)
        else:
            target, host_header = url, None  # opener testowy, brak polityki
    except ValueError as exc:
        return {"available": False, "configured": True,
                "error": redact_secrets(str(exc),
                                        _secret_values(camera, env=env))}
    headers = _headers(camera, env=env)
    if host_header:
        headers["Host"] = host_header
    last = None
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(target, method=method, headers=headers)
        try:
            code = _open_checked(req, timeout, opener, camera=camera,
                                 env=env)
            return {"available": code < 400, "configured": True,
                    "status": code}
        except urllib.error.HTTPError as exc:
            # 401/403 = urządzenie odpowiada, ale odmawia: niedostępne
            # dla operatora, z jasną przyczyną.
            return {"available": False, "configured": True,
                    "status": exc.code, "error": f"HTTP {exc.code}"}
        except RuntimeError as exc:
            last = exc
            if "redirect" in str(exc) or "limit" in str(exc):
                break
    return {"available": False, "configured": True,
            "error": redact_secrets(str(last),
                                    _secret_values(camera, env=env))[:160]}


def _validate_profile(profile):
    profile = str(profile or "Profile_1")
    if not _PROFILE_RE.match(profile):
        raise ValueError("profil ONVIF: dozwolone 1-64 znaki "
                         "[A-Za-z0-9_.-]")
    return profile


def _onvif_body(action, profile):
    if action not in ACTIONS:
        raise ValueError(f"nieznana akcja PTZ: {action!r}")
    profile = xml_escape(_validate_profile(profile))
    pan, tilt, zoom = ACTIONS[action]
    for value in (pan, tilt, zoom):  # typy/zakresy przed wstawieniem w XML
        if not isinstance(value, float) or not -1.0 <= value <= 1.0:
            raise ValueError("prędkość PTZ poza zakresem -1..1")
    if action == "stop":
        inner = (f"<tptz:Stop><tptz:ProfileToken>{profile}</tptz:ProfileToken>"
                 "<tptz:PanTilt>true</tptz:PanTilt>"
                 "<tptz:Zoom>true</tptz:Zoom></tptz:Stop>")
    elif action == "home":
        inner = (f"<tptz:GotoHomePosition><tptz:ProfileToken>{profile}"
                 "</tptz:ProfileToken></tptz:GotoHomePosition>")
    else:
        inner = (f"<tptz:ContinuousMove><tptz:ProfileToken>{profile}"
                 "</tptz:ProfileToken><tptz:Velocity>"
                 f'<tt:PanTilt x="{pan:.3f}" y="{tilt:.3f}"/>'
                 f'<tt:Zoom x="{zoom:.3f}"/></tptz:Velocity>'
                 "</tptz:ContinuousMove>")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
            'xmlns:tt="http://www.onvif.org/ver10/schema">'
            f"<s:Body>{inner}</s:Body></s:Envelope>").encode()


def ptz_command(settings, camera, action, opener=None, timeout=3.0,
                env=None, resolver=None):
    """Wykonaj ruch PTZ wg configu. Zwraca {ok, ...} albo rzuca
    ValueError (zła akcja/brak configu/allowlista) / RuntimeError
    (kamera odmawia/redirect)."""
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError(f"nieznana akcja PTZ: {action!r}")
    if isinstance(camera, bool) or camera not in (1, 2):
        raise ValueError("kamera PTZ: 1 albo 2")
    ptype = str(settings.get(f"ptz{camera}_type") or "").lower()
    url = validate_url(settings.get(f"ptz{camera}_url"),
                       f"PTZ kamera {camera}")
    if ptype not in ("http", "onvif") or not url:
        raise ValueError(f"PTZ kamery {camera} nieskonfigurowane "
                         "(typ http/onvif + URL w Ustawieniach)")
    pan, tilt, zoom = ACTIONS[action]
    target = _fill_template(url, action, pan, tilt, zoom) \
        if ptype == "http" else url
    entries = parse_allowlist(env=env)
    host_header = None
    if opener is None or entries:
        target, host_header = _check_allowlist_dns(
            target, env=env, resolver=resolver)
    headers = _headers(camera, env=env)
    if host_header:
        headers["Host"] = host_header
    if ptype == "http":
        req = urllib.request.Request(target, method="GET", headers=headers)
    else:
        profile = _validate_profile(
            settings.get(f"ptz{camera}_profile") or "Profile_1")
        req = urllib.request.Request(
            target, data=_onvif_body(action, profile), method="POST",
            headers={**headers,
                     "Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        code = _open_checked(req, timeout, opener, camera=camera, env=env)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"kamera PTZ odrzuciła komendę: HTTP {exc.code}") \
            from None
    except RuntimeError as exc:
        raise RuntimeError(redact_secrets(
            f"PTZ niedostępne: {exc}",
            _secret_values(camera, env=env))[:200]) from None
    if code >= 400:
        raise RuntimeError(f"kamera PTZ odrzuciła komendę: HTTP {code}")
    return {"ok": True, "camera": camera, "action": action,
            "type": ptype, "status": code}


def ptz_status(settings, opener=None, env=None, resolver=None):
    """Konfiguracja + realna dostępność endpointów PTZ (bez URL-i
    i poświadczeń w odpowiedzi)."""
    out = {}
    for camera in (1, 2):
        ptype = str(settings.get(f"ptz{camera}_type") or "").lower()
        url = settings.get(f"ptz{camera}_url") or ""
        configured = ptype in ("http", "onvif") and bool(url)
        entry = {"configured": configured, "type": ptype or None,
                 "available": False}
        if configured:
            probe = probe_url(_fill_template(url), opener=opener,
                              camera=camera, env=env, resolver=resolver)
            entry.update(probe)
            entry["configured"] = True
        out[f"camera{camera}"] = entry
    return out

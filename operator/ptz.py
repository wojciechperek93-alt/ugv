"""PTZ kamer (Q1): konfiguracyjnie, tylko gdy kamera wspiera.

Ustawienia panelu per kamera:
  ptz1_type: "http" | "onvif" | "" (brak PTZ)
  ptz1_url:  HTTP — szablon URL z {action}/{pan}/{tilt}/{zoom}
             (np. http://kamera/ptz?action={action}&pan={pan});
             ONVIF — endpoint usługi PTZ
             (np. http://kamera/onvif/ptz_service), profil z
             ptz1_profile (domyślnie Profile_1).
Poświadczenia NIGDY w URL/configu: opcjonalnie env UGV_PTZ_USER /
UGV_PTZ_PASSWORD (Basic auth). URL z userinfo jest odrzucany.
Dostępność jest sprawdzana realnym żądaniem (probe), nie deklarowana.
"""
import base64, os, urllib.error, urllib.request
from urllib.parse import urlparse

ACTIONS = {  # action -> (pan, tilt, zoom) prędkości względne -1..1
    "left": (-0.5, 0.0, 0.0), "right": (0.5, 0.0, 0.0),
    "up": (0.0, 0.5, 0.0), "down": (0.0, -0.5, 0.0),
    "zoom_in": (0.0, 0.0, 0.5), "zoom_out": (0.0, 0.0, -0.5),
    "stop": (0.0, 0.0, 0.0), "home": (0.0, 0.0, 0.0),
}


def validate_url(url, what="URL"):
    """http(s) bez userinfo albo ValueError; pusty -> ''."""
    url = str(url or "").strip()
    if not url:
        return ""
    u = urlparse(url.replace("{action}", "stop").replace("{pan}", "0")
                 .replace("{tilt}", "0").replace("{zoom}", "0"))
    if u.scheme not in ("http", "https") or not u.netloc:
        raise ValueError(f"{what}: wymagany adres http(s)://…")
    if u.username or u.password:
        raise ValueError(f"{what}: poświadczenia nie mogą być w URL "
                         "(użyj UGV_PTZ_USER/UGV_PTZ_PASSWORD)")
    return url


def _headers():
    user, pw = os.environ.get("UGV_PTZ_USER"), os.environ.get("UGV_PTZ_PASSWORD")
    if user:
        token = base64.b64encode(f"{user}:{pw or ''}".encode()).decode()
        return {"Authorization": f"Basic {token}"}
    return {}


def probe_url(url, timeout=2.0, opener=None):
    """Realne sprawdzenie dostępności: HEAD, przy odmowie GET (1 bajt).
    Zwraca {available, status?, error?}; nigdy nie udaje sukcesu."""
    if not url:
        return {"available": False, "configured": False,
                "error": "brak adresu"}
    open_fn = opener or urllib.request.urlopen
    last = None
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers=_headers())
        try:
            with open_fn(req, timeout=timeout) as r:
                code = getattr(r, "status", 200)
                return {"available": code < 400, "configured": True,
                        "status": code}
        except urllib.error.HTTPError as exc:
            # 401/403 = urządzenie odpowiada, ale odmawia: niedostępne
            # dla operatora, z jasną przyczyną.
            return {"available": False, "configured": True,
                    "status": exc.code,
                    "error": f"HTTP {exc.code}"}
        except Exception as exc:
            last = exc
    return {"available": False, "configured": True,
            "error": f"{type(last).__name__}: {last}"[:160]}


def _onvif_body(action, profile):
    pan, tilt, zoom = ACTIONS[action]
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
                 f'<tt:PanTilt x="{pan}" y="{tilt}"/>'
                 f'<tt:Zoom x="{zoom}"/></tptz:Velocity>'
                 "</tptz:ContinuousMove>")
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:tptz="http://www.onvif.org/ver20/ptz/wsdl" '
            'xmlns:tt="http://www.onvif.org/ver10/schema">'
            f"<s:Body>{inner}</s:Body></s:Envelope>").encode()


def ptz_command(settings, camera, action, opener=None, timeout=3.0):
    """Wykonaj ruch PTZ wg configu. Zwraca {ok, ...} albo rzuca
    ValueError (zła akcja/brak configu) / RuntimeError (kamera odmawia)."""
    if action not in ACTIONS:
        raise ValueError(f"nieznana akcja PTZ: {action!r}")
    if camera not in (1, 2):
        raise ValueError("kamera PTZ: 1 albo 2")
    ptype = str(settings.get(f"ptz{camera}_type") or "").lower()
    url = validate_url(settings.get(f"ptz{camera}_url"), f"PTZ kamera {camera}")
    if ptype not in ("http", "onvif") or not url:
        raise ValueError(f"PTZ kamery {camera} nieskonfigurowane "
                         "(typ http/onvif + URL w Ustawieniach)")
    open_fn = opener or urllib.request.urlopen
    if ptype == "http":
        pan, tilt, zoom = ACTIONS[action]
        target = (url.replace("{action}", action)
                  .replace("{pan}", str(pan)).replace("{tilt}", str(tilt))
                  .replace("{zoom}", str(zoom)))
        req = urllib.request.Request(target, method="GET", headers=_headers())
    else:
        profile = str(settings.get(f"ptz{camera}_profile")
                      or "Profile_1")[:64]
        req = urllib.request.Request(
            url, data=_onvif_body(action, profile), method="POST",
            headers={**_headers(),
                     "Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        with open_fn(req, timeout=timeout) as r:
            code = getattr(r, "status", 200)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"kamera PTZ odrzuciła komendę: HTTP {exc.code}") \
            from None
    except Exception as exc:
        raise RuntimeError(f"PTZ niedostępne: {exc}") from None
    if code >= 400:
        raise RuntimeError(f"kamera PTZ odrzuciła komendę: HTTP {code}")
    return {"ok": True, "camera": camera, "action": action,
            "type": ptype, "status": code}


def ptz_status(settings, opener=None):
    """Konfiguracja + realna dostępność endpointów PTZ."""
    out = {}
    for camera in (1, 2):
        ptype = str(settings.get(f"ptz{camera}_type") or "").lower()
        url = settings.get(f"ptz{camera}_url") or ""
        configured = ptype in ("http", "onvif") and bool(url)
        entry = {"configured": configured, "type": ptype or None,
                 "available": False}
        if configured:
            probe = probe_url(
                url.replace("{action}", "stop").replace("{pan}", "0")
                   .replace("{tilt}", "0").replace("{zoom}", "0"),
                opener=opener)
            entry.update(probe)
            entry["configured"] = True
        out[f"camera{camera}"] = entry
    return out

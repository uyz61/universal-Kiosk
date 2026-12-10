#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Home Assistant Universal Kiosk — Windows Duvar Tableti Uygulamasi
- Tek dosya, harici pip paketi gerektirmez (sadece Python standart kutuphanesi).
- Cift tiklandiginda aninda sade dokunmatik Ayar Penceresi acilir.
- Home Assistant kullanici adi ve parolasi Windows DPAPI ile sifrelenerek saklanir
  ve Kiosk acildiginda oturum otomatik olarak acilir (login ekrani gorunmez).
- Restart / kapanip acilma sonrasinda (--autostart) dogrudan tam ekran Kiosk acilir.
"""

import base64
import ctypes
import json
import math
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

APP_NAME = "UniversalKiosk"
APPDATA_DIR = os.path.join(
    os.environ.get("APPDATA") or os.path.dirname(os.path.abspath(__file__)),
    APP_NAME,
)
LOCALDATA_DIR = os.path.join(
    os.environ.get("LOCALAPPDATA") or APPDATA_DIR,
    APP_NAME,
)
SETTINGS_FILE = os.path.join(APPDATA_DIR, "settings.json")
LOG_FILE = os.path.join(APPDATA_DIR, "kiosk.log")
PROFILE_DIR = os.path.join(LOCALDATA_DIR, "KioskBrowserProfile")
STARTUP_VBS = os.path.join(
    os.environ.get("APPDATA", ""),
    "Microsoft",
    "Windows",
    "Start Menu",
    "Programs",
    "Startup",
    "UniversalKiosk_Autostart.vbs",
)
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "UniversalKioskWallAgent"

DEFAULT_SETTINGS = {
    "ha_url": os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/"),
    "ha_username": os.environ.get("HA_USERNAME", ""),
    "ha_password_dpapi": "",
    "auto_login": True,
    "ha_token": os.environ.get("HA_TOKEN", ""),
    "tablet_id": os.environ.get("TABLET_ID", "salon_tablet"),
    "dashboard_path": os.environ.get("DASHBOARD_PATH", "/lovelace-wall/0"),
    "listen_port": int(os.environ.get("KIOSK_PORT", "8765")),
    "brightness": 85,
    "volume": 65,
    "muted": False,
    "screensaver_timeout": 180,
    "no_motion_screensaver": True,
    "auto_aspect_ratio": True,
    "camera_wake": True,
    "autostart": True,
    "heartbeat_sec": 20,
}

SECRET_KEYS = {"ha_token", "ha_password", "ha_password_dpapi"}

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
BROWSER_PROC = None
HTTP_SERVER = None
BOUND_PORT = DEFAULT_SETTINGS["listen_port"]
AGENT_STARTED = False
AGENT_LOCK = threading.Lock()
RUNTIME_AUTH = {"access_token": "", "refresh_token": "", "expires": 0}


def ensure_dirs():
    for d in (APPDATA_DIR, LOCALDATA_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass


def log_msg(msg):
    try:
        ensure_dirs()
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def show_popup(title, text, is_error=False):
    log_msg(f"{'ERROR' if is_error else 'INFO'}: {title} - {text}")
    try:
        flags = 0x10 if is_error else 0x40
        ctypes.windll.user32.MessageBoxW(0, str(text), str(title), flags)
    except Exception:
        pass


def run_silent(cmd):
    try:
        subprocess.run(
            cmd,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=NO_WINDOW,
        )
    except Exception:
        pass


def normalize_url(url_text):
    u = str(url_text or "").strip().rstrip("/")
    if u and not u.startswith(("http://", "https://")):
        u = "http://" + u
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "http://homeassistant.local:8123"
    return f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"


def normalize_path(path_text):
    p = str(path_text or "").strip()
    if not p:
        return "/"
    if not p.startswith("/"):
        p = "/" + p
    return p


# --- Windows DPAPI Local Password Encryption (Zero External Packages) ---

class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def dpapi_protect(plaintext):
    """Encrypt secret for the current Windows user account via CryptProtectData."""
    text = str(plaintext or "")
    if not text:
        return ""
    raw = text.encode("utf-8")
    if os.name == "nt":
        try:
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            buf = ctypes.create_string_buffer(raw, len(raw))
            blob_in = _DATA_BLOB(len(raw), buf)
            blob_out = _DATA_BLOB()
            if crypt32.CryptProtectData(
                ctypes.byref(blob_in),
                "UniversalKioskHA",
                None,
                None,
                None,
                0x01,  # CRYPTPROTECT_UI_FORBIDDEN
                ctypes.byref(blob_out),
            ):
                try:
                    encrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return base64.b64encode(encrypted).decode("ascii")
                finally:
                    kernel32.LocalFree(blob_out.pbData)
        except Exception as exc:
            log_msg(f"DPAPI protect error: {exc}")
            return ""
    # Non-Windows fallback (only used during automated cross-platform tests)
    return "b64:" + base64.b64encode(raw).decode("ascii")


def dpapi_unprotect(encoded):
    """Decrypt secret protected with CryptProtectData for the current Windows user."""
    val = str(encoded or "").strip()
    if not val:
        return ""
    if val.startswith("b64:") and os.name != "nt":
        try:
            return base64.b64decode(val[4:]).decode("utf-8")
        except Exception:
            return ""
    if os.name == "nt":
        try:
            raw = base64.b64decode(val)
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            buf = ctypes.create_string_buffer(raw, len(raw))
            blob_in = _DATA_BLOB(len(raw), buf)
            blob_out = _DATA_BLOB()
            if crypt32.CryptUnprotectData(
                ctypes.byref(blob_in),
                None,
                None,
                None,
                None,
                0x01,
                ctypes.byref(blob_out),
            ):
                try:
                    decrypted = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return decrypted.decode("utf-8")
                finally:
                    kernel32.LocalFree(blob_out.pbData)
        except Exception as exc:
            log_msg(f"DPAPI unprotect error: {exc}")
    return ""


def get_saved_ha_password(cfg=None):
    source = cfg if cfg is not None else SETTINGS
    return dpapi_unprotect(source.get("ha_password_dpapi", ""))


def load_settings():
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception as exc:
            log_msg(f"load_settings error: {exc}")
    # Ensure plain-text ha_password is never left on disk
    if "ha_password" in cfg:
        plain = str(cfg.pop("ha_password") or "")
        if plain and not cfg.get("ha_password_dpapi"):
            cfg["ha_password_dpapi"] = dpapi_protect(plain)
    cfg["ha_url"] = normalize_url(cfg.get("ha_url", DEFAULT_SETTINGS["ha_url"]))
    cfg["dashboard_path"] = normalize_path(cfg.get("dashboard_path", "/"))
    return cfg


def save_settings(new_cfg):
    ensure_dirs()
    cfg = load_settings()
    for key in DEFAULT_SETTINGS:
        if key in new_cfg:
            if key == "ha_token":
                val = str(new_cfg[key]).strip()
                if val:
                    cfg[key] = val
                continue
            if key == "ha_password_dpapi":
                continue
            cfg[key] = new_cfg[key]
    if "ha_password" in new_cfg:
        pwd = str(new_cfg.get("ha_password") or "")
        if pwd:
            cfg["ha_password_dpapi"] = dpapi_protect(pwd)
    if new_cfg.get("clear_ha_password"):
        cfg["ha_password_dpapi"] = ""
    cfg["ha_url"] = normalize_url(cfg.get("ha_url", ""))
    cfg["dashboard_path"] = normalize_path(cfg.get("dashboard_path", "/"))
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except Exception as exc:
        log_msg(f"save_settings error: {exc}")
    return cfg


SETTINGS = load_settings()


# --- Home Assistant Automatic Username/Password Login + CDP Session Injection ---

def _http_json_post(url, payload, timeout=8):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_form_post(url, form_fields, timeout=8):
    data = urllib.parse.urlencode(form_fields).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ha_authenticate_user(ha_url, username, password, timeout=8):
    """
    Authenticate against Home Assistant's official OAuth2 Login Flow API.
    Returns (hass_tokens_dict, error_message_or_None).
    """
    base = normalize_url(ha_url)
    user = str(username or "").strip()
    pwd = str(password or "")
    if not user or not pwd:
        return None, "Kullanıcı adı veya parola boş."

    client_id = f"{base}/"
    redirect_uri = f"{base}/?auth_callback=1"

    try:
        # Step 1: Start Home Assistant auth login flow
        flow = _http_json_post(
            f"{base}/auth/login_flow",
            {
                "client_id": client_id,
                "handler": ["homeassistant", None],
                "redirect_uri": redirect_uri,
            },
            timeout=timeout,
        )
        flow_id = flow.get("flow_id")
        if not flow_id:
            return None, "Home Assistant oturum akışı başlatılamadı."

        # Step 2: Submit username and password
        step = _http_json_post(
            f"{base}/auth/login_flow/{urllib.parse.quote(str(flow_id), safe='')}",
            {
                "client_id": client_id,
                "username": user,
                "password": pwd,
            },
            timeout=timeout,
        )

        if step.get("type") == "form":
            step_id = str(step.get("step_id", ""))
            errors = step.get("errors") or {}
            if "mfa" in step_id.lower() or "code" in str(step.get("data_schema", "")).lower():
                return None, "Bu hesapta 2FA/MFA açık. Duvar tableti için MFA'sız yerel bir HA kullanıcısı oluşturun."
            if errors:
                return None, "Kullanıcı adı veya parola hatalı."
            return None, "Home Assistant ek doğrulama adımı istedi."

        if step.get("type") != "create_entry" or not step.get("result"):
            return None, "Giriş doğrulanamadı (beklenmeyen HA yanıtı)."

        auth_code = str(step["result"])

        # Step 3: Exchange authorization code for access_token & refresh_token
        token_resp = _http_form_post(
            f"{base}/auth/token",
            {
                "grant_type": "authorization_code",
                "code": auth_code,
                "client_id": client_id,
            },
            timeout=timeout,
        )
        access_token = token_resp.get("access_token")
        refresh_token = token_resp.get("refresh_token")
        expires_in = int(token_resp.get("expires_in", 1800))
        if not access_token or not refresh_token:
            return None, "HA erişim anahtarı alınamadı."

        hass_tokens = {
            "hassUrl": base,
            "clientId": client_id,
            "expires": int(time.time() * 1000) + (expires_in * 1000),
            "refresh_token": refresh_token,
            "access_token": access_token,
            "expires_in": expires_in,
        }
        RUNTIME_AUTH["access_token"] = access_token
        RUNTIME_AUTH["refresh_token"] = refresh_token
        RUNTIME_AUTH["expires"] = time.time() + max(60, expires_in - 60)
        return hass_tokens, None

    except urllib.error.HTTPError as err:
        if err.code in (400, 401, 403):
            return None, f"Kullanıcı adı veya parola reddedildi (HTTP {err.code})."
        return None, f"Home Assistant giriş hatası (HTTP {err.code})."
    except Exception as exc:
        return None, f"Bağlantı hatası: {exc}"


def ha_refresh_runtime_token(ha_url):
    """Refresh in-memory access token for heartbeat when user uses username/password."""
    rt = RUNTIME_AUTH.get("refresh_token", "")
    if not rt:
        return ""
    base = normalize_url(ha_url)
    try:
        resp = _http_form_post(
            f"{base}/auth/token",
            {
                "grant_type": "refresh_token",
                "refresh_token": rt,
                "client_id": f"{base}/",
            },
            timeout=6,
        )
        tok = resp.get("access_token", "")
        exp = int(resp.get("expires_in", 1800))
        if tok:
            RUNTIME_AUTH["access_token"] = tok
            RUNTIME_AUTH["expires"] = time.time() + max(60, exp - 60)
            return tok
    except Exception:
        pass
    return ""


def find_free_local_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _recv_exact(sock, n):
    chunks = bytearray()
    while len(chunks) < n:
        part = sock.recv(n - len(chunks))
        if not part:
            raise ConnectionError("WebSocket closed unexpectedly")
        chunks.extend(part)
    return bytes(chunks)


def _ws_send_text(sock, text):
    payload = text.encode("utf-8")
    length = len(payload)
    header = bytearray([0x81])  # FIN + text frame
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    mask = os.urandom(4)
    header.extend(mask)
    masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
    sock.sendall(bytes(header) + masked)


def _ws_recv_frame(sock):
    b1, b2 = _recv_exact(sock, 2)
    opcode = b1 & 0x0F
    is_masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        length = struct.unpack("!H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", _recv_exact(sock, 8))[0]
    mask = _recv_exact(sock, 4) if is_masked else None
    data = _recv_exact(sock, length) if length else b""
    if mask:
        data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
    return opcode, data


def cdp_eval_js(ws_url, expression, timeout=6.0):
    """Minimal pure-stdlib RFC 6455 WebSocket client for localhost Edge/Chrome CDP."""
    parsed = urllib.parse.urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost"):
        raise ValueError("Refusing non-localhost CDP WebSocket")
    port = parsed.port or 80
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query

    sock = socket.create_connection((host, port), timeout=timeout)
    try:
        sock.settimeout(timeout)
        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"Origin: http://{host}:{port}\r\n\r\n"
        )
        sock.sendall(req.encode("ascii"))

        resp_buf = b""
        while b"\r\n\r\n" not in resp_buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise ConnectionError("CDP handshake failed")
            resp_buf += chunk
            if len(resp_buf) > 32768:
                raise ValueError("CDP header too large")
        status_line = resp_buf.split(b"\r\n", 1)[0].decode("ascii", errors="ignore")
        if "101" not in status_line:
            raise ConnectionError(f"CDP WebSocket rejected: {status_line}")

        cmd = json.dumps({
            "id": 1,
            "method": "Runtime.evaluate",
            "params": {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": False,
            },
        })
        _ws_send_text(sock, cmd)

        deadline = time.time() + timeout
        while time.time() < deadline:
            opcode, data = _ws_recv_frame(sock)
            if opcode == 0x8:  # Close
                break
            if opcode == 0x9:  # Ping -> Pong
                continue
            if opcode == 0x1:  # Text
                msg = json.loads(data.decode("utf-8", errors="ignore"))
                if msg.get("id") == 1:
                    return msg.get("result", {}).get("result", {}).get("value")
        return None
    finally:
        try:
            sock.close()
        except Exception:
            pass


def _find_cdp_page_ws(cdp_port, ha_host):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{cdp_port}/json/list", timeout=1.5) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
        fallback_ws = None
        for t in targets:
            if t.get("type") != "page":
                continue
            ws_url = t.get("webSocketDebuggerUrl")
            if not ws_url:
                continue
            page_url = str(t.get("url") or "")
            if ha_host and ha_host in page_url:
                return ws_url, page_url
            if not fallback_ws and page_url.startswith(("http://", "https://")):
                fallback_ws = (ws_url, page_url)
        return fallback_ws if fallback_ws else (None, "")
    except Exception:
        return None, ""


def perform_cdp_auto_login(cdp_port, ha_url, target_url, username, password):
    """
    Background worker:
    1) Authenticates with HA's /auth/login_flow + /auth/token API to obtain real hassTokens.
    2) Injects hassTokens into Edge/Chrome's persistent localStorage on the HA origin via localhost CDP
       and redirects straight to the dashboard (no login prompt shown).
    3) Falls back to Shadow-DOM login form fill if token API wasn't available.
    """
    parsed_ha = urllib.parse.urlparse(normalize_url(ha_url))
    ha_origin = f"{parsed_ha.scheme}://{parsed_ha.netloc}"
    ha_host = parsed_ha.netloc

    tokens, auth_err = ha_authenticate_user(ha_url, username, password)
    if auth_err:
        log_msg(f"HA auto-login API info: {auth_err}")
    else:
        log_msg("HA auto-login tokens acquired via /auth/login_flow.")

    tokens_json_lit = json.dumps(json.dumps(tokens)) if tokens else "null"
    target_url_lit = json.dumps(target_url)
    ha_origin_lit = json.dumps(ha_origin)
    user_lit = json.dumps(str(username))
    pwd_lit = json.dumps(str(password))

    inject_js = f"""
    (() => {{
      const expectedOrigin = {ha_origin_lit};
      if (window.location.origin !== expectedOrigin) return "WAIT_ORIGIN:" + window.location.origin;
      const tokensStr = {tokens_json_lit};
      const targetUrl = {target_url_lit};
      if (tokensStr) {{
        const onAuth = window.location.pathname.startsWith("/auth");
        const existing = localStorage.getItem("hassTokens");
        localStorage.setItem("hassTokens", tokensStr);
        if (onAuth || !existing) {{
          window.location.replace(targetUrl);
          return "TOKEN_INJECTED_REDIRECT";
        }}
        return "TOKEN_REFRESHED";
      }}
      // Fallback: traverse Shadow DOM and fill HA login form if present
      if (!window.location.pathname.startsWith("/auth")) return "ALREADY_LOGGED_IN";
      const findAll = (root, sel, out = []) => {{
        if (!root) return out;
        root.querySelectorAll(sel).forEach((el) => out.push(el));
        root.querySelectorAll("*").forEach((el) => {{
          if (el.shadowRoot) findAll(el.shadowRoot, sel, out);
        }});
        return out;
      }};
      const inputs = findAll(document, "input");
      const uEl = inputs.find((i) => i.name === "username" || i.autocomplete === "username" || i.type === "text");
      const pEl = inputs.find((i) => i.name === "password" || i.type === "password");
      if (!uEl || !pEl) return "WAIT_FORM";
      const setNative = (el, val) => {{
        const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
        setter.call(el, val);
        el.dispatchEvent(new Event("input", {{ bubbles: true, composed: true }}));
        el.dispatchEvent(new Event("change", {{ bubbles: true, composed: true }}));
      }};
      setNative(uEl, {user_lit});
      setNative(pEl, {pwd_lit});
      const btns = findAll(document, "button, mwc-button, ha-button");
      const submit = btns.find((b) => (b.type === "submit") || /log\s*in|giriş|sign\s*in|oturum/i.test((b.textContent || "").trim()));
      if (submit) {{
        submit.click();
        return "FORM_SUBMITTED";
      }}
      pEl.dispatchEvent(new KeyboardEvent("keydown", {{ key: "Enter", code: "Enter", keyCode: 13, bubbles: true, composed: true }}));
      return "FORM_ENTER_SENT";
    }})()
    """

    deadline = time.time() + 18.0
    while time.time() < deadline:
        ws_url, _page_url = _find_cdp_page_ws(cdp_port, ha_host)
        if ws_url:
            try:
                res = cdp_eval_js(ws_url, inject_js, timeout=4.0)
                if res in ("TOKEN_INJECTED_REDIRECT", "TOKEN_REFRESHED", "ALREADY_LOGGED_IN", "FORM_SUBMITTED", "FORM_ENTER_SENT"):
                    log_msg(f"HA auto-login completed: {res}")
                    return True
            except Exception:
                pass
        time.sleep(0.4)
    log_msg("HA auto-login timed out waiting for browser origin.")
    return False


def get_pythonw_exe():
    py_dir = os.path.dirname(sys.executable)
    pyw = os.path.join(py_dir, "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable


def get_windows_autostart():
    if STARTUP_VBS and os.path.exists(STARTUP_VBS):
        return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except Exception:
        return False


def set_windows_autostart(enabled):
    """Register or remove silent Windows boot/restart Kiosk launch via Startup folder."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, RUN_VALUE_NAME)
            except FileNotFoundError:
                pass
    except Exception:
        pass

    startup_dir = os.path.dirname(STARTUP_VBS)
    if enabled:
        try:
            os.makedirs(startup_dir, exist_ok=True)
            exe = get_pythonw_exe().replace('"', '""')
            script = os.path.abspath(__file__).replace('"', '""')
            vbs = (
                'Set sh = CreateObject("WScript.Shell")\r\n'
                f'sh.Run """{exe}"" ""{script}"" --autostart", 0, False\r\n'
            )
            with open(STARTUP_VBS, "w", encoding="utf-8") as fh:
                fh.write(vbs)
            return True
        except Exception as exc:
            log_msg(f"Startup VBS error: {exc}")
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                    exe = get_pythonw_exe()
                    script = os.path.abspath(__file__)
                    winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, f'"{exe}" "{script}" --autostart')
                return True
            except Exception:
                return False
    else:
        try:
            if os.path.exists(STARTUP_VBS):
                os.remove(STARTUP_VBS)
        except Exception:
            pass
        return True


def create_desktop_shortcut():
    """Create a Desktop shortcut to open Universal Kiosk Settings anytime."""
    try:
        exe = get_pythonw_exe().replace("'", "''")
        script = os.path.abspath(__file__).replace("'", "''")
        ps = (
            "$ws = New-Object -ComObject WScript.Shell; "
            "$desk = [Environment]::GetFolderPath('Desktop'); "
            "$sc = $ws.CreateShortcut((Join-Path $desk 'Universal Kiosk Ayarlar.lnk')); "
            f"$sc.TargetPath = '{exe}'; "
            f"$sc.Arguments = '\"{script}\"'; "
            "$sc.Save()"
        )
        run_silent(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps])
        return True
    except Exception as exc:
        log_msg(f"create_desktop_shortcut error: {exc}")
        return False


# --- Windows Hardware & Display Controls ---

WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
HWND_BROADCAST = 0xFFFF


def set_monitor_power(state):
    """state: -1 = On, 2 = Off."""
    try:
        ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, state)
        if state == -1:
            ctypes.windll.user32.mouse_event(0x0001, 1, 0, 0, 0)
            ctypes.windll.user32.mouse_event(0x0001, -1, 0, 0, 0)
    except Exception:
        pass


def set_windows_brightness(level):
    clamped = max(5, min(100, int(level)))
    ps_cmd = (
        "(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods "
        f"-ErrorAction SilentlyContinue).WmiSetBrightness(1, {clamped})"
    )
    threading.Thread(
        target=run_silent,
        args=(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],),
        daemon=True,
    ).start()


def get_windows_battery():
    try:
        class SYSTEM_POWER_STATUS(ctypes.Structure):
            _fields_ = [
                ("ACLineStatus", ctypes.c_byte),
                ("BatteryFlag", ctypes.c_byte),
                ("BatteryLifePercent", ctypes.c_byte),
                ("SystemStatusFlag", ctypes.c_byte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong),
            ]

        status = SYSTEM_POWER_STATUS()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
            pct = status.BatteryLifePercent
            return (100 if pct < 0 or pct > 100 else int(pct)), bool(status.ACLineStatus == 1)
    except Exception:
        pass
    return 100, True


def set_windows_volume(level):
    clamped = max(0, min(100, int(level)))
    scalar = clamped / 100.0
    ps_script = f"""
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
  int f(); int g(); int h(); int i();
  int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);
  int j();
  int GetMasterVolumeLevelScalar(out float pfLevel);
  int k(); int l(); int m(); int n();
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid pguidEventContext);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{}}
public class AudioCtrl {{
  public static void SetVol(float v) {{
    var e = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice d; e.GetDefaultAudioEndpoint(0, 1, out d);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    IAudioEndpointVolume epv; d.Activate(ref iid, 23, 0, out epv);
    epv.SetMasterVolumeLevelScalar(v, Guid.Empty);
  }}
}}
'@
[AudioCtrl]::SetVol({scalar:.2f})
"""
    threading.Thread(
        target=run_silent,
        args=(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],),
        daemon=True,
    ).start()


def set_windows_mute(muted):
    val = "$true" if muted else "$false"
    ps_script = f"""
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
  int f(); int g(); int h(); int i();
  int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);
  int j();
  int GetMasterVolumeLevelScalar(out float pfLevel);
  int k(); int l(); int m(); int n();
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid pguidEventContext);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{}}
public class AudioMute {{
  public static void Apply(bool m) {{
    var e = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice d; e.GetDefaultAudioEndpoint(0, 1, out d);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    IAudioEndpointVolume epv; d.Activate(ref iid, 23, 0, out epv);
    epv.SetMute(m, Guid.Empty);
  }}
}}
'@
[AudioMute]::Apply({val})
"""
    threading.Thread(
        target=run_silent,
        args=(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],),
        daemon=True,
    ).start()


def play_chime():
    try:
        import winsound
        winsound.Beep(784, 110)
        winsound.Beep(1046, 150)
    except Exception:
        pass


def play_windows_tts(message):
    safe = str(message).replace("'", "''")
    ps_cmd = (
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{safe}')"
    )
    threading.Thread(
        target=run_silent,
        args=(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],),
        daemon=True,
    ).start()


def get_windows_display_profile():
    width, height, scale = 1920, 1080, 1.0
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    try:
        width = ctypes.windll.user32.GetSystemMetrics(0) or 1920
        height = ctypes.windll.user32.GetSystemMetrics(1) or 1080
    except Exception:
        pass
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi > 0:
            scale = round(max(1.0, dpi / 96.0), 2)
    except Exception:
        pass

    ratio = width / float(height or 1)
    g = math.gcd(width, height) or 1
    label = f"{width // g}:{height // g}"
    for target, name in (
        (16 / 9, "16:9"),
        (16 / 10, "16:10"),
        (3 / 2, "3:2"),
        (4 / 3, "4:3"),
        (9 / 16, "9:16"),
    ):
        if abs(ratio - target) < 0.04:
            label = name
            break

    return {
        "width": width,
        "height": height,
        "scale": scale,
        "aspect_ratio": f"{label} ({width}x{height})",
        "orientation": "portrait" if height > width else "landscape",
    }


def get_windows_idle_seconds():
    try:
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            millis = (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF
            return max(0, int(millis // 1000))
    except Exception:
        pass
    return 0


# --- Browser Kiosk Launcher (Edge / Chrome / Fallback) ---

def find_kiosk_browser():
    local_app = os.environ.get("LOCALAPPDATA", "")
    pf86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
    pf64 = os.environ.get("PROGRAMFILES", r"C:\Program Files")
    candidates = [
        os.path.join(pf86, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf64, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(local_app, "Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join(pf64, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(local_app, "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    try:
        import winreg
        for subkey in (
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
        ):
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, subkey) as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        if val and os.path.exists(val):
                            return val
                except Exception:
                    pass
    except Exception:
        pass
    return None


def close_kiosk_browser():
    global BROWSER_PROC
    if BROWSER_PROC is not None:
        pid = getattr(BROWSER_PROC, "pid", None)
        if pid and os.name == "nt":
            run_silent(["taskkill", "/F", "/T", "/PID", str(pid)])
        try:
            BROWSER_PROC.terminate()
            BROWSER_PROC.wait(timeout=1.5)
        except Exception:
            try:
                BROWSER_PROC.kill()
            except Exception:
                pass
        BROWSER_PROC = None
    else:
        run_silent(["taskkill", "/F", "/IM", "msedge.exe"])


def launch_kiosk_url(url):
    global BROWSER_PROC
    browser = find_kiosk_browser()
    disp = get_windows_display_profile()
    ha_user = str(SETTINGS.get("ha_username", "")).strip()
    ha_pass = get_saved_ha_password(SETTINGS)
    use_auto_login = bool(SETTINGS.get("auto_login", True)) and bool(ha_user) and bool(ha_pass)
    log_msg(f"Launching Kiosk URL: {url} (browser={browser}, auto_login={use_auto_login})")

    if browser:
        try:
            os.makedirs(PROFILE_DIR, exist_ok=True)
            is_edge = browser.lower().endswith("msedge.exe")
            cdp_port = find_free_local_port() if use_auto_login else None
            args = [
                browser,
                "--kiosk",
                url,
                f"--user-data-dir={PROFILE_DIR}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-networking",
                "--disable-extensions",
                "--overscroll-history-navigation=0",
                "--disable-pinch",
                "--touch-events=enabled",
                "--autoplay-policy=no-user-gesture-required",
                "--use-fake-ui-for-media-stream",
            ]
            if cdp_port:
                args.extend([
                    "--remote-debugging-address=127.0.0.1",
                    f"--remote-debugging-port={cdp_port}",
                    "--remote-allow-origins=*",
                ])
            if is_edge:
                args.extend([
                    "--edge-kiosk-type=fullscreen",
                    "--disable-features=TranslateUI,msEdgeSwipeNavigation",
                ])
            if bool(SETTINGS.get("auto_aspect_ratio", True)):
                args.extend([
                    "--window-position=0,0",
                    f"--window-size={disp['width']},{disp['height']}",
                    f"--force-device-scale-factor={disp['scale']}",
                ])
            BROWSER_PROC = subprocess.Popen(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            if cdp_port:
                threading.Thread(
                    target=perform_cdp_auto_login,
                    args=(cdp_port, SETTINGS["ha_url"], url, ha_user, ha_pass),
                    daemon=True,
                ).start()
            return True, os.path.basename(browser)
        except Exception as exc:
            log_msg(f"launch_kiosk_url error: {exc}")

    try:
        os.startfile(url)
        return True, "varsayilan tarayici"
    except Exception:
        try:
            webbrowser.open(url)
            return True, "webbrowser"
        except Exception as exc:
            return False, str(exc)


def start_kiosk_from_settings():
    target_url = f"{SETTINGS['ha_url']}{SETTINGS['dashboard_path']}"
    close_kiosk_browser()
    time.sleep(0.25)
    return launch_kiosk_url(target_url)


# --- Local Background HTTP Agent & HA Heartbeat ---

class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class AgentHandler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, code, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path == "/api/settings":
            safe = {k: v for k, v in SETTINGS.items() if k not in SECRET_KEYS}
            safe["has_password"] = bool(SETTINGS.get("ha_password_dpapi"))
            self._send_json(200, safe)
            return
        if self.path in ("/", "/settings", "/health"):
            self._send_json(200, {"status": "running", "tablet_id": SETTINGS.get("tablet_id"), "port": BOUND_PORT})
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        global SETTINGS
        length = int(self.headers.get("Content-Length", "0") or 0)
        try:
            body = json.loads((self.rfile.read(length) or b"{}").decode("utf-8"))
        except Exception:
            body = {}

        if self.path == "/api/settings":
            SETTINGS = save_settings(body)
            set_windows_autostart(bool(SETTINGS.get("autostart", True)))
            self._send_json(200, {"status": "saved"})
            return

        if self.path == "/api/start_kiosk":
            SETTINGS = save_settings(body)
            set_windows_autostart(bool(SETTINGS.get("autostart", True)))
            threading.Timer(0.2, start_kiosk_from_settings).start()
            self._send_json(200, {"status": "starting"})
            return

        if self.path == "/api/stop_kiosk":
            close_kiosk_browser()
            self._send_json(200, {"status": "stopped"})
            return

        if self.path != "/command":
            self.send_response(404)
            self.end_headers()
            return

        cmd = body.get("command")
        if cmd == "screen_on":
            set_monitor_power(-1)
        elif cmd == "screen_off":
            set_monitor_power(2)
        elif cmd == "set_brightness":
            lvl = int(body.get("brightness", SETTINGS.get("brightness", 85)))
            SETTINGS = save_settings({"brightness": lvl})
            set_windows_brightness(lvl)
        elif cmd == "set_volume":
            vol = int(body.get("volume", SETTINGS.get("volume", 65)))
            SETTINGS = save_settings({"volume": vol})
            set_windows_volume(vol)
        elif cmd == "mute":
            SETTINGS = save_settings({"muted": True})
            set_windows_mute(True)
        elif cmd == "unmute":
            SETTINGS = save_settings({"muted": False})
            set_windows_mute(False)
        elif cmd == "play_chime":
            threading.Thread(target=play_chime, daemon=True).start()
        elif cmd == "play_tts" and body.get("message"):
            play_windows_tts(str(body["message"]))
        elif cmd == "exit_kiosk":
            close_kiosk_browser()
        elif cmd == "reload_dashboard":
            threading.Timer(0.15, start_kiosk_from_settings).start()
        elif cmd == "navigate" and body.get("url"):
            nav_url = f"{SETTINGS['ha_url']}{normalize_path(body['url'])}"
            threading.Timer(0.15, lambda: launch_kiosk_url(nav_url)).start()
        elif cmd == "open_settings":
            close_kiosk_browser()
            subprocess.Popen([get_pythonw_exe(), os.path.abspath(__file__), "--settings"])

        self._send_json(200, {"status": "ok"})

    def log_message(self, fmt, *args):
        return


def _resolve_heartbeat_token(cfg):
    manual = str(cfg.get("ha_token", "")).strip()
    if manual and manual != "UZUN_OMURLU_HA_TOKEN":
        return manual
    if RUNTIME_AUTH.get("access_token") and time.time() < RUNTIME_AUTH.get("expires", 0):
        return RUNTIME_AUTH["access_token"]
    if RUNTIME_AUTH.get("refresh_token"):
        refreshed = ha_refresh_runtime_token(cfg["ha_url"])
        if refreshed:
            return refreshed
    if bool(cfg.get("auto_login", True)) and cfg.get("ha_username") and cfg.get("ha_password_dpapi"):
        pwd = get_saved_ha_password(cfg)
        if pwd:
            tokens, _err = ha_authenticate_user(cfg["ha_url"], cfg["ha_username"], pwd)
            if tokens:
                return tokens["access_token"]
    return ""


def heartbeat_loop():
    sent_idle_sleep = False
    while True:
        cfg = SETTINGS
        token = _resolve_heartbeat_token(cfg)
        if token:
            battery, charging = get_windows_battery()
            disp = get_windows_display_profile()
            idle_sec = get_windows_idle_seconds()
            timeout = int(cfg.get("screensaver_timeout", 180)) if cfg.get("no_motion_screensaver", True) else 0
            no_motion = timeout > 0 and idle_sec >= timeout
            if no_motion and not sent_idle_sleep:
                sent_idle_sleep = True
            elif not no_motion:
                sent_idle_sleep = False

            payload = json.dumps({
                "tablet_id": cfg.get("tablet_id"),
                "battery": battery,
                "charging": charging,
                "screen_on": not no_motion,
                "no_motion_timeout": no_motion and sent_idle_sleep,
                "aspect_ratio": disp["aspect_ratio"],
                "volume": int(cfg.get("volume", 65)),
                "muted": bool(cfg.get("muted", False)),
                "current_url": cfg.get("dashboard_path"),
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{cfg['ha_url']}/api/universal_kiosk/heartbeat",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {token}",
                },
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=5).read()
            except Exception:
                pass
        time.sleep(max(10, int(cfg.get("heartbeat_sec", 20))))


def start_background_agent():
    """Start local HTTP server + HA heartbeat safely in background threads."""
    global HTTP_SERVER, BOUND_PORT, AGENT_STARTED
    with AGENT_LOCK:
        if AGENT_STARTED:
            return BOUND_PORT
        preferred = int(SETTINGS.get("listen_port", 8765))
        for candidate in [preferred] + list(range(preferred + 1, preferred + 10)):
            for host in ("0.0.0.0", "127.0.0.1"):
                try:
                    HTTP_SERVER = ThreadedHTTPServer((host, candidate), AgentHandler)
                    BOUND_PORT = candidate
                    threading.Thread(target=HTTP_SERVER.serve_forever, daemon=True).start()
                    threading.Thread(target=heartbeat_loop, daemon=True).start()
                    AGENT_STARTED = True
                    log_msg(f"Background agent listening on {host}:{candidate}")
                    return BOUND_PORT
                except Exception:
                    continue
        log_msg("Warning: Could not bind HTTP server port, continuing with Kiosk only.")
        return preferred


# --- Native Dark Touch Settings GUI (Zero Browser Needed) ---

def open_settings_gui():
    import tkinter as tk
    from tkinter import ttk

    port = start_background_agent()
    disp = get_windows_display_profile()
    bat, chg = get_windows_battery()
    browser_found = find_kiosk_browser()

    root = tk.Tk()
    root.title("Universal Kiosk — Windows Tablet Ayarları")
    root.configure(bg="#0b1120")
    root.geometry("900x660")
    root.minsize(740, 560)

    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except Exception:
        pass
    style.configure("Dark.Horizontal.TScale", background="#111827", troughcolor="#020617")

    # Header
    hdr = tk.Frame(root, bg="#0b1120", pady=14, padx=20)
    hdr.pack(fill="x")

    hdr_left = tk.Frame(hdr, bg="#0b1120")
    hdr_left.pack(side="left", fill="x", expand=True)
    tk.Label(
        hdr_left,
        text="Windows Duvar Tableti — Kiosk Ayarları",
        bg="#0b1120",
        fg="#f8fafc",
        font=("Segoe UI", 15, "bold"),
        anchor="w",
    ).pack(fill="x")
    browser_lbl = os.path.basename(browser_found) if browser_found else "Varsayılan Tarayıcı"
    tk.Label(
        hdr_left,
        text=f"Ekran: {disp['aspect_ratio']}  ·  Pil: %{bat} ({'Şarjda' if chg else 'Pil'})  ·  Tarayıcı: {browser_lbl}  ·  Port: {port}",
        bg="#0b1120",
        fg="#94a3b8",
        font=("Segoe UI", 9),
        anchor="w",
    ).pack(fill="x", pady=(3, 0))

    tk.Frame(root, bg="#1e293b", height=1).pack(fill="x", padx=20)

    # 2-column body
    body = tk.Frame(root, bg="#0b1120", padx=20, pady=14)
    body.pack(fill="both", expand=True)
    body.grid_columnconfigure(0, weight=1, uniform="col")
    body.grid_columnconfigure(1, weight=1, uniform="col")

    left_card = tk.Frame(body, bg="#111827", highlightbackground="#1f2937", highlightthickness=1, padx=16, pady=14)
    left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

    right_card = tk.Frame(body, bg="#111827", highlightbackground="#1f2937", highlightthickness=1, padx=16, pady=14)
    right_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

    def make_field(parent, label_text, initial_val, is_secret=False, top_pad=8):
        tk.Label(parent, text=label_text, bg="#111827", fg="#cbd5e1", font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(top_pad, 3))
        var = tk.StringVar(value=str(initial_val))
        ent = tk.Entry(
            parent,
            textvariable=var,
            show="*" if is_secret else "",
            bg="#020617",
            fg="#f8fafc",
            insertbackground="#38bdf8",
            relief="flat",
            highlightbackground="#334155",
            highlightcolor="#0284c7",
            highlightthickness=1,
            font=("Segoe UI", 11),
        )
        ent.pack(fill="x", ipady=6)
        return var, ent

    def make_check(parent, label_text, initial_bool):
        var = tk.BooleanVar(value=bool(initial_bool))
        cb = tk.Checkbutton(
            parent,
            text=label_text,
            variable=var,
            bg="#111827",
            fg="#e2e8f0",
            activebackground="#111827",
            activeforeground="#ffffff",
            selectcolor="#020617",
            font=("Segoe UI", 10),
            anchor="w",
            padx=2,
            pady=3,
            cursor="hand2",
        )
        cb.pack(fill="x", pady=(4, 0))
        return var

    # Left Card: Connection, Auto-Login & Autostart
    tk.Label(left_card, text="1. Home Assistant ve Otomatik Giriş", bg="#111827", fg="#38bdf8", font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

    v_url, _ = make_field(left_card, "Home Assistant URL (örn. http://192.168.1.50:8123)", SETTINGS.get("ha_url", ""), top_pad=6)

    # Username & Password side-by-side
    cred_row = tk.Frame(left_card, bg="#111827")
    cred_row.pack(fill="x", pady=(6, 0))
    cred_row.grid_columnconfigure(0, weight=1, uniform="cred")
    cred_row.grid_columnconfigure(1, weight=1, uniform="cred")

    u_box = tk.Frame(cred_row, bg="#111827")
    u_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    p_box = tk.Frame(cred_row, bg="#111827")
    p_box.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    v_user, _ = make_field(u_box, "HA Kullanıcı Adı", SETTINGS.get("ha_username", ""), top_pad=2)
    has_saved_pwd = bool(SETTINGS.get("ha_password_dpapi"))
    pwd_label_text = "HA Parola (Kayıtlı ✓ — yenilemek için yazın)" if has_saved_pwd else "HA Parola (DPAPI ile şifrelenir)"
    v_pass, _ = make_field(p_box, pwd_label_text, "", is_secret=True, top_pad=2)

    v_autologin = make_check(
        left_card,
        "Kullanıcı adı ve parola ile otomatik giriş yap",
        bool(SETTINGS.get("auto_login", True)),
    )

    # Dashboard path & Tablet ID side-by-side
    path_row = tk.Frame(left_card, bg="#111827")
    path_row.pack(fill="x", pady=(6, 0))
    path_row.grid_columnconfigure(0, weight=1, uniform="pt")
    path_row.grid_columnconfigure(1, weight=1, uniform="pt")

    d_box = tk.Frame(path_row, bg="#111827")
    d_box.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
    t_box = tk.Frame(path_row, bg="#111827")
    t_box.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    v_path, _ = make_field(d_box, "Ana Pano Yolu (örn. / veya /lovelace-wall/0)", SETTINGS.get("dashboard_path", "/"), top_pad=2)
    v_tid, _ = make_field(t_box, "Tablet ID", SETTINGS.get("tablet_id", "salon_tablet"), top_pad=2)

    v_token, _ = make_field(
        left_card,
        "HA Uzun Ömürlü Token (isteğe bağlı — otomatik giriş varsa boş kalabilir)",
        SETTINGS.get("ha_token", ""),
        is_secret=True,
        top_pad=8,
    )

    tk.Frame(left_card, bg="#1e293b", height=1).pack(fill="x", pady=(12, 6))
    v_autostart = make_check(
        left_card,
        "Tablet açılışında / restartta Kiosk otomatik başlasın",
        get_windows_autostart() or bool(SETTINGS.get("autostart", True)),
    )

    # Right Card: Screen, Audio, Motion
    tk.Label(right_card, text="2. Ekran, Ses ve Hareket", bg="#111827", fg="#38bdf8", font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x", pady=(0, 4))

    v_br = tk.IntVar(value=int(SETTINGS.get("brightness", 85)))
    br_row = tk.Frame(right_card, bg="#111827")
    br_row.pack(fill="x", pady=(8, 2))
    tk.Label(br_row, text="Ekran Parlaklığı", bg="#111827", fg="#cbd5e1", font=("Segoe UI", 10)).pack(side="left")
    br_lbl = tk.Label(br_row, text=f"%{v_br.get()}", bg="#111827", fg="#38bdf8", font=("Segoe UI", 10, "bold"))
    br_lbl.pack(side="right")

    def on_br_move(val):
        br_lbl.config(text=f"%{int(float(val))}")

    def on_br_release(_evt):
        set_windows_brightness(v_br.get())

    s_br = ttk.Scale(right_card, from_=5, to=100, variable=v_br, style="Dark.Horizontal.TScale", command=on_br_move)
    s_br.pack(fill="x", pady=(0, 6))
    s_br.bind("<ButtonRelease-1>", on_br_release)

    v_vol = tk.IntVar(value=int(SETTINGS.get("volume", 65)))
    vol_row = tk.Frame(right_card, bg="#111827")
    vol_row.pack(fill="x", pady=(6, 2))
    tk.Label(vol_row, text="Ses Seviyesi", bg="#111827", fg="#cbd5e1", font=("Segoe UI", 10)).pack(side="left")
    vol_lbl = tk.Label(vol_row, text=f"%{v_vol.get()}", bg="#111827", fg="#38bdf8", font=("Segoe UI", 10, "bold"))
    vol_lbl.pack(side="right")

    def on_vol_move(val):
        vol_lbl.config(text=f"%{int(float(val))}")

    def on_vol_release(_evt):
        set_windows_volume(v_vol.get())

    s_vol = ttk.Scale(right_card, from_=0, to=100, variable=v_vol, style="Dark.Horizontal.TScale", command=on_vol_move)
    s_vol.pack(fill="x", pady=(0, 6))
    s_vol.bind("<ButtonRelease-1>", on_vol_release)

    v_idle, _ = make_field(right_card, "Ekran Koruyucu Süresi (saniye)", SETTINGS.get("screensaver_timeout", 180), top_pad=8)

    tk.Frame(right_card, bg="#1e293b", height=1).pack(fill="x", pady=(10, 6))
    v_muted = make_check(right_card, "Sessize Al", SETTINGS.get("muted", False))
    v_nomotion = make_check(right_card, "Hareket yoksa ekran koruyucuya geç", SETTINGS.get("no_motion_screensaver", True))
    v_aspect = make_check(right_card, "Otomatik en-boy oranı ve DPI ölçekle", SETTINGS.get("auto_aspect_ratio", True))
    v_cam = make_check(right_card, "Kamera önünden geçince ekranı uyandır", SETTINGS.get("camera_wake", True))

    # Status message bar
    status_var = tk.StringVar(value="Hazır. HA adresinizi, kullanıcı adınızı ve parolanızı girip 'Kaydet ve Kiosk'u Başlat' butonuna basın.")
    status_lbl = tk.Label(
        root,
        textvariable=status_var,
        bg="#0b1120",
        fg="#34d399",
        font=("Segoe UI", 10),
        anchor="w",
        padx=20,
    )
    status_lbl.pack(fill="x", pady=(0, 8))

    def collect_and_save():
        global SETTINGS
        try:
            idle_sec = max(15, int(v_idle.get().strip() or "180"))
        except ValueError:
            idle_sec = 180
        payload = {
            "ha_url": v_url.get(),
            "ha_username": v_user.get().strip(),
            "auto_login": bool(v_autologin.get()),
            "dashboard_path": v_path.get(),
            "ha_token": v_token.get(),
            "tablet_id": v_tid.get().strip() or "salon_tablet",
            "brightness": int(v_br.get()),
            "volume": int(v_vol.get()),
            "muted": bool(v_muted.get()),
            "screensaver_timeout": idle_sec,
            "no_motion_screensaver": bool(v_nomotion.get()),
            "auto_aspect_ratio": bool(v_aspect.get()),
            "camera_wake": bool(v_cam.get()),
            "autostart": bool(v_autostart.get()),
        }
        typed_pwd = v_pass.get()
        if typed_pwd:
            payload["ha_password"] = typed_pwd
        SETTINGS = save_settings(payload)
        v_url.set(SETTINGS["ha_url"])
        v_path.set(SETTINGS["dashboard_path"])
        set_windows_autostart(bool(SETTINGS["autostart"]))
        set_windows_brightness(int(SETTINGS["brightness"]))
        set_windows_volume(int(SETTINGS["volume"]))
        set_windows_mute(bool(SETTINGS["muted"]))

    def on_start_kiosk():
        collect_and_save()
        status_lbl.config(fg="#38bdf8")
        auto_note = " ve otomatik giriş yapılıyor..." if (SETTINGS.get("auto_login") and SETTINGS.get("ha_username") and SETTINGS.get("ha_password_dpapi")) else "..."
        status_var.set(f"Tam ekran Kiosk başlatılıyor{auto_note}")
        root.update_idletasks()
        ok, info = start_kiosk_from_settings()
        if ok:
            status_lbl.config(fg="#34d399")
            status_var.set(f"Kiosk başlatıldı ({info}). Çıkmak için Alt+F4 veya 'Kiosk'u Kapat' kullanın.")
            root.iconify()
        else:
            status_lbl.config(fg="#f87171")
            status_var.set(f"Tarayıcı açılamadı: {info}")

    def on_save_only():
        collect_and_save()
        auto_txt = "açık" if SETTINGS["autostart"] else "kapalı"
        login_txt = "hazır" if (SETTINGS.get("auto_login") and SETTINGS.get("ha_username") and SETTINGS.get("ha_password_dpapi")) else "kapalı"
        status_lbl.config(fg="#34d399")
        status_var.set(f"Ayarlar kaydedildi. Otomatik giriş: {login_txt} · Açılışta Kiosk: {auto_txt}.")

    def on_test_conn():
        url = normalize_url(v_url.get())
        user = v_user.get().strip()
        pwd = v_pass.get() or get_saved_ha_password(SETTINGS)
        status_lbl.config(fg="#38bdf8")
        status_var.set(f"{url} bağlantısı ve giriş bilgileri test ediliyor...")

        def worker():
            if user and pwd:
                tokens, err = ha_authenticate_user(url, user, pwd, timeout=6)
                if tokens:
                    root.after(0, lambda: (
                        status_lbl.config(fg="#34d399"),
                        status_var.set(f"Bağlantı ve otomatik giriş başarılı! ({user}) Kiosk başlatabilirsiniz."),
                    ))
                    return
                root.after(0, lambda: (
                    status_lbl.config(fg="#f87171"),
                    status_var.set(f"Giriş testi başarısız: {err}"),
                ))
                return

            try:
                req = urllib.request.Request(url, method="GET")
                with urllib.request.urlopen(req, timeout=4) as resp:
                    code = resp.status
                root.after(0, lambda: (
                    status_lbl.config(fg="#34d399"),
                    status_var.set(f"Bağlantı başarılı! {url} yanıt verdi (HTTP {code}). Otomatik giriş için kullanıcı adı/parola girebilirsiniz."),
                ))
            except urllib.error.HTTPError as err:
                root.after(0, lambda: (
                    status_lbl.config(fg="#34d399"),
                    status_var.set(f"Home Assistant erişilebilir (HTTP {err.code}). Otomatik giriş için kullanıcı adı/parola girebilirsiniz."),
                ))
            except Exception as exc:
                root.after(0, lambda: (
                    status_lbl.config(fg="#f87171"),
                    status_var.set(f"Erişilemedi ({url}): {exc}"),
                ))

        threading.Thread(target=worker, daemon=True).start()

    def on_stop_kiosk():
        close_kiosk_browser()
        status_lbl.config(fg="#fbbf24")
        status_var.set("Kiosk tarayıcısı kapatıldı.")

    def on_shortcut():
        if create_desktop_shortcut():
            status_lbl.config(fg="#34d399")
            status_var.set("Masaüstüne 'Universal Kiosk Ayarlar' kısayolu oluşturuldu.")
        else:
            status_lbl.config(fg="#f87171")
            status_var.set("Masaüstü kısayolu oluşturulamadı.")

    # Bottom touch action bar
    actions = tk.Frame(root, bg="#0b1120", padx=20, pady=12)
    actions.pack(fill="x")

    btn_opts = {"font": ("Segoe UI", 10, "bold"), "relief": "flat", "cursor": "hand2", "padx": 16, "pady": 11}
    tk.Button(actions, text="▶  Kaydet ve Kiosk'u Başlat", command=on_start_kiosk, bg="#0284c7", fg="#ffffff", activebackground="#0369a1", activeforeground="#ffffff", **btn_opts).pack(side="left", padx=(0, 8))
    tk.Button(actions, text="Sadece Kaydet", command=on_save_only, bg="#1e293b", fg="#f8fafc", activebackground="#334155", activeforeground="#ffffff", **btn_opts).pack(side="left", padx=(0, 8))
    tk.Button(actions, text="Bağlantıyı ve Girişi Test Et", command=on_test_conn, bg="#1e293b", fg="#38bdf8", activebackground="#334155", activeforeground="#ffffff", **btn_opts).pack(side="left", padx=(0, 8))
    tk.Button(actions, text="Masaüstü Kısayolu", command=on_shortcut, bg="#1e293b", fg="#cbd5e1", activebackground="#334155", activeforeground="#ffffff", **btn_opts).pack(side="left", padx=(0, 8))
    tk.Button(actions, text="Kiosk'u Kapat", command=on_stop_kiosk, bg="#7f1d1d", fg="#ffffff", activebackground="#991b1b", activeforeground="#ffffff", **btn_opts).pack(side="right")

    root.mainloop()


def run_autostart_mode():
    """Silent boot/restart mode: start background agent + immediately open fullscreen Kiosk."""
    start_background_agent()
    set_windows_brightness(int(SETTINGS.get("brightness", 85)))
    set_windows_volume(int(SETTINGS.get("volume", 65)))
    set_windows_mute(bool(SETTINGS.get("muted", False)))
    start_kiosk_from_settings()
    while True:
        time.sleep(5)


def main():
    ensure_dirs()
    if "--autostart" in sys.argv:
        run_autostart_mode()
        return

    try:
        open_settings_gui()
    except Exception as exc:
        log_msg(f"tkinter GUI error: {traceback.format_exc()}")
        show_popup(
            "Universal Kiosk Hatasi",
            f"Ayar penceresi acilirken hata olustu:\n{exc}\n\nLog dosyasi: {LOG_FILE}",
            is_error=True,
        )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log_msg(traceback.format_exc())
        show_popup(
            "Universal Kiosk Baslatma Hatasi",
            f"Beklenmeyen hata:\n{exc}\n\nLog dosyasi: {LOG_FILE}",
            is_error=True,
        )

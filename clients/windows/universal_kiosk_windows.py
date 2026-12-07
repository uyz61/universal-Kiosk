"""Universal Kiosk Windows Wall-Tablet Agent (Phase 1 - Lightweight Edition)."""
from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SETTINGS_FILE = os.path.join(BASE_DIR, "settings.json")
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "UniversalKioskWallAgent"

DEFAULT_SETTINGS: dict[str, object] = {
    "ha_url": os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/"),
    "ha_token": os.environ.get("HA_TOKEN", "UZUN_OMURLU_HA_TOKEN"),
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


def get_windows_autostart() -> bool:
    """Check whether Windows logon autostart is enabled in HKCU Run."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except Exception:
        return False


def set_windows_autostart(enabled: bool) -> bool:
    """Enable or disable automatic kiosk launch when Windows tablet restarts or boots."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                py_dir = os.path.dirname(sys.executable)
                pyw = os.path.join(py_dir, "pythonw.exe")
                exe = pyw if os.path.exists(pyw) else sys.executable
                script = os.path.abspath(__file__)
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, f'"{exe}" "{script}"')
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def is_first_run_unconfigured() -> bool:
    """Open the simple Settings App automatically on first run before Kiosk starts."""
    if not os.path.exists(SETTINGS_FILE):
        return True
    token = str(SETTINGS.get("ha_token", "")).strip()
    return not token or token == "UZUN_OMURLU_HA_TOKEN"


def load_settings() -> dict[str, object]:
    """Load persisted local settings without extra dependencies."""
    cfg = dict(DEFAULT_SETTINGS)
    if os.path.exists(SETTINGS_FILE):
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as fh:
                saved = json.load(fh)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    cfg["ha_url"] = str(cfg.get("ha_url", "")).rstrip("/")
    return cfg


def save_settings(new_cfg: dict[str, object]) -> dict[str, object]:
    """Persist settings cleanly to settings.json."""
    cfg = load_settings()
    for key in DEFAULT_SETTINGS:
        if key in new_cfg:
            if key == "ha_token" and not str(new_cfg[key]).strip():
                continue
            cfg[key] = new_cfg[key]
    cfg["ha_url"] = str(cfg.get("ha_url", "")).rstrip("/")
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return cfg


SETTINGS = load_settings()

WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
HWND_BROADCAST = 0xFFFF


def set_monitor_power(state: int) -> None:
    """state: -1 = On, 2 = Off."""
    ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, state)
    if state == -1:
        ctypes.windll.user32.mouse_event(0x0001, 1, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0001, -1, 0, 0, 0)


def set_windows_brightness(level: int) -> None:
    """Set internal laptop/tablet panel brightness via WMI (1-100)."""
    clamped = max(1, min(100, int(level)))
    ps_cmd = (
        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1, {clamped})"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
        check=False,
    )


def get_windows_battery() -> tuple[int, bool]:
    """Read Windows battery level and AC status via Win32 SYSTEM_POWER_STATUS."""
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
        return (100 if pct == 255 else int(pct)), bool(status.ACLineStatus == 1)
    return 100, True


def set_windows_volume(level: int) -> None:
    """Set Windows master audio volume (0-100) via CoreAudio COM interface."""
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
    var enumerator = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice dev; enumerator.GetDefaultAudioEndpoint(0, 1, out dev);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    IAudioEndpointVolume epv; dev.Activate(ref iid, 23, 0, out epv);
    epv.SetMasterVolumeLevelScalar(v, Guid.Empty);
  }}
}}
'@
[AudioCtrl]::SetVol({scalar:.2f})
"""
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
        check=False,
    )


def set_windows_mute(muted: bool) -> None:
    """Mute or unmute Windows master audio."""
    val = "$true" if muted else "$false"
    ps_script = f"""
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[Guid("5CDF2C82-841E-4546-9722-0CF74078229A"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IAudioEndpointVolume {{
  int f(); int g(); int h(); int i();
  int SetMasterVolumeLevelScalar(float fLevel, Guid pguidEventContext);
  int j(); int k(); int l(); int m(); int n(); int o();
  int SetMute([MarshalAs(UnmanagedType.Bool)] bool bMute, Guid pguidEventContext);
}}
[Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDevice {{ int Activate(ref Guid id, int clsCtx, int activationParams, out IAudioEndpointVolume aev); }}
[Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface IMMDeviceEnumerator {{ int f(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice endpoint); }}
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class MMDeviceEnumeratorComObject {{}}
public class AudioMute {{
  public static void Apply(bool m) {{
    var enumerator = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice dev; enumerator.GetDefaultAudioEndpoint(0, 1, out dev);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    IAudioEndpointVolume epv; dev.Activate(ref iid, 23, 0, out epv);
    epv.SetMute(m, Guid.Empty);
  }}
}}
'@
[AudioMute]::Apply({val})
"""
    subprocess.run(
        ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
        check=False,
    )


def play_windows_tts(message: str) -> None:
    """Speak text using Windows SAPI SpeechSynthesizer."""
    safe = message.replace("'", "''")
    ps_cmd = (
        f"Add-Type -AssemblyName System.Speech; "
        f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{safe}')"
    )
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd])


def get_windows_display_profile() -> dict[str, object]:
    """Detect Windows screen resolution, aspect ratio, orientation, and DPI scale."""
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    width = ctypes.windll.user32.GetSystemMetrics(0) or 1920
    height = ctypes.windll.user32.GetSystemMetrics(1) or 1080
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        scale = round(max(1.0, dpi / 96.0), 2)
    except Exception:
        scale = 1.0

    ratio = width / height
    g = math.gcd(width, height)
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


def get_windows_idle_seconds() -> int:
    """Return seconds elapsed since last keyboard/mouse/touch input on Windows."""
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        millis = ctypes.windll.kernel32.GetTickCount() - lii.dwTime
        return max(0, int(millis // 1000))
    return 0


def find_edge_binary() -> str:
    """Locate Microsoft Edge executable on Windows."""
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    return next((p for p in edge_paths if os.path.exists(p)), "msedge.exe")


def launch_settings_app(port: int) -> None:
    """Open the ultra-simple HTML Settings App in Edge App Mode (no browser tabs/bar)."""
    edge_bin = find_edge_binary()
    url = f"http://127.0.0.1:{port}/settings"
    args = [
        edge_bin,
        f"--app={url}",
        "--window-size=920,760",
        "--no-first-run",
        "--disable-extensions",
    ]
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def launch_edge_kiosk(url: str) -> None:
    """Launch Microsoft Edge in touch-optimized fullscreen kiosk mode with low memory flags."""
    edge_bin = find_edge_binary()
    disp = get_windows_display_profile()
    args = [
        edge_bin,
        "--kiosk",
        url,
        "--edge-kiosk-type=fullscreen",
        "--no-first-run",
        "--disable-background-networking",
        "--disable-extensions",
        "--disable-features=TranslateUI,msEdgeSwipeNavigation",
        "--overscroll-history-navigation=0",
        "--disable-pinch",
        "--touch-events=enabled",
        "--autoplay-policy=no-user-gesture-required",
        "--use-fake-ui-for-media-stream",
    ]
    if bool(SETTINGS.get("auto_aspect_ratio", True)):
        args.extend([
            "--window-position=0,0",
            f"--window-size={disp['width']},{disp['height']}",
            f"--force-device-scale-factor={disp['scale']}",
        ])
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def switch_edge_to_kiosk() -> None:
    """Close settings/old Edge window cleanly and enter fullscreen kiosk."""
    subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
    time.sleep(0.4)
    launch_edge_kiosk(f"{SETTINGS['ha_url']}{SETTINGS['dashboard_path']}")


def render_settings_html() -> str:
    """Zero-bloat, touch-friendly HTML Settings App (~5 KB, 0% idle CPU)."""
    disp = get_windows_display_profile()
    bat, charging = get_windows_battery()
    autostart_active = get_windows_autostart() or bool(SETTINGS.get("autostart", True))
    safe_cfg = {
        "ha_url": SETTINGS.get("ha_url", ""),
        "dashboard_path": SETTINGS.get("dashboard_path", "/lovelace-wall/0"),
        "tablet_id": SETTINGS.get("tablet_id", ""),
        "has_token": bool(str(SETTINGS.get("ha_token", "")).strip())
        and str(SETTINGS.get("ha_token", "")) != "UZUN_OMURLU_HA_TOKEN",
        "brightness": int(SETTINGS.get("brightness", 85)),
        "volume": int(SETTINGS.get("volume", 65)),
        "muted": bool(SETTINGS.get("muted", False)),
        "screensaver_timeout": int(SETTINGS.get("screensaver_timeout", 180)),
        "no_motion_screensaver": bool(SETTINGS.get("no_motion_screensaver", True)),
        "auto_aspect_ratio": bool(SETTINGS.get("auto_aspect_ratio", True)),
        "camera_wake": bool(SETTINGS.get("camera_wake", True)),
        "autostart": autostart_active,
        "heartbeat_sec": int(SETTINGS.get("heartbeat_sec", 20)),
    }
    status_line = (
        f"Ekran: {disp['aspect_ratio']} · Pil: %{bat} "
        f"({'Şarjda' if charging else 'Pil'}) · Hafif Mod"
    )
    html_tpl = """<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<title>Universal Kiosk — Windows Tablet Ayarları</title>
<style>
  *{box-sizing:border-box;font-family:"Segoe UI",system-ui,sans-serif;-webkit-tap-highlight-color:transparent}
  body{margin:0;padding:18px;background:#0b1120;color:#f1f5f9;font-size:15px}
  .wrap{max-width:880px;margin:0 auto}
  .top{display:flex;justify-content:space-between;align-items:center;gap:12px;border-bottom:1px solid #1e293b;padding-bottom:12px;margin-bottom:16px}
  h1{font-size:20px;margin:0;font-weight:600}
  .sub{font-size:12px;color:#94a3b8;margin-top:3px}
  .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:14px}
  .box{background:#111827;border:1px solid #1f2937;border-radius:12px;padding:16px}
  .box h2{margin:0 0 12px 0;font-size:15px;color:#38bdf8;font-weight:600}
  label.row{display:block;margin-bottom:12px}
  .lbl{display:flex;justify-content:space-between;font-size:13px;color:#cbd5e1;margin-bottom:6px}
  input[type=text],input[type=number],input[type=password]{width:100%;height:46px;padding:0 12px;border-radius:8px;border:1px solid #334155;background:#020617;color:#f8fafc;font-size:15px}
  input[type=range]{width:100%;height:34px;accent-color:#0284c7}
  .chk{display:flex;align-items:center;justify-content:space-between;min-height:46px;border-top:1px solid #1e293b;padding:8px 0;font-size:14px;gap:12px}
  .chk input{width:22px;height:22px;accent-color:#0284c7;flex-shrink:0}
  .actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:16px}
  button{min-height:50px;padding:0 20px;border-radius:10px;border:1px solid #334155;background:#1e293b;color:#f8fafc;font-size:14px;font-weight:600;cursor:pointer}
  button.start{background:#0284c7;border-color:#0284c7;font-size:15px}
  button.danger{background:#7f1d1d;border-color:#991b1b}
  #msg{margin-top:12px;font-size:13px;color:#34d399;min-height:20px}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <h1>Windows Tablet Ayarları</h1>
      <div class="sub">__STATUS_LINE__</div>
    </div>
    <button type="button" class="start" onclick="startKiosk()">Kaydet ve Başlat</button>
  </div>

  <div class="grid">
    <div class="box">
      <h2>1. Home Assistant ve Otomatik Başlatma</h2>
      <label class="row">
        <div class="lbl"><span>Home Assistant URL</span></div>
        <input id="ha_url" type="text" placeholder="http://homeassistant.local:8123">
      </label>
      <label class="row">
        <div class="lbl"><span>HA Uzun Ömürlü Token</span><span id="tok_state"></span></div>
        <input id="ha_token" type="password" placeholder="Home Assistant profilinden alınan token">
      </label>
      <label class="row">
        <div class="lbl"><span>Ana Pano Yolu</span></div>
        <input id="dashboard_path" type="text">
      </label>
      <label class="row">
        <div class="lbl"><span>Tablet ID</span></div>
        <input id="tablet_id" type="text">
      </label>
      <label class="chk">
        <span>Tablet açılışında / restartta Kiosk otomatik başlasın</span>
        <input id="autostart" type="checkbox">
      </label>
    </div>

    <div class="box">
      <h2>2. Ekran, Ses ve Hareket</h2>
      <label class="row">
        <div class="lbl"><span>Ekran Parlaklığı</span><span id="v_br">%__BRIGHTNESS__</span></div>
        <input id="brightness" type="range" min="5" max="100" value="__BRIGHTNESS__" oninput="v_br.textContent='%'+this.value" onchange="quickCmd('set_brightness',{brightness:Number(this.value)})">
      </label>
      <label class="row">
        <div class="lbl"><span>Ses Seviyesi</span><span id="v_vol">%__VOLUME__</span></div>
        <input id="volume" type="range" min="0" max="100" value="__VOLUME__" oninput="v_vol.textContent='%'+this.value" onchange="quickCmd('set_volume',{volume:Number(this.value)})">
      </label>
      <label class="row">
        <div class="lbl"><span>Ekran Koruyucu Süresi (sn)</span></div>
        <input id="screensaver_timeout" type="number" min="15" max="3600" value="__TIMEOUT__">
      </label>
      <label class="chk"><span>Sessize Al</span><input id="muted" type="checkbox"></label>
      <label class="chk"><span>Hareket Yoksa Ekran Koruyucu</span><input id="no_motion_screensaver" type="checkbox"></label>
      <label class="chk"><span>Otomatik En-Boy Oranı</span><input id="auto_aspect_ratio" type="checkbox"></label>
      <label class="chk"><span>Kamera Önünden Geçince Uyandır</span><input id="camera_wake" type="checkbox"></label>
      <input id="heartbeat_sec" type="hidden" value="__HEARTBEAT__">
    </div>
  </div>

  <div class="actions">
    <button type="button" class="start" onclick="startKiosk()">Kaydet ve Kiosk'u Başlat</button>
    <button type="button" onclick="saveOnly()">Sadece Kaydet</button>
    <button type="button" onclick="quickCmd('play_chime',{})">Uyarı Sesi Test Et</button>
    <button type="button" class="danger" onclick="stopKiosk()">Kiosk'u Durdur (Masaüstü)</button>
  </div>
  <div id="msg"></div>
</div>
<script>
const C=__CFG_JSON__;
ha_url.value=C.ha_url; dashboard_path.value=C.dashboard_path; tablet_id.value=C.tablet_id;
muted.checked=C.muted; no_motion_screensaver.checked=C.no_motion_screensaver;
auto_aspect_ratio.checked=C.auto_aspect_ratio; camera_wake.checked=C.camera_wake;
autostart.checked=C.autostart;
tok_state.textContent=C.has_token?'Kayitli (bos birakilirsa korunur)':'Gerekli';
function collect(){
  return {
    ha_url:ha_url.value.trim(), dashboard_path:dashboard_path.value.trim()||'/lovelace-wall/0',
    tablet_id:tablet_id.value.trim(), ha_token:ha_token.value.trim(),
    brightness:Number(brightness.value), volume:Number(volume.value), muted:muted.checked,
    screensaver_timeout:Number(screensaver_timeout.value)||180,
    no_motion_screensaver:no_motion_screensaver.checked,
    auto_aspect_ratio:auto_aspect_ratio.checked, camera_wake:camera_wake.checked,
    autostart:autostart.checked, heartbeat_sec:Number(heartbeat_sec.value)||20
  };
}
async function quickCmd(cmd,extra){
  await fetch('/command',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.assign({command:cmd},extra))});
  msg.textContent='Uygulandı.';
}
async function saveOnly(){
  const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(collect())});
  if(r.ok){ msg.textContent='Ayarlar kaydedildi ve otomatik başlatma güncellendi.'; }
}
async function startKiosk(){
  msg.textContent='Ayarlar kaydediliyor, Kiosk başlatılıyor...';
  const r=await fetch('/api/start_kiosk',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(collect())});
  if(r.ok){ msg.textContent='Tam ekran Kiosk açılıyor...'; }
}
async function stopKiosk(){
  await fetch('/api/stop_kiosk',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'});
  msg.textContent='Kiosk kapatıldı.';
}
</script>
</body>
</html>"""
    return (
        html_tpl.replace("__STATUS_LINE__", status_line)
        .replace("__BRIGHTNESS__", str(safe_cfg["brightness"]))
        .replace("__VOLUME__", str(safe_cfg["volume"]))
        .replace("__TIMEOUT__", str(safe_cfg["screensaver_timeout"]))
        .replace("__HEARTBEAT__", str(safe_cfg["heartbeat_sec"]))
        .replace("__CFG_JSON__", json.dumps(safe_cfg))
    )


class CommandHandler(BaseHTTPRequestHandler):
    def _send_cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors()
        self.end_headers()

    def do_GET(self) -> None:
        if self.path in ("/", "/settings"):
            html = render_settings_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/api/settings":
            safe = {k: v for k, v in SETTINGS.items() if k != "ha_token"}
            data = json.dumps(safe).encode("utf-8")
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)
            return

        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:
        global SETTINGS
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")

        if self.path == "/api/settings":
            SETTINGS = save_settings(body)
            set_windows_autostart(bool(SETTINGS.get("autostart", True)))
            set_windows_brightness(int(SETTINGS.get("brightness", 85)))
            set_windows_volume(int(SETTINGS.get("volume", 65)))
            set_windows_mute(bool(SETTINGS.get("muted", False)))
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"saved"}')
            return

        if self.path == "/api/start_kiosk":
            SETTINGS = save_settings(body)
            set_windows_autostart(bool(SETTINGS.get("autostart", True)))
            set_windows_brightness(int(SETTINGS.get("brightness", 85)))
            set_windows_volume(int(SETTINGS.get("volume", 65)))
            set_windows_mute(bool(SETTINGS.get("muted", False)))
            threading.Timer(0.3, switch_edge_to_kiosk).start()
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"starting"}')
            return

        if self.path == "/api/stop_kiosk":
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            self.send_response(200)
            self._send_cors()
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"stopped"}')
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
            try:
                import winsound
                winsound.Beep(784, 120)
                winsound.Beep(1046, 160)
            except Exception:
                pass
        elif cmd == "play_tts" and body.get("message"):
            play_windows_tts(str(body["message"]))
        elif cmd == "open_settings":
            port = int(SETTINGS.get("listen_port", 8765))
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            time.sleep(0.4)
            launch_edge_kiosk(f"http://127.0.0.1:{port}/settings")
        elif cmd == "exit_kiosk":
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
        elif cmd == "reload_dashboard":
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            time.sleep(0.6)
            launch_edge_kiosk(f"{SETTINGS['ha_url']}{SETTINGS['dashboard_path']}")
        elif cmd == "navigate" and body.get("url"):
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            time.sleep(0.4)
            launch_edge_kiosk(f"{SETTINGS['ha_url']}{body['url']}")

        self.send_response(200)
        self._send_cors()
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, format: str, *args: object) -> None:
        return


def open_native_settings_window() -> None:
    """Fallback ultra-lightweight standard-library tkinter settings window (--settings)."""
    import tkinter as tk

    root = tk.Tk()
    root.title("Universal Kiosk - Windows Tablet Ayarları")
    root.configure(bg="#0b1120")
    root.geometry("460x520")

    def add_entry(label_text: str, key: str) -> tk.Entry:
        tk.Label(root, text=label_text, bg="#0b1120", fg="#cbd5e1", anchor="w").pack(fill="x", padx=18, pady=(10, 2))
        ent = tk.Entry(root, bg="#111827", fg="#f8fafc", insertbackground="#f8fafc", relief="flat", font=("Segoe UI", 11))
        ent.insert(0, str(SETTINGS.get(key, "")))
        ent.pack(fill="x", padx=18, ipady=6)
        return ent

    e_url = add_entry("Home Assistant URL", "ha_url")
    e_path = add_entry("Ana Pano Yolu", "dashboard_path")
    e_id = add_entry("Tablet ID", "tablet_id")
    e_br = add_entry("Parlaklık (5-100)", "brightness")
    e_vol = add_entry("Ses Seviyesi (0-100)", "volume")
    e_idle = add_entry("Ekran Koruyucu Süresi (sn)", "screensaver_timeout")

    status_lbl = tk.Label(root, text="", bg="#0b1120", fg="#34d399")
    status_lbl.pack(pady=8)

    def on_save() -> None:
        global SETTINGS
        SETTINGS = save_settings({
            "ha_url": e_url.get().strip(),
            "dashboard_path": e_path.get().strip() or "/lovelace-wall/0",
            "tablet_id": e_id.get().strip(),
            "brightness": int(e_br.get() or 85),
            "volume": int(e_vol.get() or 65),
            "screensaver_timeout": int(e_idle.get() or 180),
        })
        set_windows_brightness(int(SETTINGS["brightness"]))
        set_windows_volume(int(SETTINGS["volume"]))
        status_lbl.config(text="Kaydedildi ve uygulandı!")

    tk.Button(root, text="Kaydet ve Uygula", command=on_save, bg="#0284c7", fg="#ffffff", relief="flat", font=("Segoe UI", 11, "bold"), height=2).pack(fill="x", padx=18, pady=6)
    root.mainloop()


def heartbeat_loop() -> None:
    sent_idle_sleep = False
    while True:
        cfg = SETTINGS
        battery, charging = get_windows_battery()
        disp = get_windows_display_profile()
        idle_sec = get_windows_idle_seconds()
        timeout = int(cfg.get("screensaver_timeout", 180)) if cfg.get("no_motion_screensaver", True) else 0
        no_motion = timeout > 0 and idle_sec >= timeout

        if no_motion and not sent_idle_sleep:
            sent_idle_sleep = True
        elif not no_motion:
            sent_idle_sleep = False

        payload = json.dumps(
            {
                "tablet_id": cfg.get("tablet_id"),
                "battery": battery,
                "charging": charging,
                "screen_on": not no_motion,
                "no_motion_timeout": no_motion and sent_idle_sleep,
                "aspect_ratio": disp["aspect_ratio"],
                "volume": int(cfg.get("volume", 65)),
                "muted": bool(cfg.get("muted", False)),
                "current_url": cfg.get("dashboard_path"),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{cfg['ha_url']}/api/universal_kiosk/heartbeat",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {cfg['ha_token']}",
            },
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass
        time.sleep(max(10, int(cfg.get("heartbeat_sec", 20))))


def is_agent_running(port: int) -> bool:
    """Check if background agent is already serving on localhost."""
    try:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/api/settings", timeout=1).read()
        return True
    except Exception:
        return False


if __name__ == "__main__":
    if "--settings" in sys.argv:
        open_native_settings_window()
        sys.exit(0)

    port = int(SETTINGS.get("listen_port", 8765))
    setup_mode = "--setup" in sys.argv or is_first_run_unconfigured()

    if is_agent_running(port):
        if setup_mode:
            launch_settings_app(port)
        else:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/command",
                data=b'{"command":"reload_dashboard"}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                urllib.request.urlopen(req, timeout=2).read()
            except Exception:
                pass
        sys.exit(0)

    # Ensure autostart stays synced when configured
    if not setup_mode and bool(SETTINGS.get("autostart", True)):
        set_windows_autostart(True)

    threading.Thread(target=heartbeat_loop, daemon=True).start()
    server = HTTPServer(("0.0.0.0", port), CommandHandler)

    if setup_mode:
        launch_settings_app(port)
    else:
        launch_edge_kiosk(f"{SETTINGS['ha_url']}{SETTINGS['dashboard_path']}")

    print(f"Universal Kiosk Windows Agent listening on port {port} (Settings: http://127.0.0.1:{port}/settings)")
    server.serve_forever()

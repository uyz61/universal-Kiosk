"""Universal Kiosk Windows Wall-Tablet Agent (Phase 1)."""
from __future__ import annotations

import ctypes
import json
import math
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.request

HA_URL = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "UZUN_OMURLU_HA_TOKEN")
TABLET_ID = os.environ.get("TABLET_ID", "salon_tablet")
DASHBOARD_PATH = os.environ.get("DASHBOARD_PATH", "/lovelace-wall/0")
LISTEN_PORT = int(os.environ.get("KIOSK_PORT", "8765"))
SCREENSAVER_TIMEOUT = int(os.environ.get("SCREENSAVER_TIMEOUT", "180"))
AUTO_ASPECT_RATIO = True

WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
HWND_BROADCAST = 0xFFFF


def set_monitor_power(state: int) -> None:
    """state: -1 = On, 2 = Off."""
    ctypes.windll.user32.SendMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, state)
    if state == -1:
        # Simulate tiny mouse nudge to wake Windows display cleanly
        ctypes.windll.user32.mouse_event(0x0001, 1, 0, 0, 0)
        ctypes.windll.user32.mouse_event(0x0001, -1, 0, 0, 0)


def set_windows_brightness(level: int) -> None:
    """Set internal laptop/tablet panel brightness via WMI (0-100)."""
    clamped = max(1, min(100, int(level)))
    ps_cmd = (
        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
        f".WmiSetBrightness(1, {clamped})"
    )
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False)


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
  public static void SetMute(bool m) {{
    var enumerator = new MMDeviceEnumeratorComObject() as IMMDeviceEnumerator;
    IMMDevice dev; enumerator.GetDefaultAudioEndpoint(0, 1, out dev);
    Guid iid = typeof(IAudioEndpointVolume).GUID;
    IAudioEndpointVolume epv; dev.Activate(ref iid, 23, 0, out epv);
    epv.SetMute(m, Guid.Empty);
  }}
}}
'@
[AudioCtrl]::SetVol({scalar:.2f})
"""
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=False)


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
    subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], check=False)


def play_windows_tts(message: str) -> None:
    """Speak text using Windows SAPI SpeechSynthesizer."""
    safe = message.replace("'", "''")
    ps_cmd = (
        f"Add-Type -AssemblyName System.Speech; "
        f"$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Speak('{safe}')"
    )
    subprocess.Popen(["powershell", "-NoProfile", "-Command", ps_cmd])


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


def launch_edge_kiosk(url: str) -> None:
    """Launch Microsoft Edge in touch-optimized fullscreen kiosk mode adapted to screen aspect ratio."""
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge_bin = next((p for p in edge_paths if os.path.exists(p)), "msedge.exe")
    disp = get_windows_display_profile()
    args = [
        edge_bin,
        "--kiosk",
        url,
        "--edge-kiosk-type=fullscreen",
        "--no-first-run",
        "--disable-features=TranslateUI,msEdgeSwipeNavigation",
        "--overscroll-history-navigation=0",
        "--disable-pinch",
        "--touch-events=enabled",
        "--autoplay-policy=no-user-gesture-required",
        "--use-fake-ui-for-media-stream",
    ]
    if AUTO_ASPECT_RATIO:
        args.extend([
            "--window-position=0,0",
            f"--window-size={disp['width']},{disp['height']}",
            f"--force-device-scale-factor={disp['scale']}",
        ])
    subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class CommandHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/command":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        cmd = body.get("command")

        if cmd == "screen_on":
            set_monitor_power(-1)
        elif cmd == "screen_off":
            set_monitor_power(2)
        elif cmd == "set_brightness":
            set_windows_brightness(body.get("brightness", 85))
        elif cmd == "set_volume":
            set_windows_volume(body.get("volume", 65))
        elif cmd == "mute":
            set_windows_mute(True)
        elif cmd == "unmute":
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
        elif cmd == "reload_dashboard":
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            time.sleep(1)
            launch_edge_kiosk(f"{HA_URL}{DASHBOARD_PATH}")
        elif cmd == "navigate" and body.get("url"):
            subprocess.run(["taskkill", "/F", "/IM", "msedge.exe"], check=False)
            time.sleep(0.5)
            launch_edge_kiosk(f"{HA_URL}{body['url']}")

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, format: str, *args: object) -> None:
        return


def heartbeat_loop() -> None:
    sent_idle_sleep = False
    while True:
        battery, charging = get_windows_battery()
        disp = get_windows_display_profile()
        idle_sec = get_windows_idle_seconds()
        no_motion = SCREENSAVER_TIMEOUT > 0 and idle_sec >= SCREENSAVER_TIMEOUT

        if no_motion and not sent_idle_sleep:
            sent_idle_sleep = True
        elif not no_motion:
            sent_idle_sleep = False

        payload = json.dumps(
            {
                "tablet_id": TABLET_ID,
                "battery": battery,
                "charging": charging,
                "screen_on": not no_motion,
                "no_motion_timeout": no_motion and sent_idle_sleep,
                "aspect_ratio": disp["aspect_ratio"],
                "current_url": DASHBOARD_PATH,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{HA_URL}/api/universal_kiosk/heartbeat",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {HA_TOKEN}",
            },
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:
            pass
        time.sleep(15)


if __name__ == "__main__":
    launch_edge_kiosk(f"{HA_URL}{DASHBOARD_PATH}")
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    server = HTTPServer(("0.0.0.0", LISTEN_PORT), CommandHandler)
    print(f"Universal Kiosk Windows Agent listening on port {LISTEN_PORT}")
    server.serve_forever()

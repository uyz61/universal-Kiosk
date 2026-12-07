"""Universal Kiosk Android Termux Local Agent (Phase 1)."""
from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import urllib.request

HA_URL = os.environ.get("HA_URL", "http://homeassistant.local:8123").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "UZUN_OMURLU_HA_TOKEN")
TABLET_ID = os.environ.get("TABLET_ID", "salon_tablet")
LISTEN_PORT = int(os.environ.get("KIOSK_PORT", "8765"))


def termux_cmd(args: list[str]) -> str:
    try:
        res = subprocess.run(args, capture_output=True, text=True, check=False, timeout=5)
        return res.stdout
    except Exception:
        return ""


class AndroidHandler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        if self.path != "/command":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        cmd = body.get("command")

        if cmd == "set_brightness":
            pct = max(1, min(100, int(body.get("brightness", 85))))
            val = round(pct * 2.55)
            termux_cmd(["termux-brightness", str(val)])
        elif cmd == "set_volume":
            pct = max(0, min(100, int(body.get("volume", 65))))
            termux_cmd(["termux-volume", "music", str(round(pct * 0.15))])
            termux_cmd(["termux-volume", "notification", str(round(pct * 0.07))])
        elif cmd == "mute":
            termux_cmd(["termux-volume", "music", "0"])
            termux_cmd(["termux-volume", "notification", "0"])
        elif cmd == "unmute":
            vol = 65
            termux_cmd(["termux-volume", "music", str(round(vol * 0.15))])
            termux_cmd(["termux-volume", "notification", str(round(vol * 0.07))])
        elif cmd == "play_chime":
            termux_cmd(["termux-tts-speak", "-l", "tr", "Hazır"])
        elif cmd == "play_tts" and body.get("message"):
            termux_cmd(["termux-tts-speak", "-l", "tr", body["message"]])
        elif cmd == "screen_on":
            termux_cmd(["termux-wake-lock"])
        elif cmd == "screen_off":
            termux_cmd(["termux-wake-unlock"])

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status":"ok"}')

    def log_message(self, format: str, *args: object) -> None:
        return


def heartbeat_loop() -> None:
    while True:
        raw = termux_cmd(["termux-battery-status"])
        battery, charging = 100, True
        if raw:
            try:
                info = json.loads(raw)
                battery = int(info.get("percentage", 100))
                charging = info.get("status") in ("CHARGING", "FULL")
            except ValueError:
                pass
        payload = json.dumps(
            {
                "tablet_id": TABLET_ID,
                "battery": battery,
                "charging": charging,
                "screen_on": True,
                "current_url": "/lovelace-wall/0",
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
        time.sleep(60)


if __name__ == "__main__":
    termux_cmd(["termux-wake-lock"])
    threading.Thread(target=heartbeat_loop, daemon=True).start()
    HTTPServer(("0.0.0.0", LISTEN_PORT), AndroidHandler).serve_forever()

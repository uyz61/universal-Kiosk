"""Universal Kiosk integration for Home Assistant wall tablets."""
from __future__ import annotations

import logging
from typing import Any

import aiohttp
from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_BRIGHTNESS,
    ATTR_MESSAGE,
    ATTR_TABLET_ID,
    ATTR_URL,
    ATTR_VOLUME,
    CONF_AGENT_HOST,
    CONF_AGENT_PORT,
    CONF_DASHBOARD_URL,
    CONF_DAY_BRIGHTNESS,
    CONF_NIGHT_BRIGHTNESS,
    CONF_NOTIFY_SERVICE,
    CONF_PLATFORM_TYPE,
    CONF_TABLET_ID,
    CONF_TABLET_NAME,
    DOMAIN,
    PLATFORM_ANDROID,
    PLATFORM_IOS,
    PLATFORM_WINDOWS,
    PLATFORMS,
    SERVICE_MUTE,
    SERVICE_NAVIGATE,
    SERVICE_PLAY_CHIME,
    SERVICE_PLAY_TTS,
    SERVICE_RELOAD,
    SERVICE_SCREEN_OFF,
    SERVICE_SCREEN_ON,
    SERVICE_SET_BRIGHTNESS,
    SERVICE_SET_VOLUME,
    SERVICE_UNMUTE,
)

_LOGGER = logging.getLogger(__name__)

SIGNAL_STATE_UPDATE = f"{DOMAIN}_state_update"


def _default_tablet_state(entry: ConfigEntry) -> dict[str, Any]:
    return {
        "tablet_id": entry.data[CONF_TABLET_ID],
        "tablet_name": entry.data[CONF_TABLET_NAME],
        "platform": entry.data[CONF_PLATFORM_TYPE],
        "battery": 100,
        "charging": True,
        "screen_on": True,
        "brightness": entry.options.get(
            CONF_DAY_BRIGHTNESS, entry.data.get(CONF_DAY_BRIGHTNESS, 85)
        ),
        "kiosk_locked": True,
        "night_dimming": entry.options.get("night_dimming", True),
        "burn_in_protection": entry.options.get("burn_in_protection", True),
        "motion_wake": True,
        "camera_wake": entry.options.get("camera_wake", True),
        "camera_sensitivity": entry.options.get("camera_sensitivity", 65),
        "camera_motion": False,
        "chime_on_wake": True,
        "screensaver_timeout": entry.options.get("screensaver_timeout", 180),
        "auto_return_sec": 120,
        "volume": 65,
        "muted": False,
        "aspect_ratio": "16:9",
        "current_url": entry.data.get(CONF_DASHBOARD_URL, "/lovelace-wall/0"),
        "ambient_lux": 180,
        "cpu_temp_or_load": 0,
        "last_heartbeat": dt_util.utcnow().isoformat(),
    }


class UniversalKioskHeartbeatView(HomeAssistantView):
    """Receive periodic telemetry from Windows, Android, iOS or Browser wall tablets."""

    url = "/api/universal_kiosk/heartbeat"
    name = "api:universal_kiosk:heartbeat"
    requires_auth = True

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    async def post(self, request: web.Request) -> web.Response:
        """Handle incoming tablet heartbeat JSON."""
        try:
            payload = await request.json()
        except ValueError:
            return web.json_response({"error": "invalid_json"}, status=400)

        tablet_id = payload.get("tablet_id")
        if not tablet_id:
            return web.json_response({"error": "missing_tablet_id"}, status=400)

        domain_data = self.hass.data.get(DOMAIN, {})
        tablets = domain_data.get("tablets", {})
        if tablet_id not in tablets:
            return web.json_response({"error": "unknown_tablet"}, status=404)

        state = tablets[tablet_id]["state"]
        for key in (
            "battery",
            "charging",
            "screen_on",
            "brightness",
            "volume",
            "muted",
            "camera_motion",
            "aspect_ratio",
            "current_url",
            "ambient_lux",
            "cpu_temp_or_load",
            "kiosk_locked",
        ):
            if key in payload:
                state[key] = payload[key]

        state["last_heartbeat"] = dt_util.utcnow().isoformat()
        async_dispatcher_send(self.hass, f"{SIGNAL_STATE_UPDATE}_{tablet_id}")

        # Auto-wake physical screen when front camera detects someone walking by
        if payload.get("camera_motion") and state.get("camera_wake", True):
            await async_send_kiosk_command(self.hass, tablet_id, "screen_on")
            if state.get("chime_on_wake"):
                await async_send_kiosk_command(self.hass, tablet_id, "play_chime")

        # Enter screensaver when no motion / input is reported
        if payload.get("no_motion_timeout"):
            await async_send_kiosk_command(self.hass, tablet_id, "screen_off")

        return web.json_response({"status": "ok", "tablet_id": tablet_id})


async def async_send_kiosk_command(
    hass: HomeAssistant, tablet_id: str, command: str, payload: dict[str, Any] | None = None
) -> None:
    """Dispatch command to Windows/Android HTTP agent, Mobile Companion App, and Browser Card."""
    payload = payload or {}
    tablets = hass.data.get(DOMAIN, {}).get("tablets", {})
    tablet_entry = tablets.get(tablet_id)
    if not tablet_entry:
        _LOGGER.warning("Universal Kiosk tablet '%s' not found", tablet_id)
        return

    entry: ConfigEntry = tablet_entry["entry"]
    state: dict[str, Any] = tablet_entry["state"]
    platform = entry.data.get(CONF_PLATFORM_TYPE, PLATFORM_WINDOWS)
    host = entry.data.get(CONF_AGENT_HOST, "").strip()
    port = entry.data.get(CONF_AGENT_PORT, 8765)
    notify_service = entry.data.get(CONF_NOTIFY_SERVICE, "").strip()

    # 1. Always fire HA event bus for Universal Kiosk Lovelace Card (Browser / WebView)
    hass.bus.async_fire(
        f"{DOMAIN}_command",
        {"tablet_id": tablet_id, "command": command, **payload},
    )

    # 2. Update local state optimistically
    if command == "screen_on":
        state["screen_on"] = True
    elif command == "screen_off":
        state["screen_on"] = False
    elif command == "set_brightness" and "brightness" in payload:
        state["brightness"] = int(payload["brightness"])
    elif command == "set_volume" and "volume" in payload:
        state["volume"] = int(payload["volume"])
    elif command == "mute":
        state["muted"] = True
    elif command == "unmute":
        state["muted"] = False
    elif command == "navigate" and "url" in payload:
        state["current_url"] = payload["url"]
    async_dispatcher_send(hass, f"{SIGNAL_STATE_UPDATE}_{tablet_id}")

    # 3. Direct local HTTP agent (Windows Python/PowerShell agent or Android Termux agent)
    if host and platform in (PLATFORM_WINDOWS, PLATFORM_ANDROID):
        session = async_get_clientsession(hass)
        url = f"http://{host}:{port}/command"
        try:
            async with session.post(
                url,
                json={"command": command, **payload},
                timeout=aiohttp.ClientTimeout(total=4),
            ) as resp:
                if resp.status >= 400:
                    _LOGGER.warning("Agent %s returned status %s", url, resp.status)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Local HTTP agent unreachable at %s: %s", url, err)

    # 4. Companion App push command (Android Phase 1 & iOS Phase 2)
    if notify_service and "." in notify_service:
        service_domain, service_name = notify_service.split(".", 1)
        data: dict[str, Any] = {}
        if platform == PLATFORM_ANDROID:
            if command == "screen_on":
                data = {"message": "command_screen_on"}
            elif command == "screen_off":
                data = {"message": "command_screen_off"}
            elif command == "set_brightness":
                pct = int(payload.get("brightness", 80))
                data = {
                    "message": "command_screen_brightness_level",
                    "data": {"command": max(0, min(255, round(pct * 2.55)))},
                }
            elif command == "set_volume":
                pct = int(payload.get("volume", 65))
                data = {
                    "message": "command_volume_level",
                    "data": {
                        "media_stream": "music_stream",
                        "command": max(0, min(15, round(pct * 0.15))),
                    },
                }
            elif command == "mute":
                data = {"message": "command_ringer_mode", "data": {"command": "silent"}}
            elif command == "unmute":
                data = {"message": "command_ringer_mode", "data": {"command": "normal"}}
            elif command == "navigate":
                data = {
                    "message": "command_webview",
                    "data": {"command": payload.get("url", DEFAULT_DASHBOARD_URL)},
                }
            elif command == "play_tts":
                data = {
                    "message": "TTS",
                    "data": {"tts_text": payload.get("message", "")},
                }
        elif platform == PLATFORM_IOS:
            if command == "navigate":
                data = {
                    "message": "Kiosk Yönlendirme",
                    "data": {"url": payload.get("url", DEFAULT_DASHBOARD_URL)},
                }
            elif command == "play_tts":
                data = {"message": payload.get("message", "")}

        if data:
            await hass.services.async_call(service_domain, service_name, data, blocking=False)


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up Universal Kiosk HTTP endpoint and services."""
    hass.data.setdefault(DOMAIN, {"tablets": {}})
    hass.http.register_view(UniversalKioskHeartbeatView(hass))

    async def handle_service(call: ServiceCall) -> None:
        tablet_id = call.data[ATTR_TABLET_ID]
        service = call.service
        payload = dict(call.data)
        payload.pop(ATTR_TABLET_ID, None)
        await async_send_kiosk_command(hass, tablet_id, service, payload)

    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_BRIGHTNESS,
        handle_service,
        schema=vol.Schema(
            {
                vol.Required(ATTR_TABLET_ID): cv.string,
                vol.Required(ATTR_BRIGHTNESS): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_VOLUME,
        handle_service,
        schema=vol.Schema(
            {
                vol.Required(ATTR_TABLET_ID): cv.string,
                vol.Required(ATTR_VOLUME): vol.All(vol.Coerce(int), vol.Range(min=0, max=100)),
            }
        ),
    )
    for simple_srv in (
        SERVICE_SCREEN_ON,
        SERVICE_SCREEN_OFF,
        SERVICE_RELOAD,
        SERVICE_MUTE,
        SERVICE_UNMUTE,
        SERVICE_PLAY_CHIME,
    ):
        hass.services.async_register(
            DOMAIN,
            simple_srv,
            handle_service,
            schema=vol.Schema({vol.Required(ATTR_TABLET_ID): cv.string}),
        )
    hass.services.async_register(
        DOMAIN,
        SERVICE_NAVIGATE,
        handle_service,
        schema=vol.Schema(
            {
                vol.Required(ATTR_TABLET_ID): cv.string,
                vol.Required(ATTR_URL): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAY_TTS,
        handle_service,
        schema=vol.Schema(
            {
                vol.Required(ATTR_TABLET_ID): cv.string,
                vol.Required(ATTR_MESSAGE): cv.string,
            }
        ),
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Universal Kiosk from a config entry."""
    hass.data.setdefault(DOMAIN, {"tablets": {}})
    tablet_id = entry.data[CONF_TABLET_ID]
    hass.data[DOMAIN]["tablets"][tablet_id] = {
        "entry": entry,
        "state": _default_tablet_state(entry),
    }

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


@callback
async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        tablet_id = entry.data[CONF_TABLET_ID]
        hass.data[DOMAIN]["tablets"].pop(tablet_id, None)
    return unload_ok

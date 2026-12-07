"""Config flow for Universal Kiosk integration."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

from .const import (
    CONF_AGENT_HOST,
    CONF_AGENT_PORT,
    CONF_BURN_IN_PROTECTION,
    CONF_DASHBOARD_URL,
    CONF_DAY_BRIGHTNESS,
    CONF_NIGHT_BRIGHTNESS,
    CONF_NIGHT_DIMMING,
    CONF_NOTIFY_SERVICE,
    CONF_PLATFORM_TYPE,
    CONF_SCREENSAVER_TIMEOUT,
    CONF_TABLET_ID,
    CONF_TABLET_NAME,
    DEFAULT_AGENT_PORT,
    DEFAULT_DASHBOARD_URL,
    DEFAULT_DAY_BRIGHTNESS,
    DEFAULT_NIGHT_BRIGHTNESS,
    DEFAULT_SCREENSAVER_TIMEOUT,
    DOMAIN,
    PLATFORM_ANDROID,
    PLATFORM_IOS,
    PLATFORM_WINDOWS,
)


class UniversalKioskConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Universal Kiosk."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            tablet_id = user_input[CONF_TABLET_ID].strip().lower().replace(" ", "_")
            await self.async_set_unique_id(tablet_id)
            self._abort_if_unique_id_configured()

            user_input[CONF_TABLET_ID] = tablet_id
            return self.async_create_entry(
                title=f"{user_input[CONF_TABLET_NAME]} ({user_input[CONF_PLATFORM_TYPE]})",
                data=user_input,
            )

        schema = vol.Schema(
            {
                vol.Required(CONF_TABLET_NAME, default="Salon Duvar Tableti"): str,
                vol.Required(CONF_TABLET_ID, default="salon_tablet"): str,
                vol.Required(CONF_PLATFORM_TYPE, default=PLATFORM_WINDOWS): vol.In(
                    {
                        PLATFORM_WINDOWS: "Windows Duvar Tableti (Faz 1)",
                        PLATFORM_ANDROID: "Android Duvar Tableti (Faz 1)",
                        PLATFORM_IOS: "iOS / iPadOS Duvar Tableti (Faz 2)",
                    }
                ),
                vol.Optional(CONF_AGENT_HOST, default=""): str,
                vol.Optional(CONF_AGENT_PORT, default=DEFAULT_AGENT_PORT): int,
                vol.Optional(CONF_NOTIFY_SERVICE, default=""): str,
                vol.Optional(CONF_DASHBOARD_URL, default=DEFAULT_DASHBOARD_URL): str,
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> UniversalKioskOptionsFlowHandler:
        """Get the options flow for this handler."""
        return UniversalKioskOptionsFlowHandler(config_entry)


class UniversalKioskOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle wall-tablet optimization options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_DAY_BRIGHTNESS,
                    default=opts.get(CONF_DAY_BRIGHTNESS, DEFAULT_DAY_BRIGHTNESS),
                ): vol.All(vol.Coerce(int), vol.Range(min=10, max=100)),
                vol.Optional(
                    CONF_NIGHT_BRIGHTNESS,
                    default=opts.get(CONF_NIGHT_BRIGHTNESS, DEFAULT_NIGHT_BRIGHTNESS),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=60)),
                vol.Optional(
                    CONF_NIGHT_DIMMING,
                    default=opts.get(CONF_NIGHT_DIMMING, True),
                ): bool,
                vol.Optional(
                    CONF_BURN_IN_PROTECTION,
                    default=opts.get(CONF_BURN_IN_PROTECTION, True),
                ): bool,
                vol.Optional(
                    CONF_SCREENSAVER_TIMEOUT,
                    default=opts.get(CONF_SCREENSAVER_TIMEOUT, DEFAULT_SCREENSAVER_TIMEOUT),
                ): vol.All(vol.Coerce(int), vol.Range(min=15, max=3600)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

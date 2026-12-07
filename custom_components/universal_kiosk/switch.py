"""Switch platform for Universal Kiosk."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SIGNAL_STATE_UPDATE, async_send_kiosk_command
from .const import CONF_TABLET_ID, CONF_TABLET_NAME, DOMAIN


@dataclass(frozen=True, kw_only=True)
class KioskSwitchDescription(SwitchEntityDescription):
    """Describe a Universal Kiosk switch."""

    state_key: str
    on_command: str
    off_command: str


SWITCH_TYPES: tuple[KioskSwitchDescription, ...] = (
    KioskSwitchDescription(
        key="screen_power",
        name="Ekran Gücü",
        state_key="screen_on",
        on_command="screen_on",
        off_command="screen_off",
        icon="mdi:monitor",
    ),
    KioskSwitchDescription(
        key="kiosk_lock",
        name="Kiosk Kilidi",
        state_key="kiosk_locked",
        on_command="lock_kiosk",
        off_command="unlock_kiosk",
        icon="mdi:lock-smart",
    ),
    KioskSwitchDescription(
        key="burn_in_protection",
        name="Ekran Yanması Koruması",
        state_key="burn_in_protection",
        on_command="enable_burn_in_protection",
        off_command="disable_burn_in_protection",
        icon="mdi:television-shimmer",
    ),
    KioskSwitchDescription(
        key="night_dimming",
        name="Gece Karartması",
        state_key="night_dimming",
        on_command="enable_night_dimming",
        off_command="disable_night_dimming",
        icon="mdi:weather-night",
    ),
    KioskSwitchDescription(
        key="camera_wake",
        name="Kamera ile Ekran Uyandırma",
        state_key="camera_wake",
        on_command="enable_camera_wake",
        off_command="disable_camera_wake",
        icon="mdi:camera-iris",
    ),
    KioskSwitchDescription(
        key="muted",
        name="Sessiz Mod (Mute)",
        state_key="muted",
        on_command="mute",
        off_command="unmute",
        icon="mdi:volume-off",
    ),
    KioskSwitchDescription(
        key="chime_on_wake",
        name="Uyanış Uyarı Sesi",
        state_key="chime_on_wake",
        on_command="enable_chime",
        off_command="disable_chime",
        icon="mdi:bell-ring-outline",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Universal Kiosk switches."""
    tablet_id = entry.data[CONF_TABLET_ID]
    async_add_entities(
        UniversalKioskSwitch(hass, entry, tablet_id, desc) for desc in SWITCH_TYPES
    )


class UniversalKioskSwitch(SwitchEntity):
    """Representation of a Universal Kiosk switch."""

    entity_description: KioskSwitchDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        tablet_id: str,
        description: KioskSwitchDescription,
    ) -> None:
        self.hass = hass
        self._tablet_id = tablet_id
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{tablet_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, tablet_id)},
            name=entry.data[CONF_TABLET_NAME],
        )

    @property
    def is_on(self) -> bool:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        return bool(state.get(self.entity_description.state_key, False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        state[self.entity_description.state_key] = True
        await async_send_kiosk_command(
            self.hass, self._tablet_id, self.entity_description.on_command
        )
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        state[self.entity_description.state_key] = False
        await async_send_kiosk_command(
            self.hass, self._tablet_id, self.entity_description.off_command
        )
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                f"{SIGNAL_STATE_UPDATE}_{self._tablet_id}",
                self._handle_update,
            )
        )

    @callback
    def _handle_update(self) -> None:
        self.async_write_ha_state()

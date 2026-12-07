"""Button platform for Universal Kiosk."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import async_send_kiosk_command
from .const import CONF_TABLET_ID, CONF_TABLET_NAME, DOMAIN


@dataclass(frozen=True, kw_only=True)
class KioskButtonDescription(ButtonEntityDescription):
    """Describe a Universal Kiosk button."""

    command: str


BUTTON_TYPES: tuple[KioskButtonDescription, ...] = (
    KioskButtonDescription(
        key="reload_dashboard",
        name="Panoyu Yenile",
        command="reload_dashboard",
        icon="mdi:refresh",
    ),
    KioskButtonDescription(
        key="bring_to_front",
        name="Öne Getir",
        command="bring_to_front",
        icon="mdi:application-import",
    ),
    KioskButtonDescription(
        key="clear_cache",
        name="Önbelleği Temizle",
        command="clear_cache",
        icon="mdi:broom",
    ),
    KioskButtonDescription(
        key="play_chime",
        name="Uyarı Sesi Çal",
        command="play_chime",
        icon="mdi:bell-ring",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Universal Kiosk buttons."""
    tablet_id = entry.data[CONF_TABLET_ID]
    async_add_entities(
        UniversalKioskButton(hass, entry, tablet_id, desc) for desc in BUTTON_TYPES
    )


class UniversalKioskButton(ButtonEntity):
    """Representation of a Universal Kiosk button."""

    entity_description: KioskButtonDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        tablet_id: str,
        description: KioskButtonDescription,
    ) -> None:
        self.hass = hass
        self._tablet_id = tablet_id
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{tablet_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, tablet_id)},
            name=entry.data[CONF_TABLET_NAME],
        )

    async def async_press(self) -> None:
        await async_send_kiosk_command(
            self.hass, self._tablet_id, self.entity_description.command
        )

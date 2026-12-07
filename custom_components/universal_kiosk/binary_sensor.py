"""Binary sensor platform for Universal Kiosk."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SIGNAL_STATE_UPDATE
from .const import CONF_TABLET_ID, CONF_TABLET_NAME, DOMAIN


@dataclass(frozen=True, kw_only=True)
class KioskBinarySensorDescription(BinarySensorEntityDescription):
    """Describe Universal Kiosk binary sensor."""

    state_key: str


BINARY_SENSOR_TYPES: tuple[KioskBinarySensorDescription, ...] = (
    KioskBinarySensorDescription(
        key="kamera_hareketi",
        name="Kamera Hareketi",
        state_key="camera_motion",
        device_class=BinarySensorDeviceClass.MOTION,
    ),
    KioskBinarySensorDescription(
        key="sarj_durumu",
        name="Şarj Oluyor",
        state_key="charging",
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Universal Kiosk binary sensors."""
    tablet_id = entry.data[CONF_TABLET_ID]
    async_add_entities(
        UniversalKioskBinarySensor(hass, entry, tablet_id, desc)
        for desc in BINARY_SENSOR_TYPES
    )


class UniversalKioskBinarySensor(BinarySensorEntity):
    """Representation of a Universal Kiosk binary sensor."""

    entity_description: KioskBinarySensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        tablet_id: str,
        description: KioskBinarySensorDescription,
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

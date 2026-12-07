"""Sensor platform for Universal Kiosk."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import LIGHT_LUX, PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SIGNAL_STATE_UPDATE
from .const import CONF_PLATFORM_TYPE, CONF_TABLET_ID, CONF_TABLET_NAME, DOMAIN


@dataclass(frozen=True, kw_only=True)
class KioskSensorDescription(SensorEntityDescription):
    """Describe Universal Kiosk sensor."""

    state_key: str


SENSOR_TYPES: tuple[KioskSensorDescription, ...] = (
    KioskSensorDescription(
        key="battery",
        name="Pil Seviyesi",
        state_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    KioskSensorDescription(
        key="ambient_lux",
        name="Ortam Işığı",
        state_key="ambient_lux",
        device_class=SensorDeviceClass.ILLUMINANCE,
        native_unit_of_measurement=LIGHT_LUX,
        state_class=SensorStateClass.MEASUREMENT,
    ),
    KioskSensorDescription(
        key="current_url",
        name="Aktif Pano URL",
        state_key="current_url",
        icon="mdi:web",
    ),
    KioskSensorDescription(
        key="platform",
        name="Platform",
        state_key="platform",
        icon="mdi:tablet-dashboard",
    ),
    KioskSensorDescription(
        key="aspect_ratio",
        name="Ekran En-Boy Oranı",
        state_key="aspect_ratio",
        icon="mdi:aspect-ratio",
    ),
    KioskSensorDescription(
        key="last_heartbeat",
        name="Son İletişim",
        state_key="last_heartbeat",
        device_class=SensorDeviceClass.TIMESTAMP,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Universal Kiosk sensors."""
    tablet_id = entry.data[CONF_TABLET_ID]
    entities = [
        UniversalKioskSensor(hass, entry, tablet_id, description)
        for description in SENSOR_TYPES
    ]
    async_add_entities(entities)


class UniversalKioskSensor(SensorEntity):
    """Representation of a Universal Kiosk sensor."""

    entity_description: KioskSensorDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        tablet_id: str,
        description: KioskSensorDescription,
    ) -> None:
        self.hass = hass
        self._tablet_id = tablet_id
        self.entity_description = description
        self._attr_unique_id = f"{DOMAIN}_{tablet_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, tablet_id)},
            name=entry.data[CONF_TABLET_NAME],
            manufacturer="Universal Kiosk",
            model=f"{entry.data[CONF_PLATFORM_TYPE].upper()} Wall Tablet",
        )

    @property
    def native_value(self) -> Any:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        return state.get(self.entity_description.state_key)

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

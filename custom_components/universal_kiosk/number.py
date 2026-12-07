"""Number platform for Universal Kiosk."""
from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import SIGNAL_STATE_UPDATE, async_send_kiosk_command
from .const import CONF_TABLET_ID, CONF_TABLET_NAME, DOMAIN


@dataclass(frozen=True, kw_only=True)
class KioskNumberDescription(NumberEntityDescription):
    """Describe a Universal Kiosk number entity."""

    state_key: str
    command: str
    payload_key: str


NUMBER_TYPES: tuple[KioskNumberDescription, ...] = (
    KioskNumberDescription(
        key="brightness",
        name="Ekran Parlaklığı",
        state_key="brightness",
        command="set_brightness",
        payload_key="brightness",
        native_min_value=1,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        icon="mdi:brightness-6",
    ),
    KioskNumberDescription(
        key="volume",
        name="Ses Seviyesi",
        state_key="volume",
        command="set_volume",
        payload_key="volume",
        native_min_value=0,
        native_max_value=100,
        native_step=5,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        icon="mdi:volume-high",
    ),
    KioskNumberDescription(
        key="screensaver_timeout",
        name="Ekran Koruyucu Süresi",
        state_key="screensaver_timeout",
        command="set_screensaver_timeout",
        payload_key="timeout",
        native_min_value=15,
        native_max_value=3600,
        native_step=15,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberMode.BOX,
        icon="mdi:timer-outline",
    ),
    KioskNumberDescription(
        key="camera_sensitivity",
        name="Kamera Hareket Hassasiyeti",
        state_key="camera_sensitivity",
        command="set_camera_sensitivity",
        payload_key="sensitivity",
        native_min_value=1,
        native_max_value=100,
        native_step=5,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        icon="mdi:motion-sensor",
    ),
    KioskNumberDescription(
        key="auto_return_sec",
        name="Ana Panoya Dönüş Süresi",
        state_key="auto_return_sec",
        command="set_auto_return",
        payload_key="seconds",
        native_min_value=0,
        native_max_value=600,
        native_step=15,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberMode.BOX,
        icon="mdi:home-clock-outline",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Universal Kiosk number entities."""
    tablet_id = entry.data[CONF_TABLET_ID]
    async_add_entities(
        UniversalKioskNumber(hass, entry, tablet_id, desc) for desc in NUMBER_TYPES
    )


class UniversalKioskNumber(NumberEntity):
    """Representation of a Universal Kiosk number entity."""

    entity_description: KioskNumberDescription
    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        tablet_id: str,
        description: KioskNumberDescription,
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
    def native_value(self) -> float:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        return float(state.get(self.entity_description.state_key, 50))

    async def async_set_native_value(self, value: float) -> None:
        tablets = self.hass.data.get(DOMAIN, {}).get("tablets", {})
        state = tablets.get(self._tablet_id, {}).get("state", {})
        state[self.entity_description.state_key] = int(value)
        await async_send_kiosk_command(
            self.hass,
            self._tablet_id,
            self.entity_description.command,
            {self.entity_description.payload_key: int(value)},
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

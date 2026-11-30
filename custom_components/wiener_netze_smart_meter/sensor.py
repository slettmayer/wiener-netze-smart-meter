"""Sensor entities for Wiener Netze Smart Meter."""

from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_ZAEHLPUNKTNUMMER, DOMAIN, PORTAL_URL
from .coordinator import SmartMeterCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities from a config entry."""
    coordinator: SmartMeterCoordinator = hass.data[DOMAIN][entry.entry_id]
    zpn = entry.data[CONF_ZAEHLPUNKTNUMMER]

    async_add_entities(
        [
            SmartMeterDiagnosticSensor(coordinator, zpn),
            SmartMeterReadingSensor(coordinator, zpn),
        ]
    )


class SmartMeterEntity(CoordinatorEntity[SmartMeterCoordinator]):
    """Base entity for Wiener Netze Smart Meter."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SmartMeterCoordinator, zpn: str) -> None:
        super().__init__(coordinator)
        self._zpn = zpn
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, zpn)},
            name=f"Smart Meter {zpn[-8:]}",
            configuration_url=PORTAL_URL,
        )


class SmartMeterDiagnosticSensor(SmartMeterEntity, SensorEntity):
    """Sensor showing the last run timestamp, with success details in attributes."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:database-clock"
    _attr_name = "Import Status"

    def __init__(self, coordinator: SmartMeterCoordinator, zpn: str) -> None:
        super().__init__(coordinator, zpn)
        self._attr_unique_id = f"{DOMAIN}_diagnostic_{zpn}"

    @property
    def native_value(self) -> datetime | None:
        last_run = self.coordinator.last_run
        if last_run is None:
            return None
        return datetime.fromisoformat(last_run.get("start"))

    @property
    def extra_state_attributes(self) -> dict:
        attrs: dict = {}
        if self.coordinator.data is not None:
            stats_count = self.coordinator.data.get("stats_count", {})
            attrs.update({f"imported_hours_{k}": v for k, v in stats_count.items()})
        last_run = self.coordinator.last_run
        if last_run is not None:
            attrs["last_run_success"] = last_run.get("success")
            attrs["last_run_error"] = last_run.get("error")
            attrs["last_run_start"] = last_run.get("start")
            attrs["last_run_end"] = last_run.get("end")
        attrs["last_run_success_time"] = self.coordinator.last_successful_run
        return attrs


class SmartMeterReadingSensor(SmartMeterEntity, SensorEntity):
    """Sensor showing the latest meter counter value."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_icon = "mdi:meter-electric"
    _attr_name = "Reading"

    def __init__(self, coordinator: SmartMeterCoordinator, zpn: str) -> None:
        super().__init__(coordinator, zpn)
        self._attr_unique_id = f"{DOMAIN}_reading_{zpn}"

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get("meter_reading")

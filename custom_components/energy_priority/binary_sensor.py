"""Capteurs binaires : tarif heures creuses et quota non atteint."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import EnergyPriorityCoordinator
from .entity import EnergyPriorityDeviceEntity, EnergyPriorityEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: EnergyPriorityCoordinator = entry.runtime_data
    entities: list = [HeuresCreusesSensor(coordinator)]
    for key, config in coordinator.devices.items():
        if config.quota_h > 0:
            entities.append(DeviceQuotaDeficitSensor(coordinator, key))
    for key in coordinator.rooms:
        entities.append(RoomGrantedSensor(coordinator, key))
    async_add_entities(entities)


class HeuresCreusesSensor(EnergyPriorityEntity, BinarySensorEntity):
    """Indique si le tarif heures creuses est actif."""

    _attr_name = "Heures creuses"
    _attr_icon = "mdi:weather-night"
    _attr_device_class = BinarySensorDeviceClass.POWER

    def __init__(self, coordinator: EnergyPriorityCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_hc_active"

    @property
    def is_on(self) -> bool:
        return self.coordinator.hc_active()


class DeviceQuotaDeficitSensor(EnergyPriorityDeviceEntity, BinarySensorEntity):
    """Quota journalier non atteint."""

    _attr_name = "Quota non atteint"
    _attr_icon = "mdi:alert-circle-outline"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: EnergyPriorityCoordinator, key: str) -> None:
        super().__init__(coordinator, key)
        self._attr_unique_id = f"{coordinator.entry.entry_id}_{key}_deficit"

    @property
    def is_on(self) -> bool:
        decision = self._decision
        return bool(decision and decision.deficit_s > 0)


class RoomGrantedSensor(EnergyPriorityEntity, BinarySensorEntity):
    """Surplus accordé à une pièce (EP ne pilote pas la pièce)."""

    _attr_name = "Surplus accordé"
    _attr_icon = "mdi:home-lightning-bolt"

    def __init__(self, coordinator: EnergyPriorityCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        config = coordinator.rooms[key]
        self._attr_unique_id = (
            f"{coordinator.entry.entry_id}_room_{key}_granted"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{coordinator.entry.entry_id}_room_{key}")},
            name=config.name,
            manufacturer="Energy Priority",
            model="Pièce consommatrice",
        )

    @property
    def is_on(self) -> bool:
        plan = self.coordinator.plan
        decision = plan.room_decisions.get(self._key) if plan else None
        return bool(decision and decision.granted)

    @property
    def available(self) -> bool:
        return (
            self.coordinator.last_update_success
            and self._key in self.coordinator.rooms
        )

    @property
    def extra_state_attributes(self):
        plan = self.coordinator.plan
        decision = plan.room_decisions.get(self._key) if plan else None
        if decision is None:
            return {}
        return {
            "raison": decision.reason,
            "puissance_w": decision.power_w,
        }

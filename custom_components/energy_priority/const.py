"""Constantes de l'intégration Energy Priority."""

from __future__ import annotations

from homeassistant.const import Platform

DOMAIN = "energy_priority"
VERSION = "1.10.1"

PLATFORMS: list[Platform] = [
    Platform.SWITCH,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
]

CONF_SOLAR = "solar_power"
CONF_LOAD = "load_power"
CONF_BATTERY_POWER = "battery_power"
CONF_BATTERY_SOC = "battery_soc"
CONF_TARIFF = "tariff_entity"
CONF_GRID = "grid_power"
CONF_USE_GRID = "use_measured_grid"
CONF_HC_VALUES = "hc_values"
CONF_BATTERY_SIGN = "battery_charge_positive"
CONF_BATTERY_CAP = "battery_discharge_cap"
CONF_BATTERY_SOC_MIN = "battery_soc_min"
CONF_ALLOW_DISCHARGE = "allow_battery_discharge"
CONF_BATTERY_USE_CAP = "battery_use_cap"
CONF_BATTERY_RESERVE_SOC = "battery_reserve_soc"  # obsolète 1.8.5, replié dans SOC_MIN
CONF_BATTERY_NO_CHARGE_BUDGET = "battery_no_budget_when_charging"
CONF_MARGIN = "margin"
CONF_HYSTERESIS = "hysteresis"
CONF_GRID_MAX = "grid_max"
CONF_FAIL_SAFE = "fail_safe_all_off"
CONF_INTERVAL = "scan_interval"
CONF_HC_BOOST = "hc_boost"
CONF_HC_IGNORE_MIN = "hc_ignore_min_times"
CONF_SETTLE = "settle"
CONF_MANUAL_GRACE = "manual_grace"
CONF_DEVICES = "devices"
CONF_ROOMS = "rooms"

CONF_KEY = "key"
CONF_NAME = "name"
CONF_ENTITY = "entity_id"
CONF_POWER = "power"
CONF_PRIORITY = "priority"
CONF_MIN_ON = "min_on"
CONF_MIN_OFF = "min_off"
CONF_QUOTA = "quota"
CONF_HC_FALLBACK = "hc_fallback"

# Consommateurs « pièce » : entités lues par l'intégration, jamais pilotées.
CONF_PRIORITY_ENTITY = "priority_entity"
CONF_DEMAND_ENTITY = "demand_entity"
CONF_ACTIVE_ENTITY = "active_entity"
CONF_POWER_ENTITY = "power_entity"

DEFAULT_HC_VALUES = "HC"
DEFAULT_SCAN_INTERVAL = 10
DEFAULT_SETTLE = 30
DEFAULT_MANUAL_GRACE = 900
DEFAULT_MARGIN = 100
DEFAULT_HYSTERESIS = 150
DEFAULT_BATTERY_CAP = 5000
DEFAULT_BATTERY_SOC_MIN = 20
DEFAULT_BATTERY_RESERVE_SOC = 0  # 0 = réserve désactivée
DEFAULT_BATTERY_NO_CHARGE_BUDGET = True
DEFAULT_DEVICE_PRIORITY = 10
DEFAULT_MIN_ON = 60
DEFAULT_MIN_OFF = 60
DEFAULT_QUOTA = 0.0
DEFAULT_ROOM_PRIORITY = 10
DEFAULT_ROOM_HYSTERESIS = 150

STORAGE_VERSION = 1

ATTR_AVAILABLE = "puissance_disponible"

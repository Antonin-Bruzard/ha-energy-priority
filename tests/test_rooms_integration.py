"""Parcours complet des pièces avec une instance Home Assistant en mémoire."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.energy_priority.const import (
    CONF_DEVICES,
    CONF_ROOMS,
    DOMAIN,
)

DATA = {
    "solar_power": "sensor.solar",
    "load_power": "sensor.load",
    "battery_power": "sensor.battery",
    "battery_soc": "sensor.soc",
    "tariff_entity": "sensor.tarif",
    "hc_values": "HC",
    "battery_charge_positive": True,
    "allow_battery_discharge": True,
    "battery_discharge_cap": 5000,
    "battery_soc_min": 20,
    "margin": 0,
    "hysteresis": 0,
    "grid_max": 0,
    "scan_interval": 10,
    "settle": 0,
    "hc_boost": True,
    "fail_safe_all_off": True,
}

DEVICES = {
    "clim": {
        "name": "Clim",
        "entity_id": "switch.clim",
        "power": 500,
        "priority": 10,
        "min_on": 0,
        "min_off": 0,
        "quota": 0,
        "hc_fallback": True,
    },
}

ROOMS = {
    "piece_exemple": {
        "name": "Pièce Exemple",
        "priority_entity": "sensor.piece_exemple_priorite",
        "priority": 80,
        "demand_entity": "input_boolean.piece_exemple_demande",
        "active_entity": "input_boolean.piece_exemple_active",
        "power_entity": "sensor.piece_exemple_puissance",
        "power": 500,
        "hysteresis": 0,
        "min_on": 0,
        "min_off": 0,
    },
}


@pytest.fixture
async def harness(hass: HomeAssistant):
    calls: list[tuple[str, str, str]] = []

    async def record(call):
        calls.append((call.domain, call.service, call.data.get("entity_id")))

    hass.services.async_register("switch", "turn_on", record)
    hass.services.async_register("switch", "turn_off", record)

    hass.states.async_set("sensor.solar", "500")
    hass.states.async_set("sensor.load", "500")
    hass.states.async_set("sensor.battery", "0")
    hass.states.async_set("sensor.soc", "80")
    hass.states.async_set("sensor.tarif", "HP")
    hass.states.async_set("switch.clim", "on")
    hass.states.async_set("sensor.piece_exemple_priorite", "1")
    hass.states.async_set("input_boolean.piece_exemple_demande", "on")
    hass.states.async_set("input_boolean.piece_exemple_active", "off")
    hass.states.async_set("sensor.piece_exemple_puissance", "500")

    entry = MockConfigEntry(
        domain=DOMAIN,
        data=DATA,
        options={CONF_DEVICES: DEVICES, CONF_ROOMS: ROOMS},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry, calls


async def test_entity_unique_id(hass: HomeAssistant, harness) -> None:
    entry, _ = harness
    registry = er.async_get(hass)
    unique = f"{entry.entry_id}_room_piece_exemple_granted"
    entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, unique)
    assert entity_id is not None
    state = hass.states.get(entity_id)
    assert state is not None


async def test_demande_preemption_accord(hass: HomeAssistant, harness) -> None:
    """La pièce plus critique accorde son surplus en préemptant la clim."""
    entry, calls = harness
    plan = entry.runtime_data.plan
    assert plan.room_decisions["piece_exemple"].granted is True
    assert plan.decisions["clim"].turn_on is False
    assert "préempté" in plan.decisions["clim"].reason
    assert ("switch", "turn_off", "switch.clim") in calls
    # Aucun service appelé pour la pièce : elle n'est que lue.
    assert all(not entite.startswith(("input_boolean", "sensor.piece")) for _, _, entite in calls)

    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_room_piece_exemple_granted"
    )
    assert hass.states.get(entity_id).state == "on"


async def test_retrait_de_la_demande(hass: HomeAssistant, harness) -> None:
    entry, _ = harness
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entry.entry_id}_room_piece_exemple_granted"
    )
    assert hass.states.get(entity_id).state == "on"

    hass.states.async_set("input_boolean.piece_exemple_demande", "off")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.plan.room_decisions["piece_exemple"].granted is False
    assert hass.states.get(entity_id).state == "off"


async def test_entites_indisponibles(hass: HomeAssistant, harness) -> None:
    entry, _ = harness
    coordinator = entry.runtime_data
    hass.states.async_set("input_boolean.piece_exemple_demande", "unavailable")
    hass.states.async_set("sensor.piece_exemple_priorite", "unavailable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    decision = coordinator.plan.room_decisions["piece_exemple"]
    assert decision.granted is False
    assert decision.reason == "aucune demande"
    # Les appareils existants gardent leurs décisions : la pièce n'interfère pas.
    assert coordinator.plan.budget.valid is True

    hass.states.async_set("sensor.solar", "unavailable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.plan.budget.valid is False
    assert coordinator.plan.room_decisions["piece_exemple"].granted is False
    assert coordinator.plan.decisions["clim"].turn_on is False


async def test_premier_accord_malgre_min_off(hass: HomeAssistant) -> None:
    """M2 : un premier accord est possible sans attendre la durée minimale.

    La pièce n'a jamais été accordée : refusée au premier cycle (demande off),
    elle doit pouvoir être accordée dès que la demande revient, même avec une
    durée minimale d'arrêt élevée.
    """
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    hass.states.async_set("sensor.battery", "0")
    hass.states.async_set("sensor.soc", "80")
    hass.states.async_set("sensor.tarif", "HP")
    hass.states.async_set("sensor.piece_exemple_priorite", "1")
    hass.states.async_set("input_boolean.piece_exemple_demande", "off")
    hass.states.async_set("input_boolean.piece_exemple_active", "off")
    hass.states.async_set("sensor.piece_exemple_puissance", "500")
    rooms = {
        "piece_exemple": dict(
            ROOMS["piece_exemple"], power=500, min_on=0, min_off=600
        )
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=DATA,
        options={CONF_DEVICES: {}, CONF_ROOMS: rooms},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.plan.room_decisions["piece_exemple"].granted is False

    hass.states.async_set("input_boolean.piece_exemple_demande", "on")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert entry.runtime_data.plan.room_decisions["piece_exemple"].granted is True


async def test_options_ajout_modification_suppression(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=DATA, options={CONF_DEVICES: {}, CONF_ROOMS: {}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_room"}
    )
    assert result["type"] == FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Pièce Exemple",
            "priority_entity": "sensor.piece_exemple_priorite",
            "priority": 20,
            "demand_entity": "input_boolean.piece_exemple_demande",
            "active_entity": "input_boolean.piece_exemple_active",
            "power_entity": "sensor.piece_exemple_puissance",
            "power": 1500,
            "hysteresis": 150,
            "min_on": 300,
            "min_off": 60,
            "add_another": False,
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert "piece_exemple" in entry.options[CONF_ROOMS]
    assert entry.options[CONF_ROOMS]["piece_exemple"]["power"] == 1500.0

    # Modification
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "edit_room"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"key": "piece_exemple"}
    )
    assert result["type"] == FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "name": "Pièce Exemple",
            "priority_entity": "sensor.piece_exemple_priorite",
            "priority": 20,
            "demand_entity": "input_boolean.piece_exemple_demande",
            "active_entity": "input_boolean.piece_exemple_active",
            "power_entity": "sensor.piece_exemple_puissance",
            "power": 1800,
            "hysteresis": 150,
            "min_on": 300,
            "min_off": 60,
        },
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_ROOMS]["piece_exemple"]["power"] == 1800.0

    # Suppression
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "remove_room"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"key": "piece_exemple"}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_ROOMS] == {}

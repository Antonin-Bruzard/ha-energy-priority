"""Vérifie les parcours de configuration (installation et options)."""

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.energy_priority.const import CONF_DEVICES, DOMAIN

USER_INPUT = {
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
    "margin": 100,
    "hysteresis": 150,
    "grid_max": 0,
    "scan_interval": 10,
    "settle": 30,
    "hc_boost": True,
    "fail_safe_all_off": True,
}

DEVICE_INPUT = {
    "entity_id": "switch.ballon",
    "name": "Ballon",
    "power": 2000,
    "priority": 2,
    "min_on": 1800,
    "min_off": 60,
    "quota": 2,
    "hc_fallback": True,
    "add_another": False,
}


FORM_INPUT = {
    "capteurs": {
        "solar_power": "sensor.solar",
        "load_power": "sensor.load",
        "battery_power": "sensor.battery",
        "battery_soc": "sensor.soc",
        "tariff_entity": "sensor.tarif",
        "hc_values": "HC",
    },
    "batterie": {
        "battery_charge_positive": True,
        "allow_battery_discharge": True,
        "battery_use_cap": False,
        "battery_discharge_cap": 5000,
        "battery_soc_min": 20,
        "battery_no_budget_when_charging": True,
    },
    "budget": {
        "use_measured_grid": False,
        "margin": 100,
        "hysteresis": 150,
        "grid_max": 0,
        "scan_interval": 10,
        "settle": 30,
    },
    "heures_creuses": {"hc_boost": True, "hc_ignore_min_times": True},
    "securite": {"fail_safe_all_off": True},
}


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], FORM_INPUT)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "device"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], DEVICE_INPUT)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_DEVICES]["ballon"]["power"] == 2000.0


async def test_user_flow_without_device(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], FORM_INPUT)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"add_another": False}
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY


async def test_options_flow_add_device(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options={CONF_DEVICES: {}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_device"}
    )
    assert result["type"] == FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(result["flow_id"], DEVICE_INPUT)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert "ballon" in entry.options[CONF_DEVICES]


async def test_options_settings_sections_are_flattened(hass: HomeAssistant) -> None:
    """Les sections du formulaire sont aplaties dans les options."""
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options={CONF_DEVICES: {}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    assert result["type"] == FlowResultType.FORM

    nouveau = {k: dict(v) for k, v in FORM_INPUT.items()}
    nouveau["budget"]["hysteresis"] = 300
    nouveau["budget"]["margin"] = 50
    result = await hass.config_entries.options.async_configure(result["flow_id"], nouveau)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["hysteresis"] == 300
    assert entry.options["margin"] == 50
    assert "budget" not in entry.options
    assert entry.options["battery_no_budget_when_charging"] is True


async def test_battery_guard_defaults_when_omitted(hass: HomeAssistant) -> None:
    """Sans saisie, la réserve reste désactivée et la charge n'est pas comptée."""
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options={CONF_DEVICES: {}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    partiel = {k: dict(v) for k, v in FORM_INPUT.items()}
    partiel["batterie"].pop("battery_no_budget_when_charging")
    result = await hass.config_entries.options.async_configure(result["flow_id"], partiel)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["battery_no_budget_when_charging"] is True


def test_battery_section_order_keeps_guards_together() -> None:
    """L'ordre du formulaire Batterie : les deux garde-fous côte à côte.

    « Compter la batterie pour son plafond » et « Ne pas compter pendant la
    charge » se lisent ensemble : le second suit immédiatement le premier.
    """
    from custom_components.energy_priority.config_flow import _settings_schema

    section_batterie = _settings_schema({}).schema["batterie"]
    ordre = list(section_batterie.schema.schema)
    assert ordre[:5] == [
        "battery_charge_positive",
        "allow_battery_discharge",
        "battery_use_cap",
        "battery_no_budget_when_charging",
        "battery_discharge_cap",
    ]


async def test_legacy_reserve_is_folded_into_soc_min(hass: HomeAssistant) -> None:
    """Une « réserve à préserver » existante devient le seuil minimal.

    L'ancienne clé faisait doublon : on la replie au lieu de la perdre, puis
    elle disparaît des options à l'enregistrement du formulaire.
    """
    options = {
        CONF_DEVICES: {},
        "battery_soc_min": 20,
        "battery_reserve_soc": 80,
    }
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options=options)
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    result = await hass.config_entries.options.async_configure(result["flow_id"], FORM_INPUT)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["battery_soc_min"] == 80
    assert "battery_reserve_soc" not in entry.options


async def _ouvrir_settings(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    """Configure l'entrée puis ouvre le formulaire des réglages."""
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )
    assert result["type"] == FlowResultType.FORM
    return result["flow_id"]


def _sans_batterie(formulaire: dict) -> dict:
    """Copie du formulaire dont les champs batterie ont été vidés."""
    vide = {k: dict(v) for k, v in formulaire.items()}
    vide["capteurs"].pop("battery_power")
    vide["capteurs"].pop("battery_soc")
    return vide


async def test_options_clearing_battery_sensors_writes_none(hass: HomeAssistant) -> None:
    """Vider les capteurs batterie les supprime réellement des options.

    `_flatten` n'omet que les clés absentes du formulaire : sans écriture
    explicite de `None`, l'ancienne valeur resterait dans les options.
    """
    options = {CONF_DEVICES: {}, "battery_power": "sensor.battery", "battery_soc": "sensor.soc"}
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options=options)
    flow_id = await _ouvrir_settings(hass, entry)

    result = await hass.config_entries.options.async_configure(flow_id, _sans_batterie(FORM_INPUT))
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["battery_power"] is None
    assert entry.options["battery_soc"] is None


def test_options_clearing_battery_sensors_accepts_empty_strings() -> None:
    """Une chaîne vide vaut « capteur retiré » et se stocke comme `None`."""
    from custom_components.energy_priority.config_flow import (
        CAPTEURS_FACULTATIFS,
        _retirer_capteurs_vides,
    )

    options = {
        "battery_power": "sensor.battery",
        "battery_soc": "sensor.soc",
        "grid_power": "sensor.grid",
        "tariff_entity": "sensor.tarif",
        "solar_power": "sensor.solar",
    }
    _retirer_capteurs_vides(
        options,
        {"battery_power": "", "battery_soc": None, "solar_power": "sensor.solar"},
    )
    for cle in CAPTEURS_FACULTATIFS:
        assert options[cle] is None
    # Les capteurs obligatoires ne sont jamais touchés.
    assert options["solar_power"] == "sensor.solar"


def test_options_keeps_capteur_when_field_is_submitted() -> None:
    """Un capteur toujours renseigné n'est pas effacé au passage."""
    from custom_components.energy_priority.config_flow import _retirer_capteurs_vides

    options = {"battery_power": "sensor.battery", "grid_power": "sensor.grid"}
    _retirer_capteurs_vides(
        options,
        {"battery_power": "sensor.battery", "grid_power": "sensor.grid"},
    )
    assert options["battery_power"] == "sensor.battery"
    assert options["grid_power"] == "sensor.grid"


async def test_options_settings_keep_values_when_all_keys_are_present(hass: HomeAssistant) -> None:
    """Formulaire complet : aucune valeur n'est écrasée."""
    options = {CONF_DEVICES: {}, "battery_power": "sensor.battery", "battery_soc": "sensor.soc"}
    entry = MockConfigEntry(domain=DOMAIN, data=USER_INPUT, options=options)
    flow_id = await _ouvrir_settings(hass, entry)

    result = await hass.config_entries.options.async_configure(flow_id, FORM_INPUT)
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options["battery_power"] == "sensor.battery"
    assert entry.options["battery_soc"] == "sensor.soc"
    assert entry.options["tariff_entity"] == "sensor.tarif"


def test_battery_section_collapsed_without_battery_sensor() -> None:
    """La section Batterie est repliée quand aucun capteur batterie n'est réglé."""
    from custom_components.energy_priority.config_flow import _settings_schema

    sans_batterie = _settings_schema({"solar_power": "sensor.solar", "load_power": "sensor.load"})
    assert sans_batterie.schema["batterie"].options["collapsed"] is True
    assert sans_batterie.schema["capteurs"].options["collapsed"] is False


def test_battery_section_expanded_with_battery_sensor() -> None:
    """Un capteur batterie configuré déplie la section Batterie."""
    from custom_components.energy_priority.config_flow import _settings_schema

    schema = _settings_schema({"battery_power": "sensor.battery"})
    assert schema.schema["batterie"].options["collapsed"] is False

    schema_soc = _settings_schema({"battery_soc": "sensor.soc"})
    assert schema_soc.schema["batterie"].options["collapsed"] is False


def test_configured_sensors_are_still_prefilled() -> None:
    """Un capteur déjà configuré reste proposé dans le formulaire.

    Il passe par `suggested_value` : le champ est pré-rempli sans que la
    validation ne réinjecte la valeur quand l'utilisateur le vide.
    """
    from custom_components.energy_priority.config_flow import _settings_schema

    schema = _settings_schema(
        {
            "solar_power": "sensor.solar",
            "load_power": "sensor.load",
            "battery_power": "sensor.battery",
            "grid_power": "sensor.grid",
        }
    )
    capteurs = schema.schema["capteurs"].schema.schema
    propose = {
        marque.schema: (marque.description or {}).get("suggested_value")
        for marque in capteurs
    }
    assert propose["battery_power"] == "sensor.battery"
    assert propose["grid_power"] == "sensor.grid"
    # Un champ laissé vide reste absent des données validées.
    valide = schema.schema["capteurs"](
        {"solar_power": "sensor.solar", "load_power": "sensor.load"}
    )
    assert "battery_power" not in valide
    assert "grid_power" not in valide



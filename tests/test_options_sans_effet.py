"""Le formulaire d'options, resoumis tel quel, ne doit rien effacer.

Émule le comportement réel du frontend : `ha-form` initialise ses données avec
`description.suggested_value` (voir `compute-initial-ha-form-data.ts`) puis
renvoie l'objet complet au serveur. Un utilisateur qui ouvre les options et
valide sans rien toucher doit retrouver exactement ses options.
"""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.energy_priority.const import (
    CONF_BATTERY_POWER,
    CONF_BATTERY_SOC,
    CONF_DEVICES,
    CONF_GRID,
    CONF_TARIFF,
    DOMAIN,
)

USER_INPUT = {
    "solar_power": "sensor.solar",
    "load_power": "sensor.load",
    "battery_power": "sensor.battery",
    "battery_soc": "sensor.soc",
    "grid_power": "sensor.grid",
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


def _champs(schema: Any) -> Any:
    """Retourne le mapping {marque: valeur} d'un schéma, section ou vol.Schema."""
    while hasattr(schema, "schema"):
        schema = schema.schema
    return schema


def _donnees_formulaire(schema: Any) -> dict[str, Any]:
    """Reproduit `computeInitialHaFormData` : valeurs suggérées puis défauts."""
    donnees: dict[str, Any] = {}
    for marque, valeur in _champs(schema).items():
        nom = str(marque)
        if hasattr(valeur, "schema"):
            # Section du formulaire : le schéma imbriqué est dans la valeur.
            donnees[nom] = _donnees_formulaire(valeur)
            continue
        description = getattr(marque, "description", None) or {}
        if "suggested_value" in description:
            donnees[nom] = description["suggested_value"]
            continue
        defaut = getattr(marque, "default", None)
        if defaut is not None and type(defaut).__name__ != "Undefined":
            donnees[nom] = defaut() if callable(defaut) else defaut
    return donnees


async def _ouvrir_options(hass: HomeAssistant, entry: MockConfigEntry):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] == FlowResultType.MENU
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "settings"}
    )


@pytest.mark.asyncio
async def test_revalider_sans_rien_toucher_ne_retire_aucun_capteur(
    hass: HomeAssistant,
) -> None:
    """Un enregistrement à l'identique conserve les quatre capteurs facultatifs."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=USER_INPUT,
        options={CONF_DEVICES: {}},
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    form = await _ouvrir_options(hass, entry)
    assert form["type"] == FlowResultType.FORM

    # Ce que le navigateur renvoie : les valeurs pré-remplies, telles quelles.
    soumis = _donnees_formulaire(form["data_schema"])
    assert soumis["capteurs"]["battery_power"] == "sensor.battery"

    result = await hass.config_entries.options.async_configure(
        form["flow_id"], soumis
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_BATTERY_POWER] == "sensor.battery"
    assert entry.options[CONF_BATTERY_SOC] == "sensor.soc"
    assert entry.options[CONF_GRID] == "sensor.grid"
    assert entry.options[CONF_TARIFF] == "sensor.tarif"


@pytest.mark.asyncio
async def test_vider_un_capteur_dans_le_formulaire_ecrit_none(
    hass: HomeAssistant,
) -> None:
    """Vider un champ pré-rempli (clé absente de la soumission) efface la valeur."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=USER_INPUT,
        options={CONF_DEVICES: {}},
    )
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.solar", "1000")
    hass.states.async_set("sensor.load", "0")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    form = await _ouvrir_options(hass, entry)
    soumis = _donnees_formulaire(form["data_schema"])
    soumis["capteurs"].pop("battery_power")
    soumis["capteurs"].pop("battery_soc")

    result = await hass.config_entries.options.async_configure(
        form["flow_id"], soumis
    )
    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_BATTERY_POWER] is None
    assert entry.options[CONF_BATTERY_SOC] is None
    # Les capteurs encore renseignés survivent au passage.
    assert entry.options[CONF_GRID] == "sensor.grid"

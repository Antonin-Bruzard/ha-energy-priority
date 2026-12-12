"""Moteur de décision pur (sans dépendance Home Assistant).

Ce module contient toute la logique d'allocation de puissance. Il est
volontairement isolé pour pouvoir être testé sans instance Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .rooms import (
    PreemptCandidate,
    RoomDecision,
    allocate_room,
    resolve_room,
)

#: En dessous de ce flux de charge, la batterie est considérée comme au repos
#: (bruit de mesure de l'onduleur). Au-dessus, elle charge réellement.
CHARGE_DEADBAND_W = 50.0


class Override(str, Enum):
    """Mode manuel d'un appareil."""

    AUTO = "auto"
    FORCE_ON = "force_on"
    FORCE_OFF = "force_off"


class DevicePhase(str, Enum):
    """État réel de l'entité contrôlée."""

    ON = "on"
    OFF = "off"
    UNKNOWN = "unknown"


@dataclass
class DeviceConfig:
    """Configuration statique d'un appareil (saisie par l'utilisateur)."""

    key: str
    name: str
    entity_id: str
    power_w: float
    priority: int = 10  # plus petit = plus critique
    min_on_s: int = 60
    min_off_s: int = 60
    quota_h: float = 0.0  # 0 = quota désactivé
    hc_fallback: bool = True  # quota non atteint -> forçage en heures creuses


@dataclass
class DeviceSnapshot:
    """État dynamique d'un appareil à l'instant t."""

    phase: DevicePhase = DevicePhase.UNKNOWN
    on_duration_s: float = 0.0
    off_duration_s: float = 0.0
    runtime_24h_s: float = 0.0
    override: Override = Override.AUTO
    available: bool = True
    grace_s: float = 0.0  # > 0 : action manuelle récente, ne pas piloter


@dataclass
class Settings:
    """Réglages globaux du contrôleur."""

    battery_charge_positive: bool = True
    battery_discharge_cap_w: float = 5000.0
    allow_battery_discharge: bool = True
    battery_use_cap: bool = False
    battery_soc_min: float = 20.0
    battery_reserve_soc: float = 0.0  # obsolète : replié dans battery_soc_min (1.8.5)
    battery_no_budget_when_charging: bool = True
    margin_w: float = 100.0
    hysteresis_w: float = 150.0
    grid_max_w: float | None = None
    fail_safe_all_off: bool = True
    hc_ignore_min_times: bool = True
    use_measured_grid: bool = False


@dataclass
class Inputs:
    """Valeurs lues sur les capteurs à l'instant t."""

    solar_w: float | None = None
    load_w: float | None = None
    battery_w: float | None = None
    battery_soc: float | None = None
    hc_active: bool = False
    grid_w: float | None = None  # positif = import, négatif = export


@dataclass
class Budget:
    """Résultat du calcul de puissance disponible."""

    valid: bool = False
    base_load_w: float = 0.0
    battery_discharge_w: float = 0.0
    available_w: float = 0.0
    grid_import_w: float = 0.0
    reason: str = ""


@dataclass
class Decision:
    """Décision pour un appareil."""

    key: str
    turn_on: bool
    reason: str
    deficit_s: float = 0.0


@dataclass
class Plan:
    """Plan complet renvoyé au coordinateur."""

    budget: Budget
    decisions: dict[str, Decision] = field(default_factory=dict)
    room_decisions: dict[str, RoomDecision] = field(default_factory=dict)
    used_w: float = 0.0

    def reason(self, key: str) -> str:
        decision = self.decisions.get(key)
        return decision.reason if decision else "inconnu"


def battery_w_signed(inputs: Inputs, settings: Settings) -> float:
    """Puissance batterie signée : positif = décharge."""
    if inputs.battery_w is None:
        return 0.0
    return -inputs.battery_w if settings.battery_charge_positive else inputs.battery_w


def battery_discharge_w(inputs: Inputs, settings: Settings) -> float:
    """Puissance de décharge batterie utilisable (>= 0).

    Deux garde-fous s'ajoutent au plafond :
    - une batterie en cours de charge ne peut rien alimenter : compter son
      plafond reviendrait à promettre une puissance inexistante. C'est le cas
      typique de la recharge en heures creuses, où il ne faut surtout pas
      consommer la réserve fraîchement constituée ;
    - ``battery_reserve_soc`` conserve un niveau de charge au-dessus du plancher
      de sécurité de l'onduleur.
    """
    if not settings.allow_battery_discharge:
        return 0.0
    soc_floor = max(settings.battery_soc_min, settings.battery_reserve_soc)
    if inputs.battery_soc is None or inputs.battery_soc < soc_floor:
        return 0.0
    signed = battery_w_signed(inputs, settings)
    if settings.battery_no_budget_when_charging and signed < -CHARGE_DEADBAND_W:
        return 0.0
    if settings.battery_use_cap:
        # Appoint restant sous le plafond : la décharge déjà en cours compte.
        measured = max(0.0, signed)
        return max(0.0, settings.battery_discharge_cap_w - measured)
    if inputs.battery_w is None:
        return 0.0
    discharge = signed
    return max(0.0, min(settings.battery_discharge_cap_w, discharge))


def compute_budget(
    inputs: Inputs,
    settings: Settings,
    on_power_w: float,
) -> Budget:
    """Calcule la puissance disponible pour les appareils pilotés.

    `on_power_w` est la puissance nominale cumulée des appareils pilotés
    actuellement allumés : elle est retirée de la consommation globale pour
    obtenir la charge de base, ce qui évite qu'un appareil que l'on allume
    fasse baisser le budget et déclenche une réaction en chaîne.
    """
    if inputs.solar_w is None or inputs.load_w is None:
        return Budget(valid=False, reason="capteur solaire ou consommation indisponible")

    base_load = max(0.0, inputs.load_w - on_power_w)
    discharge = battery_discharge_w(inputs, settings)

    if settings.use_measured_grid and inputs.grid_w is not None:
        # Le compteur réseau dit la vérité. On réintègre la puissance des
        # appareils pilotés déjà allumés : sans cela, leur propre coupure fait
        # apparaître un export artificiel et provoque un redémarrage immédiat.
        # On ajoute l'appoint batterie encore disponible (plafond moins ce qui
        # est déjà déchargé) : le compteur ne peut pas l'anticiper.
        appoint = discharge if settings.battery_use_cap else 0.0
        available = -inputs.grid_w + on_power_w + appoint - settings.margin_w
    else:
        available = inputs.solar_w + discharge - base_load - settings.margin_w

    # Import réseau réel : mesuré, pas estimé à partir de la décharge autorisée.
    if inputs.battery_w is None:
        signed_charge = 0.0
    else:
        signed_charge = (
            inputs.battery_w if settings.battery_charge_positive else -inputs.battery_w
        )
    grid_import = (
        inputs.grid_w
        if inputs.grid_w is not None
        else inputs.load_w - inputs.solar_w + signed_charge
    )
    return Budget(
        valid=True,
        base_load_w=round(base_load, 1),
        battery_discharge_w=round(discharge, 1),
        available_w=round(available, 1),
        grid_import_w=round(grid_import, 1),
        reason="ok",
    )


def _deficit_s(config: DeviceConfig, snapshot: DeviceSnapshot) -> float:
    """Temps de marche manquant pour atteindre le quota (secondes)."""
    if config.quota_h <= 0:
        return 0.0
    return max(0.0, config.quota_h * 3600.0 - snapshot.runtime_24h_s)


def _fusionner(devices: list, pieces: list) -> list[tuple[str, tuple]]:
    """Fusionne appareils et pièces par priorité croissante.

    À priorité égale, l'appareil passe avant la pièce : il conserve ainsi le
    budget qu'il occupait déjà. Les deux listes sont déjà triées.
    """
    sequence: list[tuple[str, tuple]] = []
    i = j = 0
    while i < len(devices) and j < len(pieces):
        if pieces[j][2].priority < devices[i][0].priority:
            sequence.append(("room", pieces[j]))
            j += 1
        else:
            sequence.append(("device", devices[i]))
            i += 1
    sequence.extend(("device", item) for item in devices[i:])
    sequence.extend(("room", item) for item in pieces[j:])
    return sequence


def build_plan(
    devices: list[tuple[DeviceConfig, DeviceSnapshot]],
    inputs: Inputs,
    settings: Settings,
    hc_boost_enabled: bool = True,
    now: float = 0.0,
    rooms: list = (),
) -> Plan:
    """Construit le plan d'allumage/extinction.

    En heures creuses, un appareil en retard de quota est servi en continu
    (sans rotation ni alternance) jusqu'à ce que son quota soit atteint ; les
    durées minimales de marche et d'arrêt sont alors ignorées par défaut, afin
    d'éviter les cycles marche/arrêt de quelques minutes.
    """
    usable = [(c, s) for c, s in devices if s.available]
    on_power = sum(c.power_w for c, s in usable if s.phase == DevicePhase.ON)
    budget = compute_budget(inputs, settings, on_power)
    plan = Plan(budget=budget)

    if not budget.valid:
        for config, snapshot in usable:
            if settings.fail_safe_all_off and snapshot.phase == DevicePhase.ON:
                plan.decisions[config.key] = Decision(
                    config.key, False, "capteurs indisponibles : arrêt de sécurité"
                )
            else:
                plan.decisions[config.key] = Decision(
                    config.key, snapshot.phase == DevicePhase.ON, "capteurs indisponibles"
                )
        for config, _snapshot in rooms:
            plan.room_decisions[config.key] = RoomDecision(
                config.key, False, "capteurs indisponibles"
            )
        return plan

    deficits = {config.key: _deficit_s(config, snapshot) for config, snapshot in usable}
    boosting: set[str] = set()
    if hc_boost_enabled and inputs.hc_active:
        for config, _snapshot in usable:
            if config.hc_fallback and deficits[config.key] > 0:
                boosting.add(config.key)

    ignore_min = settings.hc_ignore_min_times

    # 1. Appareils allumés : on garde les plus critiques tant que ça rentre.
    on_devices = [(c, s) for c, s in usable if s.phase == DevicePhase.ON]
    on_devices.sort(key=lambda item: (item[0].priority, item[1].runtime_24h_s))
    used = 0.0
    kept: set[str] = set()
    for config, snapshot in on_devices:
        deficit = deficits[config.key]
        if snapshot.grace_s > 0:
            kept.add(config.key)
            used += config.power_w
            plan.decisions[config.key] = Decision(
                config.key,
                True,
                f"grâce manuelle ({int(snapshot.grace_s / 60)} min restantes)",
                deficit,
            )
        elif config.key in boosting:
            kept.add(config.key)
            used += config.power_w
            plan.decisions[config.key] = Decision(
                config.key,
                True,
                f"forçage heures creuses en cours, quota restant {deficit / 3600:.1f} h",
                deficit,
            )
        elif snapshot.on_duration_s < config.min_on_s:
            kept.add(config.key)
            used += config.power_w
            plan.decisions[config.key] = Decision(
                config.key,
                True,
                f"temps minimum de marche non atteint ({int(snapshot.on_duration_s)}s)",
                deficit,
            )
        elif used + config.power_w <= budget.available_w + settings.hysteresis_w:
            kept.add(config.key)
            used += config.power_w
            plan.decisions[config.key] = Decision(
                config.key, True, "puissance disponible suffisante", deficit
            )
        else:
            plan.decisions[config.key] = Decision(
                config.key,
                False,
                f"puissance insuffisante ({budget.available_w:.0f} W disponibles)",
                deficit,
            )

    # 2. Appareils éteints : candidats, triés par urgence de service.
    off_devices = [(c, s) for c, s in usable if s.phase != DevicePhase.ON]
    boosts: list[tuple[DeviceConfig, DeviceSnapshot, float]] = []
    normal: list[tuple[DeviceConfig, DeviceSnapshot]] = []
    for config, snapshot in off_devices:
        if snapshot.grace_s > 0:
            plan.decisions[config.key] = Decision(
                config.key,
                False,
                f"grâce manuelle ({int(snapshot.grace_s / 60)} min restantes)",
                deficits[config.key],
            )
        elif config.key in boosting:
            boosts.append((config, snapshot, deficits[config.key]))
        else:
            normal.append((config, snapshot))

    boosts.sort(key=lambda item: item[2], reverse=True)
    if inputs.hc_active:
        # Pas de rotation en heures creuses : on solde les quotas par urgence.
        normal.sort(key=lambda item: (item[0].priority, -deficits[item[0].key], item[1].runtime_24h_s))
    else:
        normal.sort(key=lambda item: (item[0].priority, item[1].runtime_24h_s))

    def grid_ok(extra_w: float) -> bool:
        if settings.grid_max_w is None:
            return True
        estimate = max(0.0, budget.base_load_w + used + extra_w - inputs.solar_w)
        return estimate <= settings.grid_max_w

    # 2a. Forçage heures creuses : on passe outre le budget solaire.
    for config, snapshot, deficit in boosts:
        if snapshot.override == Override.FORCE_OFF:
            continue
        if snapshot.off_duration_s < config.min_off_s and not ignore_min:
            plan.decisions[config.key] = Decision(
                config.key,
                False,
                f"délai minimum d'arrêt en cours ({int(snapshot.off_duration_s)}s)",
                deficit,
            )
            continue
        if not grid_ok(config.power_w):
            plan.decisions[config.key] = Decision(
                config.key,
                False,
                "déclenchement heures creuses bloqué par la limite réseau",
                deficit,
            )
            continue
        used += config.power_w
        kept.add(config.key)
        plan.decisions[config.key] = Decision(
            config.key,
            True,
            f"forçage heures creuses, quota restant {deficit / 3600:.1f} h",
            deficit,
        )

    # 2b. Allocation classique dans la limite du budget. Appareils et pièces
    # sont servis ensemble par ordre de priorité (A10).
    if rooms:
        preemptibles: list[PreemptCandidate] = []
        for config, snapshot in on_devices:
            decision = plan.decisions.get(config.key)
            if decision is None or not decision.turn_on:
                continue
            if config.key in boosting or snapshot.grace_s > 0:
                continue
            if snapshot.override != Override.AUTO:
                continue
            if snapshot.on_duration_s < config.min_on_s:
                continue
            preemptibles.append(
                PreemptCandidate(config.key, config.priority, config.power_w)
            )

        pieces = sorted(
            ((c, s, resolve_room(c, s)) for c, s in rooms),
            key=lambda item: (item[2].priority, item[0].key),
        )
        devices_off = [(c, s, deficits[c.key]) for c, s in normal]
        preempted_keys: set[str] = set()
        for genre, entree in _fusionner(devices_off, pieces):
            if genre == "device":
                config, snapshot, deficit = entree
                if snapshot.off_duration_s < config.min_off_s:
                    plan.decisions[config.key] = Decision(
                        config.key,
                        False,
                        f"délai minimum d'arrêt en cours ({int(snapshot.off_duration_s)}s)",
                        deficit,
                    )
                elif used + config.power_w <= budget.available_w:
                    used += config.power_w
                    kept.add(config.key)
                    plan.decisions[config.key] = Decision(
                        config.key, True, "puissance disponible suffisante", deficit
                    )
                else:
                    plan.decisions[config.key] = Decision(
                        config.key,
                        False,
                        f"puissance insuffisante ({budget.available_w:.0f} W disponibles)",
                        deficit,
                    )
                continue

            config, snapshot, resolved = entree
            allocation = allocate_room(
                config,
                snapshot,
                resolved,
                budget.available_w,
                used,
                preemptibles,
                preempted_keys,
            )
            used = allocation.used_w
            plan.room_decisions[config.key] = allocation.decision
            for item in allocation.preempted:
                preempted_keys.add(item.key)
            for cle, nom in allocation.preempted_by.items():
                decision = plan.decisions.get(cle)
                if decision is not None:
                    decision.turn_on = False
                    decision.reason = f"préempté par la pièce « {nom} »"
                    kept.discard(cle)
    else:
        for config, snapshot in normal:
            deficit = deficits[config.key]
            if snapshot.off_duration_s < config.min_off_s:
                plan.decisions[config.key] = Decision(
                    config.key,
                    False,
                    f"délai minimum d'arrêt en cours ({int(snapshot.off_duration_s)}s)",
                    deficit,
                )
            elif used + config.power_w <= budget.available_w:
                used += config.power_w
                kept.add(config.key)
                plan.decisions[config.key] = Decision(
                    config.key, True, "puissance disponible suffisante", deficit
                )
            else:
                plan.decisions[config.key] = Decision(
                    config.key,
                    False,
                    f"puissance insuffisante ({budget.available_w:.0f} W disponibles)",
                    deficit,
                )

    # 3. Priorité au mode manuel.
    for config, snapshot in usable:
        if snapshot.override == Override.FORCE_ON:
            plan.decisions[config.key] = Decision(config.key, True, "forçage manuel")
            if config.key not in kept:
                used += config.power_w
                kept.add(config.key)
        elif snapshot.override == Override.FORCE_OFF:
            plan.decisions[config.key] = Decision(config.key, False, "forçage manuel")
            if config.key in kept:
                kept.discard(config.key)
                used -= config.power_w

    plan.used_w = round(used, 1)
    return plan

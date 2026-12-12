"""Logique pure des consommateurs « pièce » (sans dépendance Home Assistant).

Une pièce est un consommateur dont la priorité, la demande et l'activité
viennent d'entités Home Assistant choisies par l'utilisateur. Energy Priority
ne pilote jamais la pièce : il publie seulement un accord de surplus.

Ce module contient la validation des valeurs lues par le coordinateur, puis
l'allocation du budget et la sélection des appareils à préempter. Aucun import
`homeassistant` : il est testable sans instance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

#: Priorité par défaut d'une pièce dont l'entité est absente ou inexploitable.
DEFAULT_PRIORITY = 10
#: Bornes de la priorité : 1 = la plus critique, 100 = la moins critique.
PRIORITY_MIN = 1
PRIORITY_MAX = 100


@dataclass
class RoomConfig:
    """Configuration statique d'une pièce (saisie par l'utilisateur)."""

    key: str
    name: str
    priority_entity: str | None = None
    fallback_priority: int = DEFAULT_PRIORITY
    demand_entity: str | None = None
    active_entity: str | None = None
    power_entity: str | None = None
    power_w: float = 0.0
    hysteresis_w: float = 150.0
    min_on_s: int = 60
    min_off_s: int = 60


@dataclass
class RoomSnapshot:
    """Valeurs brutes lues sur les entités + suivi des durées d'accord."""

    priority_raw: object = None
    demand_raw: object = None
    active_raw: object = None
    power_raw: object = None
    on_duration_s: float = 0.0  # durée depuis le début de l'accord
    off_duration_s: float = 1e9  # durée depuis la fin de l'accord
    granted: bool = False  # accord au cycle précédent


@dataclass
class ResolvedRoom:
    """Valeurs validées d'une pièce pour un cycle."""

    priority: int
    demand: bool
    active: bool
    power_w: float


@dataclass
class RoomDecision:
    """Décision publiée pour une pièce."""

    key: str
    granted: bool
    reason: str
    power_w: float = 0.0


@dataclass
class PreemptCandidate:
    """Appareil piloté susceptible d'être coupé pour une pièce plus critique."""

    key: str
    priority: int
    power_w: float


@dataclass
class RoomAllocation:
    """Résultat de l'allocation d'une pièce."""

    decision: RoomDecision
    used_w: float = 0.0
    preempted: list[PreemptCandidate] = field(default_factory=list)
    preempted_by: dict[str, str] = field(default_factory=dict)


def _borne_priority(value: object, default: int = DEFAULT_PRIORITY) -> int:
    """Convertit en entier et borne à 1–100, repli si inexploitable."""
    try:
        nombre = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if math.isnan(nombre) or math.isinf(nombre):
        return default
    return max(PRIORITY_MIN, min(PRIORITY_MAX, int(round(nombre))))


def validate_priority(value: object, fallback: int) -> int:
    """Priorité lue : entier 1–100, repli sur la valeur configurée."""
    return _borne_priority(value, _borne_priority(fallback))


def validate_power(value: object, nominal_w: float) -> float:
    """Puissance lue : finie et >= 0, sinon puissance nominale."""
    repli = max(0.0, float(nominal_w)) if _est_fini(nominal_w) else 0.0
    if value is None:
        return repli
    try:
        nombre = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return repli
    if math.isnan(nombre) or math.isinf(nombre) or nombre < 0:
        return repli
    return nombre


def _est_fini(value: object) -> bool:
    try:
        nombre = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return False
    return not (math.isnan(nombre) or math.isinf(nombre))


def is_on(value: object) -> bool:
    """Vrai seulement pour l'état `on` ; tout le reste vaut non."""
    return value is not None and str(value).strip().lower() == "on"


def resolve_room(config: RoomConfig, snapshot: RoomSnapshot) -> ResolvedRoom:
    """Valide les valeurs brutes d'une pièce (critère 7 / S2)."""
    return ResolvedRoom(
        priority=validate_priority(
            snapshot.priority_raw, config.fallback_priority
        ),
        demand=is_on(snapshot.demand_raw),
        active=is_on(snapshot.active_raw),
        power_w=validate_power(snapshot.power_raw, config.power_w),
    )


def select_preemption(
    candidates: list[PreemptCandidate], deficit_w: float
) -> list[PreemptCandidate]:
    """Choisit les appareils à couper, la priorité avant le nombre.

    Glouton des appareils éligibles du moins prioritaire au plus prioritaire
    jusqu'à libérer assez, puis retrait des coupures devenues superflues en
    essayant d'abord les plus prioritaires. Rien n'est coupé si l'ensemble des
    éligibles ne libère pas assez : une coupure partielle ne servirait à rien
    et ferait osciller les appareils.
    """
    if deficit_w <= 0:
        return []
    total = sum(item.power_w for item in candidates)
    if total + 1e-9 < deficit_w:
        return []

    # 1. Glouton du moins prioritaire (plus grand numéro) au plus prioritaire.
    tries = sorted(candidates, key=lambda item: (-item.priority, item.key))
    choisis: list[PreemptCandidate] = []
    libere = 0.0
    for candidat in tries:
        if libere + 1e-9 >= deficit_w:
            break
        choisis.append(candidat)
        libere += candidat.power_w

    # 2. Retirer les coupures superflues, en commençant par la plus prioritaire
    # (plus petit numéro) tant que le reste libère encore assez.
    ordre_retrait = sorted(choisis, key=lambda item: (item.priority, item.key))
    retenus = list(choisis)
    for candidat in ordre_retrait:
        if libere - candidat.power_w + 1e-9 >= deficit_w:
            retenus.remove(candidat)
            libere -= candidat.power_w
    return retenus


def allocate_room(
    config: RoomConfig,
    snapshot: RoomSnapshot,
    resolved: ResolvedRoom,
    available_w: float,
    used_w: float,
    preemptibles: list[PreemptCandidate],
    preempted_keys: set[str],
) -> RoomAllocation:
    """Alloue le surplus à une pièce, en préemptant si nécessaire.

    `used_w` contient ce qui est déjà réservé (appareils et pièces plus
    critiques). Une pièce plus critique qu'un appareil allumé peut le faire
    couper, à condition que la coupure libère assez et qu'il ait tourné sa
    durée minimale (vérifié par l'appelant pour la liste `preemptibles`).
    """
    key = config.key
    used = float(used_w)

    # Puissance à réserver : la mesure ne sert que si la pièce est active. Une
    # pièce non active réserve au moins sa puissance nominale, sinon un capteur
    # à 0 W laisserait accorder sans rien réserver (double allocation).
    if resolved.active:
        power = resolved.power_w
    else:
        power = max(resolved.power_w, config.power_w)

    # Un accord déjà donné est maintenu pendant sa durée minimale de marche,
    # même si la demande vient de repasser à off. On réserve sa puissance s'il
    # n'est pas encore actif. Ce test passe avant celui de la demande.
    if snapshot.granted and snapshot.on_duration_s < config.min_on_s:
        if not resolved.active:
            used += power
        return RoomAllocation(
            RoomDecision(
                key,
                True,
                "temps minimum de marche non atteint "
                f"({int(snapshot.on_duration_s)}s)",
                power,
            ),
            used,
        )

    # Sans demande, la pièce ne réserve rien (A10).
    if not resolved.demand:
        return RoomAllocation(
            RoomDecision(key, False, "aucune demande", power), used
        )

    libre = available_w - used

    # Une pièce déjà active consomme réellement : sa puissance est déjà dans la
    # charge de base. La réserver à nouveau la compterait deux fois (A11). On
    # décide de l'accord sans consommer de budget, et un refus ne l'arrête pas.
    if resolved.active:
        if snapshot.granted and libre + config.hysteresis_w >= 0:
            reason = "consommation déjà mesurée"
            granted = True
        elif not snapshot.granted and snapshot.off_duration_s < config.min_off_s:
            return RoomAllocation(
                RoomDecision(
                    key,
                    False,
                    "délai minimum d'arrêt en cours "
                    f"({int(snapshot.off_duration_s)}s)",
                    power,
                ),
                used,
            )
        elif libre >= 0:
            reason = "consommation déjà mesurée"
            granted = True
        else:
            reason = f"puissance insuffisante ({available_w:.0f} W disponibles)"
            granted = False
        return RoomAllocation(
            RoomDecision(key, granted, reason, power), used
        )

    # Accord en cours : l'hystérésis tolère un léger creux de budget.
    if snapshot.granted and power <= libre + config.hysteresis_w:
        used += power
        return RoomAllocation(
            RoomDecision(key, True, "puissance disponible suffisante", power), used
        )

    # Pas encore d'accord : la durée minimale d'arrêt bloque un redémarrage.
    if not snapshot.granted and snapshot.off_duration_s < config.min_off_s:
        return RoomAllocation(
            RoomDecision(
                key,
                False,
                "délai minimum d'arrêt en cours "
                f"({int(snapshot.off_duration_s)}s)",
                power,
            ),
            used,
        )

    if power <= libre:
        used += power
        return RoomAllocation(
            RoomDecision(key, True, "puissance disponible suffisante", power), used
        )

    # Budget insuffisant : préemption des appareils moins prioritaires.
    deficit = power - libre
    candidats = [
        item
        for item in preemptibles
        if item.priority > resolved.priority and item.key not in preempted_keys
    ]
    choisis = select_preemption(candidats, deficit)
    if not choisis:
        return RoomAllocation(
            RoomDecision(
                key,
                False,
                f"puissance insuffisante ({available_w:.0f} W disponibles)",
                power,
            ),
            used,
        )

    for item in choisis:
        used -= item.power_w
    marge = config.hysteresis_w if snapshot.granted else 0.0
    if power <= available_w - used + marge:
        used += power
        return RoomAllocation(
            RoomDecision(
                key,
                True,
                f"préemption de {len(choisis)} appareil(s) moins prioritaire(s)",
                power,
            ),
            used,
            choisis,
            {item.key: config.name for item in choisis},
        )

    # Sécurité : la préemption n'a pas suffi, on ne coupe rien.
    return RoomAllocation(
        RoomDecision(
            key,
            False,
            "puissance insuffisante même après préemption",
            power,
        ),
        used_w,
    )

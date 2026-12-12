"""Tests de la logique pure des consommateurs « pièce ».

Exécutables sans Home Assistant, comme `test_scheduler.py`.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components"))

from energy_priority.rooms import (  # noqa: E402
    RoomConfig,
    RoomSnapshot,
    is_on,
    resolve_room,
    validate_power,
    validate_priority,
)
from energy_priority.scheduler import (  # noqa: E402
    DeviceConfig,
    DevicePhase,
    DeviceSnapshot,
    Inputs,
    Override,
    Settings,
    build_plan,
)


def dev(
    key,
    power,
    priority=10,
    quota=0.0,
    hc_fallback=True,
    min_on=0,
    min_off=0,
):
    return DeviceConfig(
        key=key,
        name=key,
        entity_id=f"switch.{key}",
        power_w=power,
        priority=priority,
        min_on_s=min_on,
        min_off_s=min_off,
        quota_h=quota,
        hc_fallback=hc_fallback,
    )


def snap(
    phase=DevicePhase.OFF,
    on_s=9999,
    off_s=9999,
    runtime=0.0,
    override=Override.AUTO,
    grace_s=0.0,
):
    return DeviceSnapshot(
        phase=phase,
        on_duration_s=on_s,
        off_duration_s=off_s,
        runtime_24h_s=runtime,
        override=override,
        grace_s=grace_s,
    )


def piece(
    key="piece",
    power=1000,
    priority=5,
    fallback=None,
    hyst=0,
    min_on=0,
    min_off=0,
):
    return RoomConfig(
        key=key,
        name=key,
        fallback_priority=priority if fallback is None else fallback,
        power_w=power,
        hysteresis_w=hyst,
        min_on_s=min_on,
        min_off_s=min_off,
    )


def piece_snap(
    priority=None,
    demand="on",
    active="off",
    power=None,
    granted=False,
    on_s=0,
    off_s=1e9,
):
    return RoomSnapshot(
        priority_raw=priority,
        demand_raw=demand,
        active_raw=active,
        power_raw=power,
        on_duration_s=on_s,
        off_duration_s=off_s,
        granted=granted,
    )


def plan_with_rooms(devices, inputs, settings, rooms):
    return build_plan(list(devices), inputs, settings, rooms=list(rooms))


class ValidationTests(unittest.TestCase):
    """Critère 7 / S2 : validation des valeurs déjà extraites."""

    def test_priority_invalid_uses_fallback(self):
        for valeur in (None, "", "abc", "unavailable", float("nan"), float("inf")):
            self.assertEqual(validate_priority(valeur, 42), 42)

    def test_priority_is_clamped_and_rounded(self):
        self.assertEqual(validate_priority("1", 10), 1)
        self.assertEqual(validate_priority("100", 10), 100)
        self.assertEqual(validate_priority("0", 10), 1)
        self.assertEqual(validate_priority("150", 10), 100)
        self.assertEqual(validate_priority("42.6", 10), 43)

    def test_priority_fallback_also_clamped(self):
        self.assertEqual(validate_priority(None, 0), 1)
        self.assertEqual(validate_priority(None, 500), 100)

    def test_demand_and_active_only_on(self):
        self.assertTrue(is_on("on"))
        self.assertTrue(is_on("ON"))
        for valeur in ("off", "unavailable", "", None, "0", 0):
            self.assertFalse(is_on(valeur))

    def test_power_invalid_uses_nominal(self):
        for valeur in (None, "abc", float("nan"), float("inf"), -5, "-1"):
            self.assertEqual(validate_power(valeur, 1200), 1200)

    def test_power_valid_value(self):
        self.assertEqual(validate_power("800", 1200), 800)
        self.assertEqual(validate_power(0, 1200), 0.0)

    def test_resolve_room(self):
        config = piece(fallback=20)
        resolved = resolve_room(
            config,
            piece_snap(priority="3", demand="on", active="off", power="700"),
        )
        self.assertEqual(resolved.priority, 3)
        self.assertTrue(resolved.demand)
        self.assertFalse(resolved.active)
        self.assertEqual(resolved.power_w, 700)


class NonRegressionTests(unittest.TestCase):
    """Critère 1 : sans pièce, sortie identique à 1.10.1."""

    def test_empty_rooms_matches_no_rooms_argument(self):
        devices = [
            (dev("clim", 1000, priority=1), snap()),
            (dev("ballon", 2000, priority=2), snap()),
        ]
        inputs = Inputs(solar_w=2500, load_w=0, battery_w=0, battery_soc=80)
        settings = Settings(margin_w=0, hysteresis_w=0)
        sans = build_plan(devices, inputs, settings)
        vide = build_plan(devices, inputs, settings, rooms=[])
        self.assertEqual(sans.used_w, vide.used_w)
        self.assertEqual(
            {k: (d.turn_on, d.reason) for k, d in sans.decisions.items()},
            {k: (d.turn_on, d.reason) for k, d in vide.decisions.items()},
        )
        self.assertEqual(sans.room_decisions, {})
        self.assertEqual(vide.room_decisions, {})


class AllocationTests(unittest.TestCase):
    """Critères 8 et 9 : réservation par priorité et invariants de budget."""

    def test_room_without_demand_reserves_nothing(self):
        devices = [(dev("clim", 1000, priority=5), snap())]
        rooms = [(piece(power=1000, priority=1), piece_snap(demand="off"))]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.decisions["clim"].turn_on)
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.used_w, 1000)

    def test_more_critical_room_is_served_before_device(self):
        devices = [(dev("clim", 1000, priority=5), snap())]
        rooms = [(piece(power=1000, priority=1), piece_snap())]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["clim"].turn_on)

    def test_more_critical_device_is_served_before_room(self):
        devices = [(dev("clim", 1000, priority=1), snap())]
        rooms = [(piece(power=1000, priority=10), piece_snap())]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.decisions["clim"].turn_on)
        self.assertFalse(plan.room_decisions["piece"].granted)

    def test_no_watt_counted_twice(self):
        devices = [(dev("clim", 400, priority=3), snap())]
        rooms = [
            (piece("a", power=300, priority=1), piece_snap()),
            (piece("b", power=300, priority=2), piece_snap()),
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        accordee = sum(
            1 for d in plan.decisions.values() if d.turn_on
        ) * 400 + sum(
            d.power_w for d in plan.room_decisions.values() if d.granted
        )
        self.assertEqual(plan.used_w, accordee)
        self.assertLessEqual(plan.used_w, 1000)

    def test_refused_active_room_is_not_reserved(self):
        devices = [(dev("clim", 1000, priority=1), snap())]
        rooms = [
            (
                piece(power=2000, priority=10),
                piece_snap(demand="on", active="on"),
            )
        ]
        inputs = Inputs(solar_w=1000, load_w=2000, battery_w=0, battery_soc=80)
        settings = Settings(margin_w=0, hysteresis_w=0)
        sans = build_plan(devices, inputs, settings)
        avec = plan_with_rooms(devices, inputs, settings, rooms)
        # La consommation de la pièce reste dans la charge de base : refusée,
        # elle n'est ni réservée ni retirée du budget.
        self.assertFalse(avec.room_decisions["piece"].granted)
        self.assertEqual(avec.budget.base_load_w, sans.budget.base_load_w)
        self.assertEqual(avec.used_w, sans.used_w)

    def test_active_room_is_not_reserved_twice(self):
        # Pièce active : ses 500 W sont déjà dans la charge de base. On ne les
        # réserve pas une seconde fois, sinon l'appareil serait privé à tort.
        devices = [(dev("clim", 500, priority=5), snap())]
        rooms = [
            (
                piece(power=500, priority=1),
                piece_snap(demand="on", active="on"),
            )
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1000, load_w=500, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.room_decisions["piece"].power_w, 500)
        self.assertEqual(plan.used_w, 500)  # la clim seule est réservée
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_inactive_zero_measure_reserves_nominal(self):
        # Capteur de puissance à 0 W sur une pièce non active : on réserve la
        # puissance nominale, sinon le surplus serait alloué deux fois (B2).
        devices = [(dev("clim", 200, priority=5), snap())]
        rooms = [
            (
                piece(power=1500, priority=1),
                piece_snap(demand="on", active="off", power="0"),
            )
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=300, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.room_decisions["piece"].power_w, 1500)
        self.assertTrue(plan.decisions["clim"].turn_on)
        self.assertEqual(plan.used_w, 200)

    def test_inactive_measure_above_nominal_is_used(self):
        # Une mesure supérieure à la nominale est réservée telle quelle.
        rooms = [
            (
                piece(power=1000, priority=1),
                piece_snap(demand="on", active="off", power="1400"),
            )
        ]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=1500, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.room_decisions["piece"].power_w, 1400)
        self.assertEqual(plan.used_w, 1400)

    def test_granted_not_active_room_reserves_power(self):
        rooms = [(piece(power=800, priority=1), piece_snap(active="off"))]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.used_w, 800)

    def test_unavailable_sensor_grants_nothing(self):
        devices = [(dev("clim", 1000, priority=5), snap(DevicePhase.ON))]
        rooms = [(piece(power=1000, priority=1), piece_snap())]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=None, load_w=1000),
            Settings(fail_safe_all_off=True),
            rooms,
        )
        self.assertFalse(plan.budget.valid)
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["clim"].turn_on)


class HysteresisTests(unittest.TestCase):
    """Critère 10 / A12 : hystérésis et durées minimales."""

    def test_hysteresis_keeps_granted_room(self):
        rooms = [
            (
                piece(power=1000, priority=1, hyst=150),
                piece_snap(granted=True, on_s=9999),
            )
        ]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=900, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)

    def test_hysteresis_does_not_start_new_grant(self):
        rooms = [
            (
                piece(power=1000, priority=1, hyst=150),
                piece_snap(granted=False),
            )
        ]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=900, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertFalse(plan.room_decisions["piece"].granted)

    def test_min_on_protects_granted_room(self):
        rooms = [
            (
                piece(power=1000, priority=1, min_on=300),
                piece_snap(granted=True, on_s=10),
            )
        ]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=0, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertIn("temps minimum", plan.room_decisions["piece"].reason)

    def test_demand_off_keeps_accord_until_min_on(self):
        # B1 : une demande qui repasse à off ne retire pas l'accord avant la
        # fin de la durée minimale de marche, et la puissance est réservée.
        config = piece(power=1000, priority=1, min_on=300)
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=3000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [
                (
                    config,
                    piece_snap(
                        demand="off", active="off", granted=True, on_s=10
                    ),
                )
            ],
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertIn("temps minimum", plan.room_decisions["piece"].reason)
        self.assertEqual(plan.used_w, 1000)

    def test_demand_off_revokes_after_min_on(self):
        config = piece(power=1000, priority=1, min_on=300)
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=3000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [
                (
                    config,
                    piece_snap(
                        demand="off", active="off", granted=True, on_s=310
                    ),
                )
            ],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertEqual(plan.room_decisions["piece"].reason, "aucune demande")

    def test_min_off_blocks_new_grant(self):
        rooms = [
            (
                piece(power=1000, priority=1, min_off=300),
                piece_snap(granted=False, off_s=10),
            )
        ]
        plan = plan_with_rooms(
            [],
            Inputs(solar_w=9000, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            rooms,
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertIn("délai minimum d'arrêt", plan.room_decisions["piece"].reason)


class PreemptionTests(unittest.TestCase):
    """Critère 11 / A21 / S14 : préemption des appareils moins prioritaires."""

    def _plan(self, device, room, solar=500):
        return plan_with_rooms(
            [(device, snap(DevicePhase.ON, on_s=9999))],
            Inputs(solar_w=solar, load_w=0, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(room, piece_snap())],
        )

    def test_more_critical_room_preempts_running_device(self):
        plan = self._plan(
            dev("clim", 500, priority=10), piece(power=500, priority=1)
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["clim"].turn_on)
        self.assertIn("préempté", plan.decisions["clim"].reason)

    def test_no_preemption_of_more_critical_device(self):
        plan = self._plan(
            dev("clim", 500, priority=1), piece(power=500, priority=5)
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_no_preemption_before_min_on(self):
        plan = plan_with_rooms(
            [(dev("clim", 500, priority=10, min_on=300), snap(DevicePhase.ON, on_s=10))],
            Inputs(solar_w=0, load_w=500, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=500, priority=1), piece_snap())],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_no_preemption_in_manual_override(self):
        plan = plan_with_rooms(
            [
                (
                    dev("clim", 500, priority=10),
                    snap(DevicePhase.ON, on_s=9999, override=Override.FORCE_ON),
                )
            ],
            Inputs(solar_w=0, load_w=500, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=500, priority=1), piece_snap())],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_no_preemption_during_manual_grace(self):
        plan = plan_with_rooms(
            [
                (
                    dev("clim", 500, priority=10),
                    snap(DevicePhase.ON, on_s=9999, grace_s=600),
                )
            ],
            Inputs(solar_w=0, load_w=500, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=500, priority=1), piece_snap())],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_no_preemption_of_hc_boosted_device(self):
        plan = plan_with_rooms(
            [(dev("ballon", 500, priority=10, quota=2.0), snap(DevicePhase.ON, on_s=9999))],
            Inputs(solar_w=0, load_w=500, hc_active=True, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=500, priority=1), piece_snap())],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["ballon"].turn_on)
        self.assertIn("heures creuses", plan.decisions["ballon"].reason)

    def test_no_preemption_if_not_enough_freed(self):
        plan = plan_with_rooms(
            [(dev("clim", 300, priority=10), snap(DevicePhase.ON, on_s=9999))],
            Inputs(solar_w=300, load_w=300, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=800, priority=1), piece_snap())],
        )
        self.assertFalse(plan.room_decisions["piece"].granted)
        self.assertTrue(plan.decisions["clim"].turn_on)

    def test_preemption_cuts_fewest_least_priority_first(self):
        devices = [
            (dev("bas", 800, priority=20), snap(DevicePhase.ON, on_s=9999)),
            (dev("haut", 800, priority=10), snap(DevicePhase.ON, on_s=9999)),
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1600, load_w=1600, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=700, priority=1), piece_snap())],
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["bas"].turn_on)
        self.assertTrue(plan.decisions["haut"].turn_on)


    def test_priority_before_count_keeps_single_cut(self):
        # Cas 1 : a (1000 W, prio 20) et b (800 W, prio 30) pour 900 W.
        # Le glouton coupe b puis a, puis retire b (superflu) : seul a tombe.
        devices = [
            (dev("a", 1000, priority=20), snap(DevicePhase.ON, on_s=9999)),
            (dev("b", 800, priority=30), snap(DevicePhase.ON, on_s=9999)),
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1800, load_w=1800, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=900, priority=1), piece_snap())],
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["a"].turn_on)
        self.assertTrue(plan.decisions["b"].turn_on)

    def test_priority_before_count_cuts_a_and_b(self):
        # Cas 2 : a (500 W, prio 20), b (500 W, prio 30), c (1000 W, prio 10)
        # pour 900 W. Le glouton coupe b puis a ; c, plus prioritaire, reste.
        devices = [
            (dev("a", 500, priority=20), snap(DevicePhase.ON, on_s=9999)),
            (dev("b", 500, priority=30), snap(DevicePhase.ON, on_s=9999)),
            (dev("c", 1000, priority=10), snap(DevicePhase.ON, on_s=9999)),
        ]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=2000, load_w=2000, battery_w=0, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0),
            [(piece(power=900, priority=1), piece_snap())],
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["a"].turn_on)
        self.assertFalse(plan.decisions["b"].turn_on)
        self.assertTrue(plan.decisions["c"].turn_on)


class OscillationTests(unittest.TestCase):
    """Critère 12 / S14 : pas de cycle plus court que les durées minimales."""

    def test_min_on_holds_despite_priority_swing(self):
        config = piece(power=1000, priority=99, min_on=300)
        for priorite in ("1", "99", "1"):
            plan = plan_with_rooms(
                [],
                Inputs(solar_w=0, load_w=0, battery_w=0, battery_soc=80),
                Settings(margin_w=0, hysteresis_w=0),
                [
                    (
                        config,
                        piece_snap(
                            priority=priorite, granted=True, on_s=10
                        ),
                    )
                ],
            )
            self.assertTrue(plan.room_decisions["piece"].granted)

    def test_min_off_blocks_flapping_grant(self):
        config = piece(power=1000, priority=1, min_off=300)
        for demande in ("on", "off", "on"):
            plan = plan_with_rooms(
                [],
                Inputs(solar_w=9000, load_w=0, battery_w=0, battery_soc=80),
                Settings(margin_w=0, hysteresis_w=0),
                [
                    (
                        config,
                        piece_snap(
                            demand=demande, granted=False, off_s=10
                        ),
                    )
                ],
            )
            self.assertFalse(plan.room_decisions["piece"].granted)


class MultiCycleTests(unittest.TestCase):
    """Critère 12 / I2 : cycles réels, horloge qui avance, état coordinateur."""

    def test_oscillation_respects_min_times(self):
        config = piece(power=1000, priority=1, min_on=300, min_off=300)
        device_config = dev("clim", 1000, priority=20, min_on=300, min_off=300)
        settings = Settings(margin_w=0, hysteresis_w=0)

        room_state = None
        room_grants = 0
        room_revocations = 0
        device_cuts = 0
        device_restarts = 0

        device_on = True
        device_since = 0.0

        for t in range(0, 1800, 30):
            demand = "on" if (t // 300) % 2 == 0 else "off"
            priorite = "1" if (t // 30) % 2 == 0 else "50"

            if room_state is None:
                granted, on_s, off_s = False, 0.0, 1e9
            elif room_state[0]:
                granted, on_s, off_s = True, t - room_state[1], 0.0
            elif room_state[1] is None:
                granted, on_s, off_s = False, 0.0, 1e9
            else:
                granted, on_s, off_s = False, 0.0, t - room_state[1]

            device_phase = DevicePhase.ON if device_on else DevicePhase.OFF
            device_on_s = t - device_since if device_on else 0.0
            device_off_s = t - device_since if not device_on else 0.0

            plan = build_plan(
                [
                    (
                        device_config,
                        snap(
                            device_phase,
                            on_s=device_on_s,
                            off_s=device_off_s,
                        ),
                    )
                ],
                Inputs(
                    solar_w=1000,
                    load_w=1000 if device_on else 0,
                    battery_w=0,
                    battery_soc=80,
                ),
                settings,
                rooms=[
                    (
                        config,
                        piece_snap(
                            priority=priorite,
                            demand=demand,
                            active="off",
                            granted=granted,
                            on_s=on_s,
                            off_s=off_s,
                        ),
                    )
                ],
            )

            new_grant = plan.room_decisions["piece"].granted
            if room_state is not None and new_grant != bool(room_state[0]):
                ecoule = t - room_state[1] if room_state[1] is not None else 1e9
                if room_state[0]:
                    self.assertGreaterEqual(
                        ecoule, config.min_on_s - 1e-9, f"accord trop court à t={t}"
                    )
                    room_revocations += 1
                else:
                    self.assertGreaterEqual(
                        ecoule, config.min_off_s - 1e-9, f"accord trop tôt à t={t}"
                    )
            if room_state is None or new_grant != bool(room_state[0]):
                if new_grant:
                    room_grants += 1
                room_state = [new_grant, t if new_grant else None]

            new_device_on = plan.decisions["clim"].turn_on
            if new_device_on != device_on:
                ecoule = t - device_since
                if device_on:
                    self.assertGreaterEqual(
                        ecoule, device_config.min_on_s - 1e-9,
                        f"coupure trop tôt à t={t}",
                    )
                    device_cuts += 1
                else:
                    self.assertGreaterEqual(
                        ecoule, device_config.min_off_s - 1e-9,
                        f"redémarrage trop tôt à t={t}",
                    )
                    device_restarts += 1
                device_since = t
                device_on = new_device_on

        # La simulation doit réellement produire des bascules à vérifier.
        self.assertGreaterEqual(room_grants, 2)
        self.assertGreaterEqual(room_revocations, 1)
        self.assertGreaterEqual(device_cuts, 1)
        self.assertGreaterEqual(device_restarts, 1)


class SafetyTests(unittest.TestCase):
    """Critère 13 / S12, S13 : une pièce invalide ne change pas les appareils."""

    def test_broken_room_does_not_change_device_decisions(self):
        devices = [(dev("clim", 1000, priority=1), snap())]
        inputs = Inputs(solar_w=1000, load_w=0, battery_w=0, battery_soc=80)
        settings = Settings(margin_w=0, hysteresis_w=0)
        sans = build_plan(devices, inputs, settings)
        avec = plan_with_rooms(
            devices,
            inputs,
            settings,
            [
                (
                    piece(power=1000, priority=1),
                    piece_snap(
                        priority=float("nan"),
                        demand="unavailable",
                        active="unavailable",
                        power="unavailable",
                    ),
                )
            ],
        )
        self.assertEqual(
            {k: (d.turn_on, d.reason) for k, d in sans.decisions.items()},
            {k: (d.turn_on, d.reason) for k, d in avec.decisions.items()},
        )
        self.assertFalse(avec.room_decisions["piece"].granted)

    def test_grid_max_still_applies_with_rooms(self):
        # Le surplus suffit à accorder la pièce, mais la limite réseau empêche
        # réellement le déclenchement heures creuses du ballon (I2).
        devices = [(dev("ballon", 3000, priority=5, quota=2.0), snap(runtime=0))]
        plan = plan_with_rooms(
            devices,
            Inputs(solar_w=1700, load_w=500, hc_active=True, battery_soc=80),
            Settings(margin_w=0, hysteresis_w=0, grid_max_w=1500),
            [(piece(power=1000, priority=1), piece_snap())],
        )
        self.assertTrue(plan.room_decisions["piece"].granted)
        self.assertFalse(plan.decisions["ballon"].turn_on)
        self.assertIn("limite réseau", plan.decisions["ballon"].reason)


if __name__ == "__main__":
    unittest.main(verbosity=2)

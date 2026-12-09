# Architecture : fork Energy Priority (consommateurs « pièce »)

Grille d'architecture du fork `Antonin-Bruzard/ha-energy-priority` de `guillian77/ha-energy-priority`. Chaque règle a un numéro stable (`A1`, `A2`…). Ne renumérote pas.

> **Ce fichier reste sur la branche `docs/grids` et n'est jamais fusionné** : il ne doit pas apparaître dans le diff de la PR proposée à l'amont. Les agents le lisent par `git show origin/docs/grids:ARCHITECTURE.md`.

## Couches

| Couche | Fichier | Responsabilité |
|---|---|---|
| Décision (pure) | `custom_components/energy_priority/scheduler.py` | Allocation de puissance, sans dépendance HA. |
| Coordination | `coordinator.py` | Lire les capteurs, appeler la décision, appliquer. |
| Consommateurs « pièce » | `rooms.py` (nouveau) | Types et logique pure propres aux pièces. |
| Entités | `binary_sensor.py`, `sensor.py`, `entity.py` | Exposer l'état. |
| Configuration | `config_flow.py`, `strings.json`, `translations/` | Saisie et validation. |

- **A1** : chaque module garde sa seule responsabilité. La logique des pièces va dans `rooms.py` ; les fichiers existants n'en reçoivent que l'appel.

## Sens des dépendances

`config_flow / entités → coordinator → scheduler → rooms`

- **A2** : `scheduler.py` et `rooms.py` n'importent pas `homeassistant`.
- **A3** : aucune dépendance à RoomMind : ni import, ni nom d'entité ou de domaine `roommind` dans le code. Les entités sont choisies par l'utilisateur dans le config flow. Un consommateur « pièce » marche avec n'importe quel producteur d'entités (helpers HA compris).

## Non-régression

- **A4** : la fonction est opt-in. Les pièces sont stockées sous une **nouvelle** clé d'options `rooms`, distincte de `devices`. Sans pièce : mêmes entités, mêmes `unique_id`, mêmes décisions, mêmes raisons, mêmes appels de service qu'en 1.10.1.
- **A5** : les tests existants passent **sans être modifiés**. Un test compare la sortie de `build_plan` avec et sans le paramètre pièces vide.
- **A6** : `ConfigFlow.VERSION` et le format de stockage existant ne changent pas ; une configuration 1.10.1 se charge sans migration.
- **A7** : EP n'appelle **aucun service** pour une pièce : il ne pilote ni `climate` ni interrupteur. Il publie seulement sa décision.

## Interface d'entités

- **A8** : contrat identique à la grille du fork RoomMind. Changer un nom, une unité ou un sens exige un ADR dans les deux dépôts.

| Rôle (entité choisie par l'utilisateur) | Domaine | Valeur | Si absente ou `unavailable` |
|---|---|---|---|
| Priorité | `sensor`, `number`, `input_number` | entier 1–100, **1 = la plus critique** | priorité de repli saisie dans EP |
| Demande | `binary_sensor`, `input_boolean` | on = la pièce peut utiliser du surplus (chaud ou froid) | off |
| Active | `binary_sensor`, `input_boolean` | on = la pièce chauffe ou refroidit réellement | off |
| Puissance mesurée (facultatif) | `sensor` | W | puissance nominale saisie |

Producteur RoomMind : `sensor.roommind_<area_id>_energy_priority`, `binary_sensor.roommind_<area_id>_energy_demand`, `binary_sensor.roommind_<area_id>_energy_active`.

- **A9** : EP publie par pièce un `binary_sensor` « surplus accordé » (`unique_id` `{entry_id}_room_{key}_granted`), que le producteur lit.

## Allocation

- **A10** : le surplus est réservé dans l'ordre de priorité, appareils et pièces confondus. Une pièce sans demande ne réserve rien. La préemption suit A21.
- **A11** : invariants de budget, chacun couvert par un test :
  - aucun watt n'est compté deux fois (talon et réservation) ;
  - un refus ne fait pas supposer que la pièce s'arrête : une pièce active reste une consommation réelle ;
  - une pièce accordée mais pas encore active réserve quand même sa puissance ;
  - capteurs solaire ou consommation indisponibles : aucun surplus accordé.
- **A12** : l'accord respecte l'hystérésis et les durées minimales (on/off) de la pièce, pour ne pas osciller.
- **A13** : les pièces n'ont ni quota ni forçage heures creuses, et ne sont pas soumises à la grâce manuelle.

## Préemption

- **A21** : seulement si au moins une pièce est configurée, une pièce qui demande peut faire couper un appareil EP **allumé et moins prioritaire** qui a déjà tourné sa durée minimale de marche. Conditions : la coupure libère assez de puissance pour la pièce (sinon rien n'est coupé) ; on coupe le moins possible, les moins prioritaires d'abord ; jamais un appareil en forçage manuel, en grâce manuelle ou en forçage heures creuses ; les durées minimales d'arrêt et la stabilisation existantes s'appliquent ensuite.

## Conventions

- **A14** : suivre l'amont : Python `snake_case`, commentaires, docstrings et messages en français, constantes `CONF_*` dans `const.py`, nouveaux textes dans `strings.json` et `translations/fr.json`.
- **A15** : pas de reformatage ni de refonte hors besoin. Le diff reste relisible par le mainteneur amont.

## Où va quoi

| Je veux ajouter | Il va dans |
|---|---|
| Une règle d'allocation de pièce | `rooms.py`, appelée par `scheduler.py` |
| Une lecture d'état | `coordinator.py` |
| Un champ de configuration | `config_flow.py` + `strings.json` + `translations/fr.json` |
| Un test | `tests/test_rooms.py` (nouveaux fichiers de test) |

- **A16** : tout nouveau code est placé selon ce tableau.
- **A22** : comme il n'y a pas d'essai réel, chaque cas de A11, A12 et A21 a un test unitaire, et un test d'intégration HA couvre le parcours complet : pièce configurée, demande, préemption, accord, retrait de la demande, entités indisponibles.

## Livraison

- **A17** : une PR par changement vers le `main` du fork, CI verte (`pytest tests`), review par un agent d'une autre famille.
- **A18** : branches de fonction créées depuis un `main` synchronisé avec l'amont, sans `ARCHITECTURE.md`, `SECURITY.md`, ni changement propre au foyer.
- **A19** : la validation de la PR amont repose sur la CI et la review : pas d'installation d'essai du fork dans le Home Assistant de l'utilisateur. La PR amont est ouverte seulement sur sa demande ; aucune issue ni commentaire amont avant cela. Elle n'inclut pas de montée de version propre au fork.

## Décisions (ADR)

| ADR | Date | Décision | Raison |
|---|---|---|---|
| ADR-001 | 2026-12-08 | Couplage uniquement par entités HA (A3, A8). | Chaque intégration reste installable seule. |
| ADR-002 | 2026-12-08 | Pièce = consommateur à priorité et demande externes (A9, A10). | La priorité varie selon le planning de chauffe. |
| ADR-003 | 2026-12-08 | Opt-in strict, comportement par défaut inchangé (A4–A6). | Le chauffe-eau est déjà piloté ; PR amont acceptable. |
| ADR-004 | 2026-12-08 | Grilles hors de `main` (branche `docs/grids`). | Les garder hors du diff de la PR amont. |
| ADR-005 | 2026-12-09 | Préemption des appareils par une pièce plus prioritaire (A21). | La priorité doit agir même quand le surplus est déjà occupé. |
| ADR-006 | 2026-12-09 | Validation par CI et review seulement (A19, A22). | Pas de test du fork chez l'utilisateur. |

- **A20** : le code respecte les décisions ci-dessus ; un changement passe par un nouvel ADR.

# Sécurité : fork Energy Priority (consommateurs « pièce »)

Grille de sécurité du fork. Chaque règle a un numéro stable (`S1`, `S2`…). Ne renumérote pas. Le dépôt est **public**.

> **Ce fichier reste sur la branche `docs/grids` et n'est jamais fusionné** : hors du diff de la PR proposée à l'amont.

## Secrets

- **S1** : aucun secret dans le code, les tests, les fixtures, la config ou l'historique.

## Entrées

- **S2** : les états externes sont validés : priorité convertie en entier et bornée à 1–100 (non numérique, `NaN`, infini → repli), puissance finie et ≥ 0, demande/active vraies seulement pour `on`. Le config flow limite les domaines d'entité. Une valeur invalide ne fait pas échouer le cycle.

## Injections

- **S3** : SQL : sans objet.
- **S4** : shell : aucune donnée externe interprétée par un shell, workflows compris.
- **S5** : XSS : si la carte `www/energy-priority-card.js` affiche des pièces, tout nom ou texte venant de la configuration ou d'un état est échappé.

## Authentification et autorisations

- **S6** : la configuration passe uniquement par le config flow HA (réservé aux admins). Aucune vue HTTP, aucun webhook, aucun service nouveau.
- **S7** : EP n'agit sur aucune entité de pièce (lecture seule). Refus par défaut : sans information fiable, pas de surplus accordé.

## Dépendances

- **S8** : `requirements` reste vide. Aucune dépendance de test ajoutée sans justification.

## Logs et erreurs

- **S9** : aucun secret ni donnée de présence ou d'horaire dans les logs.

## Données personnelles

- **S10** : EP ne lit ni personnes ni réveils : seulement priorité, demande, activité, puissance. Rien ne part vers l'extérieur.
- **S11** : aucune donnée réelle du foyer dans le dépôt, les commits ou les PR (noms, `entity_id`, pièces, puissances relevées, horaires). Exemples factices (`sensor.piece_exemple_priorite`).

## Règles propres au projet

- **S12** : sûreté : une pièce mal configurée ou indisponible ne change pas les décisions prises pour les appareils existants et ne bloque pas le pilotage.
- **S13** : la limite réseau (`grid_max`) et l'arrêt de sécurité existants gardent leur effet.
- **S14** : la préemption ne coupe que des appareils déclarés dans EP, jamais sur la base d'une donnée invalide ou indisponible, et respecte les protections listées en A21. Un test vérifie qu'une priorité ou une demande qui oscille ne produit pas de cycles plus courts que les durées minimales.

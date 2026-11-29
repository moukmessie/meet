# Création de salle et niveau d'accès

Trois réglages facultatifs, désactivés par défaut (comportement amont), pour les
déploiements où les salles sont créées par un autre système, ou qui veulent limiter
les niveaux d'accès et leur évolution.

## Réglages

| Variable                        | Description                                                                                              | Défaut  |
| ------------------------------- | -------------------------------------------------------------------------------------------------------- | ------- |
| `ROOM_CREATION_API_ENABLED`     | Faux : `POST /api/v1.0/rooms/` répond `403` avec `code: room_creation_disabled`. Aucune salle n'est créée. | `true`  |
| `ROOM_ALLOWED_ACCESS_LEVELS`    | Niveaux autorisés, séparés par des virgules (par exemple `trusted,restricted` pour refuser `public`). Vide : tous. | vide |
| `ROOM_ACCESS_LEVEL_HARDEN_ONLY` | Vrai : l'API refuse d'assouplir le niveau d'accès d'une salle (`public` < `trusted` < `restricted`).     | `false` |

`ALLOW_UNREGISTERED_ROOMS=False` reste le réglage amont qui empêche d'entrer dans une
salle inconnue.

## Comportement

- Création refusée : réponse `403` `{"detail": "...", "code": "room_creation_disabled"}`.
  Un utilisateur non authentifié reçoit toujours `401`. Les salles existantes ne sont pas touchées.
- Une salle dont l'identifiant est inconnu reste « introuvable » (`404`) à la récupération :
  le refus ne concerne que `POST /rooms/`.
- Niveau d'accès : `PUT`/`PATCH` vers un niveau plus strict ou identique est accepté ; vers un
  niveau plus souple, `403` avec `code: access_level_loosening_refused`, la salle est inchangée.
  Les autres champs ne sont pas concernés.
- L'interface (panneau d'administration de la réunion) n'offre que le niveau courant et les
  niveaux plus stricts quand `ROOM_ACCESS_LEVEL_HARDEN_ONLY` est vrai. Les deux réglages sont
  exposés au frontend par `GET /api/v1.0/config/` (`room_creation_api_enabled`,
  `room_access_level_harden_only`).
- Messages : `room_creation_disabled` et `access_level_loosening_refused` sont traduits
  (en, fr, de, es, nl), dans un ton neutre qui invite à revenir au portail de création.

## Niveaux d'accès autorisés

- Création ou changement vers un niveau hors liste : `403` avec `code: access_level_not_allowed`,
  aucune salle n'est créée ni modifiée.
- Création sans niveau demandé : la préférence de l'utilisateur ou le niveau par défaut
  (`RESOURCE_DEFAULT_ACCESS_LEVEL`, `EXTERNAL_API_DEFAULT_ACCESS_LEVEL` pour l'API externe)
  s'il est autorisé, sinon le niveau autorisé le plus strict.
- Une salle existante garde son niveau, même hors liste : ses autres champs restent modifiables.
  Le réglage ne migre pas les salles existantes.
- Un nom inconnu est ignoré. Une liste non vide sans aucun nom connu n'autorise que
  `restricted` (échec fermé).
- Réunions planifiées : un niveau hors liste est ignoré, journalisé, et la salle est `restricted`
  (même si `restricted` n'est pas listé : le repli n'ouvre jamais davantage).
- La liste est exposée par `GET /api/v1.0/config/` (`room_allowed_access_levels`, `null` si
  tous les niveaux sont autorisés). L'interface ne propose que les niveaux listés. Le message
  `access_level_not_allowed` est traduit (en, fr, de, es, nl).
- Les deux politiques se cumulent avec `ROOM_ACCESS_LEVEL_HARDEN_ONLY`.

## API externe

L'API de ressource (`/external-api/v1.0/rooms/`, scopes `rooms:create` et `rooms:update`)
applique ces réglages, avec les mêmes réponses et les mêmes codes que l'API du navigateur.
Un niveau d'accès invalide reste une erreur de validation (`400`), avant tout refus de politique.

## Cas volontairement non couverts

- La création d'une salle à la première entrée dans une réunion planifiée
  (`get_or_create_scheduled_room`, voir `scheduled-rooms.md`) n'est pas bloquée par
  `ROOM_CREATION_API_ENABLED` : cette création est pilotée par la plateforme externe.
- L'administration Django (réservée au personnel) n'est soumise ni à la liste des niveaux
  autorisés ni à la règle de durcissement.

## Retour arrière

Remettre `ROOM_CREATION_API_ENABLED=true` et `ROOM_ACCESS_LEVEL_HARDEN_ONLY=false`
et vider `ROOM_ALLOWED_ACCESS_LEVELS`
(ou supprimer les variables) : le comportement redevient celui de l'amont, sans migration.

## Tests

`src/backend/core/tests/rooms/test_api_rooms_policy.py` et
`test_api_rooms_allowed_access_levels.py` (positifs et négatifs), et
`src/frontend/src/features/rooms/utils/accessLevel.test.ts`.

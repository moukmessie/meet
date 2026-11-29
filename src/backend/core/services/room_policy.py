"""Optional restrictions on how rooms are created and how their access changes.

These are off by default, which is the upstream behavior:

- ROOM_CREATION_API_ENABLED=False refuses the room creation endpoint, for
  deployments where rooms are only created by another system.
- ROOM_ALLOWED_ACCESS_LEVELS (comma separated, for example "trusted,restricted")
  limits the access levels a room can be created with or changed to. Empty: every
  level is allowed, as upstream.
- ROOM_ACCESS_LEVEL_HARDEN_ONLY=True lets the API change the access level of a
  room only towards a stricter one (public < trusted < restricted).

Refusals are 403 responses whose body carries a machine-readable ``code`` next
to the human ``detail``, so that clients can show a translated message.
"""

from django.conf import settings

from rest_framework.exceptions import PermissionDenied

ACCESS_LEVEL_RANK = {"public": 0, "trusted": 1, "restricted": 2}


class _CodedPermissionDenied(PermissionDenied):
    """A 403 whose body is {"detail": ..., "code": ...}."""

    default_code = "refused"

    def __init__(self, detail=None):
        super().__init__(detail=detail, code=self.default_code)
        self.detail = {"detail": str(self.detail), "code": self.default_code}


class RoomCreationDisabled(_CodedPermissionDenied):
    """Rooms cannot be created through the API."""

    default_detail = "Rooms cannot be created from here."
    default_code = "room_creation_disabled"


class AccessLevelLoosening(_CodedPermissionDenied):
    """The access level of a room can only be made stricter."""

    default_detail = "The access level of a room can only be made stricter."
    default_code = "access_level_loosening_refused"


class AccessLevelNotAllowed(_CodedPermissionDenied):
    """The requested access level is not in ROOM_ALLOWED_ACCESS_LEVELS."""

    default_detail = "This access level is not available."
    default_code = "access_level_not_allowed"


def allowed_access_levels():
    """Return the allowed levels as a set, or None when every level is allowed.

    Unknown names are ignored. A non-empty setting without any known level allows
    only the most restrictive one (fail closed).
    """
    configured = [str(item).strip() for item in settings.ROOM_ALLOWED_ACCESS_LEVELS]
    configured = [item for item in configured if item]
    if not configured:
        return None
    allowed = {item for item in configured if item in ACCESS_LEVEL_RANK}
    return allowed or {"restricted"}


def listed_access_levels():
    """Return the allowed levels from least to most strict, or None (every level)."""
    allowed = allowed_access_levels()
    if allowed is None:
        return None
    return sorted(allowed, key=ACCESS_LEVEL_RANK.__getitem__)


def is_access_level_allowed(level):
    """Tell whether a room can have this access level."""
    allowed = allowed_access_levels()
    return allowed is None or level in allowed


def ensure_access_level_allowed(level):
    """Raise AccessLevelNotAllowed when the level is outside the allowed list."""
    if not is_access_level_allowed(level):
        raise AccessLevelNotAllowed()


def fallback_access_level(level):
    """Return `level` if allowed, else the most restrictive allowed level."""
    if is_access_level_allowed(level):
        return level
    return max(allowed_access_levels(), key=ACCESS_LEVEL_RANK.__getitem__)


def ensure_access_level_change_allowed(old_level, new_level):
    """Check a change of access level: allowed list, then hardening policy.

    Keeping the current level is always accepted, so that other fields of a room
    created before the policy can still be edited.
    """
    if new_level != old_level:
        ensure_access_level_allowed(new_level)
    ensure_access_level_not_loosened(old_level, new_level)


def ensure_room_creation_enabled():
    """Raise RoomCreationDisabled when the creation endpoint is turned off."""
    if not settings.ROOM_CREATION_API_ENABLED:
        raise RoomCreationDisabled()


def ensure_access_level_not_loosened(old_level, new_level):
    """Raise AccessLevelLoosening if the policy is on and the change loosens access."""
    if not settings.ROOM_ACCESS_LEVEL_HARDEN_ONLY:
        return
    if ACCESS_LEVEL_RANK.get(new_level, 0) < ACCESS_LEVEL_RANK.get(old_level, 0):
        raise AccessLevelLoosening()

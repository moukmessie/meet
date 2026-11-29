"""
Rooms API: access levels allowed at creation and modification
(ROOM_ALLOWED_ACCESS_LEVELS), anonymous entry through the lobby, and the roles of
co-hosts of planned meetings.
"""

# pylint: disable=redefined-outer-name,unused-argument
import logging
from unittest import mock

import pytest
import responses
from rest_framework.test import APIClient

from core.factories import RoomFactory, UserFactory
from core.models import ResourceAccess, RoleChoices, Room, RoomAccessLevel

from ..test_external_api_rooms import generate_test_token
from .test_api_rooms_scheduled import (
    CHECK_URL,
    LOOKUP_URL,
    ROOM_URL,
    SLUG,
    enter,
    meeting,
    mock_platform,
    organizer,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def scheduled(settings):
    """Enable planned meetings (a fixture of its own: the others do not need it)."""
    settings.SCHEDULED_ROOMS_URL = LOOKUP_URL
    settings.SCHEDULED_ROOMS_ROOM_URL = ROOM_URL
    settings.ROOM_CREATION_CHECK_URL = CHECK_URL
    settings.ROOM_CREATION_CHECK_TOKEN = "check-token"
    settings.ALLOW_UNREGISTERED_ROOMS = False


@pytest.fixture
def no_public(settings):
    """The deployment setting: `public` is not an option."""
    settings.ROOM_ALLOWED_ACCESS_LEVELS = ["trusted", "restricted"]


def _client(user):
    client = APIClient()
    client.force_login(user)
    return client


def _external_client(user, scopes):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {generate_test_token(user, scopes)}")
    return client


def _owned_room(access_level):
    user = UserFactory()
    room = RoomFactory(access_level=access_level)
    room.accesses.create(user=user, role="owner")
    return user, room


# Upstream behavior when the setting is not defined


def test_all_levels_allowed_by_default():
    """Not defined: `public` is accepted at creation and modification, as upstream."""
    user = UserFactory()
    response = _client(user).post(
        "/api/v1.0/rooms/", {"name": "open", "access_level": "public"}
    )
    assert response.status_code == 201
    assert Room.objects.get(slug="open").access_level == "public"


@pytest.mark.parametrize(
    "configured,exposed",
    [
        ([], None),
        (["restricted", "trusted"], ["trusted", "restricted"]),
        (["vip"], ["restricted"]),
    ],
)
def test_config_exposes_the_allowed_levels(settings, configured, exposed):
    """The frontend gets the list, or null when every level is allowed."""
    settings.ROOM_ALLOWED_ACCESS_LEVELS = configured
    response = APIClient().get("/api/v1.0/config/")
    assert response.json()["room_allowed_access_levels"] == exposed


# Creation


@pytest.mark.parametrize("level", ["trusted", "restricted"])
def test_create_accepts_listed_levels(no_public, level):
    """Listed levels are accepted."""
    response = _client(UserFactory()).post(
        "/api/v1.0/rooms/", {"name": "My room", "access_level": level}
    )
    assert response.status_code == 201
    assert Room.objects.get(slug="my-room").access_level == level


def test_create_refuses_public(no_public):
    """Negative test: `public` is refused with a code, no room is created."""
    response = _client(UserFactory()).post(
        "/api/v1.0/rooms/", {"name": "My room", "access_level": "public"}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "access_level_not_allowed"
    assert not Room.objects.exists()


def test_create_without_level_never_ends_up_public(no_public, settings):
    """The upstream default is `public`: it falls back to the strictest listed level."""
    settings.RESOURCE_DEFAULT_ACCESS_LEVEL = "public"
    response = _client(UserFactory()).post("/api/v1.0/rooms/", {"name": "My room"})
    assert response.status_code == 201
    assert Room.objects.get(slug="my-room").access_level == "restricted"


def test_create_with_public_user_preference_never_ends_up_public(no_public):
    """A stored `default_room_access_level=public` does not bypass the list."""
    user = UserFactory(default_room_access_level="public")
    response = _client(user).post("/api/v1.0/rooms/", {"name": "My room"})
    assert response.status_code == 201
    assert Room.objects.get(slug="my-room").access_level == "restricted"


def test_create_keeps_allowed_user_preference(no_public):
    """An allowed preference is still applied."""
    user = UserFactory(default_room_access_level="trusted")
    assert (
        _client(user).post("/api/v1.0/rooms/", {"name": "My room"}).status_code == 201
    )
    assert Room.objects.get(slug="my-room").access_level == "trusted"


def test_unknown_names_in_the_setting_are_ignored_and_fail_closed(settings):
    """A setting without any known level only allows `restricted`."""
    settings.ROOM_ALLOWED_ACCESS_LEVELS = ["secret", "vip"]
    client = _client(UserFactory())
    refused = client.post(
        "/api/v1.0/rooms/", {"name": "one", "access_level": "trusted"}
    )
    accepted = client.post(
        "/api/v1.0/rooms/", {"name": "two", "access_level": "restricted"}
    )
    assert refused.status_code == 403
    assert accepted.status_code == 201


# Modification


@mock.patch("core.services.room_management.RoomManagement.sync_room_metadata")
@pytest.mark.parametrize("old", ["restricted", "trusted"])
def test_update_to_public_refused(_sync, no_public, old):
    """Negative test: a room cannot be opened to `public`, it is unchanged."""
    user, room = _owned_room(old)
    response = _client(user).patch(
        f"/api/v1.0/rooms/{room.id}/", {"access_level": "public"}, format="json"
    )
    assert response.status_code == 403
    assert response.json()["code"] == "access_level_not_allowed"
    room.refresh_from_db()
    assert room.access_level == old


@mock.patch("core.services.room_management.RoomManagement.sync_room_metadata")
def test_update_between_listed_levels_accepted(_sync, no_public):
    """Listed levels stay switchable."""
    user, room = _owned_room("restricted")
    response = _client(user).patch(
        f"/api/v1.0/rooms/{room.id}/", {"access_level": "trusted"}, format="json"
    )
    assert response.status_code == 200


@mock.patch("core.services.room_management.RoomManagement.sync_room_metadata")
def test_existing_public_room_can_still_be_edited_without_changing_level(
    _sync, no_public
):
    """Sending back the current level does not block the edition of other fields."""
    user, room = _owned_room("public")
    response = _client(user).patch(
        f"/api/v1.0/rooms/{room.id}/",
        {"access_level": "public", "configuration": {"everyone_can_mute": True}},
        format="json",
    )
    assert response.status_code == 200


@mock.patch("core.services.room_management.RoomManagement.sync_room_metadata")
def test_update_combines_with_harden_only(_sync, no_public, settings):
    """Both policies apply: loosening between listed levels is still refused."""
    settings.ROOM_ACCESS_LEVEL_HARDEN_ONLY = True
    user, room = _owned_room("restricted")
    response = _client(user).patch(
        f"/api/v1.0/rooms/{room.id}/", {"access_level": "trusted"}, format="json"
    )
    assert response.status_code == 403
    assert response.json()["code"] == "access_level_loosening_refused"


# External API


def test_external_create_refuses_public(no_public, settings):
    """The external API applies the same list and codes, even when it allows public."""
    settings.EXTERNAL_API_ALLOW_PUBLIC_ACCESS = True
    client = _external_client(UserFactory(), ["rooms:create"])
    response = client.post(
        "/external-api/v1.0/rooms/", {"access_level": "public"}, format="json"
    )
    assert response.status_code == 403
    assert response.json()["code"] == "access_level_not_allowed"
    assert not Room.objects.exists()


def test_external_create_without_level_never_ends_up_public(no_public, settings):
    """Default level outside the list: strictest listed level."""
    settings.EXTERNAL_API_DEFAULT_ACCESS_LEVEL = "public"
    client = _external_client(UserFactory(), ["rooms:create"])
    response = client.post("/external-api/v1.0/rooms/", {}, format="json")
    assert response.status_code == 201
    assert Room.objects.get().access_level == "restricted"


@mock.patch("core.services.room_management.RoomManagement.sync_room_metadata")
def test_external_update_to_public_refused(_sync, no_public, settings):
    """Negative test on modification through the external API."""
    settings.EXTERNAL_API_ALLOW_PUBLIC_ACCESS = True
    user, room = _owned_room("trusted")
    client = _external_client(user, ["rooms:update"])
    response = client.patch(
        f"/external-api/v1.0/rooms/{room.id}/",
        {"access_level": "public"},
        format="json",
    )
    assert response.status_code == 403
    room.refresh_from_db()
    assert room.access_level == "trusted"


# Anonymous guests wait in the lobby


@pytest.mark.parametrize("level", [RoomAccessLevel.TRUSTED, RoomAccessLevel.RESTRICTED])
def test_anonymous_guest_waits_in_the_lobby(no_public, level):
    """An anonymous user on a trusted or restricted room gets the waiting state, no token."""
    room = RoomFactory(access_level=level)
    client = APIClient()

    with mock.patch("core.services.lobby.utils.notify_participants"):
        response = client.post(
            f"/api/v1.0/rooms/{room.id}/request-entry/", {"username": "guest"}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "waiting"
    assert body["livekit"] is None


# Planned meetings: policy, invalid values and co-hosts


@responses.activate
@pytest.mark.usefixtures("scheduled")
def test_scheduled_room_follows_the_allowed_list(settings):
    """The planned meeting cannot ask for a level outside the list (here: restricted only)."""
    settings.ROOM_ALLOWED_ACCESS_LEVELS = ["restricted"]
    mock_platform(lookup=meeting(access_level="trusted"))

    assert enter(organizer()).status_code == 200

    assert Room.objects.get(slug=SLUG).access_level == "restricted"


@responses.activate
@pytest.mark.usefixtures("scheduled")
@pytest.mark.parametrize("access_level", ["public", "open", None, 3, "TRUSTED"])
def test_scheduled_invalid_level_is_logged_and_never_more_open(
    caplog, no_public, access_level
):
    """Invalid values are ignored, logged, and the room is restricted."""
    mock_platform(lookup=meeting(access_level=access_level))

    with caplog.at_level(logging.WARNING, logger="core.services.scheduled_rooms"):
        assert enter(organizer()).status_code == 200

    assert Room.objects.get(slug=SLUG).access_level == "restricted"
    assert "access level not usable" in caplog.text


@responses.activate
@pytest.mark.usefixtures("scheduled")
def test_scheduled_configuration_with_unknown_field_is_logged_and_ignored(caplog):
    """A configuration with an unknown field is not stored at all."""
    mock_platform(
        lookup=meeting(
            access_level="trusted",
            configuration={"everyone_can_mute": True, "can_record_everything": True},
        )
    )

    with caplog.at_level(logging.WARNING, logger="core.services.scheduled_rooms"):
        assert enter(organizer()).status_code == 200

    room = Room.objects.get(slug=SLUG)
    assert room.configuration == {}
    assert room.access_level == "trusted"
    assert "configuration not usable" in caplog.text


@responses.activate
@pytest.mark.usefixtures("scheduled")
def test_cohosts_are_administrators_never_owners():
    """Co-host subs get `administrator`; nobody but the opener and organizer is owner."""
    host = organizer()
    cohosts = [organizer(), organizer()]
    mock_platform(
        lookup=meeting(
            organizer_sub=host.sub, cohost_subs=[cohost.sub for cohost in cohosts]
        )
    )

    assert enter(host).status_code == 200

    room = Room.objects.get(slug=SLUG)
    roles = {a.user_id: a.role for a in ResourceAccess.objects.filter(resource=room)}
    for cohost in cohosts:
        assert roles[cohost.pk] == RoleChoices.ADMIN
        assert roles[cohost.pk] != RoleChoices.OWNER
    assert [r for r in roles.values() if r == RoleChoices.OWNER] == [RoleChoices.OWNER]

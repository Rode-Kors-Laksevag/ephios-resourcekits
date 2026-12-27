from datetime import timedelta

import pytest
from django.conf import settings
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from django.utils import timezone, translation
from dynamic_preferences.registries import global_preferences_registry
from guardian.shortcuts import assign_perm, remove_perm

from ephios.core.models import Event, EventType, Shift, UserProfile
from ephios.core.plugins import get_all_plugins
from ephios_resourcekits.models import (
    Equipment,
    EquipmentList,
    EquipmentListItem,
    EquipmentLocation,
)


def enable_resourcekits_plugins(test_case=None):
    preferences = global_preferences_registry.manager()
    previous = preferences["general__enabled_plugins"]
    if test_case is not None:
        test_case.addCleanup(preferences.__setitem__, "general__enabled_plugins", previous)
    preferences["general__enabled_plugins"] = [
        plugin.module for plugin in get_all_plugins() if getattr(plugin, "visible", True)
    ]
    return previous


@pytest.fixture(autouse=True)
def _english_locale_and_plugins(request):
    with override_settings(
        LANGUAGE_CODE="en",
        SECURE_SSL_REDIRECT=False,
        ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"],
        COMPRESS_ENABLED=False,
        COMPRESS_PRECOMPILERS=(),
        PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    ), translation.override("en"):
        if "db" in request.fixturenames and not isinstance(request.instance, TestCase):
            preferences = global_preferences_registry.manager()
            previous = enable_resourcekits_plugins()
            try:
                yield
            finally:
                preferences["general__enabled_plugins"] = previous
        else:
            yield


class ResourcekitsTestCase(TestCase):
    def setUp(self):
        super().setUp()
        enable_resourcekits_plugins(self)
        self.client.cookies[settings.LANGUAGE_COOKIE_NAME] = "en"


class InventoryTestCase(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="stock@example.test",
            display_name="Stock",
            is_superuser=True,
            preferred_language="en",
        )
        self.equipment = Equipment.objects.create(
            title="Batteries", amount=10, location=EquipmentLocation.objects.create(name="Store")
        )


class SharedResourceTestCase(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="planner@example.test",
            display_name="Planner",
            is_superuser=True,
            preferred_language="en",
        )
        self.event = Event.all_objects.create(
            title="Exercise", active=True, type=EventType.objects.create(title="Training")
        )
        self.now = timezone.now()
        self.equipment = Equipment.objects.create(
            title="Radio", amount=3, location=EquipmentLocation.objects.create(name="Store")
        )
        self.packing = EquipmentList.objects.create(name="Packing", kind=EquipmentList.PACKING)
        EquipmentListItem.objects.create(equipment_list=self.packing, equipment=self.equipment)

    def shift(self, start, end):
        return Shift.objects.create(
            event=self.event,
            meeting_time=self.now + timedelta(hours=start),
            start_time=self.now + timedelta(hours=start),
            end_time=self.now + timedelta(hours=end),
        )


class CapabilityTestCase(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="member@example.test",
            display_name="Member",
            is_active=True,
            preferred_language="en",
        )
        self.group = Group.objects.create(name="Crew")
        self.user.groups.add(self.group)
        self.other = UserProfile.objects.create(
            email="other@example.test",
            display_name="Other",
            is_active=True,
            preferred_language="en",
        )
        self.client.force_login(self.user)

        self.location = EquipmentLocation.objects.create(name="Shelf A")
        self.equipment = Equipment.objects.create(title="Radio", amount=4, location=self.location)
        self.plan = EquipmentList.objects.create(name="Aksjon", kind=EquipmentList.PACKING)
        self.item = EquipmentListItem.objects.create(
            equipment_list=self.plan, equipment=self.equipment
        )
        self.now = timezone.now()

    def grant(self, *permissions, obj=None):
        for permission in permissions:
            assign_perm(permission, self.group, obj)

    def revoke(self, *permissions, obj=None):
        for permission in permissions:
            remove_perm(permission, self.group, obj)

    def assertAllowed(self, response):
        self.assertIn(response.status_code, (200, 302), response.status_code)

    def assertRefused(self, response):
        self.assertEqual(response.status_code, 403, response.status_code)

    def assertHidden(self, response):
        self.assertEqual(response.status_code, 404, response.status_code)

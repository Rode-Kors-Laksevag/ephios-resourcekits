from django.core.exceptions import PermissionDenied
from django.urls import reverse

from ephios.core.models import Notification, UserProfile
from ephios_resourcekits.models import Equipment, EquipmentLocation
from ephios_resourcekits.notifications import EquipmentRestockNotification

from .conftest import CapabilityTestCase


class EquipmentCapabilityTests(CapabilityTestCase):
    def test_seeing_equipment_needs_its_own_permission(self):
        self.assertRefused(self.client.get(reverse("resourcekits:equipment_list")))
        self.grant("resourcekits.view_equipment")
        self.assertAllowed(self.client.get(reverse("resourcekits:equipment_list")))

    def test_adding_equipment_needs_add_and_nothing_else(self):
        self.grant(
            "resourcekits.view_equipment",
            "resourcekits.change_equipment",
            "resourcekits.delete_equipment",
        )
        payload = {"title": "Compass", "location": self.location.pk, "amount": 1}
        payload.update({"contents-TOTAL_FORMS": 0, "contents-INITIAL_FORMS": 0})
        self.assertRefused(self.client.post(reverse("resourcekits:equipment_add"), payload))
        self.assertFalse(Equipment.objects.filter(title="Compass").exists())
        self.grant("resourcekits.add_equipment")
        self.assertAllowed(self.client.post(reverse("resourcekits:equipment_add"), payload))
        self.assertTrue(Equipment.objects.filter(title="Compass").exists())

    def test_changing_equipment_needs_change_and_nothing_else(self):
        self.grant(
            "resourcekits.view_equipment",
            "resourcekits.add_equipment",
            "resourcekits.delete_equipment",
        )
        url = reverse("resourcekits:equipment_edit", args=[self.equipment.pk])
        payload = {"title": "Radio mk2", "location": self.location.pk, "amount": 4}
        payload.update({"contents-TOTAL_FORMS": 0, "contents-INITIAL_FORMS": 0})
        self.assertRefused(self.client.post(url, payload))
        self.grant("resourcekits.change_equipment")
        self.assertAllowed(self.client.post(url, payload))
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.title, "Radio mk2")

    def test_deleting_equipment_needs_delete_and_nothing_else(self):
        self.grant(
            "resourcekits.view_equipment",
            "resourcekits.add_equipment",
            "resourcekits.change_equipment",
        )
        spare = Equipment.objects.create(title="Spare", amount=1, location=self.location)
        url = reverse("resourcekits:equipment_delete", args=[spare.pk])
        self.assertRefused(self.client.post(url))
        self.assertTrue(Equipment.objects.filter(pk=spare.pk).exists())
        self.grant("resourcekits.delete_equipment")
        self.assertAllowed(self.client.post(url))
        self.assertFalse(Equipment.objects.filter(pk=spare.pk).exists())

    def test_the_amount_service_refuses_without_change_equipment(self):
        self.grant("resourcekits.view_equipment", "resourcekits.add_equipment")
        with self.assertRaises(PermissionDenied):
            self.equipment.add_amount(self.user, 5, "direct call")
        self.grant("resourcekits.change_equipment")
        self.equipment.add_amount(UserProfile.objects.get(pk=self.user.pk), 5, "now allowed")
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 9)


class EquipmentLocationCapabilityTests(CapabilityTestCase):
    def formset(self, **overrides):
        payload = {
            "form-TOTAL_FORMS": "1",
            "form-INITIAL_FORMS": "1",
            "form-MIN_NUM_FORMS": "0",
            "form-MAX_NUM_FORMS": "1000",
            "form-0-id": str(self.location.pk),
            "form-0-name": "Shelf A",
            "form-0-icon": "box",
        }
        payload.update(overrides)
        return payload

    def test_the_locations_page_is_not_opened_by_the_equipment_permissions(self):
        self.grant(
            "resourcekits.view_equipment",
            "resourcekits.add_equipment",
            "resourcekits.change_equipment",
            "resourcekits.delete_equipment",
            "resourcekits.view_equipment_location",
        )
        self.assertRefused(self.client.get(reverse("resourcekits:equipment_locations")))
        self.grant("resourcekits.change_equipment_location")
        self.assertAllowed(self.client.get(reverse("resourcekits:equipment_locations")))

    def test_renaming_a_location_needs_change_location(self):
        url = reverse("resourcekits:equipment_locations")
        self.grant("resourcekits.view_equipment_location", "resourcekits.add_equipment_location")
        self.assertRefused(self.client.post(url, self.formset(**{"form-0-name": "Shelf Z"})))
        self.location.refresh_from_db()
        self.assertEqual(self.location.name, "Shelf A")
        self.grant("resourcekits.change_equipment_location")
        self.assertAllowed(self.client.post(url, self.formset(**{"form-0-name": "Shelf Z"})))
        self.location.refresh_from_db()
        self.assertEqual(self.location.name, "Shelf Z")

    def test_adding_a_location_needs_add_location(self):
        url = reverse("resourcekits:equipment_locations")
        self.grant("resourcekits.view_equipment_location", "resourcekits.change_equipment_location")
        new_row = self.formset(**{
            "form-TOTAL_FORMS": "2",
            "form-1-id": "",
            "form-1-name": "Shelf C",
            "form-1-icon": "box",
        })
        self.assertRefused(self.client.post(url, new_row))
        self.assertFalse(EquipmentLocation.objects.filter(name="Shelf C").exists())
        self.grant("resourcekits.add_equipment_location")
        self.assertAllowed(self.client.post(url, new_row))
        self.assertTrue(EquipmentLocation.objects.filter(name="Shelf C").exists())

    def test_deleting_a_location_needs_delete_location(self):
        spare = EquipmentLocation.objects.create(name="Shelf D")
        url = reverse("resourcekits:equipment_location_delete", args=[spare.pk])
        self.grant("resourcekits.view_equipment_location", "resourcekits.change_equipment_location")
        self.assertNotContains(self.client.get(reverse("resourcekits:equipment_locations")), url)
        self.assertRefused(self.client.post(url))
        self.assertTrue(EquipmentLocation.objects.filter(pk=spare.pk).exists())
        self.grant("resourcekits.delete_equipment_location")
        self.revoke("resourcekits.change_equipment_location")
        self.assertContains(self.client.get(reverse("resourcekits:equipment_locations")), url)
        self.assertAllowed(self.client.post(url))
        self.assertFalse(EquipmentLocation.objects.filter(pk=spare.pk).exists())

    def test_a_location_holding_equipment_is_refused_on_its_confirm_page(self):
        self.grant("resourcekits.view_equipment_location", "resourcekits.delete_equipment_location")
        url = reverse("resourcekits:equipment_location_delete", args=[self.location.pk])
        page = self.client.get(url)
        self.assertContains(page, "Cannot delete a location that still has equipment in it.")
        self.assertNotContains(page, 'type="submit"')
        self.assertAllowed(self.client.post(url))
        self.assertTrue(EquipmentLocation.objects.filter(pk=self.location.pk).exists())
        editor = reverse("resourcekits:equipment_locations")
        self.client.post(editor, self.formset(**{"form-0-DELETE": "on"}))
        self.assertTrue(EquipmentLocation.objects.filter(pk=self.location.pk).exists())

    def test_notifications_follow_the_change_grant(self):
        self.equipment.min_amount = 5
        self.equipment.save()
        self.grant("resourcekits.change_equipment")
        for handler in (EquipmentRestockNotification,):
            with self.subTest(handler=handler.slug):
                handler.send(self.equipment)
                notification = Notification.objects.get(slug=handler.slug, user=self.user)
                self.assertFalse(handler.is_obsolete(notification))
                self.assertFalse(
                    Notification.objects.filter(slug=handler.slug, user=self.other).exists()
                )
                self.revoke("resourcekits.change_equipment")
                notification = Notification.objects.get(pk=notification.pk)
                self.assertTrue(handler.is_obsolete(notification))
                self.grant("resourcekits.change_equipment")
                notification.delete()


class ButtonVisibilityTests(CapabilityTestCase):
    def body(self, url):
        response = self.client.get(url)
        self.assertAllowed(response)
        return response.content.decode()

    def test_the_equipment_page_draws_only_what_is_granted(self):
        self.grant("resourcekits.view_equipment")
        page = self.body(reverse("resourcekits:equipment_list"))
        for hidden in (
            reverse("resourcekits:equipment_add"),
            reverse("resourcekits:equipment_locations"),
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            reverse("resourcekits:equipment_delete", args=[self.equipment.pk]),
        ):
            self.assertNotIn(hidden, page)
        self.grant(
            "resourcekits.add_equipment",
            "resourcekits.change_equipment",
            "resourcekits.delete_equipment",
            "resourcekits.change_equipment_location",
        )
        page = self.body(reverse("resourcekits:equipment_list"))
        for shown in (
            reverse("resourcekits:equipment_add"),
            reverse("resourcekits:equipment_locations"),
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            reverse("resourcekits:equipment_delete", args=[self.equipment.pk]),
        ):
            self.assertIn(shown, page)

    def test_the_packing_page_draws_only_what_is_granted(self):
        self.grant("resourcekits.view_equipment_list")
        page = self.body(reverse("resourcekits:equipmentlist_list"))
        self.assertNotIn(reverse("resourcekits:equipmentlist_create"), page)
        self.assertNotIn(reverse("resourcekits:equipmentlist_edit", args=[self.plan.pk]), page)
        self.assertNotIn(reverse("resourcekits:equipmentlist_delete", args=[self.plan.pk]), page)
        self.grant(
            "resourcekits.add_equipment_list",
            "resourcekits.change_equipment_list",
            "resourcekits.delete_equipment_list",
        )
        page = self.body(reverse("resourcekits:equipmentlist_list"))
        self.assertIn(reverse("resourcekits:equipmentlist_create"), page)
        self.assertIn(reverse("resourcekits:equipmentlist_edit", args=[self.plan.pk]), page)
        self.assertIn(reverse("resourcekits:equipmentlist_delete", args=[self.plan.pk]), page)

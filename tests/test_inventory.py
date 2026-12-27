from datetime import date, timedelta
from unittest import mock

import recurrence
from django.contrib.auth.models import Group
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.test import RequestFactory, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format
from guardian.shortcuts import assign_perm

from ephios.core.models import Event, EventType, UserProfile
from ephios.core.signals import (
    nav_link,
    register_group_permission_fields,
    register_notification_types,
)
from ephios.modellogging.models import LogEntry
from ephios_resourcekits.forms import EquipmentForm
from ephios_resourcekits.models import (
    Equipment,
    EquipmentContent,
    EquipmentList,
    EquipmentListItem,
    EquipmentLocation,
    MaintenancePlan,
)
from ephios_resourcekits.notifications import EquipmentRestockNotification

from .conftest import InventoryTestCase, ResourcekitsTestCase

EMPTY_CONTENTS = {"contents-TOTAL_FORMS": 0, "contents-INITIAL_FORMS": 0}


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["testserver"])
class InventoryTests(InventoryTestCase):
    def test_lowering_the_amount_below_zero_is_refused_and_a_change_is_recorded(self):
        with self.assertRaises(ValidationError):
            self.equipment.add_amount(self.user, -11, "Used")
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 10)
        self.assertFalse(self.equipment.history.exists())
        entry, __ = self.equipment.add_amount(self.user, -2, "Used")
        self.assertEqual((entry.quantity_delta, entry.quantity_after), (-2, 8))
        self.assertEqual(self.equipment.add_amount(self.user, 0, "Same again"), (None, 0))

    def test_metadata_edit_does_not_restore_an_old_balance(self):
        form = EquipmentForm(
            {"title": "New name", "location": self.equipment.location_id, "amount": 10},
            instance=self.equipment,
            user=self.user,
        )
        self.assertTrue(form.is_valid(), form.errors)
        self.equipment.add_amount(self.user, -2, "Used")
        equipment = form.save()
        self.assertEqual(equipment.amount, 8)
        self.assertEqual(equipment.title, "New name")

    def test_invalid_metadata_cannot_be_saved_directly(self):
        form = EquipmentForm(
            {"title": "", "location": self.equipment.location_id, "amount": 10},
            instance=self.equipment,
            user=self.user,
        )
        self.assertFalse(form.is_valid())
        with self.assertRaises(ValueError):
            form.save()
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.title, "Batteries")

    def test_amount_can_be_changed_on_the_edit_page_and_is_recorded(self):
        url = reverse("resourcekits:equipment_edit", args=[self.equipment.pk])
        self.client.force_login(self.user)
        page = self.client.get(url)
        self.assertNotContains(page, "Bulk stock")
        self.assertNotContains(page, "equipment history page")
        self.assertFalse(page.context["form"].fields["amount"].disabled)
        response = self.client.post(
            url,
            {
                **EMPTY_CONTENTS,
                "title": "Batteries",
                "location": self.equipment.location_id,
                "amount": 4,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 4)
        entry = self.equipment.history.get()
        self.assertEqual(
            (entry.quantity_delta, entry.quantity_after, entry.actor),
            (-6, 4, self.user),
        )

    def test_a_member_with_every_equipment_permission_can_change_the_amount(self):
        member = UserProfile.objects.create(
            email="member@example.test", display_name="Member", preferred_language="en"
        )
        group = Group.objects.create(name="Equipment manager")
        for name in ("view_equipment", "add_equipment", "change_equipment", "delete_equipment"):
            assign_perm(f"resourcekits.{name}", group)
        member.groups.add(group)
        self.assertFalse(member.is_superuser or member.is_staff)
        self.client.force_login(member)
        url = reverse("resourcekits:equipment_edit", args=[self.equipment.pk])
        response = self.client.post(
            url,
            {
                **EMPTY_CONTENTS,
                "title": "Batteries",
                "location": self.equipment.location_id,
                "amount": 6,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 6)
        self.assertEqual(self.equipment.history.get().actor, member)

    def test_a_member_without_the_change_permission_cannot_change_the_amount(self):
        member = UserProfile.objects.create(
            email="viewer@example.test", display_name="Viewer", preferred_language="en"
        )
        self.client.force_login(member)
        response = self.client.post(
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            {"title": "Batteries", "location": self.equipment.location_id, "amount": 1},
        )
        self.assertIn(response.status_code, (302, 403))
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 10)

    def test_amount_below_zero_is_refused_without_saving_anything(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            {
                **EMPTY_CONTENTS,
                "title": "Renamed",
                "location": self.equipment.location_id,
                "amount": -2,
            },
        )
        self.assertContains(response, "too little equipment")
        self.equipment.refresh_from_db()
        self.assertEqual((self.equipment.title, self.equipment.amount), ("Batteries", 10))

    def test_new_equipment_starts_with_its_amount_in_the_history(self):
        self.client.force_login(self.user)
        self.assertRegex(
            self.client.get(reverse("resourcekits:equipment_locations")).content.decode(),
            r'(?s)<a [^>]*>Back</a>\s*<input type="submit" class="btn btn-primary float-end"',
        )
        page = self.client.get(reverse("resourcekits:equipment_add"))
        self.assertNotContains(page, "Bulk stock")
        self.assertNotContains(page, "Individual asset")
        self.client.post(
            reverse("resourcekits:equipment_add"),
            {
                **EMPTY_CONTENTS,
                "title": "Vests",
                "location": self.equipment.location_id,
                "amount": 3,
            },
        )
        vests = Equipment.objects.get(title="Vests")
        self.assertEqual(vests.amount, 3)
        self.assertEqual(vests.history.get().quantity_after, 3)

    def test_new_equipment_below_its_minimum_asks_for_a_restock(self):
        self.client.force_login(self.user)
        with mock.patch.object(EquipmentRestockNotification, "send") as send:
            response = self.client.post(
                reverse("resourcekits:equipment_add"),
                {
                    **EMPTY_CONTENTS,
                    "title": "Vests",
                    "location": self.equipment.location_id,
                    "amount": 1,
                    "min_amount": 3,
                },
            )
        self.assertEqual(response.status_code, 302)
        vests = Equipment.objects.get(title="Vests")
        self.assertEqual(vests.history.get().quantity_after, 1)
        send.assert_called_once_with(vests, acting_user=self.user)

    def test_equipment_with_a_fixed_amount_never_asks_for_a_restock(self):
        self.client.force_login(self.user)
        with mock.patch.object(EquipmentRestockNotification, "send") as send:
            self.client.post(
                reverse("resourcekits:equipment_add"),
                {
                    **EMPTY_CONTENTS,
                    "title": "Vests",
                    "location": self.equipment.location_id,
                    "amount": 1,
                    "fixed_amount": "on",
                    "min_amount": 3,
                },
            )
        vests = Equipment.objects.get(title="Vests")
        self.assertTrue(vests.fixed_amount)
        self.assertFalse(EquipmentRestockNotification.still_wanted(vests))
        send.assert_not_called()

    def test_subequipment_can_be_added_edited_removed_and_read_on_detail_page(self):
        self.client.force_login(self.user)
        url = reverse("resourcekits:equipment_edit", args=[self.equipment.pk])
        data = {
            "title": self.equipment.title,
            "location": self.equipment.location_id,
            "amount": 10,
            "contents-TOTAL_FORMS": 1,
            "contents-INITIAL_FORMS": 0,
            "contents-0-item": "Bandage <large>",
            "contents-0-amount": 4,
            "contents-0-expiry_date": "2027-10-20",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        content = self.equipment.contents.get()
        self.assertEqual((content.item, content.amount), ("Bandage <large>", 4))
        self.assertEqual(content.expiry_date.isoformat(), "2027-10-20")
        self.assertContains(self.client.get(url), "Bandage &lt;large&gt;")
        detail = self.client.get(reverse("resourcekits:equipment_detail", args=[self.equipment.pk]))
        self.assertContains(detail, "Bandage &lt;large&gt; × 4")
        self.assertContains(detail, date_format(date(2027, 10, 20), "SHORT_DATE_FORMAT"))
        data.update({
            "contents-INITIAL_FORMS": 1,
            "contents-0-id": content.pk,
            "contents-0-item": "Gloves",
            "contents-0-amount": 8,
            "contents-0-expiry_date": "",
        })
        self.assertEqual(self.client.post(url, data).status_code, 302)
        content.refresh_from_db()
        self.assertEqual((content.item, content.amount), ("Gloves", 8))
        self.assertIsNone(content.expiry_date)
        data["contents-0-DELETE"] = "on"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(self.equipment.contents.exists())

    def test_subequipment_amount_can_be_saved_and_cleared_to_blank(self):
        self.client.force_login(self.user)
        url = reverse("resourcekits:equipment_edit", args=[self.equipment.pk])
        data = {
            "title": self.equipment.title,
            "location": self.equipment.location_id,
            "amount": 10,
            "contents-TOTAL_FORMS": 1,
            "contents-INITIAL_FORMS": 0,
            "contents-0-item": "Fleece pledd",
            "contents-0-amount": "",
            "contents-0-expiry_date": "2027-10-20",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        content = self.equipment.contents.get()
        self.assertIsNone(content.amount)
        self.assertEqual(content.expiry_date.isoformat(), "2027-10-20")
        data.update({"contents-INITIAL_FORMS": 1, "contents-0-id": content.pk})
        for amount in (5, ""):
            data["contents-0-amount"] = amount
            self.assertEqual(self.client.post(url, data).status_code, 302)
            content.refresh_from_db()
            self.assertEqual(content.amount, amount or None)
        form = self.client.get(url).context["contents"].forms[0]
        self.assertFalse(form.fields["amount"].required)
        self.assertIsNone(form["amount"].value())
        self.assertEqual(
            str(EquipmentContent.objects.get(pk=content.pk)), "Fleece pledd · 2027-10-20"
        )
        detail = self.client.get(reverse("resourcekits:equipment_detail", args=[self.equipment.pk]))
        self.assertContains(detail, "Fleece pledd")
        self.assertNotContains(detail, "Fleece pledd ×")

    def test_invalid_subequipment_keeps_the_equipment_unchanged(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            {
                "title": "Do not save",
                "location": self.equipment.location_id,
                "amount": 9,
                "contents-TOTAL_FORMS": 1,
                "contents-INITIAL_FORMS": 0,
                "contents-0-item": "Gloves",
                "contents-0-amount": -1,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.equipment.refresh_from_db()
        self.assertEqual((self.equipment.title, self.equipment.amount), ("Batteries", 10))
        self.assertFalse(self.equipment.contents.exists())

    def test_invalid_expiry_does_not_save_parent_or_contents(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("resourcekits:equipment_edit", args=[self.equipment.pk]),
            {
                "title": "Do not save",
                "location": self.equipment.location_id,
                "amount": 9,
                "contents-TOTAL_FORMS": 1,
                "contents-INITIAL_FORMS": 0,
                "contents-0-item": "Gloves",
                "contents-0-amount": 2,
                "contents-0-expiry_date": "invalid date",
            },
        )
        self.assertContains(response, "Enter a valid date.")
        self.equipment.refresh_from_db()
        self.assertEqual((self.equipment.title, self.equipment.amount), ("Batteries", 10))
        self.assertFalse(self.equipment.contents.exists())

    def test_equipment_has_no_standalone_booking_even_with_booking_permission(self):
        self.client.force_login(self.user)
        url = reverse("resourcekits:equipment_detail", args=[self.equipment.pk])
        response = self.client.get(url)
        self.assertNotContains(response, "Book this equipment")
        self.assertNotContains(response, 'name="booking-starts_at"')
        start = timezone.now() + timedelta(days=1)
        response = self.client.post(
            url,
            {
                "action": "book",
                "booking-title": "Old equipment form",
                "booking-starts_at": start.isoformat(),
                "booking-ends_at": (start + timedelta(hours=1)).isoformat(),
                "booking-quantity": 1,
                "booking-repeats": "",
            },
        )
        self.assertEqual(response.status_code, 405)
        self.assertFalse(hasattr(self.equipment, "booking_items"))

    def test_equipment_list_shows_only_equipment_and_links_to_detail(self):
        asset = Equipment.objects.create(title="Handheld radio", location=self.equipment.location)
        EquipmentLocation.objects.create(name="Empty shelf")
        self.client.force_login(self.user)
        response = self.client.get(reverse("resourcekits:equipment_list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {equipment.pk for equipment in response.context["equipment_list"]},
            {self.equipment.pk, asset.pk},
        )
        self.assertNotContains(response, "Bulk stock")
        self.assertNotContains(response, "Individual asset")
        detail_url = reverse("resourcekits:equipment_detail", args=[asset.pk])
        self.assertContains(response, f'href="{detail_url}"')

        # Documents and history are not part of the equipment edit page.
        response = self.client.get(reverse("resourcekits:equipment_edit", args=[asset.pk]))
        self.assertNotContains(response, f'href="{detail_url}"')
        self.assertNotContains(response, "Documents and history")

    def test_equipment_list_filters_by_title_location_and_content(self):
        other_loc = EquipmentLocation.objects.create(name="Garage")
        lantern = Equipment.objects.create(title="Lantern", location=other_loc, amount=2)
        EquipmentContent.objects.create(piece=lantern, item="LED bulb", amount=2)
        self.client.force_login(self.user)
        url = reverse("resourcekits:equipment_list")
        for query, expected in (
            ("Lantern", [lantern.pk]),
            ("Garage", [lantern.pk]),
            ("LED bulb", [lantern.pk]),
            ("Batteries", [self.equipment.pk]),
        ):
            with self.subTest(query=query):
                response = self.client.get(url, {"search": query})
                self.assertEqual(
                    [item.pk for item in response.context["equipment_list"]], expected
                )


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["testserver"])
class AddAmountTests(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="mover@example.test",
            display_name="Mover",
            is_superuser=True,
            preferred_language="en",
        )
        self.equipment = Equipment.objects.create(
            title="Batteries", amount=10, location=EquipmentLocation.objects.create(name="Store")
        )

    def test_two_moves_from_the_same_stale_row_both_land(self):
        stale = Equipment.objects.get(pk=self.equipment.pk)
        stale.add_amount(self.user, 3, "First")
        stale.add_amount(self.user, 3, "Second")
        self.equipment.refresh_from_db()
        self.assertEqual(self.equipment.amount, 16)

    def test_a_loss_may_be_allowed_to_go_below_zero(self):
        with self.assertRaises(ValidationError):
            self.equipment.add_amount(self.user, -13, "Refused")
        entry, shortfall = self.equipment.add_amount(
            self.user, -13, "Loss", allow_reserved_shortfall=True
        )
        self.assertEqual((entry.quantity_delta, entry.quantity_after, shortfall), (-13, -3, 3))

    def test_a_caller_that_has_settled_who_may_move_a_piece_says_so(self):
        member = UserProfile.objects.create(
            email="packer@example.test", display_name="Packer", preferred_language="en"
        )
        with self.assertRaises(PermissionDenied):
            self.equipment.add_amount(member, -1, "Not authorised")
        entry, _ = self.equipment.add_amount(member, -1, "Authorised", authorised=True)
        self.assertEqual((entry.quantity_after, entry.actor), (9, member))


class EquipmentListOrderTests(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="equip@example.test",
            display_name="Equip",
            is_superuser=True,
            preferred_language="en",
        )
        self.client.force_login(self.user)

    def test_shelf_places_count_up_instead_of_sorting_as_text(self):
        for shelf in ("A-10", "A-2", "A-1", "B-1"):
            location = EquipmentLocation.objects.create(name=shelf)
            Equipment.objects.create(title=f"Item {shelf}", location=location, amount=1)
        response = self.client.get(reverse("resourcekits:equipment_list"))
        self.assertEqual(response.status_code, 200)
        shown = [equipment.location.name for equipment in response.context["equipment_list"]]
        self.assertEqual(shown, ["A-1", "A-2", "A-10", "B-1"])

    def test_equipment_on_one_shelf_is_ordered_by_title(self):
        location = EquipmentLocation.objects.create(name="A-1")
        for title in ("Strøm", "Arbeidslys"):
            Equipment.objects.create(title=title, location=location, amount=1)
        response = self.client.get(reverse("resourcekits:equipment_list"))
        self.assertEqual(
            [r.title for r in response.context["equipment_list"]], ["Arbeidslys", "Strøm"]
        )

    def test_picking_and_editing_a_shelf_place_reads_in_the_same_order(self):
        for shelf in ("A-10", "A-2", "A-1", "B-1"):
            EquipmentLocation.objects.create(name=shelf)
        add_page = self.client.get(reverse("resourcekits:equipment_add"))
        picked = [str(label) for __, label in add_page.context["form"].fields["location"].choices]
        self.assertEqual(picked[1:], ["A-1", "A-2", "A-10", "B-1"])
        locations = self.client.get(reverse("resourcekits:equipment_locations"))
        self.assertEqual(
            [place.name for place in locations.context["form"].get_queryset()],
            ["A-1", "A-2", "A-10", "B-1"],
        )


class MaintenancePlanTests(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.location = EquipmentLocation.objects.create(name="A-1")
        self.equipment = Equipment.objects.create(title="Defibrillator", location=self.location)
        self.event = Event.all_objects.create(
            title="Annual inspection target",
            active=True,
            type=EventType.objects.create(title="Service"),
        )

    def test_maintenance_plan_for_equipment_logs_to_equipment(self):
        plan = MaintenancePlan.objects.create(
            equipment=self.equipment,
            enabled=True,
            maintenance_title="Battery check",
            maintenance_repeats=recurrence.deserialize("RRULE:FREQ=MONTHLY"),
        )
        self.assertEqual(plan.subject, self.equipment)
        self.assertEqual(plan.subject_id, self.equipment.pk)
        self.assertEqual(str(plan), "Battery check")
        ct = ContentType.objects.get_for_model(Equipment)
        log = LogEntry.objects.filter(
            attached_to_object_type=ct,
            attached_to_object_id=self.equipment.pk,
            content_object_id=plan.pk,
        ).get()
        self.assertEqual(log.data["field-maintenance_repeats"]["data"]["new_value"], "Every month")

    def test_maintenance_plan_for_generic_target_logs_to_target(self):
        plan = MaintenancePlan.objects.create(
            target=self.event,
            enabled=True,
            maintenance_title="External inspection",
        )
        self.assertEqual(plan.subject, self.event)
        self.assertEqual(plan.subject_id, self.event.pk)
        self.assertIsNone(plan.equipment)
        self.assertEqual(str(plan), "External inspection")
        ct = ContentType.objects.get_for_model(Event)
        self.assertTrue(
            LogEntry.objects.filter(
                attached_to_object_type=ct,
                attached_to_object_id=self.event.pk,
                content_object_id=plan.pk,
            ).exists()
        )

    def test_maintenance_plan_constraint_requires_exactly_one_subject(self):
        ct = ContentType.objects.get_for_model(Event)
        for kwargs in (
            {},
            {"equipment": self.equipment, "target_content_type": ct, "target_object_id": self.event.pk},
            {"target_content_type": ct},
            {"target_object_id": self.event.pk},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    MaintenancePlan.objects.create(**kwargs)


class StockSignalsTests(ResourcekitsTestCase):
    def test_nav_links_respect_permissions(self):
        user = UserProfile.objects.create(
            email="nav@example.test", display_name="Nav", preferred_language="en"
        )
        request = RequestFactory().get("/")
        request.user = user
        request.resolver_match = None

        def urls():
            return [
                str(item["url"])
                for __, items in nav_link.send(sender=None, request=request)
                for item in items
            ]

        self.assertNotIn(reverse("resourcekits:equipment_list"), urls())
        self.assertNotIn(reverse("resourcekits:equipmentlist_list"), urls())

        assign_perm("resourcekits.view_equipment", user)
        request.user = UserProfile.objects.get(pk=user.pk)
        self.assertIn(reverse("resourcekits:equipment_list"), urls())
        self.assertNotIn(reverse("resourcekits:equipmentlist_list"), urls())

        assign_perm("resourcekits.view_equipment_list", user)
        request.user = UserProfile.objects.get(pk=user.pk)
        self.assertIn(reverse("resourcekits:equipmentlist_list"), urls())

        # Stock nav_link dicts never include non-stock keys such as "sort".
        resourcekit_links = [
            item
            for __, items in nav_link.send(sender=None, request=request)
            for item in items
            if str(item["url"])
            in {reverse("resourcekits:equipment_list"), reverse("resourcekits:equipmentlist_list")}
        ]
        self.assertEqual(len(resourcekit_links), 2)
        for item in resourcekit_links:
            self.assertEqual(set(item.keys()), {"label", "url", "active"})

    def test_delete_confirm_templates_render_directly_from_stock_base(self):
        admin = UserProfile.objects.create(
            email="delete-admin@example.test",
            display_name="Delete Admin",
            is_superuser=True,
            preferred_language="en",
        )
        self.client.force_login(admin)
        location = EquipmentLocation.objects.create(name="Shelf Z")
        empty_location = EquipmentLocation.objects.create(name="Empty Shelf")
        piece = Equipment.objects.create(title="Stretcher", amount=1, location=location)
        plan = EquipmentList.objects.create(name="Rescue kit", kind=EquipmentList.PACKING)
        EquipmentListItem.objects.create(equipment_list=plan, equipment=piece)

        equip_delete_url = reverse("resourcekits:equipment_delete", args=[piece.pk])
        equip_page = self.client.get(equip_delete_url)
        self.assertContains(equip_page, "Delete equipment")
        self.assertContains(equip_page, str(piece))
        self.assertContains(equip_page, f'href="{reverse("resourcekits:equipment_list")}"')
        # Protected delete renders the error directly on the confirm page.
        protected_resp = self.client.post(equip_delete_url)
        self.assertEqual(protected_resp.status_code, 200)
        self.assertContains(protected_resp, "cannot be deleted")

        plan_page = self.client.get(reverse("resourcekits:equipmentlist_delete", args=[plan.pk]))
        self.assertContains(plan_page, "Delete packing list")
        self.assertContains(plan_page, plan.name)
        self.assertContains(
            plan_page, f'href="{reverse("resourcekits:equipmentlist_detail", args=[plan.pk])}"'
        )

        loc_page = self.client.get(
            reverse("resourcekits:equipment_location_delete", args=[empty_location.pk])
        )
        self.assertContains(loc_page, "Delete location")
        self.assertContains(loc_page, empty_location.name)
        self.assertContains(loc_page, 'type="submit"')
        self.assertContains(loc_page, f'href="{reverse("resourcekits:equipment_locations")}"')

        list_page = self.client.get(reverse("resourcekits:equipmentlist_list"))
        self.assertEqual(list_page.status_code, 200)
        self.assertNotIn("back_url", list_page.context)
        detail_page = self.client.get(reverse("resourcekits:equipmentlist_detail", args=[plan.pk]))
        self.assertEqual(
            str(detail_page.context["back_url"]), reverse("resourcekits:equipmentlist_list")
        )

    def test_group_permission_fields_and_notifications_registered(self):
        field_names = {
            name
            for __, fields in register_group_permission_fields.send(sender=None)
            for name, __ in fields
        }
        self.assertTrue(
            {"equipment_view", "equipment_change", "packing_view", "packing_change"} <= field_names
        )
        notification_types = {
            cls
            for __, classes in register_notification_types.send(sender=None)
            for cls in classes
        }
        self.assertIn(EquipmentRestockNotification, notification_types)

from datetime import timedelta

from django.http import QueryDict
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from guardian.shortcuts import assign_perm

from ephios.core.models import Event, EventType, UserProfile
from ephios_resourcekits.models import (
    Equipment,
    EquipmentContent,
    EquipmentList,
    EquipmentListItem,
    EquipmentLocation,
)
from ephios_resourcekits.views.equipmentlist import posted_ids

from .conftest import ResourcekitsTestCase, SharedResourceTestCase


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["testserver"])
class PackingListTests(SharedResourceTestCase):
    def test_a_packing_plan_is_not_ticked_off_on_its_own(self):
        item = self.packing.items.get()
        self.client.force_login(self.user)
        response = self.client.post(
            f"/packing-lists/{self.packing.pk}/",
            {
                "action": "check",
                "item": item.pk,
                "checked": "true",
            },
            HTTP_ACCEPT="application/json",
        )
        self.assertEqual(response.status_code, 405)
        item.refresh_from_db()
        self.assertFalse(item.checked)

    def test_packing_page_rejects_retired_contents_actions(self):
        equipment_list = self.packing
        item = equipment_list.items.get()
        self.client.force_login(self.user)
        response = self.client.get(f"/packing-lists/{equipment_list.pk}/?item={item.pk}")
        self.assertEqual(response.status_code, 200)
        response = self.client.post(
            f"/packing-lists/{equipment_list.pk}/",
            {"item": item.pk, "equipment": self.equipment.pk, "quantity": 3, "action": "save"},
        )
        self.assertEqual(response.status_code, 405)
        self.assertEqual(equipment_list.items.get().equipment_id, self.equipment.pk)

    def test_original_editor_preserves_equipment_and_checked_state(self):
        self.client.force_login(self.user)
        packing = self.packing
        packing.items.update(checked=True)
        response = self.client.post(
            f"/packing-lists/{packing.pk}/edit/",
            {
                "name": "Updated packing",
                "equipment": [self.equipment.pk],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(packing.items.get().equipment_id, self.equipment.pk)
        self.assertTrue(packing.items.get().checked)

    def test_editor_preserves_equipment_outside_the_users_visibility(self):
        member = UserProfile.objects.create(
            email="partial-packer@example.test", preferred_language="en"
        )
        assign_perm("resourcekits.view_equipment_list", member)
        assign_perm("resourcekits.change_equipment_list", member)
        self.packing.items.update(contents=[{"id": 1, "item": "Radio battery", "amount": "2"}])
        self.client.force_login(member)
        response = self.client.post(
            f"/packing-lists/{self.packing.pk}/edit/",
            {
                "name": "Renamed without equipment access",
                "equipment": [],
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.packing.items.get().equipment_id, self.equipment.pk)
        self.assertEqual(
            self.packing.items.get().contents, [{"id": 1, "item": "Radio battery", "amount": "2"}]
        )

    def test_packing_save_returns_to_overview_until_user_opens_the_plan(self):
        self.client.force_login(self.user)
        response = self.client.post(
            "/packing-lists/new/",
            {"name": "Test packing plan", "equipment": [self.equipment.pk]},
            follow=True,
        )
        self.assertEqual(response.redirect_chain, [("/packing-lists/", 302)])
        self.assertContains(response, "Test packing plan")
        for field in ('name="equipment"', 'name="quantity"', 'name="checked"', "Add equipment"):
            self.assertNotContains(response, field)
        packing = EquipmentList.objects.get(name="Test packing plan")
        response = self.client.get(f"/packing-lists/{packing.pk}/")
        self.assertContains(response, self.equipment.title)
        self.assertNotContains(response, 'name="checked"')
        self.assertNotContains(response, "Add equipment")
        self.assertNotContains(response, 'name="quantity"')
        item = packing.items.get()
        response = self.client.get(f"/packing-lists/{packing.pk}/?item={item.pk}")
        self.assertNotContains(
            response, 'name="quantity"'
        )  # a packing list page has no quantity form
        response = self.client.post(
            f"/packing-lists/{packing.pk}/edit/",
            {"name": "Renamed packing plan", "equipment": [self.equipment.pk]},
        )
        self.assertRedirects(response, "/packing-lists/")


@override_settings(SECURE_SSL_REDIRECT=False, ALLOWED_HOSTS=["testserver"])
class PackingListPageTests(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.user = UserProfile.objects.create(
            email="pack@example.test",
            display_name="Packer",
            is_superuser=True,
            preferred_language="en",
        )
        vests = Equipment.objects.create(
            title="Vests", amount=10, location=EquipmentLocation.objects.create(name="Store")
        )
        self.packing = EquipmentList.objects.create(name="Weekend", kind=EquipmentList.PACKING)
        EquipmentListItem.objects.create(equipment_list=self.packing, equipment=vests)
        self.client.force_login(self.user)

    def test_packing_list_shows_stock_action_menu_and_back_button(self):
        for query in ("", "?manage=1"):
            with self.subTest(query=query):
                page = self.client.get(
                    reverse("resourcekits:equipmentlist_detail", args=[self.packing.pk]) + query
                )
                self.assertContains(page, ">Back</a>")
                self.assertContains(page, 'id="actionDropdownButton"')
                html = page.content.decode()
                edit_url = reverse("resourcekits:equipmentlist_edit", args=[self.packing.pk])
                copy_url = f"{reverse('resourcekits:equipmentlist_create')}?copy={self.packing.pk}"
                delete_url = reverse("resourcekits:equipmentlist_delete", args=[self.packing.pk])
                log_url = (
                    f"{reverse('core:log')}?object_type=equipmentlist&object_id={self.packing.pk}"
                )
                pdf_url = reverse("resourcekits:equipmentlist_detail_pdf", args=[self.packing.pk])
                positions = [
                    html.index(edit_url),
                    html.index(copy_url),
                    html.index(delete_url),
                    html.index(pdf_url),
                    html.index(log_url),
                ]
                self.assertEqual(positions, sorted(positions))
                self.assertNotContains(page, 'class="dropdown-item" type="button" disabled')
                pdf = self.client.get(pdf_url)
                self.assertEqual(pdf["Content-Type"], "application/pdf")
                self.assertEqual(pdf["Content-Disposition"], 'attachment; filename="Weekend.pdf"')
                self.assertEqual(html.count(edit_url), 1)
                log_page = self.client.get(log_url)
                self.assertEqual(log_page.status_code, 200)
                self.assertContains(log_page, "Weekend")
                self.assertContains(log_page, "Packing list")
                self.assertNotContains(log_page, "does not have any associated entries")
                for absent in (
                    ">More</button>",
                    "Quantities and contents",
                    "Create packing list",
                    "Edit quantity",
                    "Add equipment",
                    "Remove",
                    "&times;",
                ):
                    self.assertNotContains(page, absent)
                self.assertContains(page, "Vests")
                self.assertGreater(html.index(">Back</a>"), html.index("Vests"))
                self.assertNotContains(page, 'name="checked"')

    def test_copying_a_packing_plan_prefills_all_fields_and_saves_a_separate_copy(self):
        required = self.packing.items.get().equipment
        optional = Equipment.objects.create(title="Lantern", amount=2, location=required.location)
        content = EquipmentContent.objects.create(piece=required, item="Battery", amount=2)
        self.packing.description = "Bring **extra** batteries"
        self.packing.save(update_fields=["description"])
        self.packing.items.update(
            contents=[{"id": content.pk, "item": content.item, "amount": "2"}]
        )
        EquipmentListItem.objects.create(
            equipment_list=self.packing, equipment=optional, required=False
        )
        copy_url = f"{reverse('resourcekits:equipmentlist_create')}?copy={self.packing.pk}"
        page = self.client.get(copy_url)
        self.assertContains(page, "Create packing list")
        form = page.context["form"]
        self.assertEqual(form.initial["name"], "Weekend")
        self.assertEqual(form.initial["description"], "Bring **extra** batteries")
        self.assertEqual(form.fields["equipment"].initial, [required.pk])
        self.assertEqual(form.fields["optional_equipment"].initial, [optional.pk])
        self.assertEqual(
            form.sections[0]["contents"].initial, [{"item": str(content.pk), "amount": "2"}]
        )

        response = self.client.post(
            copy_url,
            {
                "name": "Weekend copy",
                "description": "Bring **extra** batteries",
                "equipment": [required.pk],
                "optional_equipment": [optional.pk],
                "contents-TOTAL_FORMS": 1,
                "contents-INITIAL_FORMS": 1,
                "contents-0-item": content.pk,
                "contents-0-amount": "2",
                "optional_contents-TOTAL_FORMS": 0,
                "optional_contents-INITIAL_FORMS": 0,
            },
        )
        self.assertRedirects(response, reverse("resourcekits:equipmentlist_list"))
        copied = EquipmentList.objects.get(name="Weekend copy")
        self.assertNotEqual(copied.pk, self.packing.pk)
        self.assertEqual(copied.description, "Bring **extra** batteries")
        self.assertEqual(
            list(copied.items.order_by("-required").values_list("equipment_id", "required")),
            [(required.pk, True), (optional.pk, False)],
        )
        self.assertEqual(
            copied.items.get(equipment=required).contents,
            [{"id": content.pk, "item": "Battery", "amount": "2"}],
        )
        self.packing.refresh_from_db()
        self.assertEqual(self.packing.name, "Weekend")

        invalid = self.client.post(copy_url, {"name": "", "equipment": [required.pk]})
        self.assertEqual(invalid.status_code, 200)
        self.assertContains(invalid, "Create packing list")
        self.packing.refresh_from_db()
        self.assertEqual(self.packing.name, "Weekend")

        for bad in ("abc", "9" * 30, "999999"):
            self.assertEqual(
                self.client.get(
                    f"{reverse('resourcekits:equipmentlist_create')}?copy={bad}"
                ).status_code,
                200,
            )

    def test_equipment_contents_are_read_only_in_packing_detail_and_track_renames(self):
        equipment = self.packing.items.get().equipment
        content = EquipmentContent.objects.create(
            piece=equipment, item="Bandage <large>", amount=4, expiry_date="2027-10-20"
        )
        self.packing.items.update(
            contents=[{"id": content.pk, "item": content.item, "amount": "4"}]
        )
        detail_url = reverse("resourcekits:equipmentlist_detail", args=[self.packing.pk])
        page = self.client.get(detail_url)
        self.assertContains(page, "Bandage &lt;large&gt; × 4")
        self.assertNotContains(page, "2027-10-20")
        self.assertNotContains(page, "<th>Amount</th>")
        self.assertNotContains(page, "<th>Expiry</th>")
        self.assertNotContains(page, 'name="contents-')
        self.assertEqual(
            self.client.post(
                detail_url,
                {
                    "action": "check",
                    "item": self.packing.items.get().pk,
                    "checked": "true",
                    "contents-0-amount": 99,
                    "contents-0-expiry_date": "2030-01-01",
                },
            ).status_code,
            405,
        )
        content.refresh_from_db()
        self.assertEqual((content.amount, content.expiry_date.isoformat()), (4, "2027-10-20"))

        content.item, content.amount = "Bandage <small>", 6
        content.save(update_fields=["item", "amount"])
        page = self.client.get(detail_url)
        self.assertContains(page, "Bandage &lt;small&gt; × 4")

    def test_saving_a_shift_creates_no_packing_plan(self):
        event = Event.objects.create(
            title="Sanitetsvakt",
            description="",
            location="Stadion",
            type=EventType.objects.create(title="Vakt"),
            active=True,
        )
        start = timezone.localtime().replace(hour=8, minute=0, second=0, microsecond=0) + timedelta(
            days=3
        )
        plans_before = EquipmentList.objects.count()
        response = self.client.post(
            reverse("core:event_createshift", args=[event.pk]),
            {
                "date": start.strftime("%Y-%m-%d"),
                "meeting_time": start.strftime("%H:%M"),
                "start_time": start.strftime("%H:%M"),
                "end_time": (start + timedelta(hours=4)).strftime("%H:%M"),
                "label": "",
                "signup_flow_slug": "instant_confirmation",
                "structure_slug": "uniform",
                "uniform-minimum_number_of_participants": "",
                "uniform-maximum_number_of_participants": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(event.shifts.count(), 1)
        self.assertEqual(EquipmentList.objects.count(), plans_before)

    def test_editing_static_contents_uses_the_existing_form_and_manual_amounts(self):
        equipment = self.packing.items.get().equipment
        thermal = EquipmentContent.objects.create(piece=equipment, item="Termoteppe", amount=1)
        vapor = EquipmentContent.objects.create(piece=equipment, item="Vapor barrier", amount=4)
        self.packing.items.update(
            contents=[
                {"id": row.pk, "item": row.item, "amount": str(row.amount)}
                for row in (thermal, vapor)
            ]
        )
        url = reverse("resourcekits:equipmentlist_edit", args=[self.packing.pk])
        data = {
            "name": self.packing.name,
            "equipment": [equipment.pk],
            "contents-TOTAL_FORMS": 2,
            "contents-INITIAL_FORMS": 2,
            "optional_contents-TOTAL_FORMS": 0,
            "optional_contents-INITIAL_FORMS": 0,
            "contents-0-item": thermal.pk,
            "contents-0-amount": "1",
            "contents-0-DELETE": "on",
            "contents-1-item": vapor.pk,
            "contents-1-amount": "2",
        }
        self.assertContains(self.client.get(url), "Add item")
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(
            self.packing.items.get().contents,
            [{"id": vapor.pk, "item": "Vapor barrier", "amount": "2"}],
        )
        vapor.refresh_from_db()
        self.assertEqual(vapor.amount, 4)
        vapor.item, vapor.amount = "Renamed inventory item", 20
        vapor.save()
        self.assertContains(self.client.get(url), "Renamed inventory item")
        self.assertContains(
            self.client.get(reverse("resourcekits:equipmentlist_detail", args=[self.packing.pk])),
            "Renamed inventory item × 2",
        )
        data["contents-1-amount"] = "2 packs"
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(
            self.client.get(reverse("resourcekits:equipmentlist_detail", args=[self.packing.pk])),
            "Renamed inventory item × 2 packs",
        )
        data.update({"contents-1-DELETE": "on", "equipment": []})
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(self.packing.items.exists())

    def test_taking_equipment_out_removes_it_with_its_contents(self):
        equipment = self.packing.items.get().equipment
        vapor = EquipmentContent.objects.create(piece=equipment, item="Vapor barrier", amount=4)
        self.packing.items.update(contents=[{"id": vapor.pk, "item": vapor.item, "amount": "4"}])
        url = reverse("resourcekits:equipmentlist_edit", args=[self.packing.pk])
        data = {
            "name": self.packing.name,
            "equipment": [],
            "optional_equipment": [equipment.pk],
            "contents-TOTAL_FORMS": 1,
            "contents-INITIAL_FORMS": 1,
            "optional_contents-TOTAL_FORMS": 0,
            "optional_contents-INITIAL_FORMS": 0,
            "contents-0-item": vapor.pk,
            "contents-0-amount": "4",
        }
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(self.packing.items.get().required)
        data["optional_equipment"] = []
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertFalse(self.packing.items.exists())

    def test_packing_plan_description_is_saved_and_shown_in_detail(self):
        equipment = self.packing.items.get().equipment
        create_url = reverse("resourcekits:equipmentlist_create")
        self.assertContains(self.client.get(create_url), 'name="description"')

        empty_detail = self.client.get(
            reverse("resourcekits:equipmentlist_detail", args=[self.packing.pk])
        )
        self.assertNotContains(empty_detail, "card-text text-body-secondary")

        raw_description = (
            "Husk **ekstra batterier**\n# Ignorert overskrift\n<script>alert(1)</script>"
        )
        response = self.client.post(
            create_url,
            {
                "name": "Aksjon Barmark",
                "description": raw_description,
                "equipment": [equipment.pk],
            },
        )
        self.assertRedirects(response, reverse("resourcekits:equipmentlist_list"))
        plan = EquipmentList.objects.get(name="Aksjon Barmark")
        self.assertEqual(plan.description, raw_description)

        detail_url = reverse("resourcekits:equipmentlist_detail", args=[plan.pk])
        detail = self.client.get(detail_url)
        self.assertContains(detail, "card-text text-body-secondary")
        self.assertContains(detail, "<strong>ekstra batterier</strong>", html=True)
        self.assertNotContains(detail, "<h1>Ignorert overskrift</h1>")
        self.assertNotContains(detail, "<script>alert(1)</script>")

        edit_url = reverse("resourcekits:equipmentlist_edit", args=[plan.pk])
        self.assertContains(self.client.get(edit_url), "Husk **ekstra batterier**")
        response = self.client.post(
            edit_url,
            {"name": "Aksjon Barmark", "description": "", "equipment": [equipment.pk]},
        )
        self.assertRedirects(response, reverse("resourcekits:equipmentlist_list"))
        plan.refresh_from_db()
        self.assertEqual(plan.description, "")
        self.assertNotContains(self.client.get(detail_url), "card-text text-body-secondary")

    def test_packing_plan_form_sorts_equipment_and_contents_in_ascending_shelf_order(self):
        created = [
            Equipment.objects.create(
                title=title, amount=2, location=EquipmentLocation.objects.create(name=shelf)
            )
            for shelf, title in (
                ("B-13", "Akuttsekk VFØR"),
                ("A-43", "Arbeidslys"),
                ("Gang", "Arme-bårer"),
                ("A-22", "ATV-hjelmer"),
                ("A-20", "ATV-hjelmer"),
                ("A-21", "ATV-hjelmer"),
                ("B-19", "ATV Intercom"),
                ("A-10", "A-lykt"),
                ("A-2", "Z-lykt"),
            )
        ]
        for piece in (created[0], created[2], created[7], created[8]):
            EquipmentContent.objects.create(piece=piece, item="Del", amount=1)
        # Deleted content saved on the packing list stays grouped under its piece in shelf order.
        self.packing.items.update(contents=[{"id": 9999, "item": "Utgått del", "amount": "1"}])

        expected_equipment = [
            "A-2 Z-lykt",
            "A-10 A-lykt",
            "A-20 ATV-hjelmer",
            "A-21 ATV-hjelmer",
            "A-22 ATV-hjelmer",
            "A-43 Arbeidslys",
            "B-13 Akuttsekk VFØR",
            "B-19 ATV Intercom",
            "Gang Arme-bårer",
            "Store Vests",
        ]
        create_groups = [
            "A-2 Z-lykt",
            "A-10 A-lykt",
            "B-13 Akuttsekk VFØR",
            "Gang Arme-bårer",
        ]
        for url, expected_groups in (
            (reverse("resourcekits:equipmentlist_create"), create_groups),
            (
                reverse("resourcekits:equipmentlist_edit", args=[self.packing.pk]),
                [*create_groups, "Store Vests"],
            ),
        ):
            with self.subTest(url=url):
                form = self.client.get(url).context["form"]
                for field_name in ("equipment", "optional_equipment"):
                    labels = [label for _, label in form.fields[field_name].choices]
                    self.assertEqual(labels, expected_equipment)
                empty_item = form.sections[0]["contents"].empty_form["item"]
                self.assertIn("django-select2", str(empty_item))
                self.assertIn('data-placeholder="Choose an item"', str(empty_item))
                self.assertEqual(empty_item.field.choices[0], ("", ""))
                self.assertEqual(
                    [group for group, _ in empty_item.field.choices[1:]], expected_groups
                )


class PostedIdsTests(SimpleTestCase):
    def test_posted_ids_keeps_only_ascii_decimals_of_at_most_ten_digits(self):
        data = QueryDict(
            "piece=1&piece=0022&piece=x&piece=-3&piece=%D9%A3&piece=&piece=1234567890"
            "&piece=12345678901"
        )
        self.assertEqual(posted_ids(data, "piece"), [1, 22, 1234567890])
        self.assertEqual(posted_ids(data, "missing"), [])

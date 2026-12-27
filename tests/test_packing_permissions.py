from django.urls import reverse

from ephios_resourcekits.models import EquipmentContent, EquipmentList

from .conftest import CapabilityTestCase


class PackingPlanCapabilityTests(CapabilityTestCase):
    def test_packing_plans_are_not_opened_by_the_equipment_permissions(self):
        self.grant(
            "resourcekits.view_equipment",
            "resourcekits.add_equipment",
            "resourcekits.change_equipment",
            "resourcekits.delete_equipment",
        )
        response = self.client.get(reverse("resourcekits:equipmentlist_list"))
        self.assertAllowed(response)
        self.assertEqual(list(response.context["object_list"]), [])
        self.assertNotContains(response, reverse("resourcekits:equipmentlist_create"))
        self.assertHidden(
            self.client.get(reverse("resourcekits:equipmentlist_detail", args=[self.plan.pk]))
        )
        self.assertRefused(
            self.client.get(reverse("resourcekits:equipmentlist_detail_pdf", args=[self.plan.pk]))
        )
        self.grant("resourcekits.view_equipment_list")
        response = self.client.get(reverse("resourcekits:equipmentlist_list"))
        self.assertIn(self.plan, list(response.context["object_list"]))
        self.assertAllowed(
            self.client.get(reverse("resourcekits:equipmentlist_detail", args=[self.plan.pk]))
        )

    def test_adding_a_plan_needs_add_packing_plan(self):
        self.grant(
            "resourcekits.view_equipment_list",
            "resourcekits.change_equipment_list",
            "resourcekits.add_equipment",
        )
        self.assertRefused(
            self.client.post(reverse("resourcekits:equipmentlist_create"), {"name": "New plan"})
        )
        self.assertFalse(EquipmentList.objects.filter(name="New plan").exists())
        self.grant("resourcekits.add_equipment_list")
        self.assertAllowed(
            self.client.post(reverse("resourcekits:equipmentlist_create"), {"name": "New plan"})
        )
        self.assertTrue(EquipmentList.objects.filter(name="New plan").exists())

    def test_changing_a_plan_needs_change_packing_plan(self):
        content = EquipmentContent.objects.create(piece=self.equipment, item="Battery", amount=4)
        self.grant(
            "resourcekits.view_equipment_list",
            "resourcekits.view_equipment",
            "resourcekits.change_equipment",
        )
        url = reverse("resourcekits:equipmentlist_edit", args=[self.plan.pk])
        payload = {
            "name": "Renamed",
            "equipment": [self.equipment.pk],
            "contents-TOTAL_FORMS": 1,
            "contents-INITIAL_FORMS": 0,
            "contents-0-item": content.pk,
            "contents-0-amount": "2",
            "optional_contents-TOTAL_FORMS": 0,
            "optional_contents-INITIAL_FORMS": 0,
        }
        self.assertRefused(self.client.post(url, payload))
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.name, "Aksjon")
        self.grant("resourcekits.change_equipment_list")
        self.assertAllowed(self.client.post(url, payload))
        self.plan.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.plan.name, "Renamed")
        self.assertEqual(self.item.equipment_id, self.equipment.pk)
        self.assertEqual(self.item.contents, [{"id": content.pk, "item": "Battery", "amount": "2"}])

    def test_deleting_a_plan_needs_delete_packing_plan(self):
        self.grant(
            "resourcekits.view_equipment_list",
            "resourcekits.change_equipment_list",
            "resourcekits.delete_equipment",
        )
        url = reverse("resourcekits:equipmentlist_delete", args=[self.plan.pk])
        self.assertRefused(self.client.post(url))
        self.assertTrue(EquipmentList.objects.filter(pk=self.plan.pk).exists())
        self.grant("resourcekits.delete_equipment_list")
        self.assertAllowed(self.client.post(url))
        self.assertFalse(EquipmentList.objects.filter(pk=self.plan.pk).exists())

    def test_detail_menu_and_copy_respect_permissions(self):
        detail_url = reverse("resourcekits:equipmentlist_detail", args=[self.plan.pk])
        copy_url = f"{reverse('resourcekits:equipmentlist_create')}?copy={self.plan.pk}"
        pdf_url = reverse("resourcekits:equipmentlist_detail_pdf", args=[self.plan.pk])

        self.grant("resourcekits.view_equipment_list", "modellogging.view_logentry")
        detail = self.client.get(detail_url)
        for absent in (
            'id="actionDropdownButton"',
            "Edit packing list",
            "Copy packing list",
            "Delete packing list",
            "Download PDF",
            pdf_url,
            "View edit history",
        ):
            self.assertNotContains(detail, absent)
        self.assertRefused(self.client.get(pdf_url))

        self.assertRefused(self.client.get(copy_url))
        self.grant("resourcekits.add_equipment_list")
        # Without view_equipment, copying pre-fills name/description without leaking equipment.
        form = self.client.get(copy_url).context["form"]
        self.assertEqual(form.initial["name"], self.plan.name)
        self.assertEqual(form.fields["equipment"].initial, [])
        self.assertNotContains(self.client.get(detail_url), 'id="actionDropdownButton"')

        self.grant("resourcekits.change_equipment_list")
        editor_detail = self.client.get(detail_url)
        for present in (
            'id="actionDropdownButton"',
            "Edit packing list",
            copy_url,
            pdf_url,
            "Download PDF",
            "View edit history",
        ):
            self.assertContains(editor_detail, present)
        self.assertNotContains(editor_detail, "Delete packing list")
        pdf = self.client.get(pdf_url)
        self.assertEqual((pdf.status_code, pdf["Content-Type"]), (200, "application/pdf"))

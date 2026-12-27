import re
from unittest import mock

from reportlab.platypus import Paragraph, Table

from ephios_resourcekits.models import (
    Equipment,
    EquipmentContent,
    EquipmentList,
    EquipmentListItem,
    EquipmentLocation,
)
from ephios_resourcekits.pdf import PackingListExporter

from .conftest import ResourcekitsTestCase

COLUMNS = ["Location", "Equipment", "Contents", "Amount"]


def headings(story):
    return [flowable.text for flowable in story if isinstance(flowable, Paragraph)]


def tables(story):
    return [
        [[str(getattr(cell, "text", cell)) for cell in row] for row in flowable._cellvalues]
        for flowable in story
        if isinstance(flowable, Table)
    ]


def readable_pdf(packing):
    """The PDF with its pages left uncompressed, so the words on them can be found."""
    with mock.patch("reportlab.rl_config.pageCompression", 0):
        return b"".join(PackingListExporter(packing).get_pdf().streaming_content)


def page_count(pdf):
    return len(re.findall(rb"/Type /Page\b", pdf))


class PackingListPDFTests(ResourcekitsTestCase):
    def setUp(self):
        super().setUp()
        self.packing = EquipmentList.objects.create(
            name="Weekend", description="Bring extra batteries", kind=EquipmentList.PACKING
        )

    def add(self, shelf, title, contents=(), required=True):
        equipment = Equipment.objects.create(
            title=title, location=EquipmentLocation.objects.create(name=shelf)
        )
        EquipmentListItem.objects.create(
            equipment_list=self.packing,
            equipment=equipment,
            required=required,
            contents=[{"id": 0, "item": item, "amount": amount} for item, amount in contents],
        )
        return equipment

    def test_a_pdf_lists_each_piece_once_beside_its_contents_and_their_amounts(self):
        self.add("A-10", "Vests")
        self.add("Store", "Radio", required=False)
        lantern = self.add("A-2", "Lantern")
        battery = EquipmentContent.objects.create(piece=lantern, item="Battery", amount=4)
        self.packing.items.filter(equipment=lantern).update(
            contents=[
                {"id": battery.pk, "item": "Renamed since", "amount": "2"},
                {"id": 0, "item": "Bulb <spare>", "amount": "2 packs"},
            ]
        )
        story = PackingListExporter(self.packing).get_story()
        self.assertEqual(
            headings(story), ["Packing list: Weekend", "Required equipment", "Consider bringing"]
        )
        description, required, optional = tables(story)
        self.assertEqual(description, [["Description", "Bring extra batteries"]])
        # shelf A-2 before A-10, the content under its current name, the amount as typed
        self.assertEqual(
            required,
            [
                COLUMNS,
                ["A-2", "Lantern", "Battery", "2"],
                ["", "", "Bulb &lt;spare&gt;", "2 packs"],
                ["A-10", "Vests", "", ""],
            ],
        )
        self.assertEqual(optional, [COLUMNS, ["Store", "Radio", "", ""]])
        response = PackingListExporter(self.packing).get_pdf()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")

    def test_a_piece_with_more_contents_than_a_page_holds_runs_on_to_the_next_page(self):
        self.add("A-1", "Emergency bag", [(f"Item {number}", "1") for number in range(60)])
        pdf = readable_pdf(self.packing)
        self.assertEqual(page_count(pdf), 2)
        # the column headings stand on both pages
        self.assertEqual(pdf.count(b"(Contents)"), 2)

    def test_a_description_longer_than_a_page_runs_on_to_the_next_page_under_its_label(self):
        self.packing.description = "Check every strap and buckle. " * 400
        pdf = readable_pdf(self.packing)
        self.assertGreater(page_count(pdf), 1)
        self.assertEqual(pdf.count(b"(Description)"), 1)

    def test_a_pdf_leaves_out_an_empty_section_and_an_empty_description(self):
        self.packing.description = ""
        self.add("A-1", "Vests")
        story = PackingListExporter(self.packing).get_story()
        self.assertEqual(headings(story), ["Packing list: Weekend", "Required equipment"])
        self.assertEqual(tables(story), [[COLUMNS, ["A-1", "Vests", "", ""]]])

    def test_pdf_escapes_xml_special_characters_in_name_and_description(self):
        self.packing.name = "Kit <A&B>"
        self.packing.description = "Check <straps> & buckles"
        self.add("A&1", "Radio <VHF>")
        response = PackingListExporter(self.packing).get_pdf()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/pdf")

# gettext, not gettext_lazy: a table row that splits over two pages loses its lazy strings.
from xml.sax.saxutils import escape

from django.utils.translation import gettext as _
from django.views import View
from django.views.generic.detail import SingleObjectMixin
from reportlab.lib import colors
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph as ReportLabParagraph
from reportlab.platypus import Spacer, Table

from ephios.core.pdf import BasePDFExporter
from ephios.extra.mixins import CustomPermissionRequiredMixin
from ephios_resourcekits.models import EquipmentList
from ephios_resourcekits.views.equipmentlist import packing_sections


def Paragraph(text, *args, **kwargs):
    """Return a ReportLab Paragraph with XML characters escaped safely."""
    return ReportLabParagraph(escape(str(text)), *args, **kwargs)


class PackingListExporter(BasePDFExporter):
    def __init__(self, equipment_list):
        self.equipment_list = equipment_list
        super().__init__(title=equipment_list.name)

    def get_section_table(self, items):
        rows = [[_("Location"), _("Equipment"), _("Contents"), _("Amount")]]
        style = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BOX", (0, 0), (-1, -1), 0.25, colors.black),
            ("LINEAFTER", (0, 0), (-2, -1), 0.25, colors.black),
            ("LINEABOVE", (2, 1), (-1, -1), 0.25, colors.black),
        ]
        for item in items:
            # A piece stands once beside its contents; a SPAN cannot run on to the next page.
            style.append(("LINEABOVE", (0, len(rows)), (1, len(rows)), 0.25, colors.black))
            piece = [Paragraph(item.equipment.location or ""), Paragraph(item.equipment.title)]
            for line in item.contents or [{"item": "", "amount": ""}]:
                rows.append([*piece, Paragraph(line["item"]), Paragraph(line["amount"] or "")])
                piece = ["", ""]
        return Table(
            rows,
            hAlign="LEFT",
            # The frame pads its content by 6 points on either side.
            colWidths=[(self.content_width - 12) * share for share in (0.12, 0.33, 0.4, 0.15)],
            repeatRows=1,
            style=style,
        )

    def get_story(self):
        story = [
            Paragraph(f"{_('Packing list')}: {self.equipment_list.name}", self.style["Heading1"])
        ]
        if self.equipment_list.description:
            story.extend((
                Spacer(height=0.5 * cm, width=15 * cm),
                Table(
                    [[_("Description"), Paragraph(self.equipment_list.description)]],
                    colWidths=[6 * cm, self.content_width - 6 * cm],
                    # splitInRow lets a description longer than a page run on to the next.
                    splitInRow=1,
                    style=[("VALIGN", (0, 0), (-1, -1), "TOP")],
                ),
            ))
        items = list(self.equipment_list.items.select_related("equipment__location"))
        for section in packing_sections(items):
            if section["items"]:
                story.extend((
                    Spacer(height=0.5 * cm, width=15 * cm),
                    Paragraph(section["title"], self.style["Heading2"]),
                    self.get_section_table(section["items"]),
                ))
        return story


class EquipmentListDetailPDFView(CustomPermissionRequiredMixin, SingleObjectMixin, View):
    permission_required = "resourcekits.change_equipment_list"
    accept_object_perms = False
    http_method_names = ["get"]

    def get_queryset(self):
        return EquipmentList.objects.viewable_by(self.request.user)

    def get(self, request, *args, **kwargs):
        return PackingListExporter(self.get_object()).get_pdf()

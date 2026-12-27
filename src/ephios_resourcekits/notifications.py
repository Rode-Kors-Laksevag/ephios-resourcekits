from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from ephios.core.models import Notification
from ephios.core.services.notifications.types import AbstractNotificationHandler
from ephios.core.templatetags.settings_extras import make_absolute
from ephios.extra.permissions import ObjectSupportingModelBackend
from ephios_resourcekits.models import Equipment


def needs_restock(amount, min_amount):
    return amount is not None and min_amount is not None and amount < min_amount


class EquipmentNotification(AbstractNotificationHandler):
    @classmethod
    def send(cls, equipment, **additional_data):
        for user in ObjectSupportingModelBackend().with_perm("resourcekits.change_equipment"):
            Notification.objects.create(
                slug=cls.slug,
                user=user,
                data={
                    "equipment": equipment.pk,
                    "equipment_title": str(equipment),
                    **additional_data,
                },
            )

    @classmethod
    def is_obsolete(cls, notification):
        try:
            equipment = Equipment.objects.get(pk=notification.data["equipment"])
        except Equipment.DoesNotExist:
            return True
        return not equipment.may_change(notification.user) or not cls.still_wanted(equipment)

    @classmethod
    def get_rows(cls, notification):
        return [(_("Equipment"), notification.data["equipment_title"])]

    @classmethod
    def get_actions(cls, notification):
        pk = notification.data["equipment"]
        url = reverse("resourcekits:equipment_detail", kwargs={"pk": pk})
        return [(str(_("View equipment")), make_absolute(url))]

    @classmethod
    def get_subject(cls, notification):
        return cls.subject.format(equipment=notification.data["equipment_title"])

    @classmethod
    def get_body(cls, notification):
        return cls.body.format(equipment=notification.data["equipment_title"])


class EquipmentRestockNotification(EquipmentNotification):
    slug = "equipment_restock"
    title = _("Equipment stock below minimum")
    subject = _("{equipment} stock below minimum")
    body = _("There is less {equipment} left than there should be.")

    @classmethod
    def get_heading(cls, notification):
        return _("Low stock of {equipment}").format(equipment=notification.data["equipment_title"])

    @classmethod
    def get_lead(cls, notification):
        return _("The stock is below the minimum quantity.")

    @classmethod
    def get_rows(cls, notification):
        equipment = Equipment.objects.get(pk=notification.data["equipment"])
        rows = [(_("In stock"), equipment.owned_amount), (_("Minimum"), equipment.min_amount)]
        return super().get_rows(notification) + rows

    @classmethod
    def still_wanted(cls, equipment):
        return needs_restock(equipment.owned_amount, equipment.min_amount)

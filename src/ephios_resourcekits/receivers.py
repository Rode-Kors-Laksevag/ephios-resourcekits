from django.dispatch import receiver
from django.urls import reverse, reverse_lazy
from django.utils.translation import gettext_lazy as _

from ephios.core.signals import (
    nav_link,
    register_group_permission_fields,
    register_notification_types,
)
from ephios.extra.permissions import PermissionField
from ephios_resourcekits._compat import page_buttons
from ephios_resourcekits.notifications import EquipmentNotification

EQUIPMENT_URL_NAMES = frozenset({
    "equipment_list",
    "equipment_add",
    "equipment_edit",
    "equipment_delete",
    "equipment_detail",
    "equipment_locations",
    "equipment_location_delete",
})

PACKING_LIST_URL_NAMES = frozenset({
    "equipmentlist_list",
    "equipmentlist_create",
    "equipmentlist_edit",
    "equipmentlist_delete",
    "equipmentlist_detail",
    "equipmentlist_detail_pdf",
})


@receiver(
    register_group_permission_fields,
    dispatch_uid="ephios_resourcekits.receivers.group_permission_fields",
)
def group_permission_fields(sender, **kwargs):
    return [
        (
            "equipment_view",
            PermissionField(
                label=_("Can view equipment"),
                help_text=_(
                    "If checked, users in this group can view equipment and where it is stored."
                ),
                permissions=["resourcekits.view_equipment", "resourcekits.view_equipment_location"],
            ),
        ),
        (
            "equipment_change",
            PermissionField(
                label=_("Can edit equipment"),
                help_text=_(
                    "If checked, users in this group can add, edit and delete equipment and "
                    "equipment locations."
                ),
                permissions=[
                    "resourcekits.add_equipment",
                    "resourcekits.change_equipment",
                    "resourcekits.delete_equipment",
                    "resourcekits.add_equipment_location",
                    "resourcekits.change_equipment_location",
                    "resourcekits.delete_equipment_location",
                ],
            ),
        ),
        (
            "packing_view",
            PermissionField(
                label=_("Can view packing lists"),
                help_text=_("If checked, users in this group can view packing lists."),
                permissions=["resourcekits.view_equipment_list"],
            ),
        ),
        (
            "packing_change",
            PermissionField(
                label=_("Can edit packing lists"),
                help_text=_(
                    "If checked, users in this group can create, edit and delete packing lists."
                ),
                permissions=[
                    "resourcekits.add_equipment_list",
                    "resourcekits.change_equipment_list",
                    "resourcekits.delete_equipment_list",
                ],
            ),
        ),
    ]


@receiver(
    register_notification_types,
    dispatch_uid="ephios_resourcekits.receivers.register_equipment_notification_types",
)
def register_equipment_notification_types(sender, **kwargs):
    # Plugins that notify about equipment of their own subclass EquipmentNotification.
    return EquipmentNotification.__subclasses__()


@receiver(nav_link, dispatch_uid="ephios_resourcekits.receivers.add_nav_links")
def add_nav_links(sender, request, **kwargs):
    links = []
    match = getattr(request, "resolver_match", None)
    in_app = bool(match and match.app_name == "resourcekits")
    if request.user.has_perm("resourcekits.view_equipment"):
        links.append({
            "label": _("Equipment"),
            "url": reverse_lazy("resourcekits:equipment_list"),
            "active": in_app and match.url_name in EQUIPMENT_URL_NAMES,
        })
    if request.user.has_perm("resourcekits.view_equipment_list"):
        links.append({
            "label": _("Packing lists"),
            "url": reverse_lazy("resourcekits:equipmentlist_list"),
            "active": in_app and match.url_name in PACKING_LIST_URL_NAMES,
        })
    return links


if page_buttons is not None:

    @receiver(page_buttons, dispatch_uid="ephios_resourcekits.receivers.offer_buttons")
    def offer_buttons(sender, request, page, **kwargs):
        if page != "depo":
            return []
        return [
            {
                "label": _("Equipment"),
                "icon": "fa-boxes",
                "url": reverse("resourcekits:equipment_list"),
                "sort": 20,
                "permission": "resourcekits.view_equipment",
            },
            {
                "label": _("Packing list"),
                "icon": "fa-clipboard-list",
                "url": reverse("resourcekits:equipmentlist_list"),
                "sort": 30,
                "permission": "resourcekits.view_equipment_list",
            },
        ]

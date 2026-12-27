import re

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _
from recurrence.fields import RecurrenceField

from ephios.modellogging.log import ModelFieldsLogConfig, dont_log, register_model_for_logging
from ephios_resourcekits.repeats import RepeatsLogRecorder
from ephios_resourcekits.signals import checked_out_amount


def _has_documents_app():
    return django_apps.apps_ready and "documents" in django_apps.app_configs


def _document_link_log_recorders(equipment):
    if not _has_documents_app() or not hasattr(Equipment, "document_links"):
        return []
    try:
        from ephios_documents.models import DocumentLinkLogRecorder
    except ImportError:
        return []
    return [DocumentLinkLogRecorder(Equipment.document_links.field)]


def natural_key(name):
    """Order shelf places the way they are read: "A-2" comes before "A-10"."""
    return [
        (1, int(part), "") if part.isdigit() else (0, 0, part)
        for part in re.split(r"(\d+)", name)
        if part
    ]


def shelf_order(piece):
    if piece.is_location:
        return natural_key(piece.name), piece.pk or 0, ""
    return natural_key(piece.location.name), piece.location_id, piece.title


def by_shelf(equipment):
    return sorted(equipment, key=shelf_order)


class EquipmentLocationQuerySet(models.QuerySet):
    def viewable_by(self, user):
        return self if user.has_perm("resourcekits.view_equipment_location") else self.none()


class EquipmentQuerySet(models.QuerySet):
    def viewable_by(self, user):
        return self if user.has_perm("resourcekits.view_equipment") else self.none()

    def changeable_by(self, user):
        return self if user.has_perm("resourcekits.change_equipment") else self.none()

    def with_related(self):
        return self.select_related("location").prefetch_related("contents")


class EquipmentManager(models.Manager.from_queryset(EquipmentQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(is_location=self.model.IS_LOCATION)


class Equipment(models.Model):
    """A piece of equipment, or with is_location set a shelf place, which EquipmentLocation shows."""

    IS_LOCATION = False

    title = models.CharField(max_length=100, verbose_name=_("Title"))
    location = models.ForeignKey(
        "EquipmentLocation",
        on_delete=models.PROTECT,
        null=True,
        db_index=False,
        verbose_name=_("Location"),
    )
    is_location = models.BooleanField(default=False, editable=False)
    name = models.CharField(max_length=50, verbose_name=_("Name"))
    icon = models.CharField(
        max_length=50, default="box", verbose_name=_("Icon"), help_text="FontAwesome icon name"
    )
    # Stock may go below zero: a checkout that finds too little is recorded, not refused.
    amount = models.IntegerField(default=1, verbose_name=_("Amount"))
    fixed_amount = models.BooleanField(default=False, verbose_name=_("Disable inventory tracking"))
    min_amount = models.PositiveIntegerField(
        null=True, blank=True, verbose_name=_("Minimum amount")
    )
    if _has_documents_app():
        document_links = GenericRelation("documents.DocumentLink", related_query_name="equipment")

    objects = EquipmentManager()

    def __str__(self):
        return f"{self.location} {self.title}" if self.location_id else str(self.title)

    class Meta:
        verbose_name = _("Equipment")
        verbose_name_plural = _("Equipment")
        indexes = [models.Index(fields=["location"], name="equipment_location_idx")]

    def save(self, *args, **kwargs):
        self.is_location = self.IS_LOCATION
        return super().save(*args, **kwargs)

    def may_change(self, user):
        return user.has_perm("resourcekits.change_equipment")

    @property
    def owned_amount(self):
        """What the depot has: the shelf and the pieces a checkout has out."""
        # Equipment that is not counted is never short.
        if self.fixed_amount:
            return float("inf")
        out = checked_out_amount.send_to_all_plugins(sender=Equipment, equipment=self)
        return self.amount + sum(amount or 0 for __, amount in out)

    @transaction.atomic
    def add_amount(
        self,
        user,
        delta,
        notes,
        *,
        allow_reserved_shortfall=False,
        authorised=False,
    ):
        """Move the amount by delta, reading it under the lock so two movers cannot race.

        Returns the log entry, or None when nothing moved, and how far what the depot has falls
        below zero. Only a lower amount is refused for it. When ``authorised`` no permission is
        asked: the caller has already settled who may move this piece.
        """
        equipment = Equipment.objects.select_for_update().get(pk=self.pk)
        amount = equipment.amount if equipment.fixed_amount else equipment.amount + delta
        if not authorised and not user.has_perm("resourcekits.change_equipment"):
            raise PermissionDenied
        owned = equipment.owned_amount - equipment.amount + amount
        shortfall = max(0, -owned)
        if shortfall and amount < equipment.amount and not allow_reserved_shortfall:
            raise ValidationError(
                gettext("This amount would leave too little equipment for existing bookings.")
            )
        delta = amount - equipment.amount
        if not delta:
            return None, shortfall
        equipment.amount = amount
        equipment.save(update_fields=["amount"])
        entry = EquipmentLog.objects.create(
            equipment=equipment,
            actor=user,
            quantity_delta=delta,
            quantity_after=amount,
            notes=notes,
        )
        return entry, shortfall


EquipmentLocationManager = EquipmentManager.from_queryset(EquipmentLocationQuerySet)


class EquipmentLocation(Equipment):
    IS_LOCATION = True

    objects = EquipmentLocationManager()

    def __str__(self):
        # pylint: disable=invalid-str-returned
        return self.name

    class Meta:
        proxy = True
        permissions = [
            ("view_equipment_location", _("Can view equipment locations")),
            ("add_equipment_location", _("Can add equipment locations")),
            ("change_equipment_location", _("Can change equipment locations")),
            ("delete_equipment_location", _("Can delete equipment locations")),
        ]
        verbose_name = _("Location")
        verbose_name_plural = _("Locations")


register_model_for_logging(EquipmentLocation, ModelFieldsLogConfig())


register_model_for_logging(
    Equipment,
    ModelFieldsLogConfig(
        unlogged_fields=["id", "amount"],
        initial_recorders_func=_document_link_log_recorders,
    ),
)


class MaintenancePlan(models.Model):
    """A maintenance schedule for a piece of equipment or an external generic target model."""

    equipment = models.ForeignKey(
        Equipment,
        on_delete=models.CASCADE,
        related_name="maintenance_plans",
        null=True,
        blank=True,
        db_index=False,
    )
    target_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        related_name="+",
        null=True,
        blank=True,
        db_index=False,
    )
    target_object_id = models.PositiveIntegerField(null=True, blank=True)
    target = GenericForeignKey("target_content_type", "target_object_id")
    next_due = models.DateField(null=True, blank=True, verbose_name=_("Next maintenance"))
    enabled = models.BooleanField(default=False, verbose_name=_("Scheduled maintenance"))
    maintenance_title = models.CharField(max_length=200, blank=True, verbose_name=_("Title"))
    maintenance_starts_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Start"))
    maintenance_ends_at = models.DateTimeField(null=True, blank=True, verbose_name=_("End"))
    # Read from maintenance_starts_at; see repeats.py.
    maintenance_repeats = RecurrenceField(blank=True, verbose_name=_("Repeats"))
    maintenance_description = models.TextField(blank=True, verbose_name=_("Description"))

    class Meta:
        verbose_name = _("Maintenance")
        indexes = [
            models.Index(fields=["equipment"], name="maintenanceplan_equipment_idx"),
            models.Index(
                fields=["target_content_type", "target_object_id"],
                name="maintenanceplan_target_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    equipment__isnull=False,
                    target_content_type__isnull=True,
                    target_object_id__isnull=True,
                )
                | models.Q(
                    equipment__isnull=True,
                    target_content_type__isnull=False,
                    target_object_id__isnull=False,
                ),
                name="maintenanceplan_one_subject",
            )
        ]

    def __str__(self):
        return self.maintenance_title or str(self.subject)

    @property
    def subject(self):
        """What the plan maintains: its equipment, else its generic target."""
        return self.equipment if self.equipment_id is not None else self.target

    @property
    def subject_id(self):
        return self.equipment_id if self.equipment_id is not None else self.target_object_id


def plan_subject(plan):
    """The model and id of what a plan maintains."""
    if plan.equipment_id is not None:
        return Equipment, plan.equipment_id
    if plan.target_content_type_id is not None:
        model = plan.target_content_type.model_class()
        if model is not None:
            return model, plan.target_object_id
    return MaintenancePlan, plan.pk


# A plan's changes read in the history of its piece or its generic target.
register_model_for_logging(
    MaintenancePlan,
    ModelFieldsLogConfig(
        unlogged_fields=[
            "id",
            "equipment",
            "target_content_type",
            "target_object_id",
            "target",
            "maintenance_repeats",
        ],
        initial_recorders_func=lambda plan: [
            RepeatsLogRecorder(MaintenancePlan._meta.get_field("maintenance_repeats"))
        ],
        attach_to_func=plan_subject,
    ),
)


@dont_log
class EquipmentLog(models.Model):
    equipment = models.ForeignKey(
        Equipment, on_delete=models.PROTECT, related_name="history", db_index=False
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        db_index=False,
    )
    quantity_delta = models.IntegerField(default=0)
    quantity_after = models.IntegerField(null=True, blank=True)
    notes = models.TextField()
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-recorded_at", "-pk"]
        indexes = [
            models.Index(fields=["equipment", "recorded_at"], name="equipment_log_equipment_time"),
            models.Index(fields=["equipment"], name="equipment_log_equipment_idx"),
            models.Index(fields=["actor"], name="equipment_log_actor_idx"),
        ]


class EquipmentListQuerySet(models.QuerySet):
    def viewable_by(self, user):
        return self if user.has_perm("resourcekits.view_equipment_list") else self.none()


class EquipmentListManager(models.Manager.from_queryset(EquipmentListQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(kind=self.model.KIND)


class EquipmentList(models.Model):
    """A packing list, an item on one, or a content line of a piece of equipment.

    EquipmentList shows the lists, EquipmentListItem the items and EquipmentContent the contents.
    """

    PACKING, ITEM, CONTENT = "packing", "item", "content"
    KIND = PACKING
    SECTIONS = (
        (True, _("Required equipment")),
        (False, _("Consider bringing")),
    )

    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="", verbose_name=_("Description"))
    kind = models.CharField(
        max_length=12,
        choices=[(PACKING, "Packing list"), (ITEM, "Packing list item"), (CONTENT, "Content")],
    )
    equipment_list = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        related_name="items",
        null=True,
        db_index=False,
    )
    equipment = models.ForeignKey(
        Equipment,
        on_delete=models.PROTECT,
        related_name="list_items",
        null=True,
        db_index=False,
    )
    checked = models.BooleanField(default=False)
    # The contents picked for this item and the amounts typed, kept with the list.
    contents = models.JSONField(default=list, blank=True)
    required = models.BooleanField(default=True)
    piece = models.ForeignKey(
        Equipment,
        on_delete=models.CASCADE,
        related_name="contents",
        null=True,
        db_index=False,
    )
    item = models.CharField(max_length=100, verbose_name=_("Item"))
    amount = models.PositiveIntegerField(
        default=1,
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        verbose_name=_("Amount"),
    )
    expiry_date = models.DateField(null=True, blank=True, verbose_name=_("Expiry date"))

    objects = EquipmentListManager()
    rows = models.Manager()

    class Meta:
        verbose_name = _("Packing list")
        verbose_name_plural = _("Packing lists")
        permissions = [
            ("view_equipment_list", _("Can view packing plans")),
            ("add_equipment_list", _("Can add packing plans")),
            ("change_equipment_list", _("Can change packing plans")),
            ("delete_equipment_list", _("Can delete packing plans")),
        ]
        default_manager_name = "rows"
        ordering = ["name", "pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(kind__in=["packing", "item", "content"]),
                name="equipment_list_kind_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=1), name="equipment_content_positive_amount"
            ),
            models.UniqueConstraint(
                fields=["equipment_list", "equipment"], name="unique_equipment_list_equipment"
            ),
        ]
        indexes = [
            models.Index(fields=["equipment_list"], name="list_item_equipment_list_idx"),
            models.Index(fields=["equipment"], name="list_item_equipment_idx"),
            models.Index(fields=["piece"], name="content_equipment_idx"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.equipment_list_id:
            self.kind = self.ITEM
        elif self.piece_id:
            self.kind = self.CONTENT
        else:
            self.kind = self.PACKING
        return super().save(*args, **kwargs)


register_model_for_logging(EquipmentList, ModelFieldsLogConfig())


class EquipmentListItem(EquipmentList):
    KIND = EquipmentList.ITEM

    objects = EquipmentListManager()

    class Meta:
        proxy = True
        default_permissions = ()

    def __str__(self):
        return f"{self.equipment_list}: {self.equipment}"


register_model_for_logging(
    EquipmentListItem,
    ModelFieldsLogConfig(
        unlogged_fields=["id", "checked"],
        attach_to_func=lambda item: (EquipmentList, item.equipment_list_id),
    ),
)


class EquipmentContent(EquipmentList):
    KIND = EquipmentList.CONTENT

    objects = EquipmentListManager()

    class Meta:
        proxy = True
        default_permissions = ()
        ordering = ["pk"]

    def __str__(self):
        amount = f" × {self.amount}" if self.amount is not None else ""
        return f"{self.item}{amount} · {self.expiry_date or '-'}"


register_model_for_logging(EquipmentContent, ModelFieldsLogConfig())


def use_current_names(groups):
    """Rename the saved content lines in each group to their content's current name.

    A line whose content was deleted keeps its saved name.
    """
    lines = [line for group in groups for line in group]
    names = dict(
        EquipmentContent.objects.filter(pk__in=[line["id"] for line in lines]).values_list(
            "pk", "item"
        )
    )
    for line in lines:
        line["item"] = names.get(line["id"], line["item"])

from django import forms
from django.db import transaction
from django.forms import BaseModelFormSet, formset_factory, modelformset_factory
from django.forms.formsets import DELETION_FIELD_NAME
from django.forms.models import inlineformset_factory
from django.utils.translation import gettext_lazy as _
from django_select2.forms import Select2MultipleWidget, Select2Widget

from ephios.extra.widgets import CustomDateInput, MarkdownTextarea
from ephios_resourcekits.models import (
    Equipment,
    EquipmentContent,
    EquipmentList,
    EquipmentLocation,
    EquipmentLog,
    by_shelf,
)
from ephios_resourcekits.notifications import EquipmentRestockNotification, needs_restock


def order_choices(field, items):
    choices = [(obj.pk, str(obj)) for obj in items]
    field.choices = (
        [("", field.empty_label), *choices] if field.empty_label is not None else choices
    )


class EquipmentForm(forms.ModelForm):
    class Meta:
        model = Equipment
        fields = ["title", "location", "amount", "fixed_amount", "min_amount"]

    def __init__(self, *args, user, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial["amount"] = None
        else:
            self.fields["amount"].show_hidden_initial = True
        self.fields["amount"].disabled = self.instance.fixed_amount
        order_choices(self.fields["location"], by_shelf(self.fields["location"].queryset))

    def clean_amount(self):
        """Keep the amount the page showed as the amount the change is counted from."""
        amount = self.cleaned_data["amount"]
        shown = self.instance.amount
        if self.instance.pk and (posted := self.data.get(self["amount"].html_initial_name)):
            shown = self.fields["amount"].to_python(posted)
        self.amount_change = amount - shown if self.instance.pk else 0
        if self.amount_change and shown != self.instance.amount:
            raise forms.ValidationError(
                _(
                    "The amount changed to %(amount)s while this page was open. Check it and save again."
                )
                % {"amount": self.instance.amount}
            )
        return amount

    @transaction.atomic
    def save(self, commit=True):
        if not commit:
            return super().save(commit=False)
        if not self.instance.pk:
            equipment = super().save()
            EquipmentLog.objects.create(
                equipment=equipment,
                actor=self.user,
                quantity_delta=equipment.amount,
                quantity_after=equipment.amount,
                notes="Initial amount",
            )
        else:
            super().save(commit=False)
            Equipment.objects.select_for_update().get(pk=self.instance.pk)
            # The amount moves through Equipment.add_amount.
            fields = ["title", "location", "fixed_amount", "min_amount"]
            if self.instance.fixed_amount:
                fields.append("amount")
            self.instance.save(update_fields=fields)
            self.instance.refresh_from_db()
            equipment = self.instance
            if self.amount_change:
                equipment.add_amount(
                    self.user, self.amount_change, "Changed when editing the equipment"
                )
                equipment.refresh_from_db()
        owned = equipment.owned_amount
        out = owned - equipment.amount
        before = self.initial
        if needs_restock(owned, equipment.min_amount) and not needs_restock(
            before["amount"] + out if before.get("amount") is not None else None,
            before.get("min_amount"),
        ):
            EquipmentRestockNotification.send(equipment, acting_user=self.user)
        return equipment


class EquipmentContentForm(forms.ModelForm):
    amount = forms.IntegerField(min_value=1, required=False, label=_("Amount"))
    expiry_date = forms.DateField(required=False, label=_("Expiry date"), widget=CustomDateInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.instance.pk:
            self.initial["amount"] = None


EquipmentContentFormset = inlineformset_factory(
    Equipment,
    EquipmentContent,
    fk_name="piece",
    form=EquipmentContentForm,
    fields=["item", "amount", "expiry_date"],
    extra=0,
)


class BaseEquipmentLocationFormset(BaseModelFormSet):
    def get_queryset(self):
        return by_shelf(super().get_queryset())

    def add_fields(self, form, index):
        super().add_fields(form, index)
        if form.instance.pk:
            del form.fields[DELETION_FIELD_NAME]


EquipmentLocationFormset = modelformset_factory(
    EquipmentLocation,
    formset=BaseEquipmentLocationFormset,
    can_delete=True,
    extra=0,
    fields=["name", "icon"],
)


class PackingContentForm(forms.Form):
    item = forms.ChoiceField(
        label=_("Item"),
        widget=Select2Widget(attrs={"data-placeholder": _("Choose an item")}),
    )
    amount = forms.CharField(label=_("Amount"), max_length=100)

    def __init__(self, *args, choices, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["item"].choices = [("", ""), *choices]


PackingContentFormset = formset_factory(PackingContentForm, extra=0, can_delete=True)


class EquipmentListForm(forms.ModelForm):
    class Meta:
        model = EquipmentList
        fields = ["name", "description"]
        labels = {"name": _("Title")}
        widgets = {"description": MarkdownTextarea}

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        equipment = Equipment.objects.viewable_by(user).with_related()
        ordered = by_shelf(equipment)
        items = (
            list(self.instance.items.filter(equipment__in=equipment)) if self.instance.pk else []
        )
        saved = {item.equipment_id: item.contents for item in items}
        self.content_choices = {}
        choices = []
        for piece in ordered:
            rows = {str(content.pk): content.item for content in piece.contents.all()}
            for content in saved.get(piece.pk, ()):
                rows.setdefault(str(content["id"]), content["item"])
            if rows:
                self.content_choices.update({key: (piece, name) for key, name in rows.items()})
                choices.append((str(piece), list(rows.items())))
        self.sections = []
        for required, title in EquipmentList.SECTIONS:
            prefix = "" if required else "optional_"
            field = f"{prefix}equipment"
            rows = [item for item in items if item.required == required]
            self.fields[field] = forms.ModelMultipleChoiceField(
                queryset=equipment,
                required=False,
                label=_("Equipment"),
                initial=[item.equipment_id for item in rows],
                widget=Select2MultipleWidget,
            )
            order_choices(self.fields[field], ordered)
            initial = [
                {"item": str(content["id"]), "amount": content["amount"]}
                for item in rows
                for content in item.contents
            ]
            contents = (
                PackingContentFormset(
                    self.data if self.is_bound else None,
                    initial=initial,
                    prefix=f"{prefix}contents",
                    form_kwargs={"choices": choices},
                )
                if choices
                else None
            )
            self.sections.append({
                "title": title,
                "required": required,
                "equipment": self[field],
                "contents": contents,
            })

    def clean(self):
        data = super().clean()
        self.selected = {}
        for section in self.sections:
            contents = section["contents"]
            if contents is not None and not contents.is_valid():
                continue
            selected = {equipment.pk: [] for equipment in data.get(section["equipment"].name, [])}
            for row in contents.cleaned_data if contents is not None else []:
                if row and not row.get("DELETE"):
                    equipment, name = self.content_choices[row["item"]]
                    if equipment.pk not in selected:
                        continue
                    selected[equipment.pk].append({
                        "id": int(row["item"]),
                        "item": name,
                        "amount": row["amount"],
                    })
            if self.selected.keys() & selected.keys():
                raise forms.ValidationError(_("Choose each equipment in only one section."))
            self.selected.update({
                equipment_id: {"required": section["required"], "contents": rows}
                for equipment_id, rows in selected.items()
            })
        return data

    def is_valid(self):
        valid = super().is_valid()
        return all([
            valid,
            *(
                section["contents"] is None or section["contents"].is_valid()
                for section in self.sections
            ),
        ])

    def save(self, commit=True):
        equipment_list = super().save(commit)
        if commit:
            items = equipment_list.items
            items.filter(equipment__in=self.fields["equipment"].queryset).exclude(
                equipment_id__in=self.selected
            ).delete()
            for equipment_id, values in self.selected.items():
                items.update_or_create(equipment_id=equipment_id, defaults=values)
        return equipment_list

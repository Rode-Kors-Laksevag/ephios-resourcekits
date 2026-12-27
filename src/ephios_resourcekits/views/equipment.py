from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import ProtectedError, Q
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils.functional import cached_property
from django.utils.translation import gettext_lazy as _
from django.views.generic import DeleteView, DetailView, ListView, UpdateView

from ephios.extra.mixins import CustomPermissionRequiredMixin
from ephios_resourcekits.forms import EquipmentContentFormset, EquipmentForm
from ephios_resourcekits.models import Equipment, by_shelf


class EquipmentFilterForm(forms.Form):
    search = forms.CharField(
        required=False, widget=forms.TextInput(attrs={"placeholder": _("Search for…")})
    )

    def filter(self, queryset):
        if not self.is_valid():
            return queryset
        if search := self.cleaned_data.get("search"):
            queryset = queryset.filter(
                Q(title__icontains=search)
                | Q(location__name__icontains=search)
                | Q(contents__item__icontains=search)
            ).distinct()
        return queryset


class EquipmentListView(CustomPermissionRequiredMixin, ListView):
    permission_required = "resourcekits.view_equipment"
    # get_queryset returns a sorted list, which names no model to derive these from.
    template_name = "resourcekits/equipment_list.html"
    context_object_name = "equipment_list"

    @cached_property
    def filter_form(self):
        return EquipmentFilterForm(self.request.GET or None)

    def get_queryset(self):
        equipment = self.filter_form.filter(
            Equipment.objects.viewable_by(self.request.user).select_related("location")
        )
        # A number-aware sort, which SQLite and PostgreSQL would each spell differently.
        return by_shelf(equipment)

    def get_context_data(self, **kwargs):
        user = self.request.user
        kwargs["can_act"] = bool(self.object_list) and any(
            user.has_perm(f"resourcekits.{verb}_equipment") for verb in ("change", "delete")
        )
        kwargs["filter_form"] = self.filter_form
        return super().get_context_data(**kwargs)


class EquipmentUpdateView(CustomPermissionRequiredMixin, UpdateView):
    permission_required = "resourcekits.change_equipment"
    model = Equipment
    form_class = EquipmentForm
    success_url = reverse_lazy("resourcekits:equipment_list")

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    @cached_property
    def contents_formset(self):
        return EquipmentContentFormset(
            self.request.POST if self.request.method == "POST" else None, instance=self.object
        )

    def get_context_data(self, **kwargs):
        kwargs["contents"] = self.contents_formset
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        contents = self.contents_formset
        if not contents.is_valid():
            return self.form_invalid(form)
        try:
            with transaction.atomic():
                self.object = form.save()
                contents.instance = self.object
                contents.save()
        except ValidationError as error:
            form.add_error("amount", error)
            return self.form_invalid(form)
        return redirect(self.get_success_url())


class EquipmentCreateView(EquipmentUpdateView):
    permission_required = "resourcekits.add_equipment"

    def get_object(self, queryset=None):
        return None


class EquipmentDeleteView(CustomPermissionRequiredMixin, DeleteView):
    permission_required = "resourcekits.delete_equipment"
    model = Equipment
    success_url = reverse_lazy("resourcekits:equipment_list")
    protected_message = _(
        "This equipment is linked to bookings, history, a vehicle or a kit and cannot be deleted."
    )

    def form_valid(self, form):
        try:
            with transaction.atomic():
                return super().form_valid(form)
        except ProtectedError:
            if self.protected_message:
                form.add_error(None, self.protected_message)
            return self.form_invalid(form)


class EquipmentDetailView(CustomPermissionRequiredMixin, DetailView):
    permission_required = "resourcekits.view_equipment"
    accept_object_perms = False
    model = Equipment

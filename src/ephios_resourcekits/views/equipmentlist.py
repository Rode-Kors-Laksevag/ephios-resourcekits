from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import RedirectURLMixin
from django.db import transaction
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.translation import gettext_lazy as _
from django.views.generic import DetailView, ListView, UpdateView

from ephios.extra.mixins import CustomPermissionRequiredMixin
from ephios_resourcekits._compat import next_page_url
from ephios_resourcekits.forms import EquipmentListForm
from ephios_resourcekits.models import EquipmentList, shelf_order, use_current_names
from ephios_resourcekits.signals import packing_list_view
from ephios_resourcekits.views.equipment import EquipmentDeleteView


def posted_ids(data, name):
    # No real id has more than 10 digits; a longer one overflows the database or int().
    return [
        int(pk) for pk in data.getlist(name) if pk.isascii() and pk.isdecimal() and len(pk) <= 10
    ]


def packing_sections(items):
    use_current_names(item.contents for item in items)
    items = sorted(items, key=lambda item: shelf_order(item.equipment))
    return [
        {"title": title, "items": [item for item in items if item.required == required]}
        for required, title in EquipmentList.SECTIONS
    ]


class EquipmentListListView(LoginRequiredMixin, ListView):
    http_method_names = ["get"]

    def get_queryset(self):
        return EquipmentList.objects.viewable_by(self.request.user)

    def get_context_data(self, **kwargs):
        kwargs["back_url"] = next_page_url(self.request, "packing_back")
        return super().get_context_data(**kwargs)


def packing_lists(request, *args, **kwargs):
    """The packing lists, or the page a plugin shows in their place."""
    for __, view in packing_list_view.send(sender=None, request=request):
        if view is not None:
            return view(request, *args, **kwargs)
    return EquipmentListListView.as_view()(request, *args, **kwargs)


class EquipmentListDetailView(RedirectURLMixin, LoginRequiredMixin, DetailView):
    http_method_names = ["get"]
    context_object_name = "equipment_list"

    def get_queryset(self):
        return EquipmentList.objects.viewable_by(self.request.user)

    def get_context_data(self, **kwargs):
        items = list(self.object.items.select_related("equipment__location"))
        kwargs.update({
            "sections": packing_sections(items),
            "back_url": self.get_redirect_url() or reverse_lazy("resourcekits:equipmentlist_list"),
        })
        return super().get_context_data(**kwargs)


@method_decorator(transaction.atomic, name="dispatch")
class EquipmentListUpdateView(CustomPermissionRequiredMixin, UpdateView):
    permission_required = "resourcekits.change_equipment_list"
    model = EquipmentList
    form_class = EquipmentListForm
    success_url = reverse_lazy("resourcekits:equipmentlist_list")
    http_method_names = ["get", "post"]

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "user": self.request.user}

    def get_queryset(self):
        return EquipmentList.objects.viewable_by(self.request.user).select_for_update()


class EquipmentListCreateView(EquipmentListUpdateView):
    permission_required = "resourcekits.add_equipment_list"

    def get_object(self, queryset=None):
        return None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if ids := posted_ids(self.request.GET, "copy"):
            kwargs["instance"] = (
                EquipmentList.objects.viewable_by(self.request.user).filter(pk=ids[0]).first()
            )
        return kwargs

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.instance = EquipmentList()
        return form


class EquipmentListDeleteView(EquipmentDeleteView):
    permission_required = "resourcekits.delete_equipment_list"
    success_url = reverse_lazy("resourcekits:equipmentlist_list")
    protected_message = _(
        "This packing list is still referenced elsewhere. Remove that link before deleting it."
    )

    def get_queryset(self):
        return EquipmentList.objects.viewable_by(self.request.user)

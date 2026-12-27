from django.urls import path

from ephios_resourcekits.pdf import EquipmentListDetailPDFView
from ephios_resourcekits.views.equipment import (
    EquipmentCreateView,
    EquipmentDeleteView,
    EquipmentDetailView,
    EquipmentListView,
    EquipmentUpdateView,
)
from ephios_resourcekits.views.equipmentlist import (
    EquipmentListCreateView,
    EquipmentListDeleteView,
    EquipmentListDetailView,
    EquipmentListUpdateView,
    packing_lists,
)
from ephios_resourcekits.views.equipmentlocation import (
    EquipmentLocationDeleteView,
    EquipmentLocationSetUpdateView,
)

app_name = "resourcekits"
urlpatterns = [
    path("equipment/", EquipmentListView.as_view(), name="equipment_list"),
    path("equipment/add/", EquipmentCreateView.as_view(), name="equipment_add"),
    path("equipment/edit/<int:pk>/", EquipmentUpdateView.as_view(), name="equipment_edit"),
    path("equipment/delete/<int:pk>/", EquipmentDeleteView.as_view(), name="equipment_delete"),
    path(
        "equipment/locations/",
        EquipmentLocationSetUpdateView.as_view(),
        name="equipment_locations",
    ),
    path(
        "equipment/locations/<int:pk>/delete/",
        EquipmentLocationDeleteView.as_view(),
        name="equipment_location_delete",
    ),
    path("equipment/<int:pk>/", EquipmentDetailView.as_view(), name="equipment_detail"),
    path("packing-lists/", packing_lists, name="equipmentlist_list"),
    path("packing-lists/new/", EquipmentListCreateView.as_view(), name="equipmentlist_create"),
    path(
        "packing-lists/<int:pk>/edit/", EquipmentListUpdateView.as_view(), name="equipmentlist_edit"
    ),
    path(
        "packing-lists/<int:pk>/delete/",
        EquipmentListDeleteView.as_view(),
        name="equipmentlist_delete",
    ),
    path("packing-lists/<int:pk>/", EquipmentListDetailView.as_view(), name="equipmentlist_detail"),
    path(
        "packing-lists/<int:pk>/pdf/",
        EquipmentListDetailPDFView.as_view(),
        name="equipmentlist_detail_pdf",
    ),
]

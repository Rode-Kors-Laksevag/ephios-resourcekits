from django.utils.translation import gettext_lazy as _

from ephios.core.plugins import PluginConfig


class PluginApp(PluginConfig):
    name = "ephios_resourcekits"
    label = "resourcekits"

    class EphiosPluginMeta:
        name = _("Equipment and Packing Lists")
        author = "Laksevåg Røde Kors"
        description = _(
            "Manage equipment inventory, storage locations, maintenance plans, and packing lists."
        )

    def ready(self):
        from . import receivers  # noqa: F401

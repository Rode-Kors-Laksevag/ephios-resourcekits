from ephios.core.plugins import PluginSignal

packing_list_view = PluginSignal()
"""
This signal is sent out to replace the packing list page. Receivers will receive the ``request``
and should return a view function that renders it, or None.
"""

checked_out_amount = PluginSignal()
"""
This signal is sent out to ask how many pieces of a piece of equipment are checked out: off the
shelf, but still owned. Receivers will receive ``equipment`` and should return that number.
"""

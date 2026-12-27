# ephios-resourcekits

Standalone [ephios](https://github.com/ephios-dev/ephios) plugin for managing **equipment inventory**, **storage locations**, **maintenance plans**, and **packing lists** (with PDF export).

Works out of the box on pure stock `ephios >= 0.27` using only idiomatic stock ephios signals, templates, and widgets, with zero edits to `ephios.settings`, `ephios.urls`, or `INSTALLED_APPS`.

## Features

- **Equipment Inventory & Stock Tracking**
  - Track equipment pieces with natural shelf-order sorting (e.g. `A-1`, `A-2`, `A-10`, `B-1`), stock counts, optional minimum thresholds, and fixed-amount mode.
  - Concurrency-safe stock adjustments via `Equipment.add_amount()` with full `EquipmentLog` history.
  - Low-stock notifications (`EquipmentRestockNotification`) sent to users with `resourcekits.change_equipment`.
  - Track sub-items (`EquipmentContent`) inside each piece of equipment with optional quantities and expiry dates.
- **Storage Locations**
  - Manage storage locations (`EquipmentLocation`) in bulk with FontAwesome icon names and deletion protection when equipment is still stored at a location.
- **Maintenance Plans & Recurrence Schedules**
  - `MaintenancePlan` supports recurring maintenance schedules (`django-recurrence`) attached either to an `Equipment` item or to any external model via a `GenericForeignKey` (`target`), without requiring any other plugins to be installed.
  - Shared `repeats` module (`RepeatsField` using stock `django-recurrence`'s `RecurrenceWidget`) for calendar-accurate recurrence evaluation, validation, human-readable descriptions, and model change logging.
- **Packing Lists & PDF Export**
  - Organize equipment into **Required equipment** and **Consider bringing** sections with markdown descriptions (sanitized via ephios's `rich_text` filter) and per-list content amounts.
  - Copy existing packing lists, inspect model edit history, and export multi-page PDF packing lists via ReportLab (with XML-escaped user text).
- **Permissions & Plugin Extensibility**
  - Granular group permission fields (`equipment_view`, `equipment_change`, `packing_view`, `packing_change`) registered into ephios's group management UI.
  - Navbar links for Equipment and Packing Lists shown automatically based on user permissions.
  - Exposes `packing_list_view` and `checked_out_amount` plugin signals, and optionally integrates with companion plugins (such as document linking) when installed.

## Installation

Install the package into the same Python environment as `ephios`:

```bash
pip install ephios-resourcekits
```

Run migrations:

```bash
python -m ephios migrate
```

Then enable **Equipment and Packing Lists** in ephios under **Management → Settings → Plugins** (or include `ephios_resourcekits` in `general__enabled_plugins`), and grant the desired Equipment / Packing List permissions to your user groups.

## URLs

All routes are registered automatically under the `resourcekits` URL namespace:

- `/equipment/` — Equipment list (`resourcekits:equipment_list`)
- `/equipment/add/` — Add equipment (`resourcekits:equipment_add`)
- `/equipment/<pk>/` — Equipment detail & contents (`resourcekits:equipment_detail`)
- `/equipment/edit/<pk>/` — Edit equipment & contents (`resourcekits:equipment_edit`)
- `/equipment/delete/<pk>/` — Delete equipment (`resourcekits:equipment_delete`)
- `/equipment/locations/` — Manage storage locations (`resourcekits:equipment_locations`)
- `/equipment/locations/<pk>/delete/` — Delete storage location (`resourcekits:equipment_location_delete`)
- `/packing-lists/` — Packing lists overview (`resourcekits:equipmentlist_list`)
- `/packing-lists/new/` — Create (or `?copy=<pk>` copy) packing list (`resourcekits:equipmentlist_create`)
- `/packing-lists/<pk>/` — Packing list detail (`resourcekits:equipmentlist_detail`)
- `/packing-lists/<pk>/edit/` — Edit packing list (`resourcekits:equipmentlist_edit`)
- `/packing-lists/<pk>/delete/` — Delete packing list (`resourcekits:equipmentlist_delete`)
- `/packing-lists/<pk>/pdf/` — Download packing list PDF (`resourcekits:equipmentlist_detail_pdf`)

## Compatibility

- `ephios >= 0.27` (verified on pure stock `ephios == 0.27.1`)
- Python `>= 3.11`

## Development & Testing

```bash
uv pip install -e . pytest pytest-django
python -m ephios check
python -m ephios migrate
pytest
```

## License

MIT — see [LICENSE](LICENSE).

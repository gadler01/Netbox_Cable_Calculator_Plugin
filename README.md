# NetBox Cable Length Calculator Plugin

A NetBox 4.x plugin that works out cable lengths for datacenter moves from the
racks, devices and cables already in NetBox, and turns them into a bill of
materials (BOM) with stock sizes.

## Features

- **Floor plan editor** per location: rows, racks at their real width, row
  gaps, and fiber tray / ladder rack position (front, middle or rear).
- **Site view** with bridges between rows and locations (separate fiber and
  copper bridges) and fixed distances between locations.
- **Routing** over the floor plan: climb to the tray, run along the row,
  aisle crossings and bridges, then down into the other rack. Cable side
  (front or rear) comes from each device's mount face and role.
- **BOM** for a site or location, with stock sizes (fiber, DAC and AOC in
  metres; copper in feet), CSV export, and a warning for cables with no
  bridge route.
- **Save lengths to NetBox** on the cables themselves.
- **Racks with no floor plan** get estimated positions from their names
  (`A-10`, `014.001.007`, ...).
- Follows NetBox permissions, including constrained ones.

## Requirements

- NetBox 4.x (tested on 4.5)
- No Node.js on the NetBox host: the compiled frontend
  (`calculator.bundle.js`) is committed to the repo.

## Installation

These steps assume the standard NetBox layout (`/opt/netbox`, venv at
`/opt/netbox/venv`, service user `netbox`). Adjust paths if yours differ.

1. Clone a release tag (or `main`):
   ```bash
   sudo git clone -b v1.1.2 https://github.com/gadler01/Netbox_Cable_Calculator_Plugin.git /opt/netbox/netbox_cable_calc_repo
   ```

   Shortcut for steps 2 and 3: `sudo /opt/netbox/netbox_cable_calc_repo/install_plugin.sh`
   (optional arguments: venv path, NetBox service user). It then prints the
   remaining steps.

2. Install it into NetBox's venv as an **editable** install:
   ```bash
   sudo /opt/netbox/venv/bin/pip install -e /opt/netbox/netbox_cable_calc_repo --no-deps
   ```
   Floor plans and BOM caches are saved in the plugin's `layouts/` folder.
   With an editable install that folder stays in the clone, so upgrades
   don't delete it. A plain `pip install .` puts it in site-packages, where
   saves may fail and the next upgrade wipes it.

3. Let NetBox write to the layouts folder:
   ```bash
   sudo mkdir -p /opt/netbox/netbox_cable_calc_repo/netbox_cable_calc/layouts
   sudo chown -R netbox:netbox /opt/netbox/netbox_cable_calc_repo/netbox_cable_calc/layouts
   ```

4. Add the plugin to `/opt/netbox/netbox/netbox/configuration.py`
   (see [Configuration](#configuration) for every setting):
   ```python
   PLUGINS = [
       'netbox_cable_calc',
   ]
   PLUGINS_CONFIG = {
       'netbox_cable_calc': {
           'aisle_width': 48,
           'rack_depth': 36,
           'rack_spacing_default': 24,
           'port_depth': 4,
           'fiber_overhead': 18,
           'copper_overhead': 12,
           'fiber_bridge_length': 60,
           'copper_bridge_length': 60,
           'default_slack_pct': 10,
           'front_exit_roles': ['switch', 'router', 'firewall', 'load-balancer'],
           'rear_exit_roles': ['server', 'storage', 'pdu'],
           'default_exit_face': 'rear',
       },
   }
   ```
   The role lists use NetBox **role slugs**. Check them against your own
   device roles: a role in neither list falls back to `default_exit_face`.

5. Copy the static files as root, like NetBox's own `upgrade.sh` (without
   this the page loads blank):
   ```bash
   cd /opt/netbox/netbox && sudo /opt/netbox/venv/bin/python manage.py collectstatic --no-input
   ```

6. Keep the plugin through NetBox upgrades by adding this line to
   `/opt/netbox/local_requirements.txt`:
   ```
   -e /opt/netbox/netbox_cable_calc_repo
   ```

7. Restart NetBox:
   ```bash
   sudo systemctl restart netbox netbox-rq
   ```

8. Check: open `/plugins/cable-calc/` (also under the Plugins menu, and as a
   "Cable calculator" button on site, location and rack pages). The browser
   console should show `calculator.bundle.js?v=<N>` with the number from
   `netbox_cable_calc/templates/netbox_cable_calc/calculator.html`.

### Permissions

- Viewing follows NetBox view permissions on sites, locations, racks,
  devices and cables.
- Saving a floor plan needs **change rack** on a rack in that site or
  location.
- Saving lengths needs **change cable**; only cables the user may change are
  updated.

### Upgrading

```bash
cd /opt/netbox/netbox_cable_calc_repo && sudo git fetch --tags && sudo git checkout <new-tag>
cd /opt/netbox/netbox && sudo /opt/netbox/venv/bin/python manage.py collectstatic --no-input
sudo systemctl restart netbox netbox-rq
```

If the new version changes lengths, delete the `*_bom_cache.json` files in
the layouts folder (or press Recalculate on the BOM tab).

### Moving to another NetBox

Floor plan files are named by NetBox site and location ID
(`site_{id}.json`, `site_{id}_loc_{id}.json`). They only carry over to a
NetBox restored from the same database. On any other instance, lay the
floor plans out again.

## Configuration

All settings go in `PLUGINS_CONFIG['netbox_cable_calc']`. Lengths are in
inches.

| Setting | Default | Description |
|---|---|---|
| `aisle_width` | 60 | Gap between rows when a row has no gap of its own |
| `rack_depth` | 48 | Cabinet depth when NetBox has no outer depth for the rack |
| `rack_spacing_default` | 24 | Cabinet width when NetBox has no outer width for the rack |
| `outer_width_field` | none | Optional rack custom field holding the width (normally leave unset: NetBox's own outer width is used) |
| `outer_width_unit` | `mm` | Unit of `outer_width_field` |
| `port_depth` | 4 | Allowance at each port |
| `fiber_overhead` | 18 | Height of the fiber tray above the rack |
| `copper_overhead` | 12 | Height of the ladder rack above the rack |
| `fiber_bridge_length` | 36 | Bridge length when a bridge has no length set (fiber) |
| `copper_bridge_length` | 36 | Bridge length when a bridge has no length set (copper) |
| `default_slack_pct` | 10 | Slack added to every cable (fiber interface types get a further 5%) |
| `front_exit_roles` | `[]` | Role slugs cabled on the side they're mounted on |
| `rear_exit_roles` | `[]` | Role slugs cabled on the opposite side to their mount face |
| `default_exit_face` | `rear` | Roles in neither list: `rear` = opposite side, `front` = mount side |
| `mount_side_roles` | `['patch-panel']` | Role slugs always cabled on their mount side (wins over the lists above) |
| `tray_position` | `middle` | Default tray position over the cabinets: `front`, `middle` or `rear` |
| `fiber_tray_position` | `tray_position` | Default for the fiber tray |
| `copper_tray_position` | `tray_position` | Default for the ladder rack |

Each location's Floor plan tab can override the tray positions.

### How a few things are estimated

- A device with no mount face counts as front-mounted (shown as "side not
  set" in the BOM).
- A device in a device bay uses its parent's RU and face.
- A 0U device with no RU (e.g. a vertical PDU) counts as halfway up the
  rack; any other device with no RU counts as RU 1.

## BOM cache

BOMs are cached per site and location in `layouts/*_bom_cache.json`. Saving
a floor plan clears that site's cache. Changes to racks, devices or cables in
NetBox don't, so press Recalculate (or add `?recalculate=true`) after them.

## Frontend development

The UI (`ui/src/*.jsx`) is a React app built with webpack into
`netbox_cable_calc/static/netbox_cable_calc/calculator.bundle.js`, which is
what gets served. After changing anything under `ui/src`:

```bash
cd ui && npm install && npm run build
```

Then bump `?v=N` in `calculator.html` and commit the source, bundle and
template together. Requires Node.js 18+. `npm run dev` runs a watch build.

## License

MIT License, see LICENSE.

#!/bin/bash
# Installs netbox-cable-calc into an existing NetBox virtualenv as an
# editable install, so floor plans saved in the plugin's layouts/ folder
# stay in this clone and survive upgrades.
#
# Usage (run as root, from anywhere):
#   sudo ./install_plugin.sh [path-to-netbox-venv] [netbox-service-user]
#
# Defaults: /opt/netbox/venv and netbox. Clone first, e.g.:
#   sudo git clone -b v1.1.1 https://github.com/gadler01/Netbox_Cable_Calculator_Plugin.git /opt/netbox/netbox_cable_calc_repo
#   sudo /opt/netbox/netbox_cable_calc_repo/install_plugin.sh
set -euo pipefail

VENV="${1:-/opt/netbox/venv}"
NB_USER="${2:-netbox}"
PIP="$VENV/bin/pip"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAYOUTS="$REPO/netbox_cable_calc/layouts"

if [ ! -x "$PIP" ]; then
    echo "error: no pip found at $PIP" >&2
    echo "usage: $0 [path-to-netbox-venv] [netbox-service-user]" >&2
    exit 1
fi

if [ ! -f "$REPO/netbox_cable_calc/static/netbox_cable_calc/calculator.bundle.js" ]; then
    echo "error: calculator.bundle.js is missing." >&2
    echo "  If you edited ui/src, rebuild it first: cd ui && npm install && npm run build" >&2
    exit 1
fi

echo "=== Installing netbox-cable-calc (editable) from $REPO into $VENV ==="
"$PIP" install -e "$REPO" --no-deps

echo
echo "=== Making $LAYOUTS writable by $NB_USER ==="
mkdir -p "$LAYOUTS"
if [ "$(id -u)" -eq 0 ] && id "$NB_USER" >/dev/null 2>&1; then
    chown -R "$NB_USER:$NB_USER" "$LAYOUTS"
    echo "done"
else
    echo "skipped (not root, or no user '$NB_USER'). Run:"
    echo "  sudo chown -R $NB_USER:$NB_USER $LAYOUTS"
fi

echo
"$PIP" show netbox-cable-calc

cat <<EOF

Next steps (see README.md for every setting):

1. Add to /opt/netbox/netbox/netbox/configuration.py:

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

   The role lists use NetBox role slugs; match them to your device roles.

2. Copy the static files (the page loads blank without this):
   cd /opt/netbox/netbox && sudo -u $NB_USER $VENV/bin/python manage.py collectstatic --no-input

3. Keep the plugin through NetBox upgrades: add this line to
   /opt/netbox/local_requirements.txt
   -e $REPO

4. Restart NetBox:
   sudo systemctl restart netbox netbox-rq
EOF

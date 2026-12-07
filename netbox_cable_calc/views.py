import glob
import math
import os
import re
import json
from decimal import Decimal

from django.shortcuts import render
from django.contrib.auth.mixins import LoginRequiredMixin
from django.views import View
from django.http import JsonResponse, Http404
from dcim.models import Rack, Device, Interface, Site, Location

MM_TO_IN = 1 / 25.4
U_HEIGHT  = 1.75

LAYOUT_DIR = os.path.join(os.path.dirname(__file__), "layouts")


# ── JSON encoder ──────────────────────────────────────────────────────────────

class _Encoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, Decimal):
            return float(obj)
        return super().default(obj)

def _dumps(obj):
    return json.dumps(obj, cls=_Encoder)


# ── interface / cable type maps ───────────────────────────────────────────────

IFACE_MAP = {
    "1000base-t":     ("cat6",  "RJ45",    1.0),
    "2.5gbase-t":     ("cat6a", "RJ45",    1.0),
    "5gbase-t":       ("cat6a", "RJ45",    1.0),
    "10gbase-t":      ("cat6a", "RJ45",    1.0),
    "10gbase-cx4":    ("dac",   "CX4",     0.0),
    "10gbase-cr":     ("dac",   "SFP+",    0.0),
    "25gbase-cr":     ("dac",   "SFP28",   0.0),
    "40gbase-cr4":    ("dac",   "QSFP+",   0.0),
    "100gbase-cr4":   ("dac",   "QSFP28",  0.0),
    "400gbase-cr4":   ("dac",   "QSFP-DD", 0.0),
    "10gbase-sr":     ("om3",   "LC",      1.05),
    "25gbase-sr":     ("om4",   "LC",      1.05),
    "40gbase-sr4":    ("om4",   "MPO-12",  1.05),
    "100gbase-sr4":   ("om4",   "MPO-12",  1.05),
    "400gbase-sr8":   ("om4",   "MPO-16",  1.05),
    "1000base-lx":    ("os2",   "LC",      1.05),
    "10gbase-lr":     ("os2",   "LC",      1.05),
    "10gbase-er":     ("os2",   "LC",      1.05),
    "25gbase-lr":     ("os2",   "LC",      1.05),
    "40gbase-lr4":    ("os2",   "LC",      1.05),
    "100gbase-lr4":   ("os2",   "LC",      1.05),
    "400gbase-lr8":   ("os2",   "LC",      1.05),
    "10gbase-sr-aoc": ("aoc",   "SFP+",    0.0),
    "25gbase-sr-aoc": ("aoc",   "SFP28",   0.0),
    "100gbase-sr-aoc":("aoc",   "QSFP28",  0.0),
}

CABLE_TYPE_MAP = {
    "cat3": ("cat6", "RJ45"), "cat5": ("cat6", "RJ45"),
    "cat5e": ("cat6", "RJ45"), "cat6": ("cat6", "RJ45"),
    "cat6a": ("cat6a", "RJ45"), "cat7": ("cat6a", "RJ45"),
    "cat7a": ("cat6a", "RJ45"), "cat8": ("cat6a", "RJ45"),
    "dac-active": ("dac", "SFP+"), "dac-passive": ("dac", "SFP+"),
    "smf": ("os2", "LC"), "smf-os1": ("os2", "LC"), "smf-os2": ("os2", "LC"),
    "mmf": ("om3", "LC"), "mmf-om1": ("om3", "LC"), "mmf-om2": ("om3", "LC"),
    "mmf-om3": ("om3", "LC"), "mmf-om4": ("om4", "LC"), "mmf-om5": ("om4", "LC"),
    "aoc": ("aoc", "SFP+"),
}

PORT_CONNECTOR_MAP = {
    "8p8c": "RJ45", "lc": "LC", "lc-apc": "LC-APC",
    "mpo": "MPO", "mpo-12": "MPO-12", "mpo-16": "MPO-16", "mpo-24": "MPO-24",
    "sc": "SC", "sc-apc": "SC-APC", "st": "ST", "fc": "FC",
    "sfp+": "SFP+", "sfp28": "SFP28", "qsfp+": "QSFP+",
    "qsfp28": "QSFP28", "qsfp-dd": "QSFP-DD",
}

MEDIA_STD = {
    "cat6":  [1, 1.5, 2, 3, 5, 7, 10, 15, 20, 25, 30],
    "cat6a": [1, 1.5, 2, 3, 5, 7, 10, 15, 20, 25, 30],
    "om3":   [1, 2, 3, 5, 7, 10, 15, 20, 30, 50],
    "om4":   [1, 2, 3, 5, 7, 10, 15, 20, 30, 50],
    "os2":   [1, 2, 3, 5, 7, 10, 15, 20, 30, 50, 100],
    "dac":   [0.5, 1, 1.5, 2, 3, 5, 7, 10],
    "aoc":   [1, 2, 3, 5, 7, 10, 15, 20, 30],
}

# Fiber, DAC and AOC are sold in metres, copper in feet (same as MEDIA in
# the browser Calculator).
MEDIA_UNIT = {"om3": "m", "om4": "m", "os2": "m", "dac": "m", "aoc": "m"}
FT_TO_M = 0.3048


def _std_len(ft, media):
    """
    Stock size for a cable of `ft` feet, in the media's own unit, using the
    same rule as stdLen in the browser Calculator: the smallest listed size
    that fits, else round up to the next whole unit.
    Returns (stock, unit, stock_ft); stock_ft is the same length in feet.
    """
    lengths = MEDIA_STD.get(media, MEDIA_STD["cat6"])
    unit = MEDIA_UNIT.get(media, "ft")
    val = ft * FT_TO_M if unit == "m" else ft
    stock = next((l for l in lengths if l >= val), None)
    if stock is None:
        stock = math.ceil(val)
    stock_ft = round(stock / FT_TO_M, 2) if unit == "m" else stock
    return stock, unit, stock_ft


def _stock_fields(with_slack_ft, media):
    stock, unit, stock_ft = _std_len(with_slack_ft, media)
    return {"stock": stock, "unit": unit, "stock_ft": stock_ft}


# ── rack helpers ──────────────────────────────────────────────────────────────

def _rack_width_in(rack, cfg):
    field   = cfg.get("outer_width_field")
    unit    = cfg.get("outer_width_unit", "mm")
    default = float(cfg.get("rack_spacing_default", 24))
    if field:
        val = rack.custom_field_data.get(field)
        if val:
            try:
                val = float(val)
                return val * MM_TO_IN if unit == "mm" else val
            except (TypeError, ValueError):
                pass
    # NetBox's outer width is the cabinet's real footprint, which is what sets
    # the spacing of side-by-side racks. rack.width is only the rail width
    # (19 or 23 in), far narrower than the cabinet, so it isn't used.
    if rack.outer_width:
        w = float(rack.outer_width)
        return w * MM_TO_IN if rack.outer_unit == "mm" else w
    return default

def _rack_depth_in(rack, cfg):
    """Rack outer depth in inches from NetBox (mm or in), else the
    configured rack_depth (48 in if unset)."""
    if getattr(rack, "outer_depth", None):
        d = float(rack.outer_depth)
        return d * MM_TO_IN if rack.outer_unit == "mm" else d
    return float(cfg.get("rack_depth") or 48)


# Where the overhead tray sits over a cabinet, front (0) to rear (1).
TRAY_POSITION = {"front": 0.0, "middle": 0.5, "rear": 1.0}


def _mounted_device(dev):
    """
    The device that actually sits in the rack: `dev` itself, or for a child
    device in a device bay (e.g. a 0U fiber cassette in a panel chassis),
    the parent it's installed in, walking up nested bays. NetBox gives
    child devices no RU or face of their own; they take the parent's.
    """
    seen = set()
    cur = dev
    while cur.position is None and cur.pk not in seen:
        seen.add(cur.pk)
        bay = getattr(cur, "parent_bay", None)
        if bay is None:
            break
        cur = bay.device
    return cur


def _device_ru(dev):
    """
    RU used for the climb to the tray. A 0U device with no parent bay (e.g. a
    vertical PDU, which NetBox can't give a position) counts as halfway up
    its rack. Any other device with no position still counts as RU 1.
    """
    mounted = _mounted_device(dev)
    if mounted.position is not None:
        return mounted.position
    dt = getattr(mounted, "device_type", None)
    if dt is not None and not dt.u_height and mounted.rack is not None:
        return max(1, int(mounted.rack.u_height or 42) // 2)
    return 1


def _cable_side(dev, cfg):
    """
    Which side of the rack a device's cables are on: (side, face_assumed).
    Patch panels (mount_side_roles) and front-exit roles are cabled on the
    side they're mounted on; every other role (servers, storage, ...) has
    its ports on its back, so it's cabled on the opposite side. A device
    with no face set counts as front-mounted (face_assumed=True).
    """
    cfg = cfg or {}
    mounted = _mounted_device(dev)  # a child device uses its parent's face
    face = mounted.face or "front"
    role = dev.role.slug if getattr(dev, "role", None) else ""
    # Config keys can be present but None (views copy a fixed key list).
    if role in (cfg.get("mount_side_roles") or ["patch-panel"]) or role in (cfg.get("front_exit_roles") or []):
        exit_side = "front"
    elif role in (cfg.get("rear_exit_roles") or []):
        exit_side = "rear"
    else:
        exit_side = cfg.get("default_exit_face") or "rear"
    side = face if exit_side == "front" else ("rear" if face == "front" else "front")
    return side, not mounted.face


def _default_tray(cfg, is_fiber):
    """Plugin default for where the fiber tray / ladder rack runs over a
    cabinet: fiber_tray_position / copper_tray_position, else
    tray_position, else middle."""
    key = "fiber_tray_position" if is_fiber else "copper_tray_position"
    pos = cfg.get(key) or cfg.get("tray_position") or "middle"
    return pos if pos in TRAY_POSITION else "middle"


def _location_trays(site_id, location_id):
    """Tray positions saved in a location's floor plan file
    (layout.trayPositions = {"fiber": ..., "copper": ...}); only valid ones."""
    if not site_id or not location_id:
        return {}
    layout, _ = _load_layout_file(site_id, location_id)
    tp = (layout or {}).get("trayPositions") or {}
    return {k: v for k, v in tp.items() if k in ("fiber", "copper") and v in TRAY_POSITION}


def _depth_to_tray(side, depth_in, position):
    """Front-to-back run from the cable's side of the rack to the tray at
    `position` (front / middle / rear)."""
    tray = TRAY_POSITION.get(position, 0.5)
    return abs((1.0 if side == "rear" else 0.0) - tray) * depth_in


def _parse_rack_name(name):
    """
    Guess (row, position) from a rack name: the last number is the position
    and everything before it is the row. "001.002" -> ("1", 2),
    "A-10" -> ("A", 10), "R01.03" -> ("R01", 3), "014.001.007" ->
    ("014.001", 7), "C4.02.30" -> ("C4.02", 30). A name that doesn't end in a
    number gives (None, None).
    """
    m = re.match(r"^(.*?)(\d+)$", name.strip())
    if not m:
        return None, None
    row = m.group(1).rstrip(" .,-_/").strip().upper()
    if row.isdigit():
        row = str(int(row))
    return row, int(m.group(2))


def _estimate_offsets(entries):
    """
    Give racks with no floor plan position an estimated x (center_offset,
    inches) instead of 0. Within each location and guessed row, racks sit
    side by side at their real width in position order. A row of two or more
    racks is counted from position 1, so the same number lines up across
    rows (A-10 faces B-10); a lone rack's number says little ("CAB 007 S42"),
    so it starts at the beginning of the row.
    A missing number leaves a gap one rack wide (those cabinets usually
    exist but aren't in NetBox). Racks whose name has no number are lined up by name
    within their location. Browser routing (routeCable) reads this value.
    """
    groups = {}
    for e in entries:
        groups.setdefault((e["location_id"], e["row"]), []).append(e)
    for (_, row), racks in groups.items():
        numbered = row is not None
        racks.sort(key=lambda e: ((e["pos"] or 0) if numbered else 0, e["name"]))
        widths = sorted(e["width_in"] for e in racks)
        gap_w = widths[len(widths) // 2]
        edge = 0.0
        prev = (0 if len(racks) > 1 else racks[0]["pos"] or 0) if numbered else None
        for e in racks:
            if numbered and e["pos"] > prev + 1:
                edge += (e["pos"] - prev - 1) * gap_w
            e["center_offset"] = round(edge + e["width_in"] / 2, 2)
            e["position_estimated"] = True
            edge += e["width_in"]
            if numbered:
                prev = max(prev, e["pos"])

def _load_layout_file(site_id, location_id=None):
    """Load one saved floorplan file. Returns (layout_dict_or_None, bridges_list)."""
    path = _layout_path(site_id, location_id)
    if not os.path.exists(path):
        return None, []
    try:
        with open(path, 'r') as f:
            data = json.load(f)
        return (data.get('layout') or None), (data.get('bridges') or [])
    except Exception:
        return None, []


def _namespace_layout(scope, layout, bridges):
    """
    Row ids (e.g. "row-?", the default bucket for racks whose name didn't
    parse into a row) are only unique within the one file they were saved
    in - every location, and the site-level file itself, can independently
    produce a row literally called "row-?". Merging those as-is collides:
    two different rows share one id, which drops one of them from a
    React list keyed by row id, and silently corrupts the row-index lookup
    _build_rack_index uses for cross-aisle distance.

    Prefixes every row id - and everything that references one
    (rackPositions[*].rowId, bridge rowIdA/rowIdB) - with a scope tag so
    ids from different files can never collide once merged. Idempotent:
    an id that already carries any scope prefix ("site:..." or
    "loc126:...") is left alone. Raw row ids ("row-?", "row-<ts>") never
    contain ":", and site-level bridges are saved with the namespaced id of
    the location row they point at, so re-prefixing those with "site:"
    would make them point at a row that doesn't exist.
    """
    def ns(row_id):
        if row_id is None or ":" in str(row_id):
            return row_id
        return f"{scope}:{row_id}"

    rows = [{**row, 'id': ns(row.get('id'))} for row in (layout or {}).get('rows', [])]
    rack_positions = {
        rack_id: {**pos, 'rowId': ns(pos.get('rowId'))}
        for rack_id, pos in (layout or {}).get('rackPositions', {}).items()
    }
    ns_bridges = [
        {**b, 'rowIdA': ns(b.get('rowIdA')), 'rowIdB': ns(b.get('rowIdB'))}
        for b in (bridges or [])
    ]
    return rows, rack_positions, ns_bridges


def _load_scoped_layout(site_id, location_id, user=None):
    """
    Rows/rackPositions are saved per location, but a site-wide BOM (and the
    site-wide floor plan view) needs all of them merged - plus the
    site-level bridges that connect rows across locations - so
    cross-location cables can be resolved.

    When merging (location_id is None), each row is tagged with the
    locationId/locationName it came from (None/None for rows that live in
    the site-level file itself) so a consumer can tell a same-location row
    apart from another location's, and by extension tell a same-location
    bridge apart from a genuine cross-location one. Row ids are namespaced
    per source file (see _namespace_layout) so same-named rows from
    different locations don't collide once merged.

    With a user, only locations that user may view are merged in (for the
    floor plan shown to them). Without one, every location is merged (for
    routing, which must see the whole site).

    Returns (rows_list, rack_positions_dict, bridges_list).
    """
    if location_id:
        layout, bridges = _load_layout_file(site_id, location_id)
        return (layout or {}).get('rows', []), (layout or {}).get('rackPositions', {}), bridges

    rows, rack_positions, bridges_by_id = [], {}, {}

    site_layout, site_bridges = _load_layout_file(site_id, None)
    ns_rows, ns_positions, ns_bridges = _namespace_layout("site", site_layout, site_bridges)
    for row in ns_rows:
        rows.append({**row, 'locationId': None, 'locationName': None})
    rack_positions.update(ns_positions)
    for b in ns_bridges:
        bridges_by_id[b.get('id') or id(b)] = b

    locations = Location.objects.restrict(user, "view") if user else Location.objects.all()
    for loc in locations.filter(site_id=site_id).order_by('name'):
        loc_layout, loc_bridges = _load_layout_file(site_id, loc.id)
        ns_rows, ns_positions, ns_bridges = _namespace_layout(f"loc{loc.id}", loc_layout, loc_bridges)
        for row in ns_rows:
            rows.append({**row, 'locationId': loc.id, 'locationName': loc.name})
        rack_positions.update(ns_positions)
        for b in ns_bridges:
            bridges_by_id[b.get('id') or id(b)] = b

    return rows, rack_positions, list(bridges_by_id.values())


def _build_bridge_graph(bridges, rack_index=None):
    """
    Edges are (neighbor, length_in, x_in, rows_crossed, extra). Real
    floorplan bridges have rows_crossed=None and extra = the x where the
    cable leaves the bridge in the far row (the bridge's xB at the rowIdB
    end, or x when it has none). Estimated edges have extra = the aisle
    distance between the two rows (the first row's aisleAfter), or None to
    use rows_crossed * the configured aisle width. If rack_index is given, consecutive rows within
    the same location are also linked by an estimated edge (x=None,
    rows_crossed=row_index gap) unless a real bridge already joins them, so
    a cable can cross a same-location aisle to reach a row that has a
    floorplan bridge (e.g. S14 Row 2 -> Row 1 -> bridge -> S15 Row 1)
    instead of skipping the bridge entirely.
    """
    graph = {}
    linked = set()
    for b in bridges:
        row_a, row_b = b.get('rowIdA'), b.get('rowIdB')
        if not row_a or not row_b:
            continue
        # A bridge with no lengthIn uses the cable's configured bridge length
        # (None here, resolved in _bridge_path/_calc_length).
        raw_len = b.get('lengthIn')
        length = None if raw_len in (None, "") else float(raw_len or 0)
        x = float(b.get('x', 0) or 0)
        raw_xb = b.get('xB')
        x_b = x if raw_xb in (None, "") else float(raw_xb or 0)
        graph.setdefault(row_a, []).append((row_b, length, x, None, x_b))
        graph.setdefault(row_b, []).append((row_a, length, x_b, None, x))
        linked.add(frozenset((row_a, row_b)))

    rows_by_loc = {}
    for r in (rack_index or {}).values():
        if r.get("resolved") and r.get("row") is not None:
            rows_by_loc.setdefault(r.get("location_id"), {})[r["row"]] = (r["row_index"], r.get("aisle_after"))
    for rows in rows_by_loc.values():
        ordered = sorted(rows.items(), key=lambda kv: kv[1][0])
        for (row_a, (idx_a, aisle_a)), (row_b, (idx_b, _)) in zip(ordered, ordered[1:]):
            if frozenset((row_a, row_b)) in linked:
                continue
            gap = idx_b - idx_a
            graph.setdefault(row_a, []).append((row_b, None, None, gap, aisle_a))
            graph.setdefault(row_b, []).append((row_a, None, None, gap, aisle_a))
    # Equal-length routes go to the lowest-x bridge, as before.
    for edges in graph.values():
        edges.sort(key=lambda e: (e[3] is not None, e[2] if e[2] is not None else 0.0))
    return graph


def _aisle_in(crossed, aisle, row_spacing):
    """Aisle travel for an estimated crossing: the row's own aisleAfter when
    the floor plan sets one, else rows crossed * the configured aisle width."""
    return float(aisle) if aisle is not None else crossed * row_spacing


def _location_links(site_id):
    """Per-location-pair distances from the site-level file
    (layout.locationLinks). Returns {frozenset((loc_a, loc_b)): inches}.
    Used only for cables between two locations that no bridge route joins."""
    if not site_id:
        return {}
    layout, _ = _load_layout_file(site_id, None)
    out = {}
    for link in (layout or {}).get('locationLinks', []) or []:
        try:
            a, b = int(link.get('locA')), int(link.get('locB'))
            d = float(link.get('distanceIn'))
        except (TypeError, ValueError):
            continue
        if a != b and d >= 0:
            out[frozenset((a, b))] = d
    return out


def _bridge_path(graph, row_a, row_b, row_spacing=0.0, bridge_len=0.0):
    """
    Dijkstra shortest path. Real bridges weigh their lengthIn; estimated
    same-location edges weigh the aisle (the row's aisleAfter, else
    rows_crossed * row_spacing) plus rows_crossed * bridge_len.
    Returns a list of (length, x_in, rows_crossed, extra) edges, or None.
    """
    if row_a not in graph or row_b not in graph:
        return None
    import heapq
    seen = set()
    counter = 0  # tie-breaker so heapq never compares paths
    heap = [(0.0, counter, row_a, [])]
    while heap:
        dist, _, node, path = heapq.heappop(heap)
        if node in seen:
            continue
        seen.add(node)
        if node == row_b:
            return path
        for neighbor, length, x, crossed, extra in graph.get(node, []):
            if neighbor in seen:
                continue
            if crossed is None:
                weight = length if length is not None else bridge_len
            else:
                weight = _aisle_in(crossed, extra, row_spacing) + crossed * bridge_len
            counter += 1
            heapq.heappush(heap, (dist + weight, counter, neighbor, path + [(length, x, crossed, extra)]))
    return None


def _build_rack_index(cfg, site_id=None, location_id=None, user=None):
    """
    Build rack index with layout data if available. Returns (index_dict, bridges_list).
    With a user, only racks (and floor plan locations) that user may view are
    included. Leave user out when routing cables, which needs every rack.
    """
    racks = Rack.objects.restrict(user, "view") if user else Rack.objects.all()
    qs = racks.select_related("site", "location")
    if site_id:
        qs = qs.filter(site_id=site_id)
    if location_id:
        qs = qs.filter(location_id=location_id)

    rows, rack_positions, bridges = [], {}, []
    if site_id:
        rows, rack_positions, bridges = _load_scoped_layout(site_id, location_id, user)
    row_index_by_id = {row_def.get('id'): idx for idx, row_def in enumerate(rows)}
    aisle_by_id = {}
    for row_def in rows:
        try:
            aisle_by_id[row_def.get('id')] = float(row_def['aisleAfter'])
        except (KeyError, TypeError, ValueError):
            aisle_by_id[row_def.get('id')] = None

    trays_by_loc = {}  # location_id -> saved tray positions

    rack_list = []
    unresolved = []  # racks with no floorplan entry — row comes from name-guessing
    for rack in qs:
        width_in = _rack_width_in(rack, cfg)

        row = None
        pos = 0
        center_offset = 0.0
        row_index = 0

        rack_pos = rack_positions.get(str(rack.pk))
        if rack_pos:
            row_id = rack_pos.get('rowId')
            pos = rack_pos.get('x', 0)
            if row_id in row_index_by_id:
                row = row_id
                row_index = row_index_by_id[row_id]
                center_offset = float(pos)

        # A rack is placed by the floor plan only when its row still exists.
        from_plan = row is not None
        # Fallback to parsing rack name
        if row is None:
            parsed_row, parsed_pos = _parse_rack_name(rack.name)
            row = parsed_row
            pos = parsed_pos if parsed_pos else 0

        entry = {
            "id": rack.pk, "name": rack.name,
            "u_height": rack.u_height, "width_in": width_in,
            "depth_in": round(_rack_depth_in(rack, cfg), 2),
            # Saved per location (None = plugin default), see _location_trays.
            "tray_fiber": None, "tray_copper": None,
            "row": row, "pos": pos,
            "resolved": from_plan,
            "site_id": rack.site_id,
            "site_name": rack.site.name if rack.site else "",
            "location_id": rack.location_id,
            "location_name": rack.location.name if rack.location else "",
            "center_offset": center_offset, "row_index": row_index,
            "aisle_after": aisle_by_id.get(row) if from_plan else None,
            "position_estimated": False,
        }
        if rack.location_id not in trays_by_loc:
            trays_by_loc[rack.location_id] = _location_trays(rack.site_id, rack.location_id)
        entry["tray_fiber"] = trays_by_loc[rack.location_id].get("fiber")
        entry["tray_copper"] = trays_by_loc[rack.location_id].get("copper")
        rack_list.append(entry)
        if not from_plan:
            unresolved.append(entry)

    # Racks outside the saved floorplan still need distinct row_index values
    # per distinct guessed row, otherwise cross-row distance silently drops to 0.
    base_index = len(rows)
    distinct_labels = sorted({e["row"] for e in unresolved if e["row"] is not None})
    label_index = {label: base_index + i for i, label in enumerate(distinct_labels)}
    for e in unresolved:
        if e["row"] in label_index:
            e["row_index"] = label_index[e["row"]]
    _estimate_offsets(unresolved)

    return {r["id"]: r for r in rack_list}, bridges


def _build_rack_data(cfg, site_id=None, location_id=None, user=None):
    rack_index, _ = _build_rack_index(cfg, site_id, location_id, user)
    return list(rack_index.values())

def _build_device_data(cfg=None, site_id=None, location_id=None, user=None):
    devices = Device.objects.restrict(user, "view") if user else Device.objects.all()
    qs = (devices
          .select_related("rack", "rack__site", "rack__location", "device_type")
          .filter(rack__isnull=False)
          .order_by("rack__name", "position"))
    if site_id:
        # Match on device.site_id OR rack.site_id to catch devices
        # that inherit site from their rack
        from django.db.models import Q
        qs = qs.filter(
            Q(site_id=site_id) | Q(rack__site_id=site_id)
        )
    if location_id:
        qs = qs.filter(rack__location_id=location_id)
    result = []
    for dev in qs:
        iface = Interface.objects.filter(device=dev).exclude(type="virtual").first()
        role_slug = dev.role.slug if dev.role else ""
        side, assumed = _cable_side(dev, cfg)
        result.append({
            "id": dev.pk, "name": dev.name or f"device-{dev.pk}",
            "rack_id": dev.rack_id, "rack_name": dev.rack.name if dev.rack else "",
            "position": _device_ru(dev), "face": _mounted_device(dev).face or "front",
            "cable_side": side, "face_assumed": assumed,
            "role": role_slug,
            "iface_type": iface.type if iface else "1000base-t",
        })
    return result

def _build_site_tree(user):
    """Sites and locations for the pickers, limited to what the user may view."""
    sites = []
    viewable_locations = Location.objects.restrict(user, "view")
    for site in Site.objects.restrict(user, "view").order_by("name"):
        locations = list(
            viewable_locations.filter(site=site).order_by("name").values("id", "name", "level")
        )
        for loc in locations:
            loc["label"] = ("— " * loc["level"]) + loc["name"]
        sites.append({"id": site.pk, "name": site.name, "locations": locations})
    return sites


# ── cable length calculator ───────────────────────────────────────────────────

def _calc_length(src, dst, rack_index, cfg, bridge_graphs=None, location_links=None):
    row_spacing = float(cfg.get("aisle_width", 60))
    rack_depth  = float(cfg.get("rack_depth", 48))
    port_depth  = float(cfg.get("port_depth", 4))
    slack_pct   = float(cfg.get("default_slack_pct", 10))

    # Pick overhead height and bridge length based on media type
    fiber_media = {"om3","om4","os2","aoc"}
    media_key   = src.get("iface_type","") if src.get("iface_type","") in IFACE_MAP else ""
    if media_key in IFACE_MAP:
        cable_media = IFACE_MAP[media_key][0]
    elif src.get("cable_type","") in CABLE_TYPE_MAP:
        cable_media = CABLE_TYPE_MAP[src.get("cable_type","")][0]
    else:
        cable_media = "cat6"

    is_fiber   = cable_media in fiber_media
    overhead   = float(cfg.get("fiber_overhead",  18) if is_fiber else cfg.get("copper_overhead", 12))
    bridge_len = float(cfg.get("fiber_bridge_length", 36) if is_fiber else cfg.get("copper_bridge_length", 36))

    src_rack = rack_index.get(src["rack_id"], {})
    dst_rack = rack_index.get(dst["rack_id"], {})
    src_rack_u = float(src_rack.get("u_height", src.get("rackU", 42)))
    dst_rack_u = float(dst_rack.get("u_height", dst.get("rackU", 42)))

    def ru_from_top(pos, rack_u):
        return (rack_u - float(pos)) * U_HEIGHT

    # Same rack — cable runs inside rack only
    if src["rack_id"] and dst["rack_id"] and src["rack_id"] == dst["rack_id"]:
        vert = abs((float(src["ru"]) - 1) * U_HEIGHT - (float(dst["ru"]) - 1) * U_HEIGHT)
        # Port depth: if both same face (both front or both rear), just port extensions
        # If different faces (front to rear), must traverse rack depth
        if src["face"] == dst["face"]:
            # Both front or both rear - minimal depth
            depth_component = port_depth + port_depth
        else:
            # One front, one rear - traverse this rack's depth
            depth_component = float(src_rack.get("depth_in", rack_depth)) + port_depth + port_depth
        raw_in = vert + depth_component
        raw_ft = raw_in / 12
        iface_key  = src.get("iface_type", "")
        cable_type = src.get("cable_type", "")
        if iface_key in IFACE_MAP:
            media, connector, slack_mult = IFACE_MAP[iface_key]
        elif cable_type in CABLE_TYPE_MAP:
            media, connector = CABLE_TYPE_MAP[cable_type]
            slack_mult = 0.0 if media in ("dac","aoc") else (1.05 if media in ("om3","om4","os2") else 1.0)
        else:
            media, connector, slack_mult = "cat6", "RJ45", 1.0
        port_type = src.get("port_type","") or dst.get("port_type","") or ""
        if port_type in PORT_CONNECTOR_MAP:
            connector = PORT_CONNECTOR_MAP[port_type]
        eff_slack = 0 if slack_mult == 0 else slack_pct * slack_mult
        with_slack = raw_ft * (1 + eff_slack / 100)
        return {
            "raw_ft": round(raw_ft, 2), "with_slack": round(with_slack, 2),
            **_stock_fields(with_slack, media),
            "media": media, "connector": connector,
            "cross_aisle": False, "fixed": slack_mult == 0,
            "same_rack": True, "missing_bridge": False,
            "breakdown": {"in_rack_vertical": round(vert, 2), "port_depth": round(depth_component, 2)},
        }

    # Different racks — route via overhead tray
    # Front and rear exits both run straight up from the device to the top
    # of the rack, then up to the overhead tray.
    src_pe = port_depth;  src_v = ru_from_top(src["ru"], src_rack_u) + overhead
    dst_pe = port_depth;  dst_v = ru_from_top(dst["ru"], dst_rack_u) + overhead
    # Front-to-back from the cable's side of each rack to the tray
    # (tray_position: over the middle by default, so half the depth).
    # Each location sets where its fiber tray and ladder rack run (front /
    # middle / rear of the cabinets); else the plugin default.
    tray_key = "tray_fiber" if is_fiber else "tray_copper"
    src_tray = src_rack.get(tray_key) or _default_tray(cfg, is_fiber)
    dst_tray = dst_rack.get(tray_key) or _default_tray(cfg, is_fiber)
    src_d = _depth_to_tray(src.get("face"), float(src_rack.get("depth_in", rack_depth)), src_tray)
    dst_d = _depth_to_tray(dst.get("face"), float(dst_rack.get("depth_in", rack_depth)), dst_tray)

    cross_aisle = src_rack.get("row") != dst_rack.get("row")
    # Fiber cables only use fiber bridges and copper only copper (bridges
    # with no pathType carry both). routeCable in ui/src/floorplan.js is a
    # port of this routing; keep the two in step (e2e/check.js compares them).
    bridge_graph = (bridge_graphs or {}).get("fiber" if is_fiber else "copper")
    path = _bridge_path(bridge_graph, src_rack.get("row"), dst_rack.get("row"), row_spacing, bridge_len) \
        if (cross_aisle and bridge_graph) else None

    if path:
        # Walk the path: real bridges move the cable to the bridge's x and
        # add its measured lengthIn; estimated same-location crossings go
        # straight across at the current x.
        cur_x = float(src_rack.get("center_offset", 0))
        horiz = row_travel = bridge_total = 0.0
        real = estimated = False
        for length, x, crossed, extra in path:
            if crossed is None:
                # Enter the bridge at its x in this row, leave at its x in
                # the far row (extra).
                horiz += abs(x - cur_x)
                cur_x = extra
                bridge_total += length if length is not None else bridge_len
                real = True
            else:
                row_travel += _aisle_in(crossed, extra, row_spacing)
                bridge_total += crossed * bridge_len
                estimated = True
        horiz += abs(float(dst_rack.get("center_offset", 0)) - cur_x)
        bridge_source = ("floorplan+estimated" if estimated else "floorplan") if real else "estimated"
    else:
        loc_a, loc_b = src_rack.get("location_id"), dst_rack.get("location_id")
        link = (location_links or {}).get(frozenset((loc_a, loc_b))) \
            if (cross_aisle and loc_a and loc_b and loc_a != loc_b) else None
        if link is not None:
            # No bridge route between the two locations: use the distance
            # set for that pair of locations as the whole run between racks.
            horiz = row_travel = 0.0
            bridge_total = link
            bridge_source = "location distance"
        else:
            horiz = abs(float(dst_rack.get("center_offset", 0)) - float(src_rack.get("center_offset", 0)))
            rows_crossed = abs(src_rack.get("row_index", 0) - dst_rack.get("row_index", 0))
            row_travel   = rows_crossed * row_spacing if cross_aisle else 0
            bridge_total = rows_crossed * bridge_len  if cross_aisle else 0
            bridge_source = "estimated" if cross_aisle else "n/a"

    raw_in = src_v + dst_v + src_d + dst_d + horiz + row_travel + bridge_total + src_pe + dst_pe
    raw_ft = raw_in / 12

    iface_key  = src.get("iface_type", "")
    cable_type = src.get("cable_type", "")
    if iface_key in IFACE_MAP:
        media, connector, slack_mult = IFACE_MAP[iface_key]
    elif cable_type in CABLE_TYPE_MAP:
        media, connector = CABLE_TYPE_MAP[cable_type]
        slack_mult = 0.0 if media in ("dac","aoc") else (1.05 if media in ("om3","om4","os2") else 1.0)
    else:
        media, connector, slack_mult = "cat6", "RJ45", 1.0

    port_type = src.get("port_type","") or dst.get("port_type","") or ""
    if port_type in PORT_CONNECTOR_MAP:
        connector = PORT_CONNECTOR_MAP[port_type]

    eff_slack  = 0 if slack_mult == 0 else slack_pct * slack_mult
    with_slack = raw_ft * (1 + eff_slack / 100)

    return {
        "raw_ft": round(raw_ft, 2), "with_slack": round(with_slack, 2), **_stock_fields(with_slack, media),
        "media": media, "connector": connector, "cross_aisle": cross_aisle,
        "fixed": slack_mult == 0, "same_rack": False,
        # Crosses rows but no floorplan route (bridges of this cable's type,
        # or same-location aisles) connects them, so the length is a rough
        # estimate that leaves out any real bridge run.
        "missing_bridge": bool(cross_aisle and not path and bridge_source != "location distance"),
        "breakdown": {
            "src_vertical": round(src_v, 2), "dst_vertical": round(dst_v, 2),
            "src_depth": round(src_d, 2), "dst_depth": round(dst_d, 2),
            "src_tray": src_tray, "dst_tray": dst_tray,
            "horizontal": round(horiz, 2), "row_travel": round(row_travel, 2),
            "bridge": round(bridge_total, 2), "port_depth": round(src_pe + dst_pe, 2),
            "bridge_source": bridge_source,
        },
    }


# ── cable termination helpers ─────────────────────────────────────────────────

def _endpoint_info_from_obj(obj, cfg=None):
    if obj is None:
        return None
    dev = getattr(obj, "device", None)
    if dev is None or dev.rack is None:
        return None

    # Side of the rack the cable is on: mount face plus role (_cable_side).
    exit_face, face_assumed = _cable_side(dev, cfg)

    iface_type = getattr(obj, "type", "1000base-t") or "1000base-t"
    iface_name = getattr(obj, "name", "") or ""
    port_type  = getattr(obj, "type", "") or ""
    return {
        "device_id":   dev.pk,
        "device_name": dev.name or f"device-{dev.pk}",
        "rack_id":     dev.rack_id,
        "rack_name":   dev.rack.name if dev.rack else "",
        "ru":          float(_device_ru(dev)),
        "rackU":       float(dev.rack.u_height) if dev.rack else 42.0,
        "face":        exit_face,
        "face_assumed": face_assumed,
        "iface_type":  iface_type,
        "iface_name":  iface_name,
        "port_type":   port_type,
    }

def _build_cable_bom(cfg, site_id=None, location_id=None):
    from dcim.models import CableTermination
    # Route with the whole site's floor plan even for a single location, so
    # a cable to another location still sees that location's racks and the
    # site-level bridges. location_id only narrows which cables are listed.
    rack_index, bridges = _build_rack_index(cfg, site_id, None if site_id else location_id)
    bridge_graphs = {
        kind: _build_bridge_graph([b for b in bridges if not b.get("pathType") or b.get("pathType") == kind], rack_index)
        for kind in ("fiber", "copper")
    }
    location_links = _location_links(site_id)

    from django.db.models import Q
    dev_qs = Device.objects.filter(rack__isnull=False)
    if site_id:
        dev_qs = dev_qs.filter(
            Q(site_id=site_id) | Q(rack__site_id=site_id)
        )
    if location_id:
        dev_qs = dev_qs.filter(rack__location_id=location_id)
    scoped_device_ids = set(dev_qs.values_list("id", flat=True))

    # Get cable IDs that involve at least one scoped device
    # by querying CableTermination filtered by content type + object_id
    from django.contrib.contenttypes.models import ContentType
    from dcim.models import Interface, FrontPort, RearPort, ConsolePort, ConsoleServerPort, PowerPort, PowerOutlet

    # Get content types for device component models
    device_component_cts = ContentType.objects.get_for_models(
        Interface, FrontPort, RearPort, ConsolePort, ConsoleServerPort, PowerPort, PowerOutlet
    ).values()
    ct_ids = [ct.pk for ct in device_component_cts]

    # Find terminations where the object belongs to a scoped device
    # We do this by finding cables that have at least one termination
    # on a device in our scoped set
    from django.db.models import Q
    scoped_cable_ids = set(
        CableTermination.objects
        .filter(termination_type_id__in=ct_ids)
        .filter(termination_id__in=list(scoped_device_ids))
        .values_list("cable_id", flat=True)
    )

    # Also try matching via Interface/FrontPort etc. on scoped devices
    # Get all component IDs for scoped devices
    scoped_component_ids = set()
    for model in [Interface, FrontPort, RearPort, ConsolePort, ConsoleServerPort, PowerPort, PowerOutlet]:
        ids = model.objects.filter(device_id__in=scoped_device_ids).values_list("id", flat=True)
        scoped_component_ids.update(ids)

    scoped_cable_ids2 = set(
        CableTermination.objects
        .filter(termination_type_id__in=ct_ids,
                termination_id__in=scoped_component_ids)
        .values_list("cable_id", flat=True)
    )
    all_scoped_cable_ids = scoped_cable_ids | scoped_cable_ids2

    terms = (CableTermination.objects
             .filter(cable_id__in=all_scoped_cable_ids)
             .select_related("cable")
             .prefetch_related("termination")
             .order_by("cable_id", "cable_end"))

    cable_ends = {}
    for t in terms:
        cid = t.cable_id
        if cid not in cable_ends:
            cable_ends[cid] = {"A": [], "B": [], "cable": t.cable}
        try:
            obj = t.termination
        except Exception:
            continue
        cable_ends[cid][t.cable_end].append(obj)

    rows = []
    for cid, data in cable_ends.items():
        a_objs = data["A"]; b_objs = data["B"]; cable = data["cable"]
        if not a_objs or not b_objs:
            continue
        src_info = _endpoint_info_from_obj(a_objs[0], cfg)
        dst_info = _endpoint_info_from_obj(b_objs[0], cfg)
        if src_info is None or dst_info is None:
            continue
        if (src_info["device_id"] not in scoped_device_ids and
                dst_info["device_id"] not in scoped_device_ids):
            continue
        try:
            src_with_cable = {**src_info, "cable_type": cable.type or ""}
            result = _calc_length(src_with_cable, dst_info, rack_index, cfg, bridge_graphs, location_links)
        except Exception as e:
            result = {
                "raw_ft": 0, "with_slack": 0, "stock": 0, "unit": "ft", "stock_ft": 0,
                "media": "unknown", "connector": "unknown",
                "cross_aisle": False, "fixed": False, "same_rack": False,
                "missing_bridge": False, "error": str(e), "breakdown": {},
            }
        rows.append({
            "cable_id": cable.pk, "cable_label": cable.label or f"Cable {cable.pk}",
            "cable_type": cable.type or "",
            "cable_color": cable.color or "",
            "src_device": src_info["device_name"], "src_iface": src_info["iface_name"],
            "src_rack": src_info["rack_name"], "src_ru": src_info["ru"], "src_face": src_info["face"], "src_face_assumed": bool(src_info.get("face_assumed")),
            "dst_device": dst_info["device_name"], "dst_iface": dst_info["iface_name"],
            "dst_rack": dst_info["rack_name"], "dst_ru": dst_info["ru"], "dst_face": dst_info["face"], "dst_face_assumed": bool(dst_info.get("face_assumed")),
            "iface_type": src_info["iface_type"],
            **result,
        })
    return rows


# ── layout persistence ────────────────────────────────────────────────────────


def _bom_cache_path(site_id, location_id=None):
    os.makedirs(LAYOUT_DIR, exist_ok=True)
    key = f"site_{site_id}"
    if location_id:
        key += f"_loc_{location_id}"
    return os.path.join(LAYOUT_DIR, f"{key}_bom_cache.json")

def _clear_bom_cache(site_id):
    """
    Delete every cached BOM for a site. A location's floorplan feeds the
    site-wide BOM, and the site file's bridges feed cross-location routing,
    so any layout save for the site can change any of its cached BOMs.
    """
    for path in glob.glob(os.path.join(LAYOUT_DIR, f"site_{site_id}_bom_cache.json")) + \
                glob.glob(os.path.join(LAYOUT_DIR, f"site_{site_id}_loc_*_bom_cache.json")):
        try:
            os.remove(path)
        except OSError:
            pass

def _layout_path(site_id, location_id=None):
    os.makedirs(LAYOUT_DIR, exist_ok=True)
    key = f"site_{site_id}"
    if location_id:
        key += f"_loc_{location_id}"
    return os.path.join(LAYOUT_DIR, f"{key}.json")


# ── views ─────────────────────────────────────────────────────────────────────

def _scope_allowed(user, site_id, location_id=None):
    """
    The user may view the requested site, and the location (which must be in
    that site). Treated like NetBox does: a scope they can't view is "not found".
    """
    if site_id and not Site.objects.restrict(user, "view").filter(pk=site_id).exists():
        return False
    if location_id:
        locs = Location.objects.restrict(user, "view").filter(pk=location_id)
        if site_id:
            locs = locs.filter(site_id=site_id)
        if not locs.exists():
            return False
    return True


_SCOPE_NOT_FOUND = {"error": "Site or location not found"}


def _visible_bom_rows(user, rows):
    """
    BOM lengths are routed with the whole site (and cached that way for every
    user), but each user only sees the cables NetBox lets them view.
    """
    from dcim.models import Cable
    ids = [r["cable_id"] for r in rows]
    visible = set(Cable.objects.restrict(user, "view").filter(pk__in=ids).values_list("pk", flat=True))
    return [r for r in rows if r["cable_id"] in visible]


class CalculatorView(LoginRequiredMixin, View):
    template_name = "netbox_cable_calc/calculator.html"

    def get(self, request):
        from django.conf import settings
        plugin_cfg = settings.PLUGINS_CONFIG.get("netbox_cable_calc", {})
        
        try:
            site_id     = int(request.GET.get("site_id") or 0) or None
            location_id = int(request.GET.get("location_id") or 0) or None
        except (ValueError, TypeError):
            raise Http404("Invalid site_id or location_id")
        if not _scope_allowed(request.user, site_id, location_id):
            raise Http404("Site or location not found")

        # Handle recalculate request by deleting cache
        if request.GET.get("recalculate") == "true" and site_id:
            try:
                cache_path = _bom_cache_path(site_id, location_id)
                if os.path.exists(cache_path):
                    os.remove(cache_path)
            except Exception:
                pass  # Ignore errors

        cfg = {k: plugin_cfg.get(k) for k in [
            "outer_width_field", "outer_width_unit", "rack_spacing_default",
            "fiber_overhead", "fiber_bridge_length",
            "copper_overhead", "copper_bridge_length",
            "aisle_width", "rack_depth", "port_depth", "default_slack_pct",
            "front_exit_roles", "rear_exit_roles", "default_exit_face",
            "mount_side_roles", "tray_position", "fiber_tray_position", "copper_tray_position",
        ]}

        user = request.user
        return render(request, self.template_name, {
            "rack_data_json":       _dumps(_build_rack_data(cfg, site_id, location_id, user)),
            "device_data_json":     _dumps(_build_device_data(cfg, site_id, location_id, user)),
            "plugin_cfg_json":      _dumps(cfg),
            "site_tree_json":       _dumps(_build_site_tree(user)),
            "selected_site_id":     site_id,
            "selected_location_id": location_id,
        })


def _can_edit_layout(user, site_id, location_id=None):
    """
    A floorplan positions racks, so saving one needs NetBox's own "change
    rack" permission on at least one rack in that site (and location, if
    given). Uses the user's object permissions, so constrained permissions
    (e.g. only some sites) are honored.
    """
    qs = Rack.objects.restrict(user, "change").filter(site_id=site_id)
    if location_id:
        qs = qs.filter(location_id=location_id)
    return qs.exists()


class LayoutApiView(LoginRequiredMixin, View):
    def get(self, request):
        site_id     = request.GET.get("site_id")
        location_id = request.GET.get("location_id")
        
        if not site_id:
            return JsonResponse({"layout": None, "bridges": []})
        
        try:
            site_id = int(site_id)
            location_id = int(location_id) if location_id else None
        except (ValueError, TypeError):
            return JsonResponse({"error": "Invalid site_id or location_id"}, status=400)

        if not _scope_allowed(request.user, site_id, location_id):
            return JsonResponse(_SCOPE_NOT_FOUND, status=404)

        try:
            rows, rack_positions, bridges = _load_scoped_layout(site_id, location_id, request.user)
            layout = {"rows": rows, "rackPositions": rack_positions}
            if not location_id:
                site_layout, _ = _load_layout_file(site_id, None)
                layout["locationLinks"] = (site_layout or {}).get("locationLinks", [])
            return JsonResponse({"layout": layout, "bridges": bridges})
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

    def post(self, request):
        site_id     = request.GET.get("site_id")
        location_id = request.GET.get("location_id")
        
        if not site_id:
            return JsonResponse({"error": "site_id required"}, status=400)
        
        try:
            site_id = int(site_id)
            location_id = int(location_id) if location_id else None
        except (ValueError, TypeError):
            return JsonResponse({"error": "Invalid site_id or location_id"}, status=400)

        if not _can_edit_layout(request.user, site_id, location_id):
            return JsonResponse({"error": "You need permission to change racks in this site/location to save its floor plan."}, status=403)

        try:
            body = json.loads(request.body)
            path = _layout_path(site_id, location_id)
            with open(path, "w") as f:
                json.dump({"layout": body.get("layout", {}), "bridges": body.get("bridges", [])}, f, indent=2)
            _clear_bom_cache(site_id)
            return JsonResponse({"saved": True})
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)


class BomApiView(LoginRequiredMixin, View):
    def get(self, request):
        from django.conf import settings
        plugin_cfg = settings.PLUGINS_CONFIG.get("netbox_cable_calc", {})
        cfg = {k: plugin_cfg.get(k) for k in [
            "outer_width_field", "outer_width_unit", "rack_spacing_default",
            "fiber_overhead", "fiber_bridge_length",
            "copper_overhead", "copper_bridge_length",
            "aisle_width", "rack_depth", "port_depth", "default_slack_pct",
            "front_exit_roles", "rear_exit_roles", "default_exit_face",
            "mount_side_roles", "tray_position", "fiber_tray_position", "copper_tray_position",
        ]}
        
        site_id     = request.GET.get("site_id") or None
        location_id = request.GET.get("location_id") or None
        recalculate = request.GET.get("recalculate") == "true"

        try:
            if site_id:     site_id     = int(site_id)
            if location_id: location_id = int(location_id)
        except (ValueError, TypeError):
            return JsonResponse({"error": "Invalid site_id or location_id"}, status=400)
        if not _scope_allowed(request.user, site_id, location_id):
            return JsonResponse(_SCOPE_NOT_FOUND, status=404)

        # Check cache unless recalculate requested
        if not recalculate and site_id:
            cache_path = _bom_cache_path(site_id, location_id)
            if os.path.exists(cache_path):
                try:
                    with open(cache_path, 'r') as f:
                        cached = json.load(f)
                    cables = _visible_bom_rows(request.user, cached.get("cables", []))
                    return JsonResponse({
                        "cables": cables,
                        "count": len(cables),
                        "cached": True,
                        "cache_time": cached.get("timestamp")
                    })
                except Exception as e:
                    pass  # Fall through to recalculation
        
        # Calculate BOM
        rows = _build_cable_bom(cfg, site_id, location_id)
        
        # Save to cache
        if site_id:
            cache_path = _bom_cache_path(site_id, location_id)
            try:
                import datetime
                cache_data = {
                    "cables": rows,
                    "count": len(rows),
                    "timestamp": datetime.datetime.now().isoformat()
                }
                with open(cache_path, 'w') as f:
                    json.dump(cache_data, f, cls=_Encoder)
            except Exception as e:
                pass  # Don't fail if cache write fails
        
        cables = _visible_bom_rows(request.user, rows)
        return JsonResponse({"cables": cables, "count": len(cables), "cached": False})
    def post(self, request):
        from dcim.models import Cable
        # Only cables the user may change in NetBox (object permissions,
        # including any constraints) can have their length saved.
        if not request.user.has_perm("dcim.change_cable"):
            return JsonResponse({"error": "You need permission to change cables to save lengths to NetBox."}, status=403)
        allowed = Cable.objects.restrict(request.user, "change")
        try:
            body    = json.loads(request.body)
            updates = body.get("lengths", {})
            updated = 0; errors = []
            for cable_id_str, value in updates.items():
                try:
                    # {"length": n, "unit": "ft" or "m"}, or a plain number of feet
                    if isinstance(value, dict):
                        length, unit = float(value.get("length")), value.get("unit", "ft")
                    else:
                        length, unit = float(value), "ft"
                    if unit not in ("ft", "m"):
                        raise ValueError(f"unsupported unit {unit!r}")
                    cable = allowed.get(pk=int(cable_id_str))
                    cable.length = length
                    cable.length_unit = unit
                    cable.save()
                    updated += 1
                except Cable.DoesNotExist:
                    errors.append(f"Cable {cable_id_str} not found or not permitted")
                except Exception as e:
                    errors.append(f"Cable {cable_id_str}: {e}")
            return JsonResponse({"updated": updated, "errors": errors})
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=400)


class RacksApiView(LoginRequiredMixin, View):
    def get(self, request):
        from django.conf import settings
        plugin_cfg = settings.PLUGINS_CONFIG.get("netbox_cable_calc", {})
        cfg = {k: plugin_cfg.get(k) for k in [
            "outer_width_field", "outer_width_unit", "rack_spacing_default",
        ]}

        site_id = request.GET.get("site_id") or None
        location_id = request.GET.get("location_id") or None

        try:
            if site_id:
                site_id = int(site_id)
            if location_id:
                location_id = int(location_id)
        except (ValueError, TypeError):
            return JsonResponse({"error": "Invalid site_id or location_id"}, status=400)
        if not _scope_allowed(request.user, site_id, location_id):
            return JsonResponse(_SCOPE_NOT_FOUND, status=404)

        try:
            racks = _build_rack_data(cfg, site_id, location_id, request.user)
            return JsonResponse({"racks": racks})
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)


class DevicesApiView(LoginRequiredMixin, View):
    def get(self, request):
        from django.conf import settings
        plugin_cfg = settings.PLUGINS_CONFIG.get("netbox_cable_calc", {})
        cfg = {k: plugin_cfg.get(k) for k in [
            "front_exit_roles", "rear_exit_roles", "default_exit_face",
            "mount_side_roles", "tray_position", "fiber_tray_position", "copper_tray_position",
        ]}

        site_id = request.GET.get("site_id") or None
        location_id = request.GET.get("location_id") or None

        try:
            if site_id:
                site_id = int(site_id)
            if location_id:
                location_id = int(location_id)
        except (ValueError, TypeError):
            return JsonResponse({"error": "Invalid site_id or location_id"}, status=400)
        if not _scope_allowed(request.user, site_id, location_id):
            return JsonResponse(_SCOPE_NOT_FOUND, status=404)

        try:
            devices = _build_device_data(cfg, site_id, location_id, request.user)
            return JsonResponse({"devices": devices})
        except Exception as e:
            return JsonResponse({"error": str(e)}, status=500)

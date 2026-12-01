"""Declarative auto-draw: one JSON/YAML blueprint becomes a placed, routed schematic.

A blueprint names devices and nets, never coordinates. The engine imports each
device from the library installed on this machine, chooses an orientation and a
grid position, wires every net with the conservative orthogonal router, adds
terminals and wire labels, saves a real ``.pdsprj`` and reports the saved
connectivity separately from the drawing quality.

What it can and cannot do:

* Any device that this installation can import can be placed, whatever its pin
  count. Device graphics come from the device definition; no symbol redraw.
* It is a grid placer and a Manhattan router, not a schematic artist. Nets are
  wired pin to pin in reading order, so a six-part drawing is readable while a
  fifty-part drawing may need manual cleanup of route channels.
* ``verify`` compares saved physical nets with the requested nets. A saved file
  with matching nets is not a simulation result; nothing here runs Proteus.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

UNITS_PER_MM = 100000
SCHEMA = "fish-proteus.blueprint.v1"
REF_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*[0-9][A-Z0-9_]*$")
ENDPOINT_PATTERN = re.compile(r"^([A-Z][A-Z0-9_]*[0-9][A-Z0-9_]*)[.]([A-Za-z0-9_+~$/\-]+(?:\[\d+\.\.\d+\])?)$")
TERMINAL_KINDS = ("bus", "label", "input", "output", "bidir", "power", "ground")
DEFAULT_GAP_MM = 12.7
DEFAULT_ROW_MM = 254.0


class BlueprintError(ValueError):
    """A blueprint or an installed device that cannot be drawn as requested."""


def _need(condition, message):
    if not condition:
        raise BlueprintError(message)


def _ascii(text, label, limit=254):
    _need(isinstance(text, str) and 0 < len(text) <= limit and all(32 <= ord(c) < 127 for c in text),
          f"{label} must be 1..{limit} printable ASCII characters")
    return text


def _number(value, label, *, positive=False):
    _need(type(value) in (int, float), f"{label} must be a number")
    _need(not positive or value > 0, f"{label} must be greater than zero")
    return float(value)


def mm_to_native(value):
    """Convert millimetres to Proteus native integers (100000 units = 1 mm)."""
    return int(round(_number(value, "coordinate") * UNITS_PER_MM))


def native_to_mm(value):
    return round(value / UNITS_PER_MM, 4)


def load_blueprint(path):
    """Read a JSON blueprint, or YAML when PyYAML is installed."""
    source = Path(path)
    text = source.read_text(encoding="utf-8-sig")
    if source.suffix.lower() in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError:  # pragma: no cover - depends on the caller's environment
            raise BlueprintError("YAML blueprints need PyYAML; use JSON or install the [dsh] extra") from None
        return yaml.safe_load(text)
    return json.loads(text)


def normalize_blueprint(spec):
    """Validate a blueprint and fill defaults; unknown keys are rejected."""
    _need(isinstance(spec, dict), "Blueprint must be a JSON/YAML object")
    allowed = {"schema", "title", "notes", "devices", "nets", "power", "layout", "graphics", "bus_spines", "connectors", "grid_routes", "grid_mm", "paper_mm"}
    unknown = set(spec) - allowed
    _need(not unknown, f"Unknown blueprint keys: {sorted(unknown)}")
    _need(spec.get("schema", SCHEMA) == SCHEMA, f"Unsupported blueprint schema: {spec.get('schema')!r}")
    title = _ascii(spec.get("title") or "Blueprint", "title", 128)
    layout_spec = spec.get("layout") or {}
    _need(isinstance(layout_spec, dict) and
          set(layout_spec) <= {"gap_mm", "row_mm", "origin_mm", "auto_orient", "routing"},
          "layout accepts gap_mm, row_mm, origin_mm, auto_orient and routing")
    layout = {"gap_mm": _number(layout_spec.get("gap_mm", DEFAULT_GAP_MM), "layout.gap_mm", positive=True),
              "row_mm": _number(layout_spec.get("row_mm", DEFAULT_ROW_MM), "layout.row_mm", positive=True),
              "auto_orient": bool(layout_spec.get("auto_orient", True)),
              "routing": layout_spec.get("routing", "auto")}
    _need(layout["routing"] in ("auto", "backend"), "layout.routing is auto or backend")
    origin = layout_spec.get("origin_mm", [0, 0])
    _need(isinstance(origin, (list, tuple)) and len(origin) == 2,
          "layout.origin_mm must be a pair of millimetres")
    layout["origin_mm"] = (_number(origin[0], "layout.origin_mm[0]"), _number(origin[1], "layout.origin_mm[1]"))

    devices, seen_refs, seen_devices = [], set(), {}
    _need(isinstance(spec.get("devices"), list) and spec["devices"], "Blueprint needs at least one device")
    for index, item in enumerate(spec["devices"]):
        _need(isinstance(item, dict), f"devices[{index}] must be an object")
        allowed_device = {"ref", "device", "value", "library", "rotation", "mirror_x", "mirror_y",
                          "properties", "donor", "position_mm", "label_mm"}
        extra = set(item) - allowed_device
        _need(not extra, f"devices[{index}] has unknown keys: {sorted(extra)}")
        ref = item.get("ref")
        _need(isinstance(ref, str) and REF_PATTERN.match(ref) and len(ref) <= 63,
              f"devices[{index}].ref must look like R1/U2/LED3")
        _need(ref not in seen_refs, f"Duplicate reference: {ref}")
        seen_refs.add(ref)
        device = _ascii(item.get("device"), f"devices[{index}].device", 63)
        source = (item.get("library"), item.get("donor"))
        if device in seen_devices:
            _need(seen_devices[device] == source,
                  f"{device} is requested from two different sources; one device name imports once per drawing")
        seen_devices[device] = source
        value = item.get("value", device)
        _ascii(value, f"devices[{index}].value", 254)
        rotation = item.get("rotation", 0)
        _need(type(rotation) is int and rotation % 90 == 0, f"devices[{index}].rotation must be a multiple of 90")
        position = item.get("position_mm")
        _need(position is None or (isinstance(position, (list, tuple)) and len(position) == 2),
              f"devices[{index}].position_mm must be [x_mm, y_mm]")
        properties = item.get("properties") or {}
        _need(isinstance(properties, dict) and all(isinstance(key, str) for key in properties),
              f"devices[{index}].properties must be an object")
        devices.append({"ref": ref, "device": device, "value": value,
                        "library": item.get("library"), "donor": item.get("donor"),
                        "rotation": rotation % 360,
                        "explicit_rotation": "rotation" in item,
                        "label_mm":item.get("label_mm",{}), "position_mm": (None if item.get("position_mm") is None else
                                        (_number(item["position_mm"][0], f"devices[{index}].position_mm[0]"),
                                         _number(item["position_mm"][1], f"devices[{index}].position_mm[1]"))),
                        "mirror_x": bool(item.get("mirror_x", False)),
                        "mirror_y": bool(item.get("mirror_y", False)),
                        "properties": {key: (None if value is None else str(value))
                                       for key, value in properties.items()}})

    owner, nets, seen_names, seen_terminals = {}, [], set(), set()
    _need(isinstance(spec.get("nets"), list), "Blueprint needs a nets list (may be empty)")
    for index, item in enumerate(spec["nets"]):
        _need(isinstance(item, dict), f"nets[{index}] must be an object")
        extra = set(item) - {"name", "pins", "terminal", "label", "terminal_each", "style", "points_mm"}
        _need(not extra, f"nets[{index}] has unknown keys: {sorted(extra)}")
        name = _ascii(item.get("name"), f"nets[{index}].name", 63)
        _need(name not in seen_names, f"Duplicate net name: {name}")
        seen_names.add(name)
        pins = item.get("pins")
        _need(isinstance(pins, list) and pins, f"nets[{index}].pins must be a non-empty list")
        endpoints = []
        for pin in pins:
            _need(isinstance(pin, str) and ENDPOINT_PATTERN.match(pin),
                  f"nets[{index}] endpoint must be REF.PIN: {pin!r}")
            ref = ENDPOINT_PATTERN.match(pin).group(1)
            _need(ref in seen_refs, f"net {name} references undeclared device {ref}")
            _need(pin not in owner, f"{pin} appears in net {owner.get(pin)} and net {name}; one pin joins one net")
            owner[pin] = name
            endpoints.append(pin)
        _need(len(set(endpoints)) == len(endpoints), f"net {name} repeats a pin")
        terminal = item.get("terminal")
        if terminal is not None:
            _need(isinstance(terminal, dict) and set(terminal) <= {"kind", "name"},
                  f"nets[{index}].terminal accepts kind and name")
            kind = terminal.get("kind", "label")
            _need(kind in TERMINAL_KINDS, f"Unknown terminal kind: {kind!r}")
            terminal = {"kind": kind, "name": _ascii(terminal.get("name", name), f"nets[{index}].terminal.name", 63)}
            _need(terminal["name"] not in seen_terminals,
                  f"net {name}: terminal name {terminal['name']} is already used by another net; "
                  f"same-named terminals merge into one net")
            seen_terminals.add(terminal["name"])
        label = item.get("label", False)
        _need(isinstance(label, bool), f"nets[{index}].label must be true or false")
        points = item.get("points_mm")
        if points is not None:
            _need(isinstance(points, list) and len(points) >= 2 and
                  all(isinstance(point, (list, tuple)) and len(point) == 2 for point in points),
                  f"nets[{index}].points_mm must be a list of [x_mm, y_mm] pairs")
            _need(len(endpoints) == 2, f"net {name}: points_mm is only supported for a two-pin net")
            points = [(mm_to_native(point[0]), mm_to_native(point[1])) for point in points]
        style = item.get("style", "auto")
        _need(style in ("auto", "wires", "label_islands", "terminals"), f"Unknown net style: {style!r}")
        terminal_each = item.get("terminal_each")
        if terminal_each is None:
            # Power and ground nets read best as one symbol per pin, never as a
            # long wire that the junction router cannot honour.
            terminal_each = bool(terminal and terminal["kind"] in ("power", "ground") and len(endpoints) > 1)
        _need(isinstance(terminal_each, bool), f"nets[{index}].terminal_each must be true or false")
        _need(not terminal_each or terminal is not None, f"net {name} sets terminal_each without a terminal")
        nets.append({"name": name, "pins": endpoints, "terminal": terminal, "label": label,
                     "style": style, "terminal_each": terminal_each, "points_mm": points})

    power = spec.get("power") or {}
    _need(isinstance(power, dict) and set(power) <= {"rails", "bindings"},
          "power accepts rails and bindings")
    rails = power.get("rails") or {}
    _need(isinstance(rails, dict), "power.rails must be an object")
    cleaned_rails = {}
    for name, value in rails.items():
        _ascii(name, "power rail name", 63)
        if isinstance(value, dict):
            _need(set(value) <= {"voltage", "flags"}, "power rail accepts voltage and flags")
            cleaned_rails[name] = {"voltage": _number(value.get("voltage"), f"rail {name} voltage"),
                                   "flags": value.get("flags", "POWER")}
        else:
            cleaned_rails[name] = {"voltage": _number(value, f"rail {name} voltage"), "flags": "POWER"}
    bindings = power.get("bindings") or {}
    _need(isinstance(bindings, dict), "power.bindings must be an object")
    for name, rail in bindings.items():
        _ascii(name, "power binding name", 63)
        _need(rail in cleaned_rails, f"power binding {name} targets unknown rail {rail}")

    return {"schema": SCHEMA, "title": title, "notes": spec.get("notes", ""),
            "devices": devices, "nets": nets, "layout": layout, "graphics": spec.get("graphics", []), "bus_spines": spec.get("bus_spines", []), "connectors":spec.get("connectors",{}), "grid_routes":spec.get("grid_routes",[]), "grid_mm":spec.get("grid_mm"), "paper_mm":spec.get("paper_mm"),
            "power": {"rails": cleaned_rails, "bindings": dict(bindings)}}


def order_devices(spec):
    """Breadth-first order over shared nets so connected parts land next to each other."""
    refs = [device["ref"] for device in spec["devices"]]
    adjacency = {ref: [] for ref in refs}
    for net in spec["nets"]:
        members = [pin.split(".", 1)[0] for pin in net["pins"]]
        for first in members:
            for second in members:
                if first != second and second not in adjacency[first]:
                    adjacency[first].append(second)
    ordered, queue, pending = [], [refs[0]], set(refs)
    while pending:
        if not queue:
            queue = [next(ref for ref in refs if ref in pending)]
        ref = queue.pop(0)
        if ref not in pending:
            continue
        pending.discard(ref)
        ordered.append(ref)
        queue.extend(neighbour for neighbour in adjacency[ref] if neighbour in pending)
    return ordered


def plan_order(spec, geometry, *, anchor=None):
    """Put parts that hang off the anchor's left pins on its left, the rest on its right.

    A chip in the middle keeps most of its nets short; the breadth-first order
    alone can send a left-side pin's partner to the far right of the row. The
    most specific shared net (fewest pins) decides the side, because a shared
    ground or supply pin says little about which way a part belongs.
    """
    base = order_devices(spec)
    anchor = anchor or base[0]
    anchor_pins = geometry[anchor]["pins"]
    centre = (min(x for x, _ in anchor_pins.values()) + max(x for x, _ in anchor_pins.values())) // 2
    left, right = [], []
    for ref in base[1:]:
        candidates = []
        for net in spec["nets"]:
            members = [pin.split(".", 1) for pin in net["pins"]]
            refs = {member[0] for member in members}
            if anchor not in refs or ref not in refs:
                continue
            offsets = [anchor_pins[name][0] - centre for part, name in members
                       if part == anchor and name in anchor_pins]
            if offsets:
                offset = sum(offsets) // len(offsets)
                candidates.append((len(net["pins"]), -abs(offset), offset))
        score = min(candidates)[2] if candidates else 0
        (left if score < -mm_to_native(2.0) else right).append(ref)
    return list(reversed(left)) + [anchor] + right


def plan_layout(devices, geometry, *, order=None, gap_mm=DEFAULT_GAP_MM, row_mm=DEFAULT_ROW_MM,
                origin_mm=(0.0, 0.0)):
    """Place device boxes left to right, wrapping rows; align each row on its pin centre."""
    order = order or [device["ref"] for device in devices]
    gap = mm_to_native(gap_mm)
    row_limit = mm_to_native(row_mm)
    left = mm_to_native(origin_mm[0])
    top = mm_to_native(origin_mm[1])
    raw, cursor_x, row_top, row_height = {}, left, top, 0
    for ref in order:
        box = geometry[ref]
        width, height = box["width"], box["height"]
        if cursor_x != left and cursor_x + width > left + row_limit:
            cursor_x = left
            row_top += row_height + gap
            row_height = 0
        row_height = max(row_height, height)
        raw[ref] = (cursor_x, row_top)
        cursor_x += width + gap
    rows = {}
    for ref in order:
        rows.setdefault(raw[ref][1], []).append(ref)
    positions = {}
    for row_top, members in rows.items():
        centre = row_top + max(geometry[ref]["height"] for ref in members) // 2
        for ref in members:
            box = geometry[ref]
            positions[ref] = (raw[ref][0] - box["min"][0], centre - box["centre"][1])
    return positions


def _choose_rotation(circuit, ref):
    """Rotate a two-pin device so it reads left to right; three-pin parts stay upright."""
    candidates = []
    for rotation in (0, 90, 180, 270):
        circuit.update(ref, rotation=rotation)
        pins = sorted(circuit.pins(ref), key=lambda pin: pin["name"])
        (x1, y1), (x2, y2) = pins[0]["position"], pins[1]["position"]
        if abs(x2 - x1) <= abs(y2 - y1):
            continue
        candidates.append((x1 > x2, rotation != 0, rotation))
    rotation = min(candidates)[2] if candidates else 0
    circuit.update(ref, rotation=rotation)
    return rotation


def _measure(circuit, spec, notes):
    """Add every device at a temporary position and measure its box and pins."""
    geometry = {}
    for index, device in enumerate(spec["devices"]):
        ref = device["ref"]
        anchor_x, anchor_y = 0, index * mm_to_native(50)
        circuit.add(device["device"], ref, device["value"], anchor_x, anchor_y,
                    rotation=device["rotation"], mirror_x=device["mirror_x"], mirror_y=device["mirror_y"],
                    properties=device["properties"] or None)
        if spec["layout"]["auto_orient"] and not device["explicit_rotation"] and len(circuit.pins(ref)) == 2:
            rotation = _choose_rotation(circuit, ref)
            if rotation != device["rotation"]:
                notes.append(f"{ref}: rotated from {device['rotation']} to {rotation} degrees to read horizontally")
                device["rotation"] = rotation
        pins = {pin["name"]: (pin["position"][0] - anchor_x, pin["position"][1] - anchor_y)
                for pin in circuit.pins(ref)}
        xs, ys = zip(*pins.values())
        geometry[ref] = {"pins": pins, "width": max(xs) - min(xs), "height": max(ys) - min(ys),
                         "min": (min(xs), min(ys)),
                         "centre": ((min(xs) + max(xs)) // 2, (min(ys) + max(ys)) // 2)}
    return geometry


def _ensure_device(circuit, device):
    """Import the device once per circuit; a donor project wins over library lookup."""
    if device["donor"]:
        try:
            circuit.import_device(device["device"], donor_project=device["donor"])
        except ValueError as error:
            raise BlueprintError(
                f"{device['ref']}: cannot import {device['device']} from donor: {error}") from None
        return
    if device["device"] in circuit.templates:
        return
    try:
        circuit.import_device(device["device"], library=device["library"])
    except ValueError as error:
        if "already imported" in str(error):
            return
        raise BlueprintError(
            f"{device['ref']}: cannot import {device['device']}: {error}. Search the installed library, then set "
            f"`library` when the name exists in more than one library") from None


def _pin_position(circuit, endpoint):
    ref, pin_name = endpoint.split(".", 1)
    for pin in circuit.pins(ref):
        if pin["name"] == pin_name:
            return pin["position"]
    available = sorted(pin["name"] for pin in circuit.pins(ref))
    raise BlueprintError(f"{ref} has no pin {pin_name!r}; available pins: {available}")


def _pin_direction(circuit, endpoint):
    ref, pin_name = endpoint.split(".", 1)
    for pin in circuit.pins(ref):
        if pin["name"] == pin_name:
            return pin["direction"]
    raise BlueprintError(f"{ref} has no pin {pin_name!r}")


def _junction_feasible(circuit, endpoints):
    """Predict the router's single-junction cone test before touching the circuit."""
    lead = 254000
    low_x, high_x = -2**31, 2**31 - 1
    low_y, high_y = -2**31, 2**31 - 1
    for endpoint in endpoints:
        x, y = _pin_position(circuit, endpoint)
        dx, dy = _pin_direction(circuit, endpoint)
        if dx > 0:
            low_x = max(low_x, x + lead)
        elif dx < 0:
            high_x = min(high_x, x - lead)
        if dy > 0:
            low_y = max(low_y, y + lead)
        elif dy < 0:
            high_y = min(high_y, y - lead)
    return low_x <= high_x and low_y <= high_y


def _island_pairs(circuit, ordered):
    """Pair pins for label-based islands, preferring pairs on different devices."""
    remaining, pairs = list(ordered), []
    while len(remaining) >= 2:
        first = remaining.pop(0)
        first_ref = first.split(".", 1)[0]
        first_at = _pin_position(circuit, first)
        candidates = [pin for pin in remaining if pin.split(".", 1)[0] != first_ref] or remaining
        second = min(candidates, key=lambda pin: (abs(_pin_position(circuit, pin)[0] - first_at[0]) +
                                                  abs(_pin_position(circuit, pin)[1] - first_at[1])))
        remaining.remove(second)
        pairs.append((first, second))
    return pairs, remaining


def _attach_terminal(circuit, kind, name, endpoint):
    return circuit.add_terminal(kind, name, pin=endpoint)


def _chain(circuit, ordered):
    """Connect pins in reading order; roll this net's wires back when the router refuses."""
    done = []
    try:
        for first, second in zip(ordered, ordered[1:]):
            circuit.connect(first, second)
            done.append((first, second))
    except ValueError:
        for first, second in done:
            circuit.disconnect(first, second)
        raise


def _route_pair(circuit, router, first, second):
    """Route one connection with the obstacle-aware router; fall back to the codec's own lanes."""
    if router is None:
        circuit.connect(first, second)
        return None
    start = _pin_position(circuit, first)
    end = _pin_position(circuit, second)
    path = router.route(start, _pin_direction(circuit, first), end, _pin_direction(circuit, second),
                        owner=(first, second))
    if path is not None:
        try:
            circuit.connect(first, second, points=path)
            router.claim(path, owner=(first, second))
            return path
        except ValueError:
            pass
    circuit.connect(first, second)
    return None


def _net_span(circuit, net):
    points = [_pin_position(circuit, pin) for pin in net["pins"]]
    return max((abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in points for b in points), default=0)


def wire_nets(circuit, spec, report, router=None):
    """Wire every net: routed two-pin connections, labelled islands for wider nets.

    A multi-pin net cannot take an explicit route through Proteus, so it is split
    into disjoint pairs that each get a routed wire, a wire label of the net name
    and, when a pin is left over, a label terminal. Power and ground nets default
    to one terminal per pin. Short nets are routed first so they get the clean
    channels near the parts.
    """
    records = {}
    for net in sorted(spec["nets"], key=lambda item: _net_span(circuit, item)):
        endpoints = [pin for pin in net["pins"] if pin]
        ordered = sorted(endpoints, key=lambda endpoint: _pin_position(circuit, endpoint))
        record = {"name": net["name"], "pins": list(net["pins"])}
        terminal = net["terminal"]

        def attach(kind, name, endpoint):
            try:
                _attach_terminal(circuit, kind, name, endpoint)
            except ValueError as error:
                report["warnings"].append(f"{net['name']}: terminal on {endpoint} not added: {error}")

        if net["terminal_each"]:
            for endpoint in ordered:
                attach(terminal["kind"], terminal["name"], endpoint)
            record.update(wired=False, style="terminals", terminal_each=True,
                          connected_by=f"{terminal['kind']} terminals named {terminal['name']}")
            records[net["name"]] = record
            continue
        if net["style"] == "terminals":
            for endpoint in ordered:
                attach("label", net["name"], endpoint)
            record.update(wired=False, style="terminals", connected_by=f"label terminals named {net['name']}")
            records[net["name"]] = record
            continue

        style, islands, leftover, segments, routed = net["style"], [], [], [], 0
        if len(ordered) == 1:
            style = "terminal_only"
        elif net["points_mm"] is not None:
            try:
                circuit.connect(ordered[0], ordered[1], points=net["points_mm"])
                style = "explicit"
                segments = [(ordered[0], ordered[1])]
            except ValueError as error:
                raise BlueprintError(
                    f"net {net['name']}: the explicit route was rejected: {error}. The first segment must leave "
                    f"the first pin along its exit direction, the last must enter the second pin against its "
                    f"direction, and both ends must sit on the pins") from None
        elif net["style"] == "wires" or (net["style"] == "auto" and len(ordered) == 2):
            style = "wires"
            if len(ordered) == 2:
                if _route_pair(circuit, router, ordered[0], ordered[1]) is not None:
                    routed += 1
                segments = [(ordered[0], ordered[1])]
            else:
                try:
                    _chain(circuit, ordered)
                    segments = list(zip(ordered, ordered[1:]))
                except ValueError as error:
                    raise BlueprintError(
                        f"net {net['name']}: the orthogonal router cannot chain these pins: {error}. "
                        f"Set \"style\": \"label_islands\", change a rotation, or move that part") from None
        else:
            islands, leftover = _island_pairs(circuit, ordered)
            style = "label_islands"
            if net["style"] == "auto":
                report["warnings"].append(f"{net['name']}: {len(ordered)} pins, drawn as {len(islands)} labelled "
                                          f"wire islands (one junction cannot honour every pin exit)")

        for first, second in islands:
            if _route_pair(circuit, router, first, second) is not None:
                routed += 1
        if style == "label_islands":
            for first, second in islands:
                try:
                    circuit.add_wire_label(first, second, net["name"])
                except ValueError as error:
                    report["warnings"].append(f"{net['name']}: wire label not added: {error}")
            record["connected_by"] = f"wire labels named {net['name']}"
        for endpoint in leftover:
            attach("label", net["name"], endpoint)

        drawn = islands or segments
        record.update(wired=bool(drawn), style=style, routed_pairs=routed,
                      islands=[[first, second] for first, second in drawn])
        if net["label"] and style in ("wires", "explicit") and drawn:
            try:
                circuit.add_wire_label(drawn[0][0], drawn[0][1], net["name"])
                record["label"] = net["name"]
            except ValueError as error:
                report["warnings"].append(f"{net['name']}: wire label not added: {error}")
        if terminal is not None:
            anchor = ordered[0]
            try:
                terminal_id = _attach_terminal(circuit, terminal["kind"], terminal["name"], anchor)
                record["terminal"] = {"id": terminal_id, "kind": terminal["kind"],
                                      "name": terminal["name"], "pin": anchor}
            except ValueError as error:
                report["warnings"].append(f"{net['name']}: terminal not added: {error}")
        records[net["name"]] = record
    report["nets"] = [records[net["name"]] for net in spec["nets"] if net["name"] in records]


def verify_nets(circuit, spec):
    """Compare the saved logical nets (labels and named terminals included) with the request."""
    expected = {net["name"]: {tuple(pin.split(".", 1)) for pin in net["pins"]} for net in spec["nets"]}
    logical = [set(map(tuple, group)) for group in circuit.nets()]
    physical = [set(map(tuple, group)) for group in circuit.nets(physical=True)]
    open_nets, merged_nets, single_pin = [], [], []
    for name, pins in expected.items():
        if len(pins) == 1:
            single_pin.append(name)
            continue
        owners = [index for index, group in enumerate(logical) if pins & group]
        covered = set().union(*(logical[index] for index in owners)) if owners else set()
        missing = pins - covered
        if missing:
            open_nets.append({"net": name, "missing": sorted(missing), "groups_touched": len(owners),
                              "reason": "no saved wire, label or terminal joins these pins"})
            continue
        if len(owners) > 1:
            open_nets.append({"net": name, "groups_touched": len(owners),
                              "split": sorted(pins), "reason": "pins sit on separate saved nets"})
            continue
        group = covered
        foreign = group - pins
        if foreign:
            merged_nets.append({"net": name, "foreign": sorted(foreign),
                                "reason": "saved net also carries other pins"})
    return {"status": "verified" if not open_nets and not merged_nets else "mismatch",
            "open_nets": open_nets, "merged_nets": merged_nets, "single_pin_nets": single_pin,
            "expected_net_count": len(expected), "saved_logical_net_count": len(logical),
            "saved_physical_island_count": len(physical)}


def lint_wires(project_path, *, pin_boxes=None):
    """Report overlapping or crossing routed wires in a saved project.

    Overlaps between different physical nets are worth a human look; plain
    crossings are only visual because Proteus joins wires at endpoints and
    junctions. ``pin_boxes`` (``{ref: (min_x, min_y, max_x, max_y)}`` in native
    units) additionally reports wires that run through the inside of a
    multi-pin symbol's pin box, which usually means "move that part". This lint
    says nothing about simulation behaviour.
    """
    from .automation import decode_net_objects

    data = decode_net_objects(str(project_path))
    wires = [{"points": [(int(x), int(y)) for x, y in wire["points"]],
              "pins": [tuple(pin) for pin in wire.get("pin_references", [])],
              "labels": [label.get("text") for label in wire.get("labels", [])]}
             for wire in data.get("wires", [])]
    parent = list(range(len(wires)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first, second):
        parent[find(first)] = find(second)

    owner = {}
    for index, wire in enumerate(wires):
        for pin in wire["pins"]:
            if pin in owner:
                union(index, owner[pin])
            else:
                owner[pin] = index
    for index, wire in enumerate(wires):
        wire["group"] = find(index)

    def segments(points):
        return [(points[i], points[i + 1]) for i in range(len(points) - 1)]

    def overlap(first, second):
        (ax1, ay1), (ax2, ay2) = first
        (bx1, by1), (bx2, by2) = second
        if ay1 == ay2 == by1 == by2:
            low = max(min(ax1, ax2), min(bx1, bx2))
            high = min(max(ax1, ax2), max(bx1, bx2))
        elif ax1 == ax2 == bx1 == bx2:
            low = max(min(ay1, ay2), min(by1, by2))
            high = min(max(ay1, ay2), max(by1, by2))
        else:
            return None
        return high - low if high > low else None

    def crosses(first, second):
        (ax1, ay1), (ax2, ay2) = first
        (bx1, by1), (bx2, by2) = second
        if ay1 == ay2 and bx1 == bx2:
            return (min(ax1, ax2) < bx1 < max(ax1, ax2)) and (min(by1, by2) < ay1 < max(by1, by2))
        if ax1 == ax2 and by1 == by2:
            return (min(bx1, bx2) < ax1 < max(bx1, bx2)) and (min(ay1, ay2) < by1 < max(ay1, ay2))
        return False

    overlaps, crossings, through_bodies = [], 0, []
    boxes = {ref: box for ref, box in (pin_boxes or {}).items()
             if box[2] > box[0] and box[3] > box[1]}
    for i, first in enumerate(wires):
        for a in segments(first["points"]):
            (x1, y1), (x2, y2) = a
            for ref, (min_x, min_y, max_x, max_y) in boxes.items():
                if y1 == y2 and min_y < y1 < max_y and max(min(x1, x2), min_x) < min(max(x1, x2), max_x):
                    through_bodies.append({"ref": ref, "pins": first["pins"], "wire": list(a)})
                elif x1 == x2 and min_x < x1 < max_x and max(min(y1, y2), min_y) < min(max(y1, y2), max_y):
                    through_bodies.append({"ref": ref, "pins": first["pins"], "wire": list(a)})
        for second in wires[i + 1:]:
            for a in segments(first["points"]):
                for b in segments(second["points"]):
                    length = overlap(a, b)
                    if length and first["group"] != second["group"]:
                        overlaps.append({"mm": native_to_mm(length), "first": first["pins"],
                                         "second": second["pins"]})
                    elif crosses(a, b):
                        crossings += 1
    return {"wire_count": len(wires), "net_count": len({wire["group"] for wire in wires}),
            "overlaps_between_different_nets": overlaps, "crossings": crossings,
            "wires_through_symbol_boxes": through_bodies}


def _build_router(circuit):
    """Obstacle map + bounds for the current placement."""
    from .routing import GRID, Router

    router = Router()
    corners = []
    for part in circuit.components():
        pins = circuit.pins(part["ref"])
        xs = [pin["position"][0] for pin in pins]
        ys = [pin["position"][1] for pin in pins]
        router.add_rectangle((min(xs), min(ys), max(xs), max(ys)), inflate=GRID)
        for pin in pins:
            router.add_point_block(pin["position"], radius=0)
            corners.append(pin["position"])
    min_x = min(point[0] for point in corners)
    min_y = min(point[1] for point in corners)
    max_x = max(point[0] for point in corners)
    max_y = max(point[1] for point in corners)
    router.set_bounds(min_x, min_y, max_x, max_y)
    return router


def draw_blueprint(spec, *, config=None, output=None, title=None, overwrite=False, save=True):
    """Draw the whole blueprint and report the saved file, its nets and its wire lint."""
    from .automation import Circuit, ProteusConfig
    from .routing import snap

    normalized = normalize_blueprint(spec)
    config = config or ProteusConfig.discover()
    report = {"schema": SCHEMA, "status": "planned", "title": title or normalized["title"],
              "output": None, "warnings": [], "components": [], "nets": [],
              "verification": None,
              "layout": {"gap_mm": normalized["layout"]["gap_mm"], "row_mm": normalized["layout"]["row_mm"],
                         "origin_mm": list(normalized["layout"]["origin_mm"]),
                         "routing": normalized["layout"]["routing"]}}
    circuit = Circuit(config=config)
    circuit.sheet_graphics = normalized["graphics"]
    circuit.bus_spines = normalized["bus_spines"]
    imported = set()
    for device in normalized["devices"]:
        if device["device"] not in imported:
            imported.add(device["device"])
            if device['device'] in normalized['connectors']:
                circuit.import_device(device['device'],connector=normalized['connectors'][device['device']])
            else:
                _ensure_device(circuit, device)
    geometry = _measure(circuit, normalized, report["warnings"])
    explicit = [device for device in normalized["devices"] if device["position_mm"] is not None]
    _need(len(explicit) in (0, len(normalized["devices"])),
          "Set position_mm on every device or on none; a mixed blueprint cannot be placed deterministically")
    if explicit:
        positions = {device["ref"]: (mm_to_native(device["position_mm"][0]),
                                     mm_to_native(device["position_mm"][1]))
                     for device in normalized["devices"]}
        report["layout"]["mode"] = "explicit"
    else:
        order = plan_order(normalized, geometry)
        positions = plan_layout(normalized["devices"], geometry, order=order,
                                gap_mm=normalized["layout"]["gap_mm"],
                                row_mm=normalized["layout"]["row_mm"],
                                origin_mm=normalized["layout"]["origin_mm"])
        report["layout"]["mode"] = "grid"
    positions = {ref: (snap(x), snap(y)) for ref, (x, y) in positions.items()}
    for device in normalized["devices"]:
        x, y = positions[device["ref"]]
        circuit.update(device["ref"], x=x, y=y, rotation=device["rotation"])
        if device['label_mm']:
            circuit.update(device['ref'], label_offsets={k:tuple(mm_to_native(v) for v in xy) for k,xy in device['label_mm'].items()})
        report["components"].append({"ref": device["ref"], "device": device["device"], "value": device["value"],
                                     "position_mm": [native_to_mm(x), native_to_mm(y)],
                                     "rotation": device["rotation"]})
    circuit.paper_mm = normalized["paper_mm"]
    router = _build_router(circuit) if normalized["layout"]["routing"] == "auto" else None
    wire_nets(circuit, normalized, report, router)
    if normalized["grid_routes"]:
        from .grid_routes import apply_routes
        apply_routes(circuit,normalized["grid_routes"],mm_to_native(normalized["grid_mm"]))
    report["routing"] = {"mode": normalized["layout"]["routing"],
                         "routed_pairs": sum(net.get("routed_pairs", 0) for net in report["nets"])}
    if normalized["power"]["rails"]:
        circuit.configure_power(normalized["power"]["rails"], normalized["power"]["bindings"])
    report["verification"] = verify_nets(circuit, normalized)
    if not save:
        report["status"] = ("verified_in_memory" if report["verification"]["status"] == "verified" else "mismatch")
        report["revision"] = circuit.revision
        return report
    _need(output, "A destination is required to save the drawing")
    destination = config.check_destination(output)
    circuit.save(destination, title=report["title"], overwrite=overwrite)
    report["output"] = str(destination)
    boxes = {}
    for part in circuit.components():
        xs = [pin["position"][0] for pin in circuit.pins(part["ref"])]
        ys = [pin["position"][1] for pin in circuit.pins(part["ref"])]
        boxes[part["ref"]] = (min(xs), min(ys), max(xs), max(ys))
    report["lint"] = lint_wires(destination, pin_boxes=boxes)
    report["revision"] = circuit.revision
    report["status"] = "drawn" if report["verification"]["status"] == "verified" else "drawn_with_mismatch"
    return report


__all__ = ["BlueprintError", "SCHEMA", "UNITS_PER_MM", "draw_blueprint", "lint_wires", "load_blueprint",
           "mm_to_native", "native_to_mm", "normalize_blueprint", "order_devices", "plan_layout",
           "plan_order", "verify_nets", "wire_nets"]

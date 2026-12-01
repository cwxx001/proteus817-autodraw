"""Device-symbol compatibility shims for the vendored Proteus codec.

The vendored parser in ``_vendor/proteus_auto`` knows the ordinary pin glyphs
(``$MKRORIGIN`` plus one ``$MKRNODE``). Some library symbols, notably
``MICRO:8086``, use the bus pin glyph ``$PINBUS`` whose connection point is a
``$MKRBUSNODE`` marker instead, so the vendored parser rejects the whole device
with ``Missing or ambiguous pin glyph: $PINBUS``.

This module re-implements that one lookup with both node markers accepted and
installs it over the vendored module at import time. The vendored files are not
edited, so their pinned provenance hashes stay valid.
"""
from __future__ import annotations

import struct

from ._vendor.proteus_auto import component_codec, pin_geometry
from ._vendor.proteus_auto.proteus_project import UnsupportedFormat, _need

NODE_MARKERS = ("$MKRNODE", "$MKRBUSNODE")


def glyph_tip(dsn, name):
    """Return one pin's local tip, accepting both ordinary and bus node markers."""
    candidates = []
    for body, end in pin_geometry._definitions(dsn, name):
        try:
            count, reserved = pin_geometry._u32(dsn, body + 4), pin_geometry._u32(dsn, body + 8)
            _need(0 < count < 256 and reserved == 1, "Unknown pin graphic list")
            pos, nodes = body + 12, []
            for _ in range(count):
                size = pin_geometry._u32(dsn, pos)
                _need(size >= 12 and pos + size <= end, "Invalid pin graphic record")
                if size >= 40 and dsn[pos + 8:pos + 10] == b"\x06\x02":
                    child, _ = pin_geometry._string(dsn, pos + 28, pos + size)
                    x, y, rotation = struct.unpack_from("<iiI", dsn, pos + 16)
                    if child in NODE_MARKERS:
                        _need(rotation == 0, "Rotated node marker")
                        nodes.append((x, y))
                    if child == "$MKRORIGIN":
                        _need((x, y, rotation) == (0, 0, 0), "Nonzero pin graphic origin")
                pos += size
            _need(pos == end and len(nodes) == 1, "Pin glyph needs exactly one node")
            candidates.append(nodes[0])
        except UnsupportedFormat:
            continue
    _need(len(candidates) == 1, f"Missing or ambiguous pin glyph: {name}")
    return candidates[0]


def symbol_pins(dsn, symbol):
    """Pin table with tips resolved through :func:`glyph_tip`."""
    candidates = []
    for body, end in pin_geometry._definitions(dsn, symbol):
        try:
            candidates.append(pin_geometry._device_pins(dsn, body, end))
        except UnsupportedFormat:
            continue
    _need(len(candidates) == 1, f"Missing or ambiguous device definition: {symbol}")
    offsets = {}
    for pin in candidates[0]:
        glyph = pin["glyph"]
        if glyph not in offsets:
            offsets[glyph] = glyph_tip(dsn, glyph)
        dx, dy = pin_geometry.transform(offsets[glyph], pin["rotation_raw"])
        x, y = pin["anchor"]
        pin["tip"] = (x + dx, y + dy)
    return candidates[0]


def install():
    """Route the vendored codec's pin lookups through this module."""
    pin_geometry.symbol_pins = symbol_pins
    component_codec.symbol_pins = symbol_pins


__all__ = ["glyph_tip", "install", "symbol_pins", "NODE_MARKERS"]

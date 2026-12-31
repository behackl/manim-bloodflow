"""Plan and replay dirty rectangles over a clean, privately owned plate."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from manim.renderer.snapshot import STROKE_WIDTH_UNIT, RPath

from . import native
from .encoding import _path_points, _uses_field


def _stroke_extent(stroke):
    # Match the native miter limit. A square cap can reach a diagonal.
    if stroke.joint.name in ("MITER", "AUTO"):
        return 10 * stroke.width
    if stroke.cap.name == "SQUARE":
        return math.sqrt(2) * stroke.width
    return stroke.width


def _bounds(node, batch):
    """The projected cubic hull plus the widest stroke extent and AA fringe."""
    path = node.payload
    points = _path_points(node, batch.config.camera)
    if not len(points):
        return (0, 0, 0, 0)
    # Match packet precision before computing bounds. Control points, not
    # just anchors, are needed for overshooting Bézier segments.
    xy = np.asarray(points[:, :2] * batch.scale + batch.offset, dtype=np.float32)
    if not np.isfinite(xy).all():
        return (0, 0, batch.config.pixel_width, batch.config.pixel_height)
    radius = (
        max(
            (
                _stroke_extent(s)
                for s in (path.stroke, path.background_stroke)
                if s is not None
            ),
            default=0,
        )
        * STROKE_WIDTH_UNIT
        * batch.scale[0]
        * 0.5
    )
    pad = 2 + float(np.float32(max(radius, 0)))
    return (
        math.floor(float(xy[:, 0].min()) - pad),
        math.floor(float(xy[:, 1].min()) - pad),
        math.ceil(float(xy[:, 0].max()) + pad),
        math.ceil(float(xy[:, 1].max()) + pad),
    )


@dataclass
class _Layer:
    """A clean plate without the movers, plus ordered commands to restore overlaps."""

    keys: list
    moving: tuple[int, ...]
    pixels: np.ndarray
    parts: list
    bounds: list

    def matches(self, keys):
        return len(keys) == len(self.keys) and all(
            k is None or k == current
            for k, current in zip(self.keys, keys, strict=True)
        )

    def render(self, nodes, batch, bg):
        h, w = self.pixels.shape[:2]
        regions = []
        parts = self.parts.copy()
        for i in self.moving:
            path = nodes[i].payload
            if not isinstance(path, RPath) or _uses_field(path):
                return None
            parts[i] = batch.command(nodes[i])
            if not parts[i]:
                continue
            x, y, r, b = _bounds(nodes[i], batch)
            x, y, r, b = max(0, x), max(0, y), min(w, r), min(h, b)
            if x >= r or y >= b:
                continue
            # Coalesce nearby damage, not the empty space between distant
            # objects. Every patch replays ALL movers, so even intersecting
            # rectangles are safe: each starts from the original matte.
            for k, (left, t, right, bottom) in enumerate(regions):
                union = (min(x, left), min(y, t), max(r, right), max(b, bottom))
                if (union[2] - union[0]) * (union[3] - union[1]) <= (r - x) * (
                    b - y
                ) + (right - left) * (bottom - t):
                    regions[k] = union
                    break
            else:
                regions.append((x, y, r, b))
        if not regions:
            return self.pixels.copy()
        patches = []
        for left, top, right, bottom in regions:
            commands = b"".join(
                part
                for part, box in zip(parts, self.bounds, strict=True)
                if box is None
                or (
                    box[0] < right
                    and box[2] > left
                    and box[1] < bottom
                    and box[3] > top
                )
            )
            patches.append(((left, top, right, bottom), commands))
        return native.patch(self.pixels, bg, *patches[0], more=patches[1:])


def _plan_layer(nodes, keys, batch, bg, previous, prefix):
    # For a moving suffix PrefixMemo is cheaper. Only build a clean plate
    # when a few movers precede enough cached paths to pay for a replay.
    if len(keys) < 16 or not previous:
        return None
    moving = []
    for i, k in enumerate(keys):
        if k not in previous:
            # A large static command can be absent just because it exceeded
            # the command cache limit. Save its pixels rather than redraw it.
            if i < prefix:
                return None
            moving.append(i)
            if len(moving) > 8 or _uses_field(nodes[i].payload):
                return None
    if not moving or len(nodes) - moving[0] - len(moving) < 12:
        return None
    if not all(isinstance(n.payload, RPath) for n in nodes):
        return None
    slots = keys.copy()
    for i in moving:
        slots[i] = None
    parts = [previous[k] if k is not None else b"" for k in slots]
    bounds = [
        _bounds(n, batch) if k is not None else None
        for n, k in zip(nodes, slots, strict=True)
    ]
    config = batch.config
    pixels = native.draw(
        config.pixel_width, config.pixel_height, b"BFC1" + bg + b"".join(parts)
    )
    return _Layer(slots, tuple(moving), pixels, parts, bounds)

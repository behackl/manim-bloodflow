"""In-process binding to Bloodflow. No Manim dependency or borrowed frame data."""

from __future__ import annotations

import ctypes as ct
import struct
import sys
from dataclasses import dataclass
from functools import cache, lru_cache
from pathlib import Path

import numpy as np

# Invalidate cached animation segments when pixel semantics change.
RENDER_REVISION = 9

LIBRARY = Path(__file__).with_name(
    "libbloodflow" + {"darwin": ".dylib", "win32": ".dll"}.get(sys.platform, ".so")
)


@cache
def _load():
    if not LIBRARY.exists():
        raise RuntimeError(
            f"{LIBRARY.name} not found. Rebuild or reinstall manim-bloodflow."
        )
    lib = ct.CDLL(str(LIBRARY.resolve()))
    revision = getattr(lib, "bf_revision_v1", None)
    if revision is None or revision() != RENDER_REVISION:
        raise RuntimeError("Stale Bloodflow native library. Rebuild manim-bloodflow.")
    # All drawing entry points borrow the same two slices: packet and RGBA.
    for draw_fn in (
        lib.bf_draw_v1,
        lib.bf_over_v1,
        lib.bf_patch_v1,
        lib.bf_straight_v1,
        lib.bf_parallel_v1,
    ):
        draw_fn.argtypes = [
            ct.c_uint32,
            ct.c_uint32,
            ct.c_void_p,
            ct.c_size_t,
            ct.c_void_p,
            ct.c_size_t,
        ]
        draw_fn.restype = ct.c_int32
    lib.blood_last_trap_msg.argtypes = []
    lib.blood_last_trap_msg.restype = ct.c_char_p
    return lib


def draw(
    width: int, height: int, packet: bytes, *, parallel: bool = False
) -> np.ndarray:
    """Draw one unframed BFC1 or BFM3 packet into a new premultiplied RGBA8 array."""
    if not (0 < width <= 8192 and 0 < height <= 8192 and width * height <= 2**24):
        raise ValueError("Bloodflow expects sides ≤8192 and at most 16 megapixels")
    pixels = np.empty((height, width, 4), dtype=np.uint8)
    lib = _load()
    return _render(lib.bf_parallel_v1 if parallel else lib.bf_draw_v1, pixels, packet)


def _copy_rgba(base):
    if base.dtype != np.uint8 or base.ndim != 3 or base.shape[2] != 4:
        raise ValueError("Expected an RGBA8 base")
    return base.copy()


def over(base: np.ndarray, commands: bytes) -> np.ndarray:
    """The caller owns each returned frame, even when nothing changes."""
    pixels = _copy_rgba(base)
    if not commands:
        return pixels
    return _render(_load().bf_over_v1, pixels, commands)


def patch(base, bg, box, commands, *, more=()):
    """Copy once, then clear and replay each dirty rectangle on the new frame."""
    pixels = _copy_rgba(base)
    for bounds, part in ((box, commands), *more):
        packet = bg + struct.pack("<4I", *bounds) + part
        _render(_load().bf_patch_v1, pixels, packet)
    return pixels


def _render(draw_fn, pixels, packet):
    height, width = pixels.shape[:2]
    # The packet must stay immutable while ctypes releases the GIL.
    data = bytes(packet)
    code = draw_fn(width, height, data, len(data), pixels.ctypes.data, pixels.nbytes)
    if code == 0:
        raise RuntimeError(f"Blood runtime trap: {_load().blood_last_trap_msg()!r}")
    if code != 1:
        raise ValueError(f"Invalid Bloodflow frame (status {code})")
    return pixels


def _straight(pixels, bg):
    """Finish a private, contiguous output in place, never a saved layer."""
    if bg[3] < 255:
        _render(_load().bf_straight_v1, pixels, bg)
    return pixels


def stops(rgbas):
    if rgbas is None or not np.any(rgbas[:, 3] > 0):
        return b""
    return np.rint(np.clip(rgbas, 0, 1) * 255).astype(np.uint8).tobytes()


@dataclass(frozen=True)
class GridPaint:
    """Affine image in pixel coordinates, with three outer corners (TL, TR, BL)."""

    rgba: np.ndarray
    corners: np.ndarray
    filter: int

    def write(self, dest):
        h, w = self.rgba.shape[:2]
        if not (0 < w <= 16384 and 0 < h <= 16384):
            raise ValueError("Bloodflow grid sides must be between 1 and 16384")
        origin, right, bottom = self.corners
        axes = np.column_stack((right - origin, bottom - origin))
        transform = np.diag([w, h]) @ np.linalg.inv(axes)
        mapping = np.column_stack((transform, -transform @ origin - 0.5))
        dest.extend(
            struct.pack("<4I6f", 0xFFFFFFFF, w, h, self.filter, *mapping.ravel())
        )
        dest.extend(memoryview(np.ascontiguousarray(self.rgba)).cast("B"))


@dataclass(frozen=True, slots=True)
class FieldRef:
    slot: int
    opacity: float


def with_fields(parts, fields):
    """Define shared affine grids once, before the draws that reference them."""
    if fields:
        header = bytearray()
        for _, paint in fields.values():
            header.extend(struct.pack("<I", 0xFFFFFFFE))
            paint.write(header)
        return b"".join([header, *parts])
    return b"".join(parts)


@lru_cache(maxsize=256)
def cubic_header(fill, stroke, width, style):
    """Reuse the paint header for single cubics with the same style."""
    header = bytearray()
    _path_header(header, 1, 0, width, (0, 0, 0, 0), (b"", fill, stroke), (0, 0), style)
    return bytes(header) + struct.pack("<I", 1)


def _path_header(
    packet, count, back_width, stroke_width, axis, paints, back_style, stroke_style
):
    # Optional prefix: (cap, join) for each stroke. Ordinary round draws keep
    # the original path record and native segment fast path.
    if back_style != (0, 0) or stroke_style != (0, 0):
        packet.extend(struct.pack("<I4B", 0xFFFFFFFC, *back_style, *stroke_style))
    packet.extend(struct.pack("<I6f", count, back_width, stroke_width, *axis))
    for paint in paints:
        if isinstance(paint, FieldRef):
            packet.extend(struct.pack("<IId", 0xFFFFFFFD, paint.slot, paint.opacity))
        elif isinstance(paint, GridPaint):
            paint.write(packet)
        else:
            packet.extend(struct.pack("<I", len(paint) // 4))
            packet.extend(paint)


def append_path(
    packet,
    points,
    contours,
    back_width,
    stroke_width,
    axis,
    paints,
    *,
    back_style=(0, 0),
    stroke_style=(0, 0),
):
    _path_header(
        packet,
        len(contours),
        back_width,
        stroke_width,
        axis,
        paints,
        back_style,
        stroke_style,
    )
    xy = np.asarray(points, dtype="<f4")
    for start, end in contours:
        curves = xy[start:end].reshape(-1, 4, 2)
        packet.extend(struct.pack("<I", len(curves)))
        packet.extend(curves[0, 0].tobytes())
        packet.extend(curves[:, 1:].tobytes())

"""Encode flat vector paths, fields, images, point stamps and camera views."""

from __future__ import annotations

import math
import struct
from functools import lru_cache

import numpy as np
from manim.appearance.material import UnlitMaterial
from manim.renderer._paint import check_path_paints, lit_color, paint_colors, shows
from manim.renderer._view import display_points, view_transform_center
from manim.renderer.protocol import CapabilityError
from manim.renderer.snapshot import (
    STROKE_WIDTH_UNIT,
    InScene,
    RCameraView,
    RColorField,
    RImage,
    RPath,
    RPoints,
    RSolidColor,
)
from manim.utils._path_points import points_equal_2d, subpath_split_indices
from PIL.Image import Resampling

from . import native


def _view(config):
    cam = config.camera
    scale = np.array(
        [config.pixel_width / cam.frame_width, -config.pixel_height / cam.frame_height]
    )
    offset = (
        np.array([config.pixel_width, config.pixel_height]) / 2
        - view_transform_center(cam)[:2] * scale
    )
    return scale, offset


def _points(node, config, scale, offset):
    """Legacy PMobject square points, in submission order, a single upload."""
    cloud = node.payload
    points = cloud.points
    if not len(points) or cloud.stroke_width <= 0:
        return b""
    # Manim projects a nonfinite cloud to one zero point, which would
    # broadcast to every stamp when writing the packet.
    if not np.isfinite(points).all():
        raise CapabilityError("Bloodflow requires finite point coordinates")
    size = (config.pixel_width + config.pixel_height) / sum(config.reference_pixel_size)
    side = max(1, int(1 + (cloud.stroke_width - 1) * size))
    xy = display_points(config.camera, node, points)[:, :2] * scale + offset
    items = np.empty(len(points), dtype=[("xy", "<f4", 2), ("rgba", "u1", 4)])
    # Snap before packing: rounding a float64 to float32 first can move
    # a point across an integer boundary.
    items["xy"] = np.floor(xy)
    items["rgba"] = np.clip(cloud.rgbas, 0, 1) * 255
    return struct.pack("<III", 0xFFFFFFFD, len(items), side) + items.tobytes()


def _image_pixels(node, previous, keep):
    image = node.payload
    # Placement changes do not affect the premultiplied texture. Cache by
    # pixel version, never by the identity of a potentially mutable array.
    version = node.versions.get("pixels")
    key = (node.uid, "pixels", version)
    cacheable = node.key is not None and version is not None
    pixels = previous.get(key) if cacheable else None
    if pixels is None:
        pixels = np.asarray(image.pixel_array, dtype=np.uint8)
        if not np.all(pixels[:, :, 3] == 255):
            pixels = pixels.copy()
            pixels[:, :, :3] = (
                pixels[:, :, :3].astype(np.uint16) * pixels[:, :, 3:] + 127
            ) // 255
        pixels = np.ascontiguousarray(pixels)
    if cacheable:
        keep[key] = pixels
    return pixels


def _image(dest, node, config, scale, offset, pixels):
    image = node.payload
    corners = display_points(config.camera, node, image.points)[:, :2] * scale + offset
    if len(corners) != 4 or not np.allclose(
        corners[0] + corners[3], corners[1] + corners[2], atol=1e-5
    ):
        raise CapabilityError("Bloodflow images must have an affine projection")
    if abs(np.linalg.det(corners[1:3] - corners[0])) < 1e-8:
        return
    filters = {Resampling.NEAREST: 0, Resampling.BILINEAR: 1, Resampling.BICUBIC: 2}
    if image.resampling_algorithm not in filters:
        raise CapabilityError(
            "Bloodflow supports nearest, bilinear and bicubic image sampling"
        )
    paint = native.GridPaint(pixels, corners[:3], filters[image.resampling_algorithm])
    # Draw the image as a textured parallelogram through the ordinary fill pass.
    points = np.repeat(corners[[0, 1, 3, 2, 0]], 4, axis=0)[2:-2]
    native.append_path(dest, points, [(0, 16)], 0, 0, (0, 0, 0, 0), [b"", paint, b""])


@lru_cache(maxsize=256)
def _solid(rgba):
    # The same few colors occur across many paths. Cache bytes by value,
    # never by snapshot identity (which can change on every translation).
    return native.stops(np.asarray(rgba).reshape(1, 4))


# Common solid paths can skip NumPy projection and contour splitting.
_FLAT = struct.Struct("<II5d4s")
_CUBIC = struct.Struct("<8f")


def _flat_cubic(path, scale, offset):
    # One cubic is already a complete contour. Project its four points
    # directly rather than allocating and slicing several tiny arrays.
    coords = path.points.ravel().tolist()
    if not all(map(math.isfinite, coords)):
        return b""  # As in display_points, even a nonfinite Z drops the path.
    ax, ay, _, bx, by, _, cx, cy, _, dx, dy, _ = coords
    style = _stroke_style(path.stroke)
    if style != (0, 0) and points_equal_2d(
        path.points[0], path.points[-1], path.tolerance
    ):
        dx, dy = ax, ay
    fill = _solid(tuple(path.fill.rgba.tolist()))
    stroke = _solid(tuple(path.stroke.paint.rgba.tolist()))
    if not stroke:
        return None
    sx, sy = scale.tolist()
    ox, oy = offset.tolist()
    width = path.stroke.width * STROKE_WIDTH_UNIT * scale[0]
    try:
        points = _CUBIC.pack(
            ax * sx + ox,
            ay * sy + oy,
            bx * sx + ox,
            by * sy + oy,
            cx * sx + ox,
            cy * sy + oy,
            dx * sx + ox,
            dy * sy + oy,
        )
    except OverflowError:
        return None  # Let the general encoder handle out-of-range points.
    return native.cubic_header(fill, stroke, width, style) + points


def _flat_path(node, config, scale, offset):
    p = node.payload
    if (
        config.camera.focal_distance is not None
        or not isinstance(node.placement, InScene)
        or not isinstance(p.material, UnlitMaterial)
        or not isinstance(p.fill, RSolidColor)
        or (p.background_stroke is not None and p.background_stroke.width)
    ):
        return None
    pts = p.points
    if (
        pts.dtype != "<f8"
        or pts.ndim != 2
        or pts.shape[1] != 3
        or len(pts) % 4
        or not 0 <= p.tolerance < math.inf
    ):
        return None
    if p.stroke is not None and p.stroke.width:
        if len(pts) != 4 or not isinstance(p.stroke.paint, RSolidColor):
            return None
        if p.background_stroke is not None:
            return None
        return _flat_cubic(p, scale, offset)
    color = _solid(tuple(p.fill.rgba.tolist()))
    if not color:
        return b""
    return (
        _FLAT.pack(
            0xFFFFFFFF,
            len(pts) // 4,
            scale[0],
            scale[1],
            offset[0],
            offset[1],
            p.tolerance,
            color,
        )
        + pts.tobytes()
    )


def _field_pixels(paint):
    grid = np.clip(paint.grid, 0, 1)
    grid[:, :, :3] *= grid[:, :, 3:]
    return np.rint(grid * 255).astype(np.uint8)


def _field(batch, paint, node):
    """The texels survive camera motion/fades; the slot and mapping don't."""
    if paint.opacity <= 0:
        return b""
    fields = batch.fields
    key = (paint.grid_id, paint.corners.tobytes())
    if key not in fields:
        resource = ("field", paint.grid_id)
        pixels = batch.keep.get(resource, batch.previous.get(resource))
        if pixels is None:
            if not shows(paint):
                return b""
            pixels = _field_pixels(paint)
        if np.ptp(paint.corners[:, 2]) > 1e-8:
            raise CapabilityError("Bloodflow color fields must be flat")
        batch.keep[resource] = pixels
        corners = paint.corners[:, :2] * batch.scale + batch.offset
        fields[key] = (len(fields) + 1, native.GridPaint(pixels, corners, 1))
    if batch.config.camera.focal_distance is not None or not isinstance(
        node.placement, InScene
    ):
        raise CapabilityError("Bloodflow color fields require a flat in-scene view")
    return native.FieldRef(fields[key][0], min(paint.opacity, 1.0))


_CAPS = {"ROUND": 0, "AUTO": 1, "BUTT": 1, "SQUARE": 2}
_JOINS = {"ROUND": 0, "AUTO": 2, "BEVEL": 1, "MITER": 2}


def _stroke_style(stroke):
    if stroke is None or not stroke.width:
        return (0, 0)
    return _CAPS[stroke.cap.name], _JOINS[stroke.joint.name]


def _path_points(node, camera):
    # A path under construction can have a trailing anchor with no cubic.
    # It isn't drawn and its projection need not be finite.
    points = display_points(camera, node, node.payload.points)
    return points[: len(points) // 4 * 4]


def _path(dest, node, batch):
    config, scale, offset = batch.config, batch.scale, batch.offset
    path = node.payload
    check_path_paints(path, "Bloodflow")
    cam = config.camera
    points = _path_points(node, cam)
    if not len(points):
        return
    # Exact shared anchors imply one contour. Preserve Manim's tolerance
    # check for approximate joins and actual compound paths.
    if len(points) == 4 or np.array_equal(points[3:-1:4, :2], points[4::4, :2]):
        contours = [(0, len(points))]
    else:
        contours = subpath_split_indices(points, path.tolerance, n_dims=2)
    xy = points[:, :2] * scale + offset
    back_style = _stroke_style(path.background_stroke)
    stroke_style = _stroke_style(path.stroke)
    if back_style != (0, 0) or stroke_style != (0, 0):
        # Decide closure before packet rounding. A closed contour gets a
        # join at its seam, not two overlapping caps.
        for start, end in contours:
            if points_equal_2d(points[start], points[end - 1], path.tolerance):
                xy[end - 1] = xy[start]
    lit = lit_color(node, cam, config.lights, config.ambient, "Bloodflow")
    # Each paint may have a different gradient axis. Group consecutive layers
    # when their axes agree, otherwise emit the geometry again in painter order.
    paints = [b"", b"", b""]
    widths = [0.0, 0.0, 0.0]
    axis = None

    def emit():
        native.append_path(
            dest,
            xy,
            contours,
            widths[0],
            widths[2],
            axis or (0, 0, 0, 0),
            paints,
            back_style=back_style if paints[0] else (0, 0),
            stroke_style=stroke_style if paints[2] else (0, 0),
        )

    for slot, stroke in enumerate((path.background_stroke, None, path.stroke)):
        if slot != 1:
            if stroke is None or not stroke.width:
                continue
            widths[slot] = stroke.width * STROKE_WIDTH_UNIT * scale[0]
        paint = path.fill if slot == 1 else stroke.paint
        if isinstance(paint, RColorField):
            paints[slot] = _field(batch, paint, node)
            continue
        if not shows(paint):
            continue
        if isinstance(paint, RSolidColor) and (slot != 1 or lit is None):
            paints[slot] = _solid(tuple(paint.rgba.tolist()))
            continue
        colors, ends = paint_colors(paint, lit if slot == 1 else None)
        if ends is not None:
            current = tuple(
                (display_points(cam, node, ends)[:, :2] * scale + offset).ravel()
            )
            if axis is not None and axis != current:
                emit()
                paints = [b"", b"", b""]
            axis = current
        paints[slot] = native.stops(colors)
    if any(paints):
        emit()


def _uses_field(path):
    """Only field references depend on a batch-local slot number."""
    return isinstance(path, RPath) and (
        isinstance(path.fill, RColorField)
        or (path.stroke is not None and isinstance(path.stroke.paint, RColorField))
        or (
            path.background_stroke is not None
            and isinstance(path.background_stroke.paint, RColorField)
        )
    )


class _Batch:
    """One self-contained path stream: prefix, suffix, underlay or overlay."""

    def __init__(self, config, previous, keep, pictures):
        self.pictures = pictures
        self.config = config
        self.scale, self.offset = _view(config)
        self.previous, self.keep = previous, keep
        self.fields = {}
        self.parts = []

    def command(self, node):
        if isinstance(node.payload, RPath):
            fast = _flat_path(node, self.config, self.scale, self.offset)
            if fast is not None:
                return fast
            dest = bytearray()
            _path(dest, node, self)
        elif isinstance(node.payload, RPoints):
            return _points(node, self.config, self.scale, self.offset)
        elif isinstance(node.payload, (RImage, RCameraView)):
            if isinstance(node.payload, RCameraView):
                # Already premultiplied. A secondary view never shows another
                # view, and an unregistered view has no picture to display.
                pixels = self.pictures.get(node.payload.view_uid)
                if pixels is None:
                    return b""
            else:
                pixels = _image_pixels(node, self.previous, self.keep)
            dest = bytearray()
            _image(dest, node, self.config, self.scale, self.offset, pixels)
        else:
            raise CapabilityError(
                f"Unsupported Bloodflow snapshot: {type(node.payload).__name__}"
            )
        return bytes(dest)

    def pack(self, shared_edges=False):
        parts = [b"\xfb\xff\xff\xff", *self.parts] if shared_edges else self.parts
        try:
            return native.with_fields(parts, self.fields)
        except np.linalg.LinAlgError as exc:
            raise CapabilityError(
                "Bloodflow color field axes must span a plane"
            ) from exc

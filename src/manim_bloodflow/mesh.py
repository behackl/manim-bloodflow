"""Pack mesh layers and depth-tested paths, preserving vector submission order."""

from __future__ import annotations

import math
import struct
from functools import lru_cache
from itertools import chain

import numpy as np
from manim.appearance.material import PbrMaterial, UnlitMaterial
from manim.renderer._lighting import srgb_to_linear
from manim.renderer._mesh import faces_of, vertex_normals
from manim.renderer._paint import check_path_paints, lit_color, shows
from manim.renderer._view import display_points, view_transform_center
from manim.renderer.protocol import CapabilityError
from manim.renderer.snapshot import (
    STROKE_WIDTH_UNIT,
    FacingCamera,
    InScene,
    RMesh,
    RPath,
    RSolidColor,
)

from .encoding import _Batch


def _convex_fill(points, tolerance):
    """Certify a single planar convex boundary before sending a triangle fan.

    Check the control polygon, not just anchors: a handle can introduce a
    loop. A full turn of consistently directed edges also excludes stars.
    """
    if np.any(np.abs(points[3:-1:4] - points[4::4]) > tolerance):
        return False
    centered = points - points.mean(axis=0)
    _, singular, axes = np.linalg.svd(centered, full_matrices=False)
    if singular[2] > max(1.0, singular[0]) * 1e-8:
        return False
    xy = centered @ axes[:2].T
    edges = np.roll(xy, -1, axis=0) - xy
    edges = edges[np.max(np.abs(edges), axis=1) > max(1.0, singular[0]) * 1e-12]
    if len(edges) < 3:
        return True
    angles = np.arctan2(edges[:, 1], edges[:, 0])
    turns = np.diff(np.unwrap(np.append(angles, angles[0])))
    return (
        abs(abs(turns.sum()) - math.tau) < 1e-7
        and np.abs(turns).sum() <= math.tau + 1e-7
    )


@lru_cache(maxsize=256)
def _linear_rgb(rgb):
    return tuple(srgb_to_linear(np.clip(rgb, 0, 1)))


def _depth_path(node, config, previous, keep):
    """Reuse unlit paints across camera moves, never the projected points."""
    path, cam = node.payload, config.camera
    if not isinstance(node.placement, InScene):
        raise CapabilityError("Depth-tested paths must be in scene coordinates")
    # Stroke widths depend on the horizontal pixel scale. A lit fill also
    # depends on the view and lights, so compute it for every frame.
    key = None
    if node.key is not None and isinstance(path.material, UnlitMaterial):
        key = (node.key, "depth", config.pixel_width, cam.frame_width)
    headers = previous.get(key) if key is not None else None
    if headers is None:
        headers = tuple(_depth_headers(node, config))
    if key is not None:
        keep[key] = headers
    if not headers:
        return []
    data = np.asarray(
        (path.points - cam.center) @ cam.rotation.T, dtype="<f4"
    ).tobytes()
    return [header + data for header in headers]


def _depth_headers(node, config):
    path, cam = node.payload, config.camera
    check_path_paints(path, "Bloodflow")
    points = path.points
    if not len(points):
        return
    if len(points) % 4:
        raise CapabilityError("Expected complete depth-tested cubics")
    for width, paint in _depth_paints(path, config):
        if not isinstance(paint, RSolidColor) or paint.rgba[3] < 1:
            raise CapabilityError("Depth-tested paths require opaque solid paints")
        rgb = paint.rgba[:3]
        if not width:
            if not _convex_fill(points, path.tolerance):
                raise CapabilityError(
                    "Depth-tested fills require one convex planar contour"
                )
            lit = lit_color(node, cam, config.lights, config.ambient, "Bloodflow")
            if lit is not None:
                rgb = lit[0, :3]
        yield struct.pack(
            "<II4f",
            0xFFFFFFFF,
            len(points) // 4,
            width,
            *_linear_rgb(tuple(rgb.tolist())),
        )


def _check_stroke(stroke):
    # The independent 3D capsule pass still resolves AUTO to round.
    if stroke.joint.name not in ("ROUND", "AUTO") or stroke.cap.name not in (
        "ROUND",
        "AUTO",
    ):
        raise CapabilityError(
            "Depth-tested paths support round and automatic strokes only"
        )


def _depth_paints(path, config):
    for i, stroke in enumerate((path.background_stroke, None, path.stroke)):
        if i == 1:
            if shows(path.fill):
                yield 0.0, path.fill
        elif stroke is not None and stroke.width > 0 and shows(stroke.paint):
            _check_stroke(stroke)
            yield (
                stroke.width
                * STROKE_WIDTH_UNIT
                * config.pixel_width
                / config.camera.frame_width,
                stroke.paint,
            )


def _outline_ids(faces, triangles):
    """Manim groups a polygon's triangles together, in face order."""
    per_face = faces.shape[1] - 2
    if len(triangles) == len(faces) * per_face:
        return np.repeat(np.arange(len(faces)), per_face)
    # pointwise_become_partial may trim either end of the triangle list
    # while retaining the whole boundary of the first and last polygon.
    ids = []
    i = 0
    for triangle in triangles:
        while i < len(faces) and not np.isin(triangle, faces[i]).all():
            i += 1
        if i == len(faces):
            raise CapabilityError("Expected triangles grouped by outlined face")
        ids.append(i)
    return ids


def _mesh(node, camera, previous, keep):
    mesh = node.payload
    if not mesh.depth_test:
        raise CapabilityError("Bloodflow requires depth-tested meshes")
    if not isinstance(mesh.material, (PbrMaterial, UnlitMaterial)):
        raise CapabilityError(
            f"Unsupported Bloodflow mesh material: {type(mesh.material).__name__}"
        )
    material = mesh.material
    lit = isinstance(material, PbrMaterial) and not node.is_fixed_in_frame
    if not lit:
        material = PbrMaterial()
    points = np.asarray(mesh.points)
    # World-space resources survive camera motion. Cache each slot separately:
    # deformation need not invalidate colors, nor recoloring the index buffer.
    geometry = node.versions.get("geometry")
    colors = node.versions.get("rgbas")
    usable = node.key is not None
    geo_key = (node.uid, "geometry", geometry)
    rgb_key = (node.uid, "rgbas", colors)
    data = previous.get(geo_key) if usable and geometry is not None else None
    linear = previous.get(rgb_key) if usable and colors is not None else None
    if linear is None:
        rgbas = np.clip(mesh.rgbas, 0, 1)
        linear = srgb_to_linear(rgbas[:, :3]).astype("<f4")
        if np.any(rgbas[:, 3] < 1):
            linear = np.column_stack((linear, rgbas[:, 3].astype("<f4")))
    if data is None:
        data = (
            vertex_normals(points, mesh.triangles),
            np.asarray(mesh.triangles, dtype="<u4").tobytes(),
        )
    normals, indices = data
    if usable:
        keep[geo_key] = data
        keep[rgb_key] = linear
    # Preserve the compact opaque format. Outlines carry polygon boundaries,
    # never the internal diagonals of the triangulation.
    alpha = linear.shape[1] == 4
    flags = int(lit) | (2 if alpha else 0)
    count = len(mesh.triangles)
    if mesh.stroke_width > 0 and np.any(mesh.stroke_rgbas[:, 3] > 0):
        flags |= 4
        faces = faces_of(mesh)
        face_count, corners = faces.shape
        strokes = np.clip(mesh.stroke_rgbas, 0, 1)
        records = np.empty(
            face_count, dtype=[("rgba", "<f4", 4), ("indices", "<u4", corners)]
        )
        records["rgba"][:, :3] = srgb_to_linear(strokes[:, :3])
        records["rgba"][:, 3] = strokes[:, 3]
        records["indices"] = faces
        width = mesh.stroke_width * STROKE_WIDTH_UNIT
        # Borders do not define the fill tessellation. In particular a
        # Manim Surface splits its quads across 1–3, not the fan's 0–2.
        outlined = np.empty((count, 4), dtype="<u4")
        outlined[:, :3] = mesh.triangles
        outlined[:, 3] = _outline_ids(faces, mesh.triangles)
        indices = b"".join(
            (
                struct.pack("<IIf", face_count, corners, width),
                records.tobytes(),
                outlined.tobytes(),
            )
        )
    # Texture replaces vertex RGB, but opacity still varies over the face.
    texture = ()
    if mesh.texture.size:
        if mesh.uvs.shape != (len(points), 2):
            raise CapabilityError("Bloodflow requires one UV per textured vertex")
        pixels = np.asarray(mesh.texture, dtype=np.uint8)
        if pixels.ndim != 3 or pixels.shape[2] != 4 or max(pixels.shape[:2]) > 16384:
            raise CapabilityError("Expected an RGBA mesh texture up to 16384 × 16384")
        flags |= 8
        height, width = pixels.shape[:2]
        texture = (struct.pack("<II", width, height), np.ascontiguousarray(pixels))
    vertices = np.empty((len(points), (8 if texture else 9) + alpha), dtype="<f4")
    facing = (
        isinstance(node.placement, FacingCamera) and camera.focal_distance is not None
    )
    if facing or node.is_fixed_in_frame:
        if facing:
            flags |= 16
        vertices[:, :3] = display_points(camera, node, points) - view_transform_center(
            camera
        )
        vertices[:, 3:6] = normals
    else:
        vertices[:, :3] = (points - camera.center) @ camera.rotation.T
        vertices[:, 3:6] = normals @ camera.rotation.T
    if texture:
        vertices[:, 6:8] = mesh.uvs
        if alpha:
            vertices[:, 8] = linear[:, 3]
    else:
        vertices[:, 6:] = linear
    return b"".join(
        (
            struct.pack(
                "<3I5f",
                len(points),
                count,
                flags,
                material.roughness,
                material.metallic,
                *material.emissive,
            ),
            *texture,
            vertices.tobytes(),
            indices,
        )
    )


def _layer(config, options, underlay, meshes, *, fixed=False):
    """An independent depth buffer, preceded by its vector commands."""
    cam = config.camera
    zoom = 1 if fixed else cam.zoom
    lights = () if fixed else config.lights
    header = struct.pack(
        "<9f4I",
        config.pixel_width * zoom / cam.frame_width,
        config.pixel_height * zoom / cam.frame_height,
        0 if fixed else (cam.focal_distance or 0),
        zoom,
        *config.ambient,
        options.threshold,
        0 if fixed else options.bloom,
        options.levels,
        options.reinhard and not fixed,
        options.samples,
        len(lights),
    )
    light_data = [
        struct.pack(
            "<6f",
            *(cam.rotation @ (light.position - cam.center)),
            *(np.asarray(light.rgb) * light.intensity),
        )
        for light in lights
    ]
    return [
        struct.pack("<I", len(underlay)),
        underlay,
        header,
        *light_data,
        struct.pack("<I", len(meshes)),
        *meshes,
    ]


def mesh_packet(ordered, config, opt, bg, previous, resources, pictures):
    """Alternate independent depth buffers with painter-ordered vector batches."""
    cam = config.camera
    batch = _Batch(config, previous, resources, pictures)
    layers = []
    meshes = []
    underlay = b""
    # A fixed mesh has private depth, even relative to other fixed meshes.
    # Split the vector list at each such mesh, preserving submission order.
    for node in ordered:
        if isinstance(node.payload, RMesh):
            # A billboard has no projected anchor at or behind the eye.
            # Once placed, its individual faces still clip in world depth.
            if (
                isinstance(node.placement, FacingCamera)
                and cam.focal_distance is not None
            ):
                anchor = node.placement.center - cam.center
                if cam.rotation[2] @ anchor >= cam.focal_distance:
                    continue
            mesh = _mesh(node, cam, previous, resources)
            if node.is_fixed_in_frame:
                if meshes:
                    layers.append(_layer(config, opt, underlay, meshes))
                    meshes = []
                layers.append(
                    _layer(
                        config,
                        opt,
                        batch.pack(opt.shared_edges),
                        [mesh],
                        fixed=True,
                    )
                )
                batch = _Batch(config, previous, resources, pictures)
                continue
            records = [mesh]
        elif (
            isinstance(node.payload, RPath)
            and node.payload.depth_reference is not None
            and cam.focal_distance is not None
            and not node.is_fixed_in_frame
        ):
            records = _depth_path(node, config, previous, resources)
            if not records:
                continue
        else:
            part = batch.command(node)
            if part:
                batch.parts.append(part)
            continue
        if not meshes:
            underlay = batch.pack(opt.shared_edges)
            batch = _Batch(config, previous, resources, pictures)
        elif batch.parts:
            raise CapabilityError(
                "Cannot interleave paths or images between depth-tested meshes"
            )
        meshes.extend(records)
    if meshes:
        layers.append(_layer(config, opt, underlay, meshes))
    return b"".join(
        [
            b"BFM3",
            bg,
            struct.pack("<I", len(layers)),
            *chain.from_iterable(layers),
            batch.pack(opt.shared_edges),
        ]
    )

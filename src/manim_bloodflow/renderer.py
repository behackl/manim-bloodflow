"""Manim renderer factory, per-camera resources and frame lifetime."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass

import numpy as np
from manim.renderer._reuse import PrefixMemo, node_key, view_key
from manim.renderer._view import sort_for_display
from manim.renderer.protocol import (
    CapabilityError,
    PixelFrame,
    RendererCapabilities,
    RendererState,
)
from manim.renderer.snapshot import RMesh

from . import native
from .damage import _plan_layer
from .encoding import _Batch, _uses_field
from .mesh import mesh_packet


@dataclass(frozen=True)
class Blood:
    """Renderer factory. Bloom is off by default.

    ``samples`` controls mesh visibility. ``shared_edges`` composites solid
    vector layers before resolving coverage, at the cost of pixel-prefix reuse.
    """

    bloom: float = 0.0
    threshold: float = 1.0
    levels: int = 5
    reinhard: bool = False
    samples: int = 1
    parallel: bool = False
    shared_edges: bool = False
    name = "bloodflow"
    capabilities = RendererCapabilities()

    @classmethod
    def from_config(cls, options: Mapping[str, str]) -> Blood:
        """Build a factory from Manim's string-valued renderer options."""
        parsed = {}
        for key, value in options.items():
            if not isinstance(value, str):
                raise TypeError(f"{key} must be a string")
            if key in ("reinhard", "parallel", "shared_edges"):
                value = value.lower()
                if value not in ("true", "false"):
                    raise ValueError(f"{key} must be true or false")
                parsed[key] = value == "true"
                continue
            if key in ("bloom", "threshold"):
                convert = float
            elif key in ("levels", "samples"):
                convert = int
            else:
                raise ValueError(f"Unknown Bloodflow option: {key!r}")
            try:
                parsed[key] = convert(value)
            except ValueError as exc:
                raise ValueError(f"Invalid {key}: {value!r}") from exc
        return cls(**parsed)

    def __post_init__(self):
        for key, value in (("bloom", self.bloom), ("threshold", self.threshold)):
            if isinstance(value, bool) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{key} must be finite and nonnegative")
        if not isinstance(self.reinhard, bool):
            raise TypeError("reinhard must be a bool")
        if not isinstance(self.shared_edges, bool):
            raise TypeError("shared_edges must be a bool")
        if not isinstance(self.parallel, bool):
            raise TypeError("parallel must be a bool; set BLOOD_THREADS before startup")
        if type(self.samples) is not int or self.samples not in (1, 4):
            raise ValueError("samples must be 1 or 4")
        if type(self.levels) is not int or not 1 <= self.levels <= 12:
            raise ValueError("levels must be an integer from 1 to 12")

    @property
    def cache_identity(self):
        return {"format": "BFM3", "revision": native.RENDER_REVISION, **asdict(self)}

    def create(self, preview=None):
        if preview is not None:
            raise CapabilityError("Bloodflow has no window")
        return BloodRenderer(self)


class BloodRenderer:
    def __init__(self, options):
        self.options = options
        self._state = RendererState.UNOPENED
        self._resources = {}
        self._views = {}
        self._memo = PrefixMemo()
        self._commands = {}
        self._clear_flat()

    @property
    def state(self):
        return self._state

    def close(self):
        for view in self._views.values():
            view.close()
        self._views.clear()
        self._resources.clear()
        self._clear_flat()
        self._state = RendererState.CLOSED

    def _clear_flat(self):
        self._memo.clear()
        self._commands.clear()
        self._view_key = None
        self._layer = None
        self._saved = None

    def _pictures(self, views):
        # One cache per target, independent of the primary camera. A copied
        # display shares its source's pixels, not its transform or sampling.
        for uid in self._views.keys() - {v.uid for v in views}:
            self._views.pop(uid).close()
        pictures = {}
        for view in views:
            if view.config.camera_views:
                raise CapabilityError("Camera views cannot contain nested cameras")
            if view.uid not in self._views:
                self._views[view.uid] = self.options.create()
            target = self._views[view.uid]
            pictures[view.uid] = target._pixels(view.nodes, view.config)
        return pictures

    def _flat(self, nodes, config, bg, pictures):
        # Same validity rules as Cairo. Neither mesh visibility nor bloom can
        # be split into independent layers, so this is strictly the 2D case.
        w, h = config.pixel_width, config.pixel_height
        view = view_key(
            config.camera,
            (w, h),
            config.reference_pixel_size,
            bg,
            config.lights,
            config.ambient,
        )
        keys = [node_key(node) for node in nodes]
        memo = self._memo
        # A saved pixel prefix has already lost its subpixel coverage. In
        # shared mode reuse the commands, not a flattened prefix or plate.
        start = memo.count_reusable(keys, view)
        save = (
            0
            if start or self.options.shared_edges
            else memo.count_worth_saving(keys, view)
        )
        previous = self._commands if self._view_key == view else {}
        commands = {}
        resources = {}
        batch = _Batch(config, self._resources, resources, pictures)
        scale, offset = batch.scale, batch.offset

        layer = self._layer if self._view_key == view else None
        if layer is not None and not layer.matches(keys):
            layer = None
        if layer is None and not start and not self.options.shared_edges:
            layer = _plan_layer(nodes, keys, config, bg, previous, scale, offset)
        if layer is not None:
            pixels = layer.render(nodes, batch, bg)
            if pixels is not None:
                self._saved = None
                memo.clear()
                self._commands = {}
                self._view_key = view
                self._resources.clear()
                self._layer = layer
                return pixels

        def encode(batch, first, last):
            for i in range(first, last):
                key = keys[i]
                part = previous.get(key)
                if part is None:
                    part = batch.command(nodes[i])
                # Only small, independently replayable commands can enter the
                # damage cache. Field references belong to this batch alone.
                if (
                    i >= save
                    and nodes[i].key is not None
                    and len(part) <= 65536
                    and (not batch.fields or not _uses_field(nodes[i].payload))
                ):
                    commands[key] = part
                batch.parts.append(part)
            return batch.pack(self.options.shared_edges)

        base = self._saved if start else None
        if save:
            base = native.draw(w, h, b"BFC1" + bg + encode(batch, 0, save))
            batch = _Batch(config, self._resources, resources, pictures)
            start = save
        suffix = encode(batch, start, len(nodes))
        pixels = (
            native.over(base, suffix)
            if base is not None
            else native.draw(
                w, h, b"BFC1" + bg + suffix, parallel=self.options.parallel
            )
        )
        # Publish only after a successful frame; exceptions never poison reuse.
        if save:
            memo.mark_saved(keys[:save], view)
        elif not start:
            memo.forget_saved()
        memo.record_drawn(keys, view)
        self._layer = None
        self._saved = base
        self._view_key = view
        self._resources = resources
        self._commands = commands
        return pixels

    def render(self, nodes, config, /):
        bg = _background(config)
        return PixelFrame(native._straight(self._pixels(nodes, config, bg), bg))

    def _pixels(self, nodes, config, bg=None):
        """Premultiplied, including secondary views, saved layers and patches."""
        if not self.state.accepts_work:
            raise RuntimeError("Bloodflow renderer is closed")
        if config.background_image is not None:
            raise CapabilityError("Bloodflow does not yet support background images")
        pictures = (
            self._pictures(config.camera_views)
            if config.camera_views or self._views
            else {}
        )
        self._state = RendererState.OPEN
        opt = self.options
        cam = config.camera
        w, h = config.pixel_width, config.pixel_height
        if bg is None:
            bg = _background(config)
        ordered = sort_for_display(cam, nodes)
        if not any(isinstance(n.payload, RMesh) for n in ordered):
            return self._flat(ordered, config, bg, pictures)
        self._clear_flat()
        if opt.bloom and config.background_opacity < 1:
            raise CapabilityError("Bloom requires an opaque background")
        resources = {}
        packet = mesh_packet(
            ordered, config, opt, bg, self._resources, resources, pictures
        )
        pixels = native.draw(w, h, packet, parallel=opt.parallel)
        self._resources = resources
        return pixels


def _background(config):
    return np.asarray(
        config.background_color.to_int_rgba_with_alpha(config.background_opacity),
        dtype=np.uint8,
    ).tobytes()

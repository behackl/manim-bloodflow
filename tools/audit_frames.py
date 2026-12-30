"""Opt-in pytest probe: compare Bloodflow draws on the Cairo tests' *same* snapshots.

Use on a disposable snapshot checkout; see docs/AUDIT.md. Never writes controls,
never replaces a comparison. pytest is still testing Cairo, not Bloodflow.
"""

import os
from dataclasses import replace
from pathlib import Path

import numpy as np


def _fresh(renderer, nodes, cfg):
    try:
        return renderer.render(nodes, cfg).pixels()
    finally:
        renderer.close()


def _reduce(pixels, factor):
    # Box filter in the byte domain used for 2D coverage compositing. Keep
    # fractions so two independent estimates don't round in different ways.
    h, w, _ = pixels.shape
    return pixels.reshape(h // factor, factor, w // factor, factor, 4).sum(
        axis=(1, 3), dtype=np.uint16
    )


def pytest_configure(config):
    from manim.renderer.backends import Cairo
    from manim.renderer.cairo import CairoRenderer
    from manim.utils.testing import frames_comparison as fc

    from manim_bloodflow import Blood

    if config.getoption("--set_test", default=False):
        raise ValueError("Never combine the audit with --set_test")
    root = Path(os.environ["BF_AUDIT"])
    if not root.is_absolute():
        raise ValueError("Use an absolute BF_AUDIT path outside the source tree")
    options = Blood(shared_edges=os.environ.get("BF_AUDIT_SHARED") == "1")
    last = None

    class Paired(CairoRenderer):
        def __init__(self):
            super().__init__()
            self.cached = options.create()
            self.parallel = replace(options, parallel=True).create()

        def render(self, nodes, cfg, /):
            nonlocal last
            frame = super().render(nodes, cfg)
            pixels = self.cached.render(nodes, cfg).pixels()
            cold = _fresh(options.create(), nodes, cfg)
            threaded = self.parallel.render(nodes, cfg).pixels()
            kinds = sorted({type(n.payload).__name__ for n in nodes})
            results = {
                "blood": pixels,
                "kinds": ",".join(kinds),
                "cold_diff": np.count_nonzero(cold != pixels),
                "parallel_diff": np.count_nonzero(threaded != pixels),
            }
            if results["cold_diff"]:
                results["cold"] = cold
            if results["parallel_diff"]:
                results["threaded"] = threaded
            if "RMesh" in kinds:
                results["msaa"] = _fresh(
                    replace(options, samples=4).create(), nodes, cfg
                )
            # Re-render exclusively vector scenes at 4x per axis. No mesh
            # lighting, pixel-defined point sizes or image filtering in this probe.
            if (
                kinds == ["RPath"]
                and not cfg.camera_views
                and cfg.background_opacity == 1
                and cfg.pixel_width * cfg.pixel_height <= 2**20
                and max(cfg.pixel_width, cfg.pixel_height) <= 2048
            ):
                factor = 4
                larger = replace(
                    cfg,
                    pixel_width=cfg.pixel_width * factor,
                    pixel_height=cfg.pixel_height * factor,
                )
                for name, r in [
                    ("hi_cairo", CairoRenderer()),
                    ("hi_blood", options.create()),
                ]:
                    results[name] = _reduce(_fresh(r, nodes, larger), factor)
            last = (frame.pixels(), results)
            return frame

        def close(self):
            self.cached.close()
            self.parallel.close()
            super().close()

    class Audit(fc._FramesTester):
        def check_frame(self, frame_number, frame):
            i = self._frames_compared
            super().check_frame(frame_number, frame)
            if self._file_path.parent.name == "opengl":
                return
            cairo, paired = last
            if not np.array_equal(frame, cairo):
                raise ValueError("The comparison is not the latest draw")
            folder = root / self._file_path.parent.name / self._file_path.stem
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / f"{i:04d}.npz").open("xb") as f:
                np.savez(f, cairo=cairo, **paired)

    Cairo.create = lambda self, preview=None: Paired()
    fc._FramesTester = Audit

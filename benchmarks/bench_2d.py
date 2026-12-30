"""Compare moving 2D snapshots. Both backends receive the same immutable nodes."""

import argparse
import statistics
import time

import numpy as np
from manim import (
    BLUE,
    GOLD,
    PINK,
    RIGHT,
    TAU,
    Annulus,
    Circle,
    LinearGradient,
    ParametricFunction,
    Rectangle,
    Scene,
    Text,
    VGroup,
    tempconfig,
)
from manim.renderer.cairo import CairoRenderer
from manim.renderer.frame import FrameBuilder

from examples.spirograph import arm
from manim_bloodflow import Blood


def cases(extended=False):
    yield (
        "spirograph",
        ParametricFunction(
            lambda t: 2.15 * arm(3 * t) + 1.48 * arm(-4 * t),
            t_range=[0, TAU, TAU / 360],
            stroke_width=8,
        ).set_color([BLUE, PINK]),
    )
    yield (
        "100 circles",
        VGroup(
            *(
                Circle(radius=0.32, stroke_width=3, fill_opacity=0.5, color=BLUE)
                for _ in range(100)
            )
        ).arrange_in_grid(rows=10, buff=0.08),
    )
    yield (
        "gradient",
        Rectangle(width=15, height=9, stroke_width=0).set_fill([BLUE, PINK], opacity=1),
    )

    if extended:
        yield (
            "solid",
            Rectangle(width=15, height=9, stroke_width=0).set_fill(BLUE, opacity=1),
        )
        yield (
            "3 stops",
            Rectangle(width=15, height=9, stroke_width=0).set_fill(
                LinearGradient([BLUE, GOLD, PINK])
            ),
        )
        yield (
            "alpha ramp",
            Rectangle(width=15, height=9, stroke_width=0).set_fill(
                LinearGradient([BLUE, PINK], opacities=[0.1, 0.9])
            ),
        )
        yield (
            "rings",
            VGroup(
                *(
                    Annulus(
                        inner_radius=0.25,
                        outer_radius=0.6,
                        fill_opacity=0.6,
                        color=PINK,
                    )
                    for _ in range(60)
                )
            ).arrange_in_grid(rows=6, buff=0.05),
        )
        yield (
            "text",
            Text("The quick brown fox jumps\nover the lazy dog. 0123456789", width=12),
        )


def compare(w, h, extended=False):
    camera = Scene(renderer=Blood()).camera
    for name, obj in cases(extended):
        builder = FrameBuilder(w, h)
        renderers = [CairoRenderer(), Blood().create()]
        timings = [[], []]
        images = [None, None]
        try:
            for i in range(12):
                obj.shift(0.01 * RIGHT)
                nodes, cfg = builder.build(camera, [obj])
                for j in (0, 1) if i % 2 else (1, 0):
                    start = time.perf_counter()
                    frame = renderers[j].render(nodes, cfg)
                    timings[j].append(1000 * (time.perf_counter() - start))
                    images[j] = frame.pixels()
            cairo, blood = [statistics.median(t[2:]) for t in timings]
            diff = np.abs(np.subtract(images[0], images[1], dtype=np.int16))
            print(
                f"{w}×{h} {name:12} Cairo {cairo:6.2f} ms  Blood {blood:6.2f} ms  last-frame RGB MAE {diff[:, :, :3].mean():.3f}/255",
                flush=True,
            )
        finally:
            for renderer in renderers:
                renderer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--extended",
        action="store_true",
        help="Also draw solid, multi-stop and translucent fills, rings and text",
    )
    args = parser.parse_args()
    for w, h in [(854, 480), (1920, 1080), (3840, 2160)]:
        with tempconfig({"pixel_width": w, "pixel_height": h, "dry_run": True}):
            compare(w, h, args.extended)

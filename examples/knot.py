"""A metallic trefoil and a strand of hot glass. Uses the snapshot API."""

from __future__ import annotations

import argparse
import math
import statistics
import time
from functools import lru_cache

import numpy as np
from manim import (
    DEGREES,
    TAU,
    PbrMaterial,
    PointLight,
    Surface,
    ThreeDScene,
    config,
    tempconfig,
)

from manim_bloodflow import Blood


@lru_cache(maxsize=512)
def _frame(t):
    # A (2,3) torus knot. The torus normal supplies a periodic frame for the
    # tube; no Frenet-frame flips, and the end circles match exactly.
    a, b = 2 * t, 3 * t
    radial = np.array([math.cos(a), math.sin(a), 0])
    up = np.array([0, 0, 1])
    normal = math.cos(b) * radial + math.sin(b) * up
    radius = 2.08 + 0.86 * math.cos(b)
    center = radius * radial + 0.86 * math.sin(b) * up
    tangent = 2 * radius * np.array([-math.sin(a), math.cos(a), 0]) + 3 * 0.86 * (
        -math.sin(b) * radial + math.cos(b) * up
    )
    side = np.cross(normal, tangent / np.linalg.norm(tangent))
    return center, normal, side


def _tube(u, v):
    center, normal, side = _frame(u)
    return center + 0.41 * (math.cos(v) * normal + math.sin(v) * side)


def _filament(u, v):
    center, normal, side = _frame(u)
    a = 5 * u
    return (
        center
        + 0.43 * (math.cos(a) * normal + math.sin(a) * side)
        + 0.048 * (math.cos(v) * normal + math.sin(v) * side)
    )


class Trefoil(ThreeDScene):
    def setup(self):
        self.ambient_light = 0.055
        self.set_camera_orientation(
            phi=18 * DEGREES, theta=-75 * DEGREES, focal_distance=18
        )
        self.light.move_to([-3.5, 4, 5])
        self.light.intensity = 140
        self.add(
            PointLight([4, 1, 1], color="#38CAFF", intensity=135),
            PointLight([-3, -4, -1], color="#FF5633", intensity=165),
        )
        self.add(
            Surface(
                _tube,
                u_range=(0, TAU),
                v_range=(0, TAU),
                resolution=(192, 28),
                color="#479ABB",
                material=PbrMaterial(metallic=0.56, roughness=0.39),
            ),
            Surface(
                _filament,
                u_range=(0, TAU),
                v_range=(0, TAU),
                resolution=(192, 8),
                color="#FD4D21",
                material=PbrMaterial(emissive=(7, 0.64, 0.08)),
            ),
        )

    def construct(self):
        self.begin_ambient_camera_rotation(rate=TAU / 6)
        self.wait(6)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--movie", action="store_true")
    mode.add_argument(
        "--benchmark", action="store_true", help="Time get_image() during camera motion"
    )
    parser.add_argument(
        "--parallel", action="store_true", help="Use Blood workers (BLOOD_THREADS)"
    )
    parser.add_argument("--samples", type=int, choices=(1, 4), default=4)
    parser.add_argument("--bloom", type=float, default=0.95)
    parser.add_argument("--width", type=int, default=960)
    args = parser.parse_args()
    if not 4 <= args.width <= 5460 or args.width % 2:
        parser.error("Expected an even width between 4 and 5460")
    with tempconfig(
        {
            "background_color": "#080D19",
            "pixel_width": args.width,
            "pixel_height": round(args.width * 9 / 32) * 2,
            "frame_rate": 24,
            "disable_caching": True,
            "dry_run": not args.movie,
        }
    ):
        scene = Trefoil(
            renderer=Blood(
                bloom=args.bloom,
                threshold=1.3,
                levels=6,
                reinhard=True,
                samples=args.samples,
                parallel=args.parallel,
            )
        )
        if args.movie:
            scene.render()
        else:
            scene.setup()
            if args.benchmark:
                scene.get_image()
                timings = []
                for i in range(12):
                    scene.camera.set_theta(-75 * DEGREES + i * TAU / 144)
                    start = time.perf_counter()
                    scene.get_image()
                    timings.append(1000 * (time.perf_counter() - start))
                print(
                    f"{args.width}×{config.pixel_height}, {args.samples}×, bloom {args.bloom:g}: "
                    f"{statistics.median(timings[2:]):.1f} ms/frame (median of 10)"
                )
                return
            output = config.get_dir("media_dir") / "bloodflow-trefoil.png"
            output.parent.mkdir(exist_ok=True, parents=True)
            scene.get_image().save(output)
            print(output)


if __name__ == "__main__":
    main()

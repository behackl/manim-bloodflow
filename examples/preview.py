"""Standalone preview for the installed Manim + Bloodflow wheels. No TeX needed."""

import argparse

import numpy as np
from manim import (
    DEGREES,
    TAU,
    Camera,
    CapStyleType,
    Dot,
    ImageMobjectFromCamera,
    LineJointType,
    MultiCamera,
    ParametricFunction,
    PbrMaterial,
    PointLight,
    Rectangle,
    Scene,
    Sphere,
    Surface,
    ThreeDAxes,
    ThreeDScene,
    VMobject,
    tempconfig,
)

from manim_bloodflow import Blood


class Orbit(ThreeDScene):
    def setup(self):
        self.ambient_light = 0.12
        self.light.move_to([-3, -4, 5])
        self.light.intensity = 140
        self.set_camera_orientation(phi=62 * DEGREES, theta=-64 * DEGREES)
        axes = ThreeDAxes(axis_config={"color": "#7588A9"})
        self.add(
            axes,
            PointLight([3, 3, 1], color="#47D6FF", intensity=185),
            Sphere(
                radius=2.24,
                resolution=(64, 48),
                color="#368CBD",
                material=PbrMaterial(metallic=0.36, roughness=0.44),
            ),
        )
        for phase, color in ((0, "#FFB440"), (np.pi, "#8BF7DB")):

            def curve(t, phase=phase):
                radius = 2.66 + 0.84 * np.cos(3 * t + phase)
                return np.array(
                    [
                        radius * np.cos(t),
                        radius * np.sin(t),
                        0.94 * np.sin(3 * t + phase),
                    ]
                )

            self.add(
                ParametricFunction(
                    curve, t_range=(0, TAU, 0.06), color=color, stroke_width=7
                ).set_sort_by_depth(True)
            )

    def construct(self):
        self.begin_ambient_camera_rotation(rate=TAU / 6)
        self.wait(6)


class Glass(ThreeDScene):
    """Two intersecting translucent sheets, with per-face borders."""

    def setup(self):
        self.ambient_light = 0.18
        self.light.move_to([-3, -5, 6])
        self.light.intensity = 165
        self.set_camera_orientation(phi=62 * DEGREES, theta=-63 * DEGREES)
        self.add(PointLight([4, 3, 5], color="#BCE8FF", intensity=110))
        for sign, color, outline in [
            (1, "#19CDDD", "#9DFBFF"),
            (-1, "#FF6940", "#FFE1A8"),
        ]:
            self.add(
                Surface(
                    lambda u, v, sign=sign: [
                        u,
                        v,
                        sign * 1.35 * np.sin(u) * np.cos(v * 0.9),
                    ],
                    u_range=(-4.3, 4.3),
                    v_range=(-2.7, 2.7),
                    resolution=(26, 16),
                    fill_color=color,
                    fill_opacity=0.56,
                    stroke_color=outline,
                    stroke_width=1.6,
                    stroke_opacity=0.7,
                    material=PbrMaterial(roughness=0.65),
                )
            )

    def construct(self):
        self.begin_ambient_camera_rotation(rate=TAU / 6)
        self.wait(6)


class Strokes(Scene):
    def setup(self):
        for x, color, cap, join in [
            (-4.4, "#52DACE", CapStyleType.BUTT, LineJointType.BEVEL),
            (0, "#FFA454", CapStyleType.ROUND, LineJointType.ROUND),
            (4.4, "#BBABFF", CapStyleType.SQUARE, LineJointType.MITER),
        ]:
            path = VMobject(
                stroke_width=76, stroke_color=color, cap_style=cap, joint_type=join
            )
            path.set_points_as_corners(
                [[x - 1.6, -1.7, 0], [x, 1.7, 0], [x + 1.6, -1.7, 0]]
            )
            self.add(path)


class Inset(Scene):
    def __init__(self, **kwargs):
        kwargs.setdefault("camera_class", MultiCamera)
        super().__init__(**kwargs)

    def setup(self):
        def wave(x):
            return np.array([x, 0.92 * np.sin(x * 2) - 1.9, 0])

        focus = Camera(frame_width=2.5, frame_height=1.25, background_color="#132640")
        focus.frame.move_to(wave(-1.25))
        display = ImageMobjectFromCamera(focus).set(width=6).move_to([2.9, 1.8, 0])
        display.add_display_frame(stroke_color="#8BF7DB")
        self.camera.add_image_mobject_from_camera(display)
        graph = ParametricFunction(
            wave, t_range=(-6, 6, 0.04), color="#8BF7DB", stroke_width=3
        )
        points = [
            Dot(wave(x), radius=0.056, color="#FFB440") for x in np.linspace(-6, 6, 49)
        ]
        frame = Rectangle(
            width=2.5, height=1.25, stroke_color="#FFB440", stroke_width=2
        ).move_to(focus.frame)
        self.add(graph, *points, frame, display)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--movie",
        action="store_true",
        help="Render the six-second orbit instead of stills",
    )
    parser.add_argument(
        "--glass",
        action="store_true",
        help="Use intersecting glass surfaces for --movie",
    )
    parser.add_argument(
        "--parallel",
        action="store_true",
        help="Enable the Blood worker pool; set BLOOD_THREADS before launch",
    )
    args = parser.parse_args()
    with tempconfig(
        {
            "pixel_width": 960,
            "pixel_height": 540,
            "frame_rate": 24,
            "disable_caching": True,
            "dry_run": not args.movie,
            "background_color": "#0A1020",
        }
    ):
        renderer = Blood(samples=4, parallel=args.parallel)
        orbit = Orbit(renderer=renderer)
        if args.movie:
            movie = Glass(renderer=renderer) if args.glass else orbit
            movie.render()
            return
        inset = Inset(renderer=renderer)
        for scene in (
            orbit,
            inset,
            Glass(renderer=renderer),
            Strokes(renderer=renderer),
        ):
            scene.setup()
            scene.get_image().save(f"{type(scene).__name__}.png")


if __name__ == "__main__":
    main()

"""A pair of counter-rotating arms drawing a seven-lobed hypotrochoid."""

import numpy as np
from manim import (
    BLUE,
    ORIGIN,
    PINK,
    PURPLE,
    TAU,
    TEAL,
    YELLOW,
    Circle,
    Create,
    Dot,
    FadeOut,
    Line,
    ParametricFunction,
    Scene,
    ValueTracker,
    VGroup,
    always_redraw,
    linear,
)

from manim_bloodflow import Blood


def arm(angle):
    return np.array([np.cos(angle), np.sin(angle), 0.0])


class Spirograph(Scene):
    def __init__(self, **kwargs):
        kwargs.setdefault("renderer", Blood())
        super().__init__(**kwargs)

    def construct(self):
        def joint(t):
            return 2.15 * arm(3 * t)

        def pen(t):
            return joint(t) + 1.48 * arm(-4 * t)

        clock = ValueTracker(0)
        orbit = Circle(radius=2.15, color=BLUE, stroke_opacity=0.45)
        curve = ParametricFunction(pen, t_range=[0, TAU, TAU / 360], stroke_width=8)
        curve.set_color([TEAL, BLUE, PURPLE, PINK])

        @always_redraw
        def compass():
            t = clock.get_value()
            return VGroup(
                Line(ORIGIN, joint(t), color=BLUE),
                Line(joint(t), pen(t), color=YELLOW),
                Dot(joint(t), color=BLUE),
                Dot(pen(t), radius=0.13, color=YELLOW),
            )

        self.add(orbit, curve, compass)
        self.play(
            Create(curve), clock.animate.set_value(TAU), run_time=7, rate_func=linear
        )
        compass.clear_updaters()
        self.play(FadeOut(compass), FadeOut(orbit), run_time=0.5)
        self.wait(1)

"""Moving Manim workloads on identical paint/material snapshots, no video encoding."""

import argparse
import statistics
import time
from pathlib import Path
from unittest.mock import patch

import numpy as np
from manim import (
    BLUE,
    DEGREES,
    RIGHT,
    YELLOW,
    Camera,
    Circle,
    ColorField,
    Cube,
    Dodecahedron,
    Dot,
    ImageMobject,
    ImageMobjectFromCamera,
    MathTex,
    MultiCamera,
    NumberPlane,
    PMobject,
    Rectangle,
    Scene,
    Sphere,
    Surface,
    ThreeDAxes,
    ThreeDScene,
    VGroup,
    tempconfig,
)
from manim.renderer.cairo import CairoRenderer
from manim.renderer.frame import FrameBuilder
from manim.renderer.snapshot import RMesh
from PIL import Image

from examples.knot import Trefoil
from manim_bloodflow import Blood


def benchmark_config(width):
    return tempconfig(
        {
            "pixel_width": width,
            "pixel_height": round(width * 9 / 16),
            "dry_run": True,
            "verbosity": "ERROR",
            "background_color": "#080D19",
        }
    )


def surfaces():
    for resolution in [(8, 6), (24, 16), (64, 48)]:
        scene = ThreeDScene(renderer=Blood())
        scene.set_camera_orientation(phi=55 * DEGREES, theta=-65 * DEGREES)
        scene.add(Sphere(radius=3, resolution=resolution, color=BLUE))
        yield f"sphere-{resolution[0]}", scene
    scene = ThreeDScene(renderer=Blood())
    scene.set_camera_orientation(phi=55 * DEGREES, theta=-65 * DEGREES)
    scene.add(
        Surface(
            lambda u, v: np.array([u, v, 1.3 * np.sin(u) * np.cos(v)]),
            u_range=(-4, 4),
            v_range=(-3, 3),
            resolution=(40, 30),
        )
    )
    yield "wave", scene
    scene.add(ThreeDAxes())
    yield "wave + axes", scene
    for name, obj in [("cube alpha", Cube()), ("outlined", Dodecahedron())]:
        scene = ThreeDScene(renderer=Blood())
        scene.set_camera_orientation(phi=55 * DEGREES, theta=-65 * DEGREES)
        scene.add(obj.scale(2))
        yield name, scene
    scene = Trefoil(renderer=Blood())
    scene.setup()
    yield "trefoil", scene


def surface_frames(scene, count):
    theta = scene.camera.get_theta()
    for i in range(count):
        scene.camera.set_theta(theta + 2 * i * DEGREES)
        yield scene.mobjects


def flat_cases(count):
    plane = NumberPlane()
    curve = plane.plot(lambda x: 2 * np.sin(x), x_range=[-6, 6, 0.02], color=YELLOW)
    dot = Dot(color=YELLOW)

    def trace():
        for x in np.linspace(-5, 5, count):
            dot.move_to(plane.c2p(x, 2 * np.sin(x)))
            yield [plane, curve, dot]

    yield "trace", trace()
    formula = MathTex(r"\sum_{k=0}^{n} {n \choose k} x^k = (1+x)^n").scale_to_fit_width(
        3.0
    )
    page = VGroup(*(formula.copy() for _ in range(28))).arrange_in_grid(
        rows=7, cols=4, buff=0.25
    )

    def move(front):
        for x in np.linspace(-5, 5, count):
            dot.move_to([x, 0, 0])
            yield [page, dot] if front else [dot, page]

    yield "math + dot", move(True)
    yield "dot + math", move(False)

    def markers():
        dots = [Dot(radius=0.12, color=BLUE) for _ in range(7)]
        for i in range(count):
            for j, marker in enumerate(dots):
                x = (-1) ** j * (4.4 + 0.7 * np.sin(i * 0.25 + j))
                y = (-1) ** (j // 2 + j) * (2.2 + 0.65 * np.cos(i * 0.29 + j))
                marker.move_to([x, y, 0])
            yield [*dots, page]

    yield "7 markers", markers()

    def translate(group):
        for _ in range(count):
            group.shift(0.01 * RIGHT)
            yield [group]

    yield "moving math", translate(page)
    dots = VGroup(*(Dot(radius=0.04, color=BLUE) for _ in range(600))).arrange_in_grid(
        rows=20, cols=30, buff=0.24
    )
    yield "600 dots", translate(dots)
    line = plane.plot(
        lambda x: 2 * np.sin(21 * x) * np.cos(x), x_range=[-6, 6, 0.003], color=YELLOW
    )
    yield "dense plot", translate(line)
    # A panning raster layer (e.g. data from an external solver), at the
    # default bicubic filter. No image I/O inside or outside the timing loop.
    y, x = np.mgrid[-1:1:360j, -1:1:640j]
    z = np.sin(40 * (x * x + y * y)) * np.exp(-2 * (x * x + y * y))
    rgb = np.stack([120 + 110 * z, 120 - 90 * z, 130 + 90 * x], axis=-1).astype(
        np.uint8
    )
    image = ImageMobject(rgb)
    image.width = 14.5
    yield "panning image", translate(image)
    alpha = np.rint(128 + 120 * z).astype(np.uint8)
    overlay = ImageMobject(np.dstack((rgb, alpha)))
    overlay.width = 14.5
    yield "alpha image", translate(overlay)
    yield "tilted image", translate(image.rotate(8 * DEGREES))

    # One shared field, not a separately premultiplied texture per stripe.
    field = ColorField(
        np.dstack((rgb, alpha)) / 255, [[-7, 4, 0], [7, 4, 0], [-7, -4, 0]]
    )

    def fade():
        stripes = [
            Rectangle(width=0.4, height=7, stroke_width=0).shift(x * RIGHT)
            for x in np.linspace(-6.75, 6.75, 32)
        ]
        for i in range(count):
            for j, stripe in enumerate(stripes):
                stripe.set_fill(field.with_opacity(((i + j) % 32 + 1) / 32))
            yield stripes

    yield "field fade", fade()
    cloud = PMobject(stroke_width=4)
    cloud.add_points(
        np.random.default_rng(42).uniform([-7, -3.95, 0], [7, 3.95, 0], (100000, 3)),
        color="#00FFFF",
    )
    yield "100k points", translate(cloud)


def planar_scenes(count):
    scene = Scene(renderer=Blood())
    for name, frames in flat_cases(count):
        yield name, scene, frames
    inset = Scene(camera_class=MultiCamera, renderer=Blood())
    focus = Camera(frame_width=4, frame_height=3)
    display = ImageMobjectFromCamera(focus).move_to([3, 1, 0])
    inset.camera.add_image_mobject_from_camera(display)
    inset.add(Circle(), display.add_display_frame())

    def pan():
        for x in np.linspace(-1, 1, count):
            focus.frame.move_to([x, 0, 0])
            yield inset.mobjects

    yield "pan inset", inset, pan()


def measure_stages(name, scene, frames, options, build):
    """Split one draw into extraction, preparation and binding/native time.

    Capture *all* native calls, including subviews, prefix saves and patches.
    Count the bytes passed to the renderer, not the size of Python objects.
    """
    from manim_bloodflow import native

    draw = native._render
    renderer = Blood(parallel=options.parallel).create()
    timings = []

    def timed(fn, pixels, packet):
        nonlocal elapsed, size
        size += len(packet)
        start = time.perf_counter()
        result = draw(fn, pixels, packet)
        elapsed += time.perf_counter() - start
        return result

    try:
        with patch.object(native, "_render", timed):
            for objects in frames:
                elapsed = size = 0
                start = time.perf_counter()
                nodes, cfg = build.build(scene.camera, objects, scene.ambient_light)
                ready = time.perf_counter()
                frame = renderer.render(nodes, cfg)
                end = time.perf_counter()
                timings.append(
                    [
                        1000 * (ready - start),
                        1000 * (end - ready - elapsed),
                        1000 * elapsed,
                        1000 * (end - start),
                        size / 1e6,
                    ]
                )
                del frame
    finally:
        renderer.close()
    print(
        f"{name:16s}",
        *(f"{v:9.3f}" for v in np.median(timings[2:], axis=0)),
        flush=True,
    )


def measure(name, scene, frames, options, meshes):
    build = FrameBuilder(options.width, round(options.width * 9 / 16))
    if options.stages:
        measure_stages(name, scene, frames, options, build)
        return
    renderers = {
        "Cairo": CairoRenderer(),
        "Blood": Blood(parallel=options.parallel).create(),
    }
    if meshes:
        renderers["Blood4"] = Blood(samples=4, parallel=options.parallel).create()
    times = {key: [] for key in ["extract", *renderers]}
    try:
        for i, objects in enumerate(frames):
            start = time.perf_counter()
            nodes, cfg = build.build(scene.camera, objects, scene.ambient_light)
            times["extract"].append(1000 * (time.perf_counter() - start))
            keys = list(renderers)
            shift = i % len(keys)
            for key in keys[shift:] + keys[:shift]:
                start = time.perf_counter()
                frame = renderers[key].render(nodes, cfg)
                times[key].append(1000 * (time.perf_counter() - start))
                if i == 0 and options.save:
                    Image.fromarray(frame.pixels()).save(
                        options.save / f"{name}-{key}.png"
                    )
                del frame
        triangles = sum(
            len(n.payload.triangles) for n in nodes if isinstance(n.payload, RMesh)
        )
        stats = "  ".join(
            f"{key} {statistics.median(values[2:]):7.2f}"
            for key, values in times.items()
        )
        print(
            f"{name:14} {len(nodes):4} nodes {triangles:5} tris  {stats} ms", flush=True
        )
    finally:
        for renderer in renderers.values():
            renderer.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--parallel", action="store_true", help="Use Blood workers (BLOOD_THREADS)"
    )
    parser.add_argument(
        "--stages",
        action="store_true",
        help="Split Blood 1x into extraction, adapter and native time",
    )
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument(
        "--frames", type=int, default=6, help="Timed frames after two warm-ups"
    )
    parser.add_argument("--suite", choices=("2d", "3d", "all"), default="all")
    parser.add_argument(
        "--save", type=Path, help="Save the first frame from each renderer"
    )
    args = parser.parse_args()
    if args.frames < 1:
        parser.error("Need at least one timed frame")
    if args.save:
        args.save.mkdir(parents=True, exist_ok=True)
    if args.stages:
        if args.save:
            parser.error("--save is only for renderer comparisons")
        print("scene               extract   adapter    native     total  MB/frame")
    count = args.frames + 2
    with benchmark_config(args.width):
        if args.suite != "2d":
            for name, scene in surfaces():
                measure(name, scene, surface_frames(scene, count), args, True)
        if args.suite != "3d":
            for name, scene, frames in planar_scenes(count):
                measure(name, scene, frames, args, False)


if __name__ == "__main__":
    main()

"""Exercise Manim's snapshot boundary and the actual native library."""

import unittest
from contextlib import closing
from dataclasses import replace
from unittest.mock import patch

import numpy as np
import pytest
from manim import (
    BLACK,
    WHITE,
    Camera,
    CapStyleType,
    Circle,
    ColorField,
    CubicBezier,
    Dot,
    ImageMobject,
    ImageMobjectFromCamera,
    Line,
    LineJointType,
    MeshMobject,
    MultiCamera,
    PbrMaterial,
    PMobject,
    Polygon,
    Scene,
    Sphere,
    Square,
    ThreeDAxes,
    ThreeDScene,
    UnlitMaterial,
    VMobject,
    tempconfig,
)
from manim.renderer._lighting import shade
from manim.renderer._view import eye
from manim.renderer.cairo import CairoRenderer
from manim.renderer.frame import FrameBuilder
from manim.renderer.protocol import CapabilityError, RendererFactory
from manim.utils.bezier import split_bezier
from PIL import Image
from PIL.Image import Resampling

from manim_bloodflow import Blood, damage, encoding, native


def triangle(z, color=WHITE, material=None):
    p = np.array([[-3.0, -2.0, 0.0], [3.0, -2.0, 0.0], [0.0, 3.0, 0.0]])
    p[:, 2] = z
    return MeshMobject(
        points=p,
        triangles=np.array([[0, 1, 2]]),
        color=color,
        material=material or UnlitMaterial(),
    )


def fresh_pixels(nodes, config, options=None):
    with closing((options or Blood()).create()) as renderer:
        return renderer.render(nodes, config).pixels()


class SnapshotTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(
            tempconfig(
                {
                    "pixel_width": 161,
                    "pixel_height": 91,
                    "dry_run": True,
                    "background_color": BLACK,
                }
            )
        )
        self.enterContext(
            patch.object(
                CairoRenderer,
                "__init__",
                side_effect=AssertionError("unexpected Cairo draw"),
            )
        )
        self.scene = ThreeDScene(renderer=Blood())
        self.builder = FrameBuilder(161, 91)

    def renderer(self, options=None):
        return self.enterContext(closing((options or Blood()).create()))

    def image(self, *objects, options=None):
        nodes, config = self.builder.build(
            self.scene.camera, [self.scene.light, *objects]
        )
        return fresh_pixels(nodes, config, options)

    def test_camera_views_share_copies_not_pixels_across_frames(self):
        main = MultiCamera()
        left = Camera(frame_width=2, frame_height=2)
        right = Camera(frame_width=2, frame_height=2)
        view = ImageMobjectFromCamera(left).move_to([-4, 2, 0])
        copy = view.copy().move_to([0, 2, 0])
        other = ImageMobjectFromCamera(right).move_to([4, 2, 0])
        for display in (view, other):
            main.add_image_mobject_from_camera(display)
        a = Dot([-3, -2, 0], color="#FF0000", radius=0.5)
        b = Dot([3, -2, 0], color="#00FF00", radius=0.5)
        objects = [a, b, view, copy, other]
        renderer = self.renderer(Blood(parallel=True))
        for i in range(5):
            left.frame.move_to(a if i % 2 else b)
            right.frame.move_to(b if i % 2 else a)
            if i == 3:
                view.scale(0.7)
            nodes, cfg = self.builder.build(main, objects)
            frame = renderer.render(nodes, cfg).pixels()
            expected = (
                [[255, 0], [255, 0], [0, 255]]
                if i % 2
                else [[0, 255], [0, 255], [255, 0]]
            )
            assert frame[22, [35, 80, 126], :2].tolist() == expected
            np.testing.assert_array_equal(frame, fresh_pixels(nodes, cfg))
            frame[:] = 0
        targets = list(renderer._views.values())
        assert len(targets) == 2
        assert (
            not renderer.render(nodes, replace(cfg, camera_views=()))
            .pixels()[22, :, :3]
            .any()
        )
        assert all(not target.state.accepts_work for target in targets)

    def test_translucent_camera_view_is_not_premultiplied_twice(self):
        camera = MultiCamera(background_color="#0000FF")
        source = Camera(background_color="#FF0000", background_opacity=0.5)
        display = ImageMobjectFromCamera(source)
        camera.add_image_mobject_from_camera(display)
        renderer = self.renderer()
        nodes, cfg = self.builder.build(camera, [display])
        pixel = renderer.render(nodes, cfg).pixels()[45, 80]
        np.testing.assert_allclose(pixel, [128, 0, 127, 255], atol=1)
        invalid = replace(cfg.camera_views[0], config=cfg)
        with pytest.raises(CapabilityError):
            renderer.render(nodes, replace(cfg, camera_views=(invalid,)))

    def test_point_sets_cross_bands_in_painter_order(self):
        main = Scene(renderer=Blood()).camera
        dots = PMobject(stroke_width=5)
        dots.add_points(
            np.array([[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [20.0, 0.0, 0.0]]),
            rgbas=np.array(
                [[1.0, 0.0, 0.0, 1.0], [0.0, 0.0, 1.0, 0.5], [1.0, 1.0, 1.0, 1.0]]
            ),
        )
        white = Square(
            fill_color=WHITE, fill_opacity=1, stroke_width=0, side_length=0.16
        )
        serial = self.renderer()
        parallel = self.renderer(Blood(parallel=True))
        for row in (32, 64, 90, 0, 45):
            target = [0.0, (45 - row) * main.frame_height / 91, 0.0]
            dots.shift(np.array(target) - dots.points[0])
            white.move_to(target)
            nodes, cfg = self.builder.build(main, [dots, white])
            frame = parallel.render(nodes, cfg).pixels()
            np.testing.assert_array_equal(frame, serial.render(nodes, cfg).pixels())
            assert frame[row, 80].tolist() == [255, 255, 255, 255]
            assert frame[row, 78].tolist() == [128, 0, 127, 255]
            assert frame[row, 77].tolist() == [0, 0, 0, 255]
            assert (frame[:, :, 0] > 0).sum() == (15 if row in (0, 90) else 25)

    def test_nonfinite_point_does_not_move_the_whole_cloud_to_the_origin(self):
        cloud = PMobject().add_points(np.array([[np.nan, 0, 0], [3.0, 0, 0]]))
        with pytest.raises(CapabilityError, match="finite"):
            self.image(cloud)

    def test_truncated_point_set_rejected(self):
        cloud = PMobject().add_points(np.array([[0.0, 0.0, 0.0]]))
        nodes, cfg = self.builder.build(self.scene.camera, [cloud])
        packet = (
            b"BFC1" + bytes(4) + encoding._points(nodes[0], cfg, *encoding._view(cfg))
        )
        for parallel in (False, True):
            with pytest.raises(ValueError, match="status -2"):
                native.draw(10, 11, packet[:-1], parallel=parallel)

    def test_mesh_placement_is_not_baked_into_cached_geometry(self):
        renderer = self.renderer()
        mesh = triangle(0)
        for x in (-3, 3, -3):
            mesh.move_to([x, 0, 0])
            nodes, cfg = self.builder.build(self.scene.camera, [mesh])
            pixels = renderer.render(nodes, cfg).pixels()
            assert pixels[45, 80 + 11 * x, 0] == 255
            assert pixels[45, 80 - 11 * x, 0] == 0

    def test_coplanar_depth_does_not_depend_on_triangulation(self):
        corners = np.array([[-3, -3, 0.1], [3, -3, 0.1], [3, 3, 0.1], [-3, 3, 0.1]])

        def quad(faces, color):
            return MeshMobject(
                points=corners.copy(),
                triangles=np.array(faces),
                color=color,
                material=UnlitMaterial(),
            )

        a = quad([[0, 1, 2], [0, 2, 3]], "#ff0000")
        b = quad([[0, 1, 3], [1, 2, 3]], "#00ff00")
        for samples in (1, 4):
            for parallel in (False, True):
                options = Blood(samples=samples, parallel=parallel)
                np.testing.assert_array_equal(
                    self.image(a, b, options=options), self.image(b, options=options)
                )

    def test_open_caps_and_depth_stroke_limit(self):
        images = {}
        for cap in CapStyleType:
            line = Line(
                [0, 0, 0],
                [2, 0, 0],
                stroke_width=140,
                cap_style=cap,
                joint_type=LineJointType.ROUND,
            )
            images[cap] = self.image(line)[:, :, 0]
        # Start is at (80.5, 45.5), radius just under eight pixels.
        np.testing.assert_array_equal(
            images[CapStyleType.AUTO], images[CapStyleType.BUTT]
        )
        assert images[CapStyleType.BUTT][45, [76, 80, 81]].tolist() == [0, 128, 255]
        assert images[CapStyleType.ROUND][[45, 39], [76, 74]].tolist() == [255, 0]
        assert images[CapStyleType.SQUARE][[45, 39], [76, 74]].tolist() == [255, 255]
        for options in (
            {"cap_style": CapStyleType.BUTT},
            {"joint_type": LineJointType.MITER},
        ):
            with pytest.raises(CapabilityError, match="round and automatic"):
                self.image(triangle(0), Line(**options).set_sort_by_depth(True))

    def test_closed_joins_and_translucent_coverage(self):
        # The top-right corner is the seam; both directions must join there,
        # ignoring square caps. The inside of the bend must not blend twice.
        points = np.array(
            [[0, 0, 0], [-3, 0, 0], [-3, -3, 0], [0, -3, 0], [0, 0, 0]], dtype=float
        )
        # Leave a gap that is visible to f32 rounding but within tolerance.
        points[-1, 0] = 8e-7
        for joint, samples in [
            (LineJointType.BEVEL, [0, 0]),
            (LineJointType.ROUND, [128, 0]),
            (LineJointType.MITER, [128, 128]),
            (LineJointType.AUTO, [128, 128]),
        ]:
            for vertices in (points, points[::-1]):
                path = VMobject(
                    stroke_width=140,
                    stroke_opacity=0.5,
                    color=WHITE,
                    joint_type=joint,
                    cap_style=CapStyleType.SQUARE,
                ).set_points_as_corners(vertices)
                img = self.image(path)
                assert img[[40, 38], [85, 87], 0].tolist() == samples
                assert img[48, 77, 0] == img[:, :, 0].max() == 128
                np.testing.assert_array_equal(
                    img, self.image(path, options=Blood(parallel=True))
                )

    def test_acute_miter_bounds_and_bevel_fallback(self):
        path = VMobject(stroke_width=100, joint_type=LineJointType.MITER)
        path.set_points_as_corners([[-2, 0, 0], [0, 0, 0], [-2, 1, 0]])
        assert self.image(path)[49, 96, 0] == 255
        nodes, cfg = self.builder.build(self.scene.camera, [path])
        assert damage._bounds(nodes[0], encoding._Batch(cfg, {}, {}, {}))[2] > 96
        path.set_points_as_corners([[-2, 0, 0], [0, 0, 0], [-2, 0.1, 0]])
        clipped = self.image(path)
        path.joint_type = LineJointType.BEVEL
        np.testing.assert_array_equal(clipped, self.image(path))

    def test_short_cap_handle_does_not_taper_the_stroke(self):
        # The vertical tangent turns horizontal within a fraction of a pixel.
        # Splitting the same curve must not change the width of its body.
        _, cfg = self.builder.build(self.scene.camera, [])
        scale, offset = encoding._view(cfg)
        pixels = np.array([[10, 50], [10, 50.001], [80, 50], [90, 50]])
        points = np.column_stack(((pixels - offset) / scale, np.zeros(4)))
        width = 10 / (encoding.STROKE_WIDTH_UNIT * scale[0])
        for controls in (points, split_bezier(points, 0.5)):
            for order in (controls, controls[::-1]):
                path = VMobject(color=WHITE, stroke_width=width).set_points(order)
                img = self.image(path)
                assert np.all(img[45:55, 10:90, 0] == 255)
                assert not img[:45, 10:90, 0].any()
                assert not img[55:, 10:90, 0].any()
                np.testing.assert_array_equal(
                    img, self.image(path, options=Blood(parallel=True))
                )

    def test_short_butt_stroke_turns_continuously(self):
        # Cross the 0.1px taper threshold on a chord shorter than its radius.
        header = b"BFC1" + bytes(4) + native.cubic_header(b"", b"\xff" * 4, 40, (1, 2))

        def stroke(h):
            x = np.linspace(20, 22.5, 4)
            points = np.column_stack((x, [24, 24 + h, 24 + h, 24])).astype("<f4")
            return native.draw(48, 48, header + points.tobytes())[:, :, 3]

        np.testing.assert_allclose(stroke(0.0836), stroke(0.0837), atol=2)

    def test_curved_caps_use_endpoint_tangents(self):
        # Quarter circle: vertical at the start, horizontal at the end.
        arc = np.array([[36, 32], [36, 21], [27, 12], [16, 12]], dtype=float)
        for cap, extension in [(1, 0), (2, 5)]:
            for reverse in (False, True):
                for collapsed in (False, True):
                    # If the first handle coincides with the anchor, the
                    # second still gives the limiting direction.
                    points = arc.copy()
                    if collapsed:
                        points[1:3] = [[36, 32], [36, 12]]
                    # Leading/trailing zero cubics carry no direction.
                    points = np.vstack(
                        [
                            np.tile(points[0], (4, 1)),
                            points,
                            np.tile(points[-1], (4, 1)),
                        ]
                    )
                    packet = bytearray(b"BFC1" + bytes(4))
                    native.append_path(
                        packet,
                        points[::-1] if reverse else points,
                        [(0, 12)],
                        0,
                        10,
                        (0, 0, 0, 0),
                        [b"", b"", bytes([255] * 4)],
                        stroke_style=(cap, 2),
                    )
                    img = native.draw(48, 48, packet)
                    alpha = img[:, :, 3]
                    assert not alpha[32 + extension :].any()
                    assert not alpha[:, : 16 - extension].any()
                    assert np.all(alpha[31 + extension, 32:40] == 255)
                    assert np.all(alpha[8:16, 16 - extension] == 255)
                    np.testing.assert_array_equal(
                        img, native.draw(48, 48, packet, parallel=True)
                    )

    def test_shared_edges_resolve_coverage_before_blending(self):
        # Two half pixels can form one opaque pixel, or cover the same
        # half twice. Independently blending 50% coverage cannot tell.
        self.scene.camera.background_opacity = 0
        left = Square(
            side_length=2, stroke_width=0, fill_opacity=1, fill_color="#FF0000"
        ).shift([-1, 0, 0])
        right = left.copy().shift([2, 0, 0]).set_fill("#0000FF")
        opts = Blood(shared_edges=True)
        renderer = self.renderer(opts)

        def center(*objects):
            nodes, cfg = self.builder.build(self.scene.camera, list(objects))
            img = renderer.render(nodes, cfg).pixels()
            np.testing.assert_array_equal(
                img, self.image(*objects, options=replace(opts, parallel=True))
            )
            return img[45, 80].tolist()

        assert center(left, right) == [128, 0, 128, 255]
        assert center(right, left) == [128, 0, 128, 255]
        assert center(left, right) == [128, 0, 128, 255]
        right.shift([-2, 0, 0])
        assert center(left, right) == [0, 0, 255, 128]
        right.set_fill(opacity=0.5)
        assert center(left, right) == [128, 0, 128, 128]
        assert center(right, left) == [255, 0, 0, 128]

    def test_shared_edges_diagonal_and_hole(self):
        # Opposite triangles meet on exact pixel centers. They are
        # separate draws; a hole, in contrast, is part of one winding.
        packet = bytearray(b"BFC1" + bytes(4) + b"\xfb\xff\xff\xff")

        def fill(color, *paths):
            data = []
            contours = []
            for path in paths:
                start = len(data)
                data.extend(np.repeat([*path, path[0]], 4, axis=0)[2:-2])
                contours.append((start, len(data)))
            native.append_path(
                packet, data, contours, 0, 0, (0, 0, 0, 0), [b"", bytes(color), b""]
            )

        a, b, c, d = [[0, 0], [64, 0], [64, 64], [0, 64]]
        fill([255, 0, 0, 255], [a, b, c])
        fill([0, 0, 255, 255], [a, d, c])
        fill([0, 255, 0, 255], [a, b, c, d], [[1, 1], [1, 63], [63, 63], [63, 1]])
        img = native.draw(64, 64, packet)
        assert np.all(img[:, :, 3] == 255)
        assert np.all(img[:, 0] == [0, 255, 0, 255])
        assert img[32, 32].tolist() == [128, 0, 128, 255]
        assert img[32, 31].tolist() == [0, 0, 255, 255]
        assert img[31, 32].tolist() == [255, 0, 0, 255]
        np.testing.assert_array_equal(img, native.draw(64, 64, packet, parallel=True))

    def test_styled_compound_stroke_paints(self):
        # Two opposite strokes cross a band boundary. The background has
        # square ends; the narrower gradient uses butt ends and blends once.
        packet = bytearray(b"BFC1" + bytes(4))
        xy = np.repeat([[12, 32], [40, 32], [40, 32], [12, 32]], 2, axis=0)
        native.append_path(
            packet,
            xy,
            [(0, 4), (4, 8)],
            12,
            8,
            (12, 32, 40, 32),
            [bytes([0, 255, 0, 255]), b"", bytes([255, 0, 0, 128, 0, 0, 255, 128])],
            back_style=(2, 0),
            stroke_style=(1, 0),
        )
        img = native.draw(52, 48, packet)
        assert img[31, 8].tolist() == img[32, 44].tolist() == [0, 255, 0, 255]
        assert img[32, 13, 0] > img[32, 13, 2]
        assert img[32, 38, 0] < img[32, 38, 2]
        assert np.all(img[28:36, 12:40, 1] == 127)
        np.testing.assert_array_equal(img, native.draw(52, 48, packet, parallel=True))
        packet[12] = 3
        with pytest.raises(ValueError):
            native.draw(52, 48, packet)

    def test_opaque_stroke_and_fill_cross_a_mesh(self):
        plane = triangle(0, "#0000FF").scale(2)
        line = Line([-2, 0, -2], [2, 0, 2], color="#FF0000", stroke_width=32)
        square = Square(stroke_width=0, fill_color="#FF0000", fill_opacity=1).rotate(
            -np.pi / 4, axis=np.array([0, 1, 0])
        )
        for path in (line, square):
            path.set_sort_by_depth(True)
            for samples in (1, 4):
                opts = Blood(samples=samples)
                image = self.image(path, plane, options=opts)
                assert image[45, 75, :3].tolist() == [0, 0, 255]
                assert image[45, 85, :3].tolist() == [255, 0, 0]
                if samples == 4:
                    assert image[45, 80, :3].tolist() == [188, 0, 188]
                other = self.image(plane, path, options=replace(opts, parallel=True))
                np.testing.assert_array_equal(other[:, [75, 85]], image[:, [75, 85]])

    def test_depth_fill_clips_the_fan_not_just_the_boundary(self):
        # Only the first corner is visible. The opposite edge is entirely
        # behind the eye, but its fan triangle supplies the whole fill.
        points = [(0, -2, 0), (3, 2, 25), (-3, 2, 25)]
        plane = triangle(-2, "#0000FF").scale(2)
        mesh = triangle(0, "#FF0000")
        mesh.points = np.array(points, dtype=float)
        for opts in (Blood(samples=1), Blood(samples=4, parallel=True)):
            expected = self.image(plane, mesh, options=opts)
            assert expected[45, 80, 0] == 255
            for i in range(3):
                path = Polygon(
                    *(points[i:] + points[:i]),
                    stroke_width=0,
                    fill_color="#FF0000",
                    fill_opacity=1,
                ).set_sort_by_depth(True)
                np.testing.assert_array_equal(
                    self.image(plane, path, options=opts), expected
                )

    def test_stroke_depth_is_perspective_correct_and_clipped(self):
        # A screen-space midpoint between z=-10 and z=10 (focal 20)
        # would give z=0. Correct perspective interpolation gives z=5.
        plane = triangle(3, "#0000FF").scale(2)

        def line(a, b):
            return Line(a, b, color="#FF0000", stroke_width=32).set_sort_by_depth(True)

        path = line([-3, 0, -10], [1, 0, 10])
        assert self.image(path, plane)[45, 80, :3].tolist() == [255, 0, 0]
        hidden = line([-2, 0, 21], [2, 0, 21])
        np.testing.assert_array_equal(self.image(plane, hidden), self.image(plane))
        clipped = line([-2, 0, 4], [1, 0, 22])
        assert self.image(plane, clipped)[45, 80, 0] == 255

    def test_projected_flat_cubic_retains_its_depth_and_round_caps(self):
        curve = CubicBezier(
            *map(np.array, [[-2.0, 0, -1], [-1.0, 0, 2], [1.0, 0, 2], [2.0, 0, -1]]),
            color="#FF0000",
            stroke_width=32,
        ).set_sort_by_depth(True)
        plane = triangle(0, "#0000FF").scale(4)
        img = self.image(plane, curve)
        assert img[45, 80, 0] == 255
        assert img[45, 60, 0] == 0
        cap = Line(
            [0, 0, 1], [2, 0, 1], color="#FF0000", stroke_width=40
        ).set_sort_by_depth(True)
        img = self.image(plane, cap)
        assert img[45, 78, 0] == 255
        assert img[43, 78, 0] == 0

    def test_subpixel_depth_bow_crosses_plane(self):
        plane = triangle(0, "#0000FF").scale(4)
        # z(t) = -.002 + .024 t(1-t) crosses z=0 at x ≈ ±3.27.
        pts = np.column_stack(
            (np.linspace(-4, 4, 4), np.zeros(4), [-0.002, 0.006, 0.006, -0.002])
        )
        for controls in (pts, split_bezier(pts, 0.5)):
            curve = VMobject(color="#FF0000", stroke_width=32).set_points(controls)
            img = self.image(plane, curve.set_sort_by_depth(True))
            assert np.all(img[45, 45:116, 0] == 255)
            assert img[45, 39, 0] == img[45, 121, 0] == 0

    def test_subdivision_caps_stay_behind_sloped_plane(self):
        self.builder = FrameBuilder(121, 91)
        camera = self.scene.camera
        camera.frame_width, camera.frame_height = 12.1, 9.1
        camera.set_focal_distance(20)
        # Every control point lies behind z = .01x. Discs at internal
        # subdivision points must not poke through the sloping surface.
        plane = MeshMobject(
            points=np.array([[-20, -20, -0.2], [20, -20, 0.2], [0, 20, 0]]),
            triangles=np.array([[0, 1, 2]]),
            color="#0000FF",
            material=UnlitMaterial(),
        )
        points = np.array(
            [[-9, 0, -0.091], [-3, 0, -0.035], [3, 0, 0.025], [9, 0, 0.089]]
        )
        for controls in (points, points[::-1]):
            curve = CubicBezier(*controls, color="#FF0000", stroke_width=100)
            curve.set_sort_by_depth(True)
            for samples in (1, 4):
                img = self.image(plane, curve, options=Blood(samples=samples))
                assert not img[:, :, 0].any()

    def test_depth_stroke_tracks_camera_and_pixel_scale(self):
        path = Line([-2, 0, 1], [2, 0, 1], stroke_width=40).set_sort_by_depth(True)
        nodes, cfg = self.builder.build(self.scene.camera, [path, triangle(0)])
        renderer = self.renderer()
        renderer.render(nodes, cfg)
        moved = replace(cfg.camera, center=np.array([0.0, 1.0, 0.0]))
        for camera in (moved, replace(moved, frame_width=moved.frame_width / 2)):
            view = replace(cfg, camera=camera)
            np.testing.assert_array_equal(
                renderer.render(nodes, view).pixels(),
                fresh_pixels(nodes, view),
            )

    def test_depth_path_limits_and_fixed_overlay(self):
        plane = triangle(0, "#0000FF")
        square = Square(
            stroke_width=0, fill_color="#FF0000", fill_opacity=0.5
        ).set_sort_by_depth(True)
        with pytest.raises(CapabilityError, match="opaque solid"):
            self.image(square, plane)
        square.fix_in_frame()
        assert self.image(square, plane)[45, 80, 0] == 128
        ring = Circle(fill_opacity=1).set_sort_by_depth(True)
        ring.append_points(Circle(radius=0.5).reverse_points().points)
        with pytest.raises(CapabilityError, match="convex"):
            self.image(ring, plane)

    def test_axes_and_mesh_in_camera_view(self):
        scene = self.scene
        scene.set_camera_orientation(phi=1.2, theta=-0.7)
        axes = ThreeDAxes()
        objects = [axes, Sphere(radius=1.8, resolution=(8, 8))]
        opt = Blood(samples=4, bloom=0.3)
        expected = self.image(*objects, options=opt)
        np.testing.assert_array_equal(
            expected, self.image(*objects, options=replace(opt, parallel=True))
        )
        assert (expected[:, :, :3] == 255).all(axis=2).any()
        view = ImageMobjectFromCamera(scene.camera)
        main = MultiCamera()
        main.add_image_mobject_from_camera(view)
        nodes, cfg = self.builder.build(main, [view])
        inset = cfg.camera_views[0]
        inset = replace(inset, nodes=self.builder.nodes(scene.camera, objects))
        renderer = self.renderer(opt)
        frame = renderer.render(nodes, replace(cfg, camera_views=(inset,))).pixels()
        assert frame[45, 80, :3].any()

    def test_intersecting_triangles_change_winner_within_one_face(self):
        a = triangle([-2, 2, 0], "#FF0000")
        b = triangle([2, -2, 0], "#0000FF")
        first = self.image(a, b)
        second = self.image(b, a)
        assert first[45, 66].tolist() == [0, 0, 255, 255]
        assert first[45, 94].tolist() == [255, 0, 0, 255]
        # Exclude exact depth ties on the centre column.
        assert np.array_equal(
            np.delete(first, 80, axis=1), np.delete(second, 80, axis=1)
        )

    def test_clip_behind_eye_and_degenerate(self):
        hidden = triangle(21)
        collapsed = triangle(0)
        collapsed.points = np.zeros((3, 3))
        assert not self.image(hidden, collapsed)[:, :, :3].any()
        clipped = self.image(triangle([0, 0, 21]))[:, :, 0]
        assert clipped[45, 80] == 255
        assert clipped[-1, 80] == 0

    def test_perspective_correct_vertex_colour(self):
        # The projected vertices are (-3,-2), (3,-2), (0,2). At the centre
        # screen weights .25,.25,.5 become 1/6,1/6,2/3 (last vertex at half depth).
        obj = triangle(0)
        obj.points = np.array([[-3.0, -2.0, 0.0], [3.0, -2.0, 0.0], [0.0, 1.0, 10.0]])
        obj.rgbas = np.column_stack([np.eye(3), np.ones(3)])
        rgb = self.image(obj)[45, 80, :3]
        np.testing.assert_allclose(rgb, [113, 113, 213], atol=1)

    def test_material_matches_shared_lighting_at_origin(self):
        scene = self.scene
        scene.light.move_to([1, 1, 4])
        scene.light.intensity = 9
        for roughness, metallic in [(0.8, 0.0), (0.37, 0.7)]:
            mat = PbrMaterial(
                roughness=roughness, metallic=metallic, emissive=(0.1, 0, 0)
            )
            obj = triangle(0, "#4279BA", mat)
            nodes, cfg = self.builder.build(scene.camera, [scene.light, obj])
            expected = shade(
                nodes[0].payload.rgbas[:1, :3],
                np.array([[0.0, 0.0, 1.0]]),
                np.zeros((1, 3)),
                eye(cfg.camera),
                cfg.lights,
                cfg.ambient,
                mat,
            )
            np.testing.assert_allclose(
                self.image(obj)[45, 80, :3], expected[0] * 255, atol=1
            )
        scene.remove(scene.light)
        scene.add(obj)
        assert np.asarray(scene.get_image())[45, 80, :3].tolist() == [66, 121, 186]

    def test_bloom_is_after_occlusion_before_overlay(self):
        hot = triangle(0, BLACK, PbrMaterial(emissive=(10, 0, 0)))
        self.scene.light.intensity = 0
        opt = Blood(bloom=1, levels=5, samples=4)
        assert self.image(hot)[45, 103, 0] == 0
        assert self.image(hot, options=opt)[45, 103, 0] > 0
        blocker = triangle(1, BLACK).scale(1.25)
        assert not self.image(hot, blocker, options=opt)[:, :, :3].any()
        mask = Square(
            side_length=1, fill_color=BLACK, fill_opacity=1, stroke_width=0
        ).fix_in_frame()
        assert self.image(hot, mask, options=opt)[45, 80, :3].tolist() == [0, 0, 0]

    def test_bloom_below_threshold_preserves_translucent_mesh(self):
        self.scene.camera.background_color = "#37593B"
        face = triangle(0, "#9437DA").set_opacity(0.6)
        opts = Blood(samples=4, reinhard=True)
        glow = replace(opts, bloom=1, threshold=2, parallel=True)
        np.testing.assert_array_equal(
            self.image(face, options=opts), self.image(face, options=glow)
        )

    def test_sample_coverage_and_no_cracks(self):
        quad = MeshMobject(
            points=np.array(
                [[-3.0, -3.0, 0.0], [3.0, -3.0, 0.0], [3.0, 3.0, 0.0], [-3.0, 3.0, 0.0]]
            ),
            triangles=np.array([[0, 1, 2], [0, 2, 3]]),
            color=WHITE,
            material=UnlitMaterial(),
        )
        img = self.image(quad, options=Blood(samples=4))[:, :, 0]
        assert np.all(img[15:76, 50:111] == 255)
        assert np.any((img > 0) & (img < 255))

    def test_translucent_shared_edge_at_eye(self):
        self.builder = FrameBuilder(101, 101)
        camera = self.scene.camera
        camera.frame_width = camera.frame_height = 10.1
        camera.set_focal_distance(1)
        # The centre column is just to the right of the shared edge. Moving
        # either opposite vertex to the eye clips that face into a huge quad
        # but must not change which face covers the column.
        cases = [
            [[-1e-6, 10, 0], [-1e-6, -10, 0], [-10, 0, left], [10, 0, right]]
            for left, right in ((0, 0), (0, 1), (1, 0))
        ]
        # Clip the shared edge itself. Computing the cut separately in
        # opposite directions can put samples on different sides.
        cases.append([[-14, 2, 0], [14, -2, 1.08], [4, 28, 0], [-4, -28, 0]])
        for points in cases:
            for winding in (1, -1):
                mesh = MeshMobject(
                    points=np.array(points),
                    triangles=np.array([[0, 1, 2], [0, 3, 1]])[:, ::winding],
                    color=WHITE,
                    material=UnlitMaterial(),
                ).set_opacity(0.5)
                img = self.image(mesh)
                assert np.all(img[20:81, 20:81] == [128, 128, 128, 255])
                np.testing.assert_array_equal(
                    img, self.image(mesh, options=Blood(parallel=True))
                )

    def test_translucent_intersections_are_sorted_per_sample(self):
        a = triangle([-2, 2, 0], "#FF0000").set_opacity(0.5)
        b = triangle([2, -2, 0], "#0000FF").set_opacity(0.5)
        self.scene.camera.background_opacity = 0
        for samples in (1, 4):
            opts = Blood(samples=samples)
            img = self.image(a, b, options=opts)
            other = self.image(b, a, options=replace(opts, parallel=True))
            np.testing.assert_array_equal(img[:, [70, 90]], other[:, [70, 90]])
            # Front contributes .5 and rear .25 in linear light. Convert
            # the unassociated color to sRGB and return straight RGBA.
            assert img[45, 70].tolist() == [156, 0, 214, 191]
            assert img[45, 90].tolist() == [214, 0, 156, 191]
            back = triangle(-4, "#00FF00").scale(3)
            blocker = triangle(3, "#FF0000").scale(3)
            assert self.image(back, a, b, blocker, options=opts)[45, 80].tolist() == [
                255,
                0,
                0,
                255,
            ]

    def test_coplanar_translucent_faces_keep_both_layers(self):
        red = triangle(0, "#FF0000").set_opacity(0.5)
        blue = triangle(0, "#0000FF").set_opacity(0.5)
        self.scene.camera.background_opacity = 0
        # Later submissions win the tie, but the other face is still visible.
        assert self.image(red, blue)[45, 80].tolist() == [156, 0, 214, 191]
        assert self.image(blue, red)[45, 80].tolist() == [214, 0, 156, 191]

    def test_outline_preserves_supplied_triangles(self):
        quad = MeshMobject(
            points=np.array(
                [[-2.0, -2.0, 0], [2.0, -2.0, 1], [2.0, 2.0, 0], [-2.0, 2.0, 1]]
            ),
            triangles=np.array([[0, 1, 3], [1, 2, 3]]),
            stroke_color="#FF0000",
            stroke_width=0,
            material=UnlitMaterial(),
        )
        quad.faces = np.array([[0, 1, 2, 3]])
        quad.set_vertex_colors(np.array([[0, 0, 1, 1], [0, 1, 0, 1]] * 2))
        for obj in [quad, quad.copy().pointwise_become_partial(quad, 0.5, 1)]:
            for samples in (1, 4):
                opts = Blood(samples=samples)
                obj.set_stroke(width=0)
                ref = self.image(obj, options=opts)
                obj.set_stroke(width=10, opacity=0)
                np.testing.assert_array_equal(self.image(obj, options=opts), ref)
                obj.set_stroke(opacity=1)
                img = self.image(obj, options=opts)
                assert img[:, :, 0].max() > 0
                # Red border may change color, not support or the interior.
                np.testing.assert_array_equal(
                    img[:, :, :3].any(2), ref[:, :, :3].any(2)
                )
                np.testing.assert_array_equal(img[35:55, 70:90], ref[35:55, 70:90])

    def test_outline_follows_polygon_and_not_fan_diagonal(self):
        corners = np.array(
            [[-2.0, -2.0, 0], [2.0, -2.0, 0], [2.0, 2.0, 0], [-2.0, 2.0, 0]]
        )
        quad = MeshMobject(
            points=corners,
            triangles=np.array([[0, 1, 2], [0, 2, 3]]),
            stroke_color="#FF0000",
            stroke_width=40,
            material=UnlitMaterial(),
        )
        quad.set_fill("#0000FF", opacity=0.5)
        quad.faces = np.array([[0, 1, 2, 3]])
        self.scene.camera.background_opacity = 0
        for samples in (1, 4):
            opts = Blood(samples=samples)
            img = self.image(quad, options=opts)
            # No double opacity or outline on the diagonal, including its midpoint.
            assert np.all(img[27:64, 62:99] == [0, 0, 255, 128])
            assert img[45, 102].tolist() == [255, 0, 0, 255]
            np.testing.assert_array_equal(
                img, self.image(quad, options=replace(opts, parallel=True))
            )
            assert self.image(quad, triangle(1, "#00FF00").scale(4), options=opts)[
                45, 102
            ].tolist() == [0, 255, 0, 255]

    def test_translucent_vertex_alpha_perspective_and_reuse(self):
        obj = triangle(0)
        obj.points = np.array([[-3.0, -2.0, 0], [3.0, -2.0, 0], [0.0, 1.0, 10.0]])
        renderer = self.renderer()
        self.scene.camera.background_opacity = 0
        for alpha, expected in [
            ([1, 1, 1], 255),
            ([0, 0, 1], 170),
            ([1, 1, 0], 85),
            ([0, 0, 0], 0),
        ]:
            obj.set_vertex_colors(np.column_stack([np.ones((3, 3)), alpha]))
            nodes, cfg = self.builder.build(self.scene.camera, [obj])
            color = 255 if expected else 0
            assert renderer.render(nodes, cfg).pixels()[45, 80].tolist() == [
                color,
                color,
                color,
                expected,
            ]

    def test_lit_translucent_face_matches_uniform_texture(self):
        face = triangle([-1, 2, 0], material=PbrMaterial(roughness=0.37))
        face.set_vertex_colors(np.column_stack([np.ones((3, 3)), [0.1, 0.6, 1]]))
        face.set_stroke(color="#2EDAC3", width=12, opacity=0.7)
        # A white texel forces individual samples instead of four-wide shading.
        textured = face.copy()
        textured.uvs = np.zeros((3, 2))
        textured.texture = np.full((1, 1, 4), 255, dtype=np.uint8)
        for samples in (1, 4):
            opts = Blood(samples=samples)
            np.testing.assert_array_equal(
                self.image(face, options=opts), self.image(textured, options=opts)
            )

    def test_texture_uvs_survive_clipping_and_perspective(self):
        mesh = triangle(0, "#00FF00")
        # The apex lies behind the eye. The ray through the centre still
        # bisects the triangle's altitude, sampling the four texels equally.
        mesh.points = np.array([[-3.0, -2, 0], [3.0, -2, 0], [0.0, 2, 25]])
        mesh.uvs = np.array([[0, 1], [1, 1], [0.5, 0]])
        mesh.texture = np.array(
            [
                [[0, 0, 200, 255], [240, 0, 200, 255]],
                [[0, 220, 200, 255], [240, 220, 200, 255]],
            ],
            dtype=np.uint8,
        )
        img = self.image(mesh)
        assert img[45, 80].tolist() == [120, 110, 200, 255]
        assert img[45, 70, 0] < 120 < img[45, 90, 0]
        assert img[35, 80, 1] < 110 < img[55, 80, 1]
        np.testing.assert_array_equal(
            img, self.image(mesh, options=Blood(parallel=True))
        )

    def test_texture_alpha_modulates_vertex_alpha(self):
        mesh = triangle(0)
        mesh.uvs = np.zeros((3, 2))
        mesh.texture = np.array([[[255, 0, 0, 153]]], dtype=np.uint8)
        mesh.set_vertex_colors(np.column_stack([np.ones((3, 3)), [0, 0, 1]]))
        # At y=0 the top vertex contributes 2/5, and the texel is 60% opaque.
        assert self.image(mesh)[45, 80].tolist() == [61, 0, 0, 255]
        back = triangle(-1, "#0000FF")
        img = self.image(mesh, back, options=Blood(samples=4))
        assert img[45, 80].tolist() == [134, 0, 226, 255]
        np.testing.assert_array_equal(
            img, self.image(back, mesh, options=Blood(samples=4, parallel=True))
        )

    def test_fixed_mesh_layers_do_not_share_world_or_overlay_depth(self):
        world = triangle(7, "#0000FF")
        near = triangle(2, "#FF0000").fix_in_frame()
        far = triangle(-5, "#00FF00").scale(0.5).fix_in_frame()
        label = Square(
            side_length=1.5, stroke_width=0, fill_opacity=1, fill_color=WHITE
        ).fix_in_frame()
        for opts in (Blood(), Blood(parallel=True, samples=4)):
            img = self.image(world, near, label, far, options=opts)
            assert img[45, 80].tolist() == [0, 255, 0, 255]
            assert img[45, 96].tolist() == [255, 0, 0, 255]
            assert (
                self.image(world, near, far, label, options=opts)[45, 80].tolist()
                == [255] * 4
            )
            self.scene.set_camera_orientation(phi=1.2, theta=0.25, zoom=2)
            np.testing.assert_array_equal(
                self.image(near, far, options=opts),
                self.image(
                    near, far, options=replace(opts, parallel=not opts.parallel)
                ),
            )
            self.scene.set_camera_orientation(phi=0, theta=-np.pi / 2, zoom=1)

    def test_facing_mesh_keeps_its_size_at_projected_center(self):
        mesh = triangle(0, "#FF0000").shift([1.0, 0.0, 0.0])
        self.scene.add_fixed_orientation_mobjects(mesh)
        self.scene.set_camera_orientation(phi=0, theta=-np.pi / 2, zoom=2)
        # The anchor moves with zoom but the mesh itself doesn't enlarge.
        img = self.image(mesh)
        assert img[45, 103, 0] == 255
        assert img[45, 75, 0] == 0

    def test_facing_mesh_and_outline_clip_at_world_near_plane(self):
        # Centre both anchors on the optical axis, so projection cannot
        # move the hidden triangle offscreen instead of clipping it.
        hidden = [triangle(z).shift([0, -0.5, 0]) for z in (20, 25)]
        mesh = triangle([20.5, 20.5, 0], "#0000FF").shift([0, -0.5, 0])
        mesh.set_stroke(color="#FF0000", width=60, opacity=1)
        self.scene.add_fixed_orientation_mobjects(*hidden, mesh)
        self.scene.set_camera_orientation(phi=0, theta=-np.pi / 2, zoom=2)
        for opts in (Blood(samples=1), Blood(samples=4, parallel=True)):
            assert not self.image(*hidden, options=opts)[:, :, :3].any()
            img = self.image(mesh, options=opts)
            # The side stays outlined at its unscaled position. The hidden
            # base must not bleed onto the cut, which lies in row 72.
            assert img[45, 65, :3].tolist() == [255, 0, 0]
            assert img[71, 80, :3].tolist() == [0, 0, 255]
            assert not img[73:, :, :3].any()

    def test_transparent_vector_frames_are_straight_even_after_reuse(self):
        camera = Scene(renderer=Blood()).camera
        renderer = self.renderer()
        square = Square(
            side_length=4, stroke_width=0, fill_color="#FF0000", fill_opacity=0.5
        )
        dot = Dot()
        for x in range(5):
            dot.move_to([x - 2, 1, 0])
            nodes, cfg = self.builder.build(camera, [square, dot])
            cfg = replace(cfg, background_opacity=0)
            pixels = renderer.render(nodes, cfg).pixels()
            assert pixels[45, 80].tolist() == [255, 0, 0, 128]
            np.testing.assert_array_equal(pixels, fresh_pixels(nodes, cfg))

    def test_many_layers_and_occluded_bloom(self):
        self.scene.camera.background_opacity = 0
        layers = [triangle(z).set_opacity(0.125) for z in np.linspace(-2, 2, 12)]
        assert self.image(*layers)[45, 80, 3] == round(255 * (1 - 0.875**12))
        self.scene.camera.background_opacity = 1
        hot = triangle(-1, BLACK, PbrMaterial(emissive=(10, 0, 0)))
        self.scene.light.intensity = 0
        blocker = triangle(0, BLACK).scale(2)
        front = triangle(1, BLACK).set_opacity(0.5)
        opts = Blood(samples=4, bloom=1)
        assert not self.image(front, hot, blocker, options=opts)[:, :, :3].any()
        visible = self.image(front, hot, options=opts)
        assert visible[45, 103, 0] > 0
        np.testing.assert_array_equal(
            visible, self.image(front, hot, options=replace(opts, parallel=True))
        )

    def test_frame_ownership_and_capability_errors(self):
        assert isinstance(Blood(), RendererFactory)
        renderer = Blood().create()
        obj = Circle(fill_color=WHITE, fill_opacity=1)
        nodes, cfg = self.builder.build(self.scene.camera, [obj])
        first = renderer.render(nodes, cfg)
        before = first.pixels().copy()
        assert first.size == (161, 91)
        assert before[45, 80, 0] == 255
        renderer.render([], cfg)
        assert np.array_equal(first.pixels(), before)
        with pytest.raises(CapabilityError):
            renderer.render(nodes, replace(cfg, background_image="unsupported.png"))
        assert self.image(triangle(0).set_opacity(0.5))[45, 80, 0] == 128
        renderer.close()
        with pytest.raises(RuntimeError):
            renderer.render(nodes, cfg)

    def test_color_field_and_image_interpolate_premultiplied_texels(self):
        grid = np.array(
            [
                [[1.0, 0.0, 0.0, 1.0], [0.0, 1.0, 0.0, 0.0]],
                [[0.0, 0.0, 1.0, 1.0], [1.0, 1.0, 1.0, 1.0]],
            ]
        )
        field = ColorField(grid, [[-2, 2, 0], [2, 2, 0], [-2, -2, 0]])
        square = Square(side_length=4, stroke_width=0).set_fill(field)
        image = ImageMobject(
            (255 * grid).astype(np.uint8), resampling_algorithm=Resampling.BILINEAR
        ).set(width=4)
        scene = Scene(renderer=Blood())
        scene.add(square)
        expected = np.asarray(scene.get_image())
        # The invisible green sample must not introduce a green fringe.
        np.testing.assert_allclose(expected[45, 80], [128, 64, 128, 255], atol=1)
        scene.remove(square)
        scene.add(image)
        np.testing.assert_array_equal(np.asarray(scene.get_image()), expected)
        image.set_resampling_algorithm(Resampling.NEAREST).rotate(np.pi / 2)
        rotated = np.asarray(scene.get_image())
        assert rotated[56, 69].tolist() == [255, 0, 0, 255]
        assert rotated[34, 69].tolist() == [0, 0, 0, 255]

    def test_image_bicubic_uses_the_pillow_transform_kernel(self):
        scene = Scene(renderer=Blood())
        self.addCleanup(scene.renderer.close)
        rgb = np.random.default_rng(42).integers(0, 256, (5, 7, 3), dtype=np.uint8)
        image = ImageMobject(rgb, resampling_algorithm=Resampling.BICUBIC)
        image.stretch_to_fit_width(scene.camera.frame_width).stretch_to_fit_height(
            scene.camera.frame_height
        )
        scene.add(image)
        expected = Image.fromarray(rgb).transform(
            (161, 91),
            Image.Transform.AFFINE,
            (7 / 161, 0, 0, 0, 5 / 91, 0),
            Resampling.BICUBIC,
        )
        # Pillow truncates the result where the native sampler rounds.
        np.testing.assert_allclose(
            np.asarray(scene.get_image())[:, :, :3], np.asarray(expected), atol=1
        )

    def test_singular_field_reports_invalid_projection(self):
        field = ColorField(np.ones((2, 2, 4)), [[-1, 0, 0], [0, 0, 0], [1, 0, 0]])
        scene = Scene(renderer=Blood())
        nodes, cfg = self.builder.build(scene.camera, [Square().set_fill(field)])
        with pytest.raises(CapabilityError, match="color field"):
            fresh_pixels(nodes, cfg)

    def test_shared_field_keeps_each_paths_opacity(self):
        field = ColorField(np.ones((2, 2, 4)), [[-5, 2, 0], [5, 2, 0], [-5, -2, 0]])
        scene = Scene(renderer=Blood())
        for x, opacity in [(-3, 1), (0, 0.5), (3, 1)]:
            square = Square(stroke_width=0).shift([x, 0, 0])
            scene.add(square.set_fill(field.with_opacity(opacity)))
        pixels = np.asarray(scene.get_image())
        assert pixels[45, [47, 80, 113], 0].tolist() == [255, 128, 255]

    def test_field_is_sent_once_per_batch_including_saved_prefixes(self):
        grid = np.random.default_rng(42).random((64, 64, 4))
        field = ColorField(grid, [[-5, 2, 0], [5, 2, 0], [-5, -2, 0]])
        objects = [
            Square(side_length=0.8, stroke_width=0)
            .shift([x, 0, 0])
            .set_fill(field.with_opacity((x + 5) / 9))
            for x in range(-4, 5)
        ]
        camera = Scene(renderer=Blood()).camera
        renderer = self.renderer(Blood(parallel=True))
        with patch.object(native, "_render", wraps=native._render) as draw:
            for _ in range(4):
                objects[-1].shift([0.1, 0, 0])
                nodes, cfg = self.builder.build(camera, objects)
                actual = renderer.render(nodes, cfg).pixels()
                for call in draw.call_args_list:
                    # One 64x64 RGBA grid plus headers and nine square paths.
                    assert len(call.args[2]) < 64 * 64 * 4 + 4096
                np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))
                draw.reset_mock()

    def test_field_pixels_survive_fades_and_camera_motion_not_replacement(self):
        corners = [[-5, 2, 0], [5, 2, 0], [-5, -2, 0]]
        field = ColorField(np.ones((2, 2, 4)), corners)
        square = Square(stroke_width=0)
        camera = Scene(renderer=Blood()).camera
        renderer = self.renderer()
        with patch.object(
            encoding, "_field_pixels", wraps=encoding._field_pixels
        ) as convert:
            for i, alpha in enumerate([1.0, 0.5, 0.25, 1.0]):
                if i == 3:
                    field = ColorField(np.full((2, 2, 4), [0, 1, 1, 1]), corners)
                square.set_fill(field.with_opacity(alpha))
                camera.frame.shift([0.1, 0, 0])
                nodes, cfg = self.builder.build(camera, [square])
                image = renderer.render(nodes, cfg).pixels()
                assert image[45, 80, 0] == [255, 128, 64, 0][i]
                assert convert.call_count == (2 if i == 3 else 1)

    def test_fields_do_not_prevent_later_command_reuse(self):
        field = ColorField(np.ones((2, 2, 4)), [[-5, 2, 0], [5, 2, 0], [-5, -2, 0]])
        mover = Dot()
        square = Square(stroke_width=0).set_fill(field)
        circles = [Circle(radius=0.2).shift([x, 0, 0]) for x in np.linspace(-5, 5, 20)]
        camera = Scene(renderer=Blood()).camera
        renderer = self.renderer()
        for objects in ([mover, square, *circles], [mover, *circles, square]):
            renderer.render(*self.builder.build(camera, objects))
            mover.shift([0.1, 0, 0])
            nodes, cfg = self.builder.build(camera, objects)
            with patch.object(encoding, "_path", wraps=encoding._path) as encode:
                actual = renderer.render(nodes, cfg).pixels()
                assert encode.call_count <= 2
            np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))

    def test_public_mesh_edges_are_straight_rgba(self):
        self.scene.camera.background_opacity = 0
        pixels = self.image(triangle(0), options=Blood(samples=4))
        assert np.all(pixels[pixels[:, :, 3] > 0, :3] == 255)
        assert np.any((pixels[:, :, 3] > 0) & (pixels[:, :, 3] < 255))
        with pytest.raises(CapabilityError):
            self.image(triangle(0), options=Blood(bloom=1))

    def test_prefix_reuse_invalidation_and_frame_ownership(self):
        renderer = self.renderer()
        back = Square(side_length=3, stroke_width=0, fill_color=WHITE, fill_opacity=0.3)
        dot = Dot(radius=0.25, color=WHITE)

        def compare(nodes, cfg):
            cached = renderer.render(nodes, cfg).pixels()
            np.testing.assert_array_equal(cached, fresh_pixels(nodes, cfg))
            return cached

        with patch.object(native, "over", wraps=native.over) as over:
            for _ in range(4):
                dot.shift([0.3, 0, 0])
                nodes, cfg = self.builder.build(self.scene.camera, [back, dot])
                pixels = compare(nodes, cfg)
                pixels[:] = 127  # The returned frame must not alias the cache.
            assert over.call_count == 3
            # No stale suffix after removal, or stale prefix after recoloring.
            compare(nodes[:1], cfg)
            back.set_fill("#DD4411", opacity=0.8)
            nodes, cfg = self.builder.build(self.scene.camera, [back, dot])
            compare(nodes, cfg)
            compare(nodes, cfg)
            compare(nodes, replace(cfg, pixel_width=151))
            compare(nodes, replace(cfg, background_opacity=0))
            compare(nodes, replace(cfg, camera=replace(cfg.camera, zoom=2.0)))
            compare(nodes[::-1], cfg)
            compare([], cfg)

    def test_keyless_paths_and_mesh_transitions(self):
        renderer = self.renderer()
        nodes, cfg = self.builder.build(self.scene.camera, [Circle(fill_opacity=1)])
        keyless = [nodes[0]._replace(key=None)]
        with patch.object(native, "over", wraps=native.over) as over:
            renderer.render(keyless, cfg)
            renderer.render(keyless, cfg)
            renderer.render(nodes, cfg)
            renderer.render(nodes, cfg)
            assert over.call_count == 1
            meshes, mesh_cfg = self.builder.build(self.scene.camera, [triangle(0)])
            renderer.render(meshes, mesh_cfg)
            renderer.render(nodes, cfg)
            assert over.call_count == 1

    def test_damage_ignores_unfinished_cubic_at_eye_plane(self):
        mover = Dot()
        square = Square(fill_opacity=1)
        square.start_new_path(np.array([1.0, 1.0, self.scene.camera.focal_distance]))
        objects = [mover, square, *(Dot() for _ in range(14))]
        renderer = self.renderer()
        with np.errstate(divide="ignore", invalid="ignore"):
            renderer.render(*self.builder.build(self.scene.camera, objects))
            mover.shift([2, 0, 0])
            nodes, cfg = self.builder.build(self.scene.camera, objects)
            actual = renderer.render(nodes, cfg).pixels()
            np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))

    def test_large_static_path_stays_in_saved_prefix(self):
        camera = Scene(renderer=Blood()).camera
        plot = VMobject().set_points_as_corners(
            np.linspace([-6, 0, 0], [6, 0, 0], 3000)
        )
        dot = Dot()
        objects = [plot, *(Dot() for _ in range(14)), dot]
        renderer = self.renderer()
        renderer.render(*self.builder.build(camera, objects))
        dot.shift([1, 0, 0])
        nodes, cfg = self.builder.build(camera, objects)
        with patch.object(native, "over", wraps=native.over) as over:
            actual = renderer.render(nodes, cfg).pixels()
            over.assert_called_once()
        np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))

    def test_patch_replays_overlapping_paths_in_order(self):
        scene = Scene(renderer=Blood())
        renderer = self.renderer()
        objects = [
            Circle(
                radius=0.8, fill_color=WHITE, fill_opacity=0.3, stroke_width=6
            ).shift([x, 0, 0])
            for x in np.linspace(-7, 7, 21)
        ]
        dot = Dot(radius=0.42, color="#dd8855")
        objects.insert(3, dot)
        with patch.object(native, "patch", wraps=native.patch) as redraw:
            for i, x in enumerate(
                [-3.0, -2.0, 1.0, 7.0, -7.0, 11.0, 0.0, 1.0, 2.0, 3.0]
            ):
                dot.move_to([x, 0, 0])
                if i == 7:
                    objects[12].set_fill("#1155AA", opacity=0.73)
                if i == 9:
                    objects.reverse()
                nodes, cfg = self.builder.build(scene.camera, objects)
                cfg = replace(cfg, background_opacity=0.4)
                if i == 6:
                    nodes = [
                        n._replace(key=None) if j == 3 else n
                        for j, n in enumerate(nodes)
                    ]
                actual = renderer.render(nodes, cfg).pixels()
                np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))
                actual[:] = 23
            assert redraw.call_count >= 5

    def test_flat_cubic_matches_regular_packet(self):
        scene = Scene(renderer=Blood())
        curve = CubicBezier(
            *map(np.array, [[1.0, 0, 0], [2.0, 2, 0], [-1.0, 1, 0], [1.000008, 0, 0]]),
            fill_opacity=0.4,
            stroke_opacity=0.75,
        )
        # NumPy float32 tolerances can round an open seam into a closed one
        # if the comparison uses Python floats instead of the original points.
        open_curve = CubicBezier(
            *map(np.array, [[1.000011, 0, 0], [1.0, 2, 0], [-1.0, 1, 0], [1.0, 0, 0]]),
            tolerance_for_point_equality=np.float32(1e-6),
        )
        nodes, cfg = self.builder.build(scene.camera, [curve, open_curve, Line()])
        batch = encoding._Batch(cfg, {}, {}, {})
        for node in nodes:
            fast = encoding._flat_path(node, cfg, batch.scale, batch.offset)
            regular = bytearray()
            encoding._path(regular, node, batch)
            assert fast == regular

    def test_flat_fill_matches_regular_encoder_for_multiple_contours(self):
        scene = Scene(renderer=Blood())
        ring = Circle(radius=2, fill_color=WHITE, fill_opacity=0.8, stroke_width=0)
        ring.append_points(Circle(radius=1).reverse_points().points)
        points = ring.points.copy()
        points[4, 0] += 1e-10
        ring.set_points(points)
        nodes, cfg = self.builder.build(scene.camera, [ring])
        with patch.object(native, "draw", wraps=native.draw) as draw:
            actual = fresh_pixels(nodes, cfg)
            assert draw.call_args.args[2][8:12] == b"\xff" * 4
        with patch.object(encoding, "_flat_path", return_value=None):
            np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))

    def test_parallel_mesh_band_tail_hdr_and_mixed_visibility(self):
        # Exercise the parallel bloom pyramid (first mip > 16K pixels),
        # a partial SIMD group and a short last band.
        self.builder = FrameBuilder(259, 269)
        first = triangle([-1.0, 1.0, 0.0], "#B32277", PbrMaterial(emissive=(2, 0, 0)))
        second = triangle([1.0, -1.0, 0.0], "#118855", PbrMaterial(roughness=0.37))
        overlay = Circle(radius=1.6, stroke_width=5).fix_in_frame()
        for samples in (1, 4):
            for glow in (0.0, 0.9):
                opts = Blood(samples=samples, bloom=glow, reinhard=bool(glow))
                expected = self.image(first, second, overlay, options=opts)
                for _ in range(2):
                    actual = self.image(
                        first, second, overlay, options=replace(opts, parallel=True)
                    )
                    np.testing.assert_array_equal(actual, expected)

    def test_multi_region_replay_and_coalescing(self):
        scene = Scene(renderer=Blood())
        renderer = self.renderer(Blood(parallel=True))
        markers = [Dot(color="#7E0055", radius=0.31), Dot(color="#3322DD", radius=0.4)]
        shapes = [
            Circle(radius=1.0, fill_opacity=0.3).shift([x, 0, 0])
            for x in np.linspace(-6, 6, 20)
        ]
        with patch.object(native, "patch", wraps=native.patch) as patch_bound:
            for dist in [3.7, 4.0, 2.0, 0.07, 0.0, 3.8]:
                markers[0].move_to([dist, 0, 0])
                markers[1].move_to([-dist, 0, 0])
                nodes, cfg = self.builder.build(scene.camera, [*markers, *shapes])
                actual = renderer.render(nodes, cfg).pixels()
                np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))
            assert [len(c.kwargs["more"]) for c in patch_bound.call_args_list] == [
                1,
                1,
                0,
                0,
                1,
            ]

    def test_parallel_image_resource_invalidation_and_strokes(self):
        scene = Scene(renderer=Blood())
        renderer = self.renderer(Blood(parallel=True))
        image = ImageMobject(
            np.random.default_rng(42).integers(0, 256, (17, 19, 4), dtype=np.uint8)
        ).set(width=8)
        circle = Circle(radius=2.7, fill_opacity=0.3, stroke_width=3)
        for i in range(4):
            if i == 2:
                image.pixel_array = np.flip(image.pixel_array, axis=1).copy()
            image.shift([0.1, 0, 0])
            circle.shift([0, 0.04, 0])
            nodes, cfg = self.builder.build(scene.camera, [image, circle])
            actual = renderer.render(nodes, cfg).pixels()
            np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))

    def test_depth_rejection_and_mesh_resource_invalidation(self):
        renderer = self.renderer(Blood(parallel=True))
        front = triangle(1, "#44CCFF").scale(3)
        back = triangle(-2, "#CC4455").scale(3)
        # Cover full interior tiles, then issue enough faces to trigger the
        # hierarchical depth test. An equal-depth draw must still win.
        for i in range(4):
            if i == 1:
                front.set_color("#114477")
            if i == 2:
                front.shift([0.8, 0, 0])
            nodes, cfg = self.builder.build(self.scene.camera, [front, back])
            if i == 3:
                nodes[1] = nodes[1]._replace(
                    payload=nodes[1].payload._replace(points=nodes[0].payload.points),
                    key=None,
                )
            actual = renderer.render([nodes[0]] * 25 + [nodes[1]], cfg).pixels()
            np.testing.assert_array_equal(actual, fresh_pixels(nodes, cfg))


def test_bad_packet_returns_error():
    for data in [b"", b"BFM3", b"BFC1" + bytes(6), b"BFC1" + bytes(8)]:
        for parallel in (False, True):
            with pytest.raises(ValueError, match="status -2"):
                native.draw(10, 11, data, parallel=parallel)


def test_invalid_patch_bounds():
    with pytest.raises(ValueError):
        native.patch(
            np.zeros((11, 10, 4), dtype=np.uint8), bytes(4), (0, 0, 11, 11), b""
        )


def test_invalid_field_slot_or_opacity_is_a_bad_packet():
    grid = native.GridPaint(
        np.ones((1, 1, 4), dtype=np.uint8), np.array([[0, 0], [1, 0], [0, 1]]), 1
    )
    for slot, alpha in ((0, 1), (2, 1), (1, np.nan), (1, -0.5), (1, 1.1)):
        path = bytearray()
        native.append_path(
            path,
            np.empty((0, 2)),
            [],
            0,
            0,
            (0, 0, 0, 0),
            [b"", native.FieldRef(slot, alpha), b""],
        )
        packet = b"BFC1" + bytes(4) + native.with_fields([path], {0: (1, grid)})
        for parallel in (False, True):
            with pytest.raises(ValueError, match="status -2"):
                native.draw(10, 11, packet, parallel=parallel)

"""Exercise the normal snapshot renderer and the actual terminal encoder."""

import io
import subprocess
import sys
from unittest.mock import patch

import numpy as np
import pytest
from manim import RIGHT, WHITE, Annulus, Circle, Manager, Scene, tempconfig
from manim.renderer.backends import Cairo
from manim.renderer.cairo import CairoRenderer
from PIL import Image

from manim_bloodflow import Blood
from manim_bloodflow.terminal import BINARY, _pixels, _Playback, screen, snapshot


class Motion(Scene):
    def construct(self):
        dot = Circle(fill_opacity=1, color=WHITE)
        self.add(dot)
        self.play(dot.animate.shift(2 * RIGHT))
        self.wait(0.75)


@pytest.fixture(autouse=True)
def small_frame():
    with tempconfig(
        {
            "dry_run": True,
            "disable_caching": True,
            "progress_bar": "none",
            "verbosity": "ERROR",
            "pixel_width": 160,
            "pixel_height": 88,
            "frame_rate": 4,
        }
    ):
        yield


@pytest.mark.parametrize("factory", [Blood(), Cairo()])
def test_playback(factory):
    stream = io.BytesIO()
    listener = _Playback(stream, 4)
    with (
        Manager(Motion(renderer=factory)) as manager,
        patch("manim_bloodflow.terminal.time") as clock,
    ):
        clock.monotonic.return_value = 10.0
        manager._add_listener(listener)
        manager.render()
    # Four moving frames and a single drawing held for three ticks.
    assert listener.deadline == 11.75
    raw = stream.getvalue()
    assert len(raw) == 5 * 160 * 88 * 4
    lines = (
        subprocess.check_output([BINARY, "80", "22", "plain"], input=raw)
        .decode()
        .splitlines()
    )
    assert len(lines) == 22 * 5
    assert lines[11][40] == "⣿"
    assert lines[-11][40] == " "
    assert lines[-11][51] == "⣿"


def test_snapshot_hole_projection_and_alpha():
    scene = Scene(renderer=Blood())
    scene.add(
        Annulus(inner_radius=0.5, outer_radius=1.5, color=WHITE, fill_opacity=0.5)
    )
    scene.camera.frame.shift(2 * RIGHT)
    with (
        Manager(scene) as manager,
        patch.object(
            CairoRenderer,
            "__init__",
            side_effect=AssertionError("unexpected Cairo renderer"),
        ),
    ):
        pixels = np.asarray(snapshot(manager, None))
    assert pixels.shape == (88, 160, 4)
    assert pixels[44, 58].tolist() == [0, 0, 0, 255]
    assert pixels[44, 69].tolist() == [128, 128, 128, 255]
    assert pixels[44, 80].tolist() == [0, 0, 0, 255]
    assert _pixels(Image.new("RGBA", (1, 1), (255, 100, 0, 128))) == bytes(
        [128, 50, 0, 128]
    )


def test_out_of_range_frame():
    with (
        Manager(Motion(renderer=Blood())) as manager,
        pytest.raises(SystemExit, match="No frame"),
    ):
        snapshot(manager, 2)


def test_screen_cleanup_on_interrupt():
    stream = io.StringIO()
    with pytest.raises(KeyboardInterrupt), screen(stream):
        raise KeyboardInterrupt
    assert stream.getvalue().endswith("\033[0m\033[?25h\033[?1049l")


def test_cli_demo(tmp_path):
    data = subprocess.check_output(
        [
            sys.executable,
            "-m",
            "manim_bloodflow.terminal",
            "play",
            "--at",
            "3",
            "--cols",
            "44",
        ],
        cwd=tmp_path,
    )
    assert b"\x1b" not in data
    lines = data.decode().splitlines()
    assert lines and all(len(line) == 44 for line in lines)
    assert any(line.strip() for line in lines)

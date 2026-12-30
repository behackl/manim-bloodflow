"""Exercise Manim's own scene, image and movie paths with the installed backend."""

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import av
import numpy as np
from manim import RIGHT, WHITE, Annulus, Manager, Scene, tempconfig
from manim.renderer.cairo import CairoRenderer

from manim_bloodflow import Blood


def test_snapshot_hole_projection_and_alpha():
    with (
        tempconfig({"dry_run": True, "pixel_width": 160, "pixel_height": 88}),
        patch.object(
            CairoRenderer,
            "__init__",
            side_effect=AssertionError("unexpected Cairo renderer"),
        ),
        Manager(Scene(renderer=Blood())) as manager,
    ):
        scene = manager.scene
        scene.add(
            Annulus(inner_radius=0.5, outer_radius=1.5, color=WHITE, fill_opacity=0.5)
        )
        scene.camera.frame.shift(2 * RIGHT)
        manager.evaluate()
        pixels = np.asarray(scene.get_image())
    assert pixels.shape == (88, 160, 4)
    assert pixels[44, 58].tolist() == [0, 0, 0, 255]
    assert pixels[44, 69].tolist() == [128, 128, 128, 255]
    assert pixels[44, 80].tolist() == [0, 0, 0, 255]


def test_manim_movie(tmp_path):
    scene = Path(__file__).resolve().parents[1] / "examples" / "spirograph.py"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "manim",
            "-r",
            "320,180",
            "--fps",
            "4",
            "--timeline-output",
            "timeline.json",
            scene,
            "Spirograph",
        ],
        cwd=tmp_path,
        check=True,
    )
    timeline = json.loads((tmp_path / "timeline.json").read_text())
    assert timeline["backend"] == "BloodRenderer"
    (movie,) = tmp_path.rglob("Spirograph.mp4")
    with av.open(str(movie)) as container:
        frames = [
            frame.to_ndarray(format="rgb24") for frame in container.decode(video=0)
        ]
    # Seven seconds of drawing, half a second of fading and a one-second hold.
    assert len(frames) == 34
    assert frames[-1].shape == (180, 320, 3)
    assert frames[-1].max() > 100
    assert not np.array_equal(frames[0], frames[-1])

"""Play Manim scenes in a UTF-8 terminal, or print individual frames."""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager, redirect_stdout
from pathlib import Path

from manim import Manager, config, tempconfig
from manim._run.loop import _RunListener
from manim.renderer.backends import Cairo
from manim.utils.module_ops import get_module, get_scene_classes_from_module

from . import Blood
from .demo import Spirograph

BINARY = Path(__file__).with_name("bloodflow-terminal")


def fit(width, height):
    # Typical terminal characters are twice as tall as they are wide.
    aspect = 2 * config.frame_width / config.frame_height
    cols = min(width, round(height * aspect))
    return max(1, cols), max(1, min(height, round(cols / aspect)))


@contextmanager
def screen(output):
    try:
        output.write("\033[?1049h\033[?25l\033[2J")
        output.flush()
        yield
    finally:
        output.write("\033[0m\033[?25h\033[?1049l")
        output.flush()


def _pixels(image):
    # Manim delivers straight RGBA. Composite against black for the terminal,
    # whose cell sampler ignores the fourth byte (Pillow RGBa is premultiplied).
    return image.convert("RGBa").tobytes()


class _Playback(_RunListener):
    """Use Manim's actual display frames, including a single draw for a wait."""

    def __init__(self, stream, fps):
        self.stream = stream
        self.fps = fps
        self.deadline = None

    def frame(self, frame):
        if frame.play.drawn:
            self.show(frame.image(), frame.repeat)

    def show(self, image, repeat):
        data = _pixels(image)
        now = time.monotonic()
        deadline = max(now, self.deadline or now)
        time.sleep(deadline - now)
        self.stream.write(data)
        self.stream.flush()
        self.deadline = deadline + repeat / self.fps


def animate(manager, command, fps, output):
    with (
        screen(output),
        subprocess.Popen(command, stdin=subprocess.PIPE, stdout=output) as player,
    ):
        playback = _Playback(player.stdin, fps)
        # Private upstream hook, confined to live playback. No replacement
        # file writer and no second evaluation to discover the duration.
        manager._add_listener(playback)
        manager.render()
        if playback.deadline is None:
            playback.show(manager.get_image(), fps)
        time.sleep(max(0, playback.deadline - time.monotonic()))
    if player.returncode:
        raise SystemExit(f"bloodflow-terminal exited with status {player.returncode}")


def snapshot(manager, at):
    if at is None:
        manager.evaluate()
        return manager.get_image()
    frames = []
    manager.evaluate(frame_times=[at], on_frame=frames.append)
    if not frames:
        raise SystemExit(f"No frame at {at:g}s (scene duration {manager.time:g}s).")
    return frames[0].image


def play(argv):
    parser = argparse.ArgumentParser(prog="bloodflow play", description=__doc__)
    parser.add_argument(
        "file", nargs="?", type=Path, help="Python file (default: demo)"
    )
    parser.add_argument("scene", nargs="?", help="class name if the file has several")
    parser.add_argument("--fps", type=int, default=24)
    parser.add_argument("--backend", choices=["blood", "cairo"], default="blood")
    parser.add_argument("--mode", choices=["braille", "blocks", "plain"])
    parser.add_argument("--cols", type=int, help="maximum width in terminal columns")
    still = parser.add_mutually_exclusive_group()
    still.add_argument("--at", type=float, metavar="SECONDS", help="print one frame")
    still.add_argument("--last", action="store_true", help="print the final state")
    args = parser.parse_args(argv)
    if not 1 <= args.fps <= 240 or (
        args.cols is not None and not 1 <= args.cols <= 1024
    ):
        parser.error("expected 1–240 fps and 1–1024 columns")
    if args.at is not None and (not math.isfinite(args.at) or args.at < 0):
        parser.error("--at must be a nonnegative finite time")
    if args.file is not None and not args.file.is_file():
        parser.error(f"no such file: {args.file}")

    output = sys.stdout
    tty = output.isatty()
    live = tty and not args.last and args.at is None
    mode = args.mode or ("braille" if tty else "plain")
    width, height = shutil.get_terminal_size() if tty else (args.cols or 96, 512)
    # Keep scene output off the stream of terminal cells (especially in pipes).
    with redirect_stdout(sys.stderr):
        scenes = {Spirograph.__name__: Spirograph}
        if args.file is not None:
            scenes = {
                c.__name__: c
                for c in get_scene_classes_from_module(get_module(args.file))
            }
        name = args.scene or (next(iter(scenes)) if len(scenes) == 1 else None)
        if name not in scenes:
            parser.error(f"choose a scene: {', '.join(scenes) or 'none found'}")
        cols, rows = fit(min(width, args.cols or 1024), min(height, 512))
        command = [BINARY, str(cols), str(rows), mode]
        with tempconfig(
            {
                "renderer": "cairo",  # CPU mobjects; pass the actual factory below.
                "dry_run": True,
                "disable_caching": True,
                "verbosity": "ERROR",
                "progress_bar": "none",
                "frame_rate": args.fps,
                "pixel_width": cols * 2,
                "pixel_height": rows * 4,
            }
        ):
            scene = scenes[name](
                renderer=Blood() if args.backend == "blood" else Cairo()
            )
            with scene.manager or Manager(scene) as manager:
                if live:
                    command.extend(
                        [str((width - cols) // 2), str((height - rows) // 2)]
                    )
                    animate(manager, command, args.fps, output)
                else:
                    image = snapshot(manager, args.at)
                    subprocess.run(
                        command, input=_pixels(image), stdout=output, check=True
                    )


def main():
    try:
        play(sys.argv[2:] if sys.argv[1:2] == ["play"] else sys.argv[1:])
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()

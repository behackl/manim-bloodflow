"""Measure steady-state scaling in fresh processes; verify frames outside the timer."""

import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path


def physical_first():
    """On Linux, choose one logical CPU per physical core before SMT siblings."""
    if not hasattr(os, "sched_getaffinity"):
        return []
    cores = {}
    for cpu in sorted(os.sched_getaffinity(0)):
        path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        group = path.read_text().strip() if path.exists() else str(cpu)
        cores.setdefault(group, []).append(cpu)
    return [cpu for siblings in cores.values() for cpu in siblings[:1]] + [
        cpu for siblings in cores.values() for cpu in siblings[1:]
    ]


def measure(args, scene, frames, options, cairo=False):
    from manim.renderer.cairo import CairoRenderer
    from manim.renderer.frame import FrameBuilder

    from manim_bloodflow import Blood

    builder = FrameBuilder(args.width, round(args.width * 9 / 16))
    renderer = (
        CairoRenderer()
        if cairo
        else Blood(
            parallel=args.worker > 1, shared_edges=args.shared_edges, **options
        ).create()
    )
    elapsed = []
    busy = []
    digest = None if cairo else hashlib.sha256()
    try:
        for i, objects in enumerate(frames):
            nodes, cfg = builder.build(scene.camera, objects, scene.ambient_light)
            start = time.perf_counter()
            cpu = time.process_time()
            frame = renderer.render(nodes, cfg)
            dt = time.perf_counter() - start
            if i >= 2:
                elapsed.append(dt * 1000)
                busy.append((time.process_time() - cpu) / dt)
            if digest is not None:
                digest.update(frame.pixels().tobytes())
            del frame
    finally:
        renderer.close()
    return {
        "ms": statistics.median(elapsed),
        "cpu": statistics.median(busy),
        "frames": digest.hexdigest() if digest is not None else None,
    }


def child(args):
    cpus = physical_first()[: max(args.worker, 1)]
    if cpus:
        os.sched_setaffinity(0, cpus)
    from .bench_scenes import (
        planar_scenes,
        surface_frames,
        surfaces,
        tempconfig,
    )

    count = args.frames + 2
    result = {}
    cairo = args.worker == 0
    with tempconfig(
        {
            "pixel_width": args.width,
            "pixel_height": round(args.width * 9 / 16),
            "dry_run": True,
            "verbosity": "ERROR",
            "background_color": "#080D19",
        }
    ):
        if args.suite != "2d":
            for name, scene in surfaces():
                variants = [("", {})]
                if not cairo and name in ("sphere-64", "wave + axes", "trefoil"):
                    variants.append((" 4x", {"samples": 4}))
                if not cairo and name == "trefoil":
                    variants.extend(
                        (
                            f" {samples}x glow",
                            {
                                "samples": samples,
                                "bloom": 0.95,
                                "threshold": 1.3,
                                "levels": 6,
                                "reinhard": True,
                            },
                        )
                        for samples in (1, 4)
                    )
                theta = scene.camera.get_theta()
                for label, opt in variants:
                    scene.camera.set_theta(theta)
                    result[name + label] = measure(
                        args, scene, surface_frames(scene, count), opt, cairo
                    )
        if args.suite != "3d":
            for name, scene, frames in planar_scenes(count):
                result[name] = measure(args, scene, frames, {}, cairo)
    print(json.dumps({"cpus": cpus, "times": result}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--frames", type=int, default=10)
    parser.add_argument("--suite", choices=("all", "2d", "3d"), default="all")
    parser.add_argument("--workers", nargs="+", type=int, default=[1, 2, 4, 8])
    parser.add_argument("--worker", type=int, help=argparse.SUPPRESS)
    parser.add_argument(
        "--shared-edges",
        action="store_true",
        help="Composite solid vector draws before resolving coverage",
    )
    parser.add_argument(
        "--cairo", action="store_true", help="Also time Cairo pinned to one logical CPU"
    )
    parser.add_argument(
        "--save",
        type=Path,
        help="Save JSON with CPU masks, digests and CPU time ratios",
    )
    args = parser.parse_args()
    if args.frames < 1 or args.width < 4 or any(n < 1 or n > 256 for n in args.workers):
        parser.error("Expected positive frames, width >=4 and 1..256 workers")
    if args.worker is not None:
        child(args)
        return
    runs = {}
    for n in dict.fromkeys([1, *args.workers] + ([0] if args.cairo else [])):
        env = dict(
            os.environ,
            BLOOD_THREADS=str(max(n, 1)),
            OPENBLAS_NUM_THREADS="1",
            MKL_NUM_THREADS="1",
            OMP_NUM_THREADS="1",
        )
        # The pool width is chosen at first use, not per renderer.
        cmd = [
            sys.executable,
            *(["-P"] if sys.flags.safe_path else []),
            "-m",
            __spec__.name,
            "--worker",
            str(n),
            "--width",
            str(args.width),
            "--frames",
            str(args.frames),
            "--suite",
            args.suite,
            *(["--shared-edges"] if args.shared_edges else []),
        ]
        label = f"{n}T" if n else "Cairo"
        data = json.loads(
            subprocess.check_output(cmd, env=env, text=True).splitlines()[-1]
        )
        print(label, "CPU affinity:", data["cpus"] or "not pinned", flush=True)
        if n > 1:
            for name, timing in data["times"].items():
                if timing["frames"] != runs["1T"]["times"][name]["frames"]:
                    raise RuntimeError(f"{name}: serial and {label} frames differ")
        runs[label] = data
    if args.save:
        args.save.write_text(json.dumps(runs, indent=2) + "\n")
    print("median ms".ljust(20), *(label.rjust(8) for label in runs))
    for name in runs["1T"]["times"]:
        print(
            name.ljust(20),
            *(
                f"{r['times'][name]['ms']:8.2f}" if name in r["times"] else "       -"
                for r in runs.values()
            ),
        )


if __name__ == "__main__":
    main()

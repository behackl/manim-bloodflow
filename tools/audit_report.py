"""Summarize paired captures, including later frames of failing animations."""

import argparse
import json
from concurrent.futures import ProcessPoolExecutor
from contextlib import nullcontext
from pathlib import Path

import numpy as np
from scipy.ndimage import label, maximum_filter, minimum_filter


def largest(mask):
    if not mask.any():
        return 0
    regions, _ = label(mask, np.ones((3, 3)))
    return int(np.bincount(regions.ravel())[1:].max())


def peak(a):
    y, x = np.unravel_index(a.argmax(), a.shape)
    return [int(x), int(y)]


def outside(a, b):
    """Excess outside the other image's local per-channel envelope."""
    return np.maximum(
        a - maximum_filter(b, (3, 3, 1)), minimum_filter(b, (3, 3, 1)) - a
    ).max(2)


def vector_metrics(a, b, high):
    # Box-filtered RGBA sums at four times the width and height. Supply a
    # common baseline to keep these estimates fixed across reports.
    A = high["hi_blood"][:, :, :3].astype("i2")
    B = high["hi_cairo"][:, :, :3].astype("i2")
    disagreement = abs(A - B).max(2)
    consensus = (A + B) // 2
    agree = disagreement <= 32
    err = abs(16 * a - consensus).max(2)
    other = abs(16 * b - consensus).max(2)
    # Separate likely Blood-specific issues from common failures of
    # pixel-level compositing at intersecting, partially covered edges.
    isolated = agree & (other <= 64)
    return {
        "high_peak": float(disagreement.max() / 16),
        "high_xy": peak(disagreement),
        "high_8": int((disagreement > 128).sum()),
        "high_32": int((disagreement > 512).sum()),
        "consensus16": int(((err > 256) & agree).sum()),
        "consensus32": int(((err > 512) & agree).sum()),
        "consensus_xy": peak(err * agree),
        "blood16": int(((err > 256) & isolated).sum()),
        "blood32": int(((err > 512) & isolated).sum()),
        "cairo16": int(((other > 256) & agree & (err <= 64)).sum()),
        "both16": int(((other > 256) & agree & (err > 256)).sum()),
        "isolated_xy": peak(err * isolated),
        "isolated_peak": float((err * isolated).max() / 16),
    }


def inventory(root):
    return {
        folder.relative_to(root): sorted(f.name for f in folder.glob("*.npz"))
        for folder in sorted(root.glob("*/*"))
        if folder.is_dir()
    }


def inspect(task):
    folder, files, baseline, controls = task
    name = Path(folder.parent.name) / folder.name
    frames = []
    with np.load(controls / name.with_suffix(".npz")) as archive:
        refs = archive["frame_data"]
    if refs.ndim == 3:
        refs = refs[None]
    if not files or files != [f"{i:04d}.npz" for i in range(len(refs))]:
        raise ValueError(f"{name}: expected {len(refs)} consecutive control frames")
    prev = None
    for i, (ref, file) in enumerate(zip(refs, files, strict=True)):
        with (
            np.load(folder / file) as d,
            np.load(baseline / name / file) if baseline else nullcontext(d) as high,
        ):
            pixels = d["blood"].astype("i2")
            cairo = d["cairo"].astype("i2")
            if baseline and not np.array_equal(cairo, high["cairo"]):
                raise ValueError(f"{name / file}: live Cairo differs from baseline")
            err = abs(pixels - ref)
            types = str(d["kinds"])
            a = pixels[:, :, :3]
            b = cairo[:, :, :3]
            e = a - b
            p = abs(e).max(2)
            g = np.maximum(outside(a, b), outside(b, a)).clip(0)
            # A support hole must be dark here even though its counterpart
            # is bright, with no nearby bright signal in this image.
            u = a.max(2)
            v = b.max(2)
            lost = (v > 16) & (maximum_filter(u, 3) <= 1)
            added = (u > 16) & (maximum_filter(v, 3) <= 1)
            out = {
                "frame": i,
                "types": types,
                "width": a.shape[1],
                "height": a.shape[0],
                "stored": int(np.count_nonzero(ref != cairo)),
                "cold": int(d["cold_diff"]),
                "threaded": int(d["parallel_diff"]),
                "fail": bool(np.mean(err > 1) >= 1e-5),
                "bad": int((err > 1).sum()),
                "alpha": int(err[:, :, 3].max()),
                "peak": int(p.max()),
                "peak_xy": peak(p),
                "energy": int(abs(e).sum()),
                "over32": int((p > 32).sum()),
                "blob32": largest(p > 32),
                "gap": int(g.max()),
                "gap_xy": peak(g),
                "gap8": int((g > 8).sum()),
                "gap32": int((g > 32).sum()),
                "gap_blob": largest(g > 8),
                "lost": int(lost.sum()),
                "added": int(added.sum()),
                "support_blob": largest(lost | added),
            }
            if baseline:
                out["changed"] = int((pixels != high["blood"]).any(2).sum())
            if prev is not None:
                delta = abs(e - prev).max(2)
                out.update(
                    flick=int(delta.max()),
                    flick_xy=peak(delta),
                    flick32=int((delta > 32).sum()),
                )
            prev = e
            if "hi_cairo" in high:
                out.update(vector_metrics(a, b, high))
            if "msaa" in d:
                out["msaa_energy"] = int(abs(d["msaa"][:, :, :3] - b).sum())
            frames.append(out)
    return str(name), frames


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument(
        "--partial", action="store_true", help="Allow a subset of complete cases"
    )
    parser.add_argument(
        "--controls", type=Path, default=Path("tests/test_graphical_units/control_data")
    )
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    cases = inventory(args.capture)
    total = sum(map(len, cases.values()))
    scope = "partial" if args.partial else "capture"
    print(f"{scope}: {len(cases)} cases, {total} frames")
    if not total:
        parser.error("No captures")
    if args.baseline:
        previous = inventory(args.baseline)
        for name in sorted(cases.keys() | previous.keys()):
            if cases.get(name) != previous.get(name):
                parser.error(f"{name}: case or frame set differs from baseline")
    if not args.partial and (len(cases), total) != (233, 799):
        parser.error("Expected 233 cases and 799 frames; use --partial for a subset")
    tasks = [
        (args.capture / name, files, args.baseline, args.controls)
        for name, files in cases.items()
    ]
    with ProcessPoolExecutor(args.workers) as pool:
        stats = dict(pool.map(inspect, tasks))
    args.capture.with_name(args.capture.name + ".json").write_text(json.dumps(stats))
    for field in (
        "fail",
        "cold",
        "threaded",
        "changed",
        "gap32",
        "flick32",
        "consensus16",
        "consensus32",
        "blood16",
        "blood32",
        "lost",
        "added",
    ):
        if field == "changed" and not args.baseline:
            continue
        vals = [[r.get(field, 0) for r in v] for v in stats.values()]
        print(
            field,
            sum(map(any, vals)),
            "cases",
            sum(bool(x) for v in vals for x in v),
            "frames",
            sum(map(sum, vals)),
            "total",
        )


if __name__ == "__main__":
    main()

# Bloodflow frame audit

## Geometry fixes · render revision 9

With the same pinned Manim and Blood 0.0.28, one of 799 frames changed in each coverage mode relative to revision 8. In `threed/Cube`, six pixels changed by at most three channel levels. The high-resolution and multisample captures were unchanged, as were the Cairo disagreement counts below. Fresh and two-worker draws still matched the cached frames.

The corpus alone would have missed three bugs. The snapshot tests also check that a nearly collapsed Bézier handle cannot taper a long stroke, that a shallow bow in depth stays visible in front of a plane, and that two translucent faces cover their shared edge exactly once near the eye.

## After preview 8

We compared the optimized renderer (`6e025c9`) with preview 8 (`9130db8`) on Linux x86-64 using Blood 0.0.28 and Manim `055931a09`. All 799 frames in each coverage mode matched byte for byte, including fresh draws and two-worker draws. The 26 default and 13 shared-coverage benchmark digests also matched at one and eight workers. No reference images or tolerances changed.

For a separate check, we sent the same snapshots to both renderers during a Manim documentation build. All 16,249 calls returned identical RGBA pixels. Comparing the final media files across independent builds would not establish this: examples can use random inputs, and encoded output can vary. Both versions rendered 465 examples. The same four examples failed on both: `DissipatingPathExample`, `GraphAutoPosition`, `LaTeXTemplateLibrary` and `RotatingDifferentAxis`.

The [README timings](../README.md#how-fast-is-it) are from a separate run of `python -m benchmarks.bench_scaling --workers 1 8 --cairo` with the optimized generic CPU wheel on a Ryzen 7 7700X. The harness pins each renderer to its own CPU set in a fresh process. It times ten renderer calls at 1080p after two warm-ups. Scene updates, snapshot creation and encoding are outside the timed interval. The older table below records preview 8 before these optimizations.

## Preview 8

**Does the renderer give the same answer twice?** For each of 233 Manim cases we saved every frame, including the frames after the first disagreement with Cairo. Across 799 frames per mode, the cached, fresh and two-worker renders were byte-identical. Both modes also matched their own preview 7 output. The [capture instructions](#repeating-the-paired-capture) reproduce the current comparison without needing old builds.

**Does that answer match Cairo?** Often not, even when the pictures look alike. For instance, two solid shapes that meet inside a pixel can leave a seam if each shape's coverage is blended separately. Shared coverage preserves more information until the pixel is resolved. It can move the result *away* from Cairo while bringing it closer to a pair of independently supersampled estimates.

| Pinned Manim `055931a09`, Blood 0.0.28 | Default | `shared_edges=True` |
| --- | ---: | ---: |
| Cases outside Manim's Cairo tolerance | 205 / 233 | 207 / 233 |
| Frames outside tolerance | 548 / 799 | 572 / 799 |
| Pixels >32 levels from the fine midpoint where estimates agree | 41,500 | 1,379 |

For the last row, both columns use the **same** reference: box-filter the default Bloodflow and Cairo renders at four times the width and height, then take the midpoint. This check covers 765 path-only frames, not 3D visibility. No reference images or tolerances were changed.

**What did the comparison miss?** Two new regression scenes exposed near-plane bugs outside the historical corpus. A filled triangle with two corners behind the eye could disappear when its vertices were cyclically reordered. A camera-facing triangle behind the eye could obscure a visible mesh. The tests now compare every cyclic order against a clipped mesh, and check hidden anchors and clipped outlines separately. Preview 8 also rejects nonfinite point sets instead of drawing them at the origin. These pixel changes invalidate the animation cache via render revision 8.

### Build and timing checks

On Linux x86-64, Python 3.12 and Clang 22.1.8, Blood 0.0.25, 0.0.26 and 0.0.28 each passed 13 native checks and 78 tests against an installed wheel built from the source distribution. All three builds matched the previous four preview PNGs and the same 26 workload digests at 640×360 with one and four workers. On the [Manim discovery branch](https://github.com/ManimCommunity/manim/pull/5288), the installed name and an explicit provider reference matched the Python factory pixel for pixel. Equivalent settings reused a movie segment; changing `samples` invalidated it.

Here are selected 1080p medians in milliseconds per **renderer call**, not scene or export times. Ryzen 7 7700X, generic CPU wheel, Blood 0.0.28, two warm-ups and ten measured frames per workload. The depth and transparency algorithms differ, so timing a 3D scene does not imply matching output. The [scaling harness](../benchmarks/bench_scaling.py) runs each pool size in a fresh process. All 26 default and 13 shared-coverage digests matched preview 7 at one and eight workers.

| Workload | Bloodflow, 1 worker | Bloodflow, 8 workers | Cairo |
| --- | ---: | ---: | ---: |
| Moving math | 11.28 | 3.96 | 18.94 |
| Dense plot | 7.64 | 2.52 | 8.30 |
| Field fade | 13.85 | 2.96 | 12.17 |
| Translucent cube | 67.84 | 9.53 | 1.93 |
| Trefoil | 39.22 | 8.59 | 256.96 |

## Repeating the paired capture

Start in the root of a disposable **Manim** checkout at `055931a09` with its test dependencies (including pytest-xdist) and the Bloodflow wheel installed. You will need the usual graphical test prerequisites, including TeX, Cairo and a working OpenGL context for the OpenGL tests. Point `PYTHONPATH` at this repository for the tools, not at `src/`. Use fresh absolute output paths outside both repositories (roughly 3 GB per run). Never use `--set_test` or overwrite controls.

```sh
export PYTHONPATH=/path/to/manim-bloodflow
export BLOOD_THREADS=2 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONHASHSEED=0
export BF_AUDIT=/absolute/scratch/default BF_AUDIT_SHARED=0
python -m pytest -p tools.audit_frames -o addopts= -n 4 -q tests/test_graphical_units &&
    python -m tools.audit_report "$BF_AUDIT"
```

**Require both a successful pytest run and 233 cases / 799 frames** for the pinned audit. The report checks counts, not pytest's exit status. Discard failed or interrupted runs. For an intentional subset, select tests with pytest and pass `--partial` to the report. Every included case must still have all its control frames.

`tools/audit_frames.py` replaces the Cairo factory only in the diagnostic process. The original assertion checks Cairo against stored controls. The plugin draws the same snapshots with Bloodflow and verifies that the Cairo frame under test is the latest paired draw. **The pytest pass count is not a Bloodflow pass count.** In the JSON beside the capture, `fail` measures Bloodflow against stored RGBA controls; `cold` and `threaded` count channel differences against cached serial Bloodflow.

To compare shared coverage with that default run, keep the same environment and use:

```sh
export BF_AUDIT=/absolute/scratch/shared BF_AUDIT_SHARED=1
python -m pytest -p tools.audit_frames -o addopts= -n 4 -q tests/test_graphical_units &&
    python -m tools.audit_report "$BF_AUDIT" --baseline /absolute/scratch/default
```

Without a baseline the report uses its own fine renders and omits `changed`. With `--baseline`, both captures must have identical case and frame sets and identical live Cairo draws. `changed` counts native pixels differing from baseline Bloodflow, not errors. Use the same fine references for both reports. `consensus32` counts pixels over 32 levels from the fine RGB midpoint where the two estimates agree within two. The midpoint is rounded down in units of 1/16 of a channel level. Agreement is not ground truth.

**`flick32` is not the preview 5 temporal fine-midpoint diagnostic.** It counts pixels where the signed native Bloodflow−Cairo RGB difference changes by more than 32 in any channel between consecutive frames. It does not establish visible flicker.

For current renderer-only timings see [scaling commands](RENDERING.md#native-parallel-rendering-and-scaling). `bench_scaling` hashes Bloodflow frames (including warm-ups) outside the timer; Cairo is timed only (`frames: null`). `bench_2d` reports RGB MAE on the last frame, not an average across the motion.

## Earlier investigations

The [archived report for previews 3–7](https://github.com/behackl/manim-bloodflow/blob/efe597bb7428e5a40f11f516a71aaa2752ec44d3/docs/AUDIT.md#renderer-only-build--preview-7) includes pixel-level zooms, temporal comparisons and an independent mesh visibility check. Those investigations used separate probes, not the capture commands above.

Shared coverage removes many seams, but it does not guarantee exact area. Crowded rows still use a bounded number of samples and curved edges are flattened. Some outliers got worse in the zoom study, including two frames of `Arcs02`. For a mesh, check which surface is visible at a sample before treating a difference from Cairo as an error.

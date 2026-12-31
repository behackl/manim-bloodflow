# Bloodflow frame audit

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

**`flick32` is not the preview 5 temporal fine-midpoint diagnostic.** It counts pixels where the signed native Bloodflow−Cairo RGB difference changes by more than 32 in any channel between consecutive frames. It does not establish visible flicker. The historical zoom studies, geometry oracle and ablations below also need separate probes not included here.

For current renderer-only timings see [scaling commands](RENDERING.md#native-parallel-rendering-and-scaling). `bench_scaling` hashes Bloodflow frames (including warm-ups) outside the timer; Cairo is timed only (`frames: null`). `bench_2d` reports RGB MAE on the last frame, not an average across the motion.

---

## Renderer-only build · preview 7

With Blood 0.0.25, default and shared coverage each matched the preview 6 audit on 799 frames (233 cases), including fresh and two-worker draws. The 26 default and 13 shared 1080p benchmark frame digests also matched at one and eight workers. No controls or thresholds changed.

On Linux x86-64, both Blood 0.0.25 and 0.0.26 passed 13 native checks and 57 installed-wheel tests (one wire-only skip). These include a real Manim CLI render of `examples/spirograph.py`: the timeline identifies `BloodRenderer` and the decoded 320×180 movie contains 34 frames at 4 fps. The four stills from `examples/preview.py` were byte-identical to preview 6 on both builds.

## Extraction check · preview 6

The standalone generic-CPU build was compared against saved preview 5 draws on the same host revision and test inputs. Both default and `shared_edges=True` reproduced **all 799 native frames each** (233 cases) byte-for-byte, also across cached, fresh and two-worker rendering. This compares Bloodflow with itself, not with Cairo. The remaining Cairo disagreements below still apply. The 1080p benchmark frame digests also matched preview 5 in all 26 default and 13 shared cases, at one and eight workers.

The reports below predate the extraction. They record experiments, not performance guarantees for a wheel. In particular the generic build need not run as fast as a machine-specific development build. On a new 10-frame run of the generic build, for example, the field fade took 13.33 ms single-threaded versus Cairo's 12.15 ms. The dense plot took 7.75 versus 8.13 ms. These timings exclude scene evaluation and snapshot extraction.

## Preview 5 · curved caps, shared edges and scanline cost

Upstream `055931a09`, Blood 0.0.25, Ryzen 7 7700X. **No changed controls or tolerances.** See the earlier report below for the preview 3 → 4 investigation. Historical local files (not distributed): `media/bloodflow-edges.html` (nine pixel-inspectable crops and an interactive one-pixel experiment) and `media/bloodflow-edges.json` (per-frame diagnostics, selected zooms and timings).

### What changed

* **On by default:** `strokes.blood` uses the first distinct endpoint handle, not a flattened chord, to orient open caps. The parser skips collapsed cubics and falls back through the handles to the opposite anchor for a vanishing derivative. No artificial cap at a closed seam. Both directions, square and butt, degenerate handles and parallel drawing have regression checks. At (271,270) in `vmobject_cap_styles` green is now 0 instead of 52. The whole case peaks at 11 rather than 52. Across 799 frames only 548 pixels in 31 frames changed in the default mode.
* **On by default:** compact 16-byte crossings, a linear merge of regular heights with the sorted vertex heights, and stable horizontal binning on crowded rows. This sorts the same crossings, **not fewer samples**. 1,200 randomized fill/patch comparisons matched preview 4 exactly. The sorting-only prototype matched all 13 prior 2D benchmark hashes. Including the cap change, `trace` and `dense plot` differ as expected.
* **Opt-in `Blood(shared_edges=True)`:** `shared.blood` keeps intersecting solid paints separate in the winding calculation but on the same scanline samples. Between crossings it composites the active stack in painter order, then integrates the premultiplied result over the pixel. Two opaque adjacent halves cover a whole pixel. Two opaque paints on the *same* half cover only that half. Resolving each independently would return 75% alpha in **both** cases. No supersampled framebuffer. A numeric check of 1,300 random scenes of clipped, translucent rectangles aligned to eighths, including reversed winding, matched an independent 8×8 sample grid exactly across 148,454 output pixels, in serial and parallel.

Shared mode covers consecutive solid vector fills and outlined strokes, including the default 2D style. Gradients, images, fields, points, the distance-based round/round stroke and mesh layer boundaries separate runs. Batches also split at 65,536 paints or two million edges. This is still approximate vertical integration: up to sixteen vertex bands plus seven regular cuts, then sixteen samples over the occupied height for crowded rows. It reuses packed commands but **not** flattened pixel prefixes or clean plates. The `samples` option is still for mesh visibility, independently. Shared coverage is deliberately not the default: it can be much more expensive on mostly static scenes.

### Measured effects

Same 233 cases and 799 frames as before. Both modes matched their own fresh and two-worker output byte for byte. An additional 60 mixed draws alternating images, gradients, points and meshes matched fresh serial renders. The unchanged default strict suite produced **2,139 passes, 211 failures** (205 graphical, six backend-specific), one skip, one xfail, **exactly the same failure IDs as preview 4**. 16 native checks, two legacy checks, 54 applicable snapshot checks on main and both installed wheel variants, 55 on wire. Same strict docs workload (465 examples, 19,626 video timestamps, 645 HTML pages, 532 exact social cards, same four example errors).

| Diagnostic | Default | Shared |
|---|---:|---:|
| Failing Cairo cases / frames | 205 / 548 | 207 / 572 |
| Native RGB error >16 from fine midpoint, where the estimates agree | 57,870 | 4,753 |
| Same >32 | 41,500 | 1,379 |
| Both native engines >16 from that midpoint | 56,682 | 3,797 |
| Change >32 between adjacent frames in residual vs fine midpoint | 1,421 | 11 |

The fine midpoint here is the fixed **preview 4** pair of box-filtered renders at 4× per axis for all 765 nonempty path-only frames. Agreement requires max RGB distance ≤2. Count pixels, not channels; the temporal diagnostic uses every such adjacent pair without the agreement filter. This is a different question from the preview 4 single-engine outlier screen. The two extra failures against Cairo are `ShowPassingFlash` and `LastFrameWhenCleared`.

A second check zoomed the camera to a single original pixel and rerendered both engines at 256². Select the worst site above 16 for **either** mode per frame in the agreement mask, deduplicate identical locations within a frame, and use available unambiguous orthographic snapshots. Across 232 selected sites in 95 cases both fine estimates agreed within one channel level. Median maximum-channel distance to their midpoint fell from 33.09 to 3.98. 158 sites improved, 72 tied and two worsened (same `Arcs02` location in two frames, 18.77 → 21.77). This deliberately biased sample assesses outliers, not overall accuracy.

| Case · frame · pixel | Default | Shared | 256² midpoint |
|---|---:|---:|---:|
| `ContiguousUSMap` · 0 · (549,282), gray | 223 | 134 | 133.4 |
| `Penrose` · 0 · (392,258), blue | 63 | 127 | 127.3 |
| `ShowPassingFlash` · 1 · (237,89), gray | 214 | 153 | 153.2 |
| `LastFrameWhenCleared` · 0 · (211,118), gray | 213 | 248 | 249.5 |
| `number_plane` · 0 · (67,316), blue | 167 | 117 | 116.6 |

All 1,379 residuals >32 in shared mode were investigated by case. **1,265** are repeated squares in `UpdateSceneDuringAnimation`; the 4× estimates themselves still overpaint the same edge. Against 256² zooms the shared result there has median error 0.39 and worst 9.49. **94** are real remaining excess brightness at the solid/gradient boundaries in two `gradient_line_graph` examples, up to 62 levels against the zooms. **20** are perspective `threed/Axes` pixels outside this orthographic zoom probe; not classified. Other limitations include curve flattening, crowded rows and subpixel differences at image boundaries.

### Renderer-only 1080p medians (ms)

10 measured frames after two warm-ups. Physical cores before SMT, BLAS restricted, hashes outside timing. Not scene or extraction time. All 26 default and 13 shared benchmark serial/parallel digest pairs matched.

| Workload | Preview 4 1T / 8T | Preview 5 1T / 8T | Shared 1T / 8T | Cairo 1T |
|---|---:|---:|---:|---:|
| Dense plot | 19.05 / 4.03 | 7.41 / 2.63 | 17.32 / 3.77 | 8.13 |
| Moving math | 13.38 / 4.37 | 10.70 / 3.83 | 19.02 / 6.37 | 20.35 |
| 600 dots | 2.92 / 1.96 | 2.59 / 1.90 | 3.87 / 2.54 | 14.52 |
| Static math + moving dot | — | 0.26 / 0.27 | 18.56 / 5.64 | 0.84 |
| Trefoil | 39.28 / 8.54 | 39.59 / 8.59 | — | 268.89 |

The [paired capture](#repeating-the-paired-capture) above can compare the two modes today. It does not reconstruct the preview 4 reference renders, the temporal fine-midpoint probe or the selected zooms.

---

## Bloodflow · frame audit, previews 3 → 4

**Question:** which Cairo-control disagreements are evidence of an incorrect picture? Upstream `ManimCommunity/manim` at `055931a09`, Blood 0.0.25, Linux x86-64. The Cairo controls, test sources and comparison tolerances are unchanged. Strict Blood only; no fallback. This is a bounded investigation, not a declaration of visual equivalence.

Historical local outputs (not distributed): `media/bloodflow-audit.html` (15 comparisons, pixel inspector and searchable case table), `media/bloodflow-audit.json` (both runs by frame, plus the single-pixel zooms), `media/bloodflow-audit-probes.zip` (previous renderer sources, extra lab scripts, oracle and scaling logs). All coordinates are zero-based, from the top left. The interactive crops are nearest-neighbor enlargements, not new reference images.

### Accounting

| Cairo-control group | Cases | Frames | Failing cases 3 → 4 | Failing frames 3 → 4 |
|---|---:|---:|---:|---:|
| Paths, including animations ending on an empty frame | 204 | 770 | 184 → 182 | 564 → 525 |
| Images or secondary cameras | 5 | 5 | 4 → 4 | 4 → 4 |
| Meshes, sometimes with axes | 19 | 19 | 19 → 19 | 19 → 19 |
| Point cloud and four entirely empty cases | 5 | 5 | 0 → 0 | 0 → 0 |
| **Total** | **233** | **799** | **207 → 205** | **587 → 548** |

* 69 multi-frame cases, 566 transitions. Explicit OpenGL controls excluded. The paired diagnostic uses the real Cairo checker on the Cairo draw, while also rendering the same snapshots with persistent serial, cold serial, and persistent two-worker Blood. All 799 compared outputs were byte-identical across those three modes in **both** versions. This covers the exercised cache and parallel paths, not all schedules or arbitrary inputs. Alpha matches the controls everywhere; these scenes provide little coverage of transparent backgrounds.
* Report pass/fail against **stored** RGBA, using `abs(delta)>1` for integer samples and the repository's `>=1e-5` fraction. 3,239,627 → 3,131,631 bad channels. For attribution use **live** Cairo on the same input: it differs from stored data in 428 channel values across 12 frames, within the original tolerance. The live Cairo images matched across runs. The preview 3 paired outputs also matched the earlier diagnostic captures exactly.
* 478 frames changed, 137,846 pixels. Summed absolute RGB difference to live Cairo fell in 164 cases, tied in 67 and increased in two: `Polygon` (+1) and the rotated partially offscreen image (+57), measured in channel levels **summed**, not per pixel. The number of bad channels rose in `brace_sharpness`, `Star` and that image; in the first two, total error fell substantially. Only `Dot` and `LastFrameWhenCleared` changed case status, both to passing.

### Paths: distinguish lost coverage from harmless differences

**Reproducible coverage bug.** Put a horizontal white strip ⅛ pixel high inside a row, then add a separate, non-overlapping triangle in the same path crossing that row. At 57 offsets spaced 1/64 pixel apart, the strip alone always gave alpha 32. With the triangle it gave 0 at 25 offsets and 64 at the others. A sloped edge switched the whole row from vertex-aware integration to four sample heights. The strip could fall between them. The updated `raster.blood` keeps vertex heights and adds regular cuts (four intervals for steep edges, eight if shallow). The example now gives 32 at every offset. Up to eight vertex bands plus seven additional cuts. More crowded rows still use bounded eight-sample integration over the occupied height: this is **not** exact area integration for arbitrary curves. A native regression includes a separate diagonal and crosses a scanline boundary.

**Checks on actual scenes.** For all 765 nonempty path-only frames render the same snapshots at 4× width and 4× height with **both** engines. Box-filter in byte space. Keep the two preview 3 estimates fixed when evaluating the changes. At pixels where their maximum RGB distance is ≤2 and native Cairo is within 4 of their midpoint, flag native Blood outliers. This intentionally asks a one-sided question and is **not** an unbiased renderer ranking. High-resolution agreement can also be wrong. Separately test spatial support, connected regions and temporal change without this filter.

| Diagnostic, counting pixels across frames | Preview 3 | Preview 4 |
|---|---:|---:|
| Blood-specific outliers >16 vs high-resolution midpoint | 2,991 in 102 cases | 134 in 30 cases |
| Same, >32 | 59 | 0 |
| Native RGB peak difference >32 vs live Cairo | 414 in 38 cases | 55 in 4 cases |
| Largest 8-connected region of these pixels | 14 | 5 |
| More than 32 outside the other image's 3×3 RGB range, either direction | 43 | 10 |
| Bright (>16) where other image and its 8 neighbors are dark (≤1), either direction | 0 | 0 |
| Frame-to-frame change >32 in signed Blood−Cairo residual | 463 in 18 cases | 20 in 1 case |

These thresholds triage outliers; **none changes pytest**. A neighborhood range is not a segmentation mask: it can miss subpixel shifts, thin features and mismatches amid nearby colors. Temporal residual means a renderer disagreement changed, not necessarily visible flicker. `ApplyWave` alone goes from 204 such changes to zero; `Wiggle` 8 → 0 and `Homotopy` 66 → 0. Worst RGB differences: `RoundedRectangle` 21 → 5, `Wiggle` 34 → 17, both `plot_log_x_axis` variants 30 → 19. A separate ablation increased curve flatness precision tenfold without changing scanlines; that left 2,971 of these >16 outlier events by count and **increased** temporal events to 1,196. Merely increasing uniform samples to eight helped (234 and 24), but still leaves the same failure mode for strips narrower than the sample spacing.

**Zoom probe.** Selected 161 site/frame pairs in 47 cases from native peaks, temporal jumps, local range outliers, high-resolution disagreements and spot checks of extended regions. Recenter the camera on that *one original pixel*, with an extent of one pixel, and average renders at 16², 64² and 256². For 149 sites the last two engines' estimates agree within one level at 256². Against their midpoint, the median worst-channel deviation at these selected sites fell from 24.13 to 0.87; 113 improved, 30 tied, six worsened. Selection favors large old discrepancies. Do not extrapolate this statistic to arbitrary pixels. Examples:

| Case · frame · pixel | Live Cairo | Before | After | 256² Cairo / Blood (preview 3) |
|---|---:|---:|---:|---:|
| `change_bar_values_negative` · 0 · (76,194) | 119 | 64 | 118 | 118.14 / 118.04 |
| `TransformMatchingTex` · 2 · (212,119) | 85 | 128 | 84 | 83.87 / 83.67 |
| `ApplyWave` · 4 · (219,91) | 34 | 0 | 28 | 32.74 / 32.75 |
| `implicit_graph` · 0 · (374,316) | 194 | 234 | 233 | 232.85 / 232.85 |
| `ContiguousUSMap` · 0 · (450,210) | 63 | 0 | 60 | 31.29 / 31.28 |

The map pixel illustrates why we should not optimize for Cairo agreement alone. In fact **56,154** path pixels in preview 4 have both native engines >16 from the midpoint even though their high-resolution estimates agree within two. Overlapping partially covered paths are composited per pixel, not at shared subsamples. That and resolution-dependent flattening can change the answer for both. The count is a warning, not proof of any one mechanism. Shared coverage, `Homotopy` and small SVG details deserve more work.

**All four residual path cases with native peak >32:**

* `vmobject_cap_styles` (38 pixels): a genuine remaining endpoint defect. A butt cap on a quarter circle should stop at y=270. At (271,270) green is 52 instead of zero. Terminal normals use the flattened chord, not the cubic tangent. Increasing sampling alone won't fix this. `boolean_ops/difference` (3 pixels) also converges slowly near a curve boundary; not proven to have the same cause.
* `implicit_graph` (4 pixels): the zooms favor Blood at the worst site above. Fine-scale path flattening near a small reversal matters.
* `Broadcast` (10 pixels): all 20 remaining temporal events involve the same two pixels, (213,119–120), as tiny circles appear. A centerline radius of 0.3434 px with stroke radius 0.6 px should cover the center. For the circular ideal the outer disk intersects that pixel over 0.89715 px², predicting red 223.5 after color and opacity. Native Blood gives 222 and converges to 223.4; Cairo gives 185 and converges to 198.4. The difference is consistent with subtracting an inner disk even after the stroke crosses the center. This is not a reason to thin the Blood stroke. The increased event count in this case (2 → 20) also reflects a correction on alternating frames: the residual drops from 13 to 2 there instead of partly canceling the other frame's error of 37.

### Images and views

Measure distance from the pixel center to the finite projected sides of each original image. Every pixel off by >1 in `ImageMobject` (920, peak 102) and `ImageMobject_partially_off_frame` (324, peak 41) is within 0.56 pixel of an edge. No evidence of a large interior filtering or alignment problem in these examples. The fractional edge versus center-inclusion policy still matters. `ImageInterpolation` peaks at 1. Both zoomed views peak at ≤9 and stay within one level of the opposite 3×3 channel envelope; some residuals are on the overlaid vector paths. This does not test perspective image warping.

### Meshes: check visibility against geometry

All 19 original mesh frames are **unchanged** by these fixes. A separate NumPy calculation used snapshot vertices and supplied triangle indices, double-precision homogeneous inversion, a global per-pixel sort, explicit illumination and linear compositing. A second draw used exploded unlit triangles with unique colors to expose the winning index. It shares Manim's normals, ordering, eye and transfer functions; it does not share the native projection, tiling, intersection or depth kernels. It covers these scenes' axes, opacity and outlines, not generic textures, near-plane clipping or every material.

* 1,302,671 nonblack Blood pixels. Of 901 triangle-ID disagreements, 15 are `ConvexHull3D` silhouette centers (4 missing, 11 extra) eliminated by quantizing the source coordinates to the packet's float32 precision. The other 886 are equal-depth shared edges (distance ≤1.61×10⁻¹³ px, depth difference ≤5.22×10⁻¹⁵). No non-tied wrong winner found. Apart from those 15, the reconstructed image differs at nine pixels by just one level. The translucent `Cube` and `CameraMove` reconstructions match exactly.
* 8,364 pixels differ from the actual Cairo controls by >128 in at least one channel, 7,169 of them black in Blood. On `Line3D` the independent 16×16 subpixel union touches 2,788 pixels (estimated **area** 1,840.28 px²). Blood touches 1,530 at one sample and 2,776 at four. Cairo touches 3,224, including 436 outside that sampled support. `Arrow3D`: 290 / 510 / 524 / 566 touched (Blood 1 / Blood 4 / oracle / Cairo). Neither misses a fully covered pixel, but the default single sample is a real thin-feature quality issue. Use `Blood(samples=4)` for these; it is not a vector-AA switch. Four samples reduced summed RGB disagreement in 13 of 19 cases, not all.
* On `plot_surface`, all 108 large interior differences away from visible axes are arrow geometry actually behind the surface by 0.0061–0.0484 camera units. On `Y_Direction`, all 548 foreground pixels absent in Cairo intersect oppositely projected triangles of a folded quad whose projected polygon has zero winding. Across the five polyhedron cases, all 354 large interior discrepancies lie within 5.53 px of a projected dot center. Smooth lighting and interpolated colors also differ broadly from Cairo's per-face shading.

**Separate bug found by changing one property.** Isolate the original `Y_Direction` surface and add a width-1 outline with zero alpha. Preview 3 changes 102,158 pixels and loses 1,113 foreground pixels. It replaced `RMesh.triangles` by a fan of `faces`; Manim's parametric quads use the other diagonal. The alternate fan predicts the lost footprint exactly. The new private BFM3 format retains the original fill triangles, associates each with its outline, and skips fully invisible outlines. Tested unoutlined vs alpha 0 **and 10⁻⁸**: zero changed pixels on `Y_Direction`, `SurfaceColorscale`, `plot_surface`, `Torus` and `Sphere`. Opaque outlines changed colors, not support. A regression also checks a partial quad, vertex interpolation and 1/4 samples. As in Manim's mesh partial-animation code, triangles are expected grouped by face. The original `Y_Direction` had no stroke; this is **not** an explanation of that test failure.

### Verification and cost

* Unchanged strict upstream suite: 2,139 passed / **211 failed** (205 graphical, six backend-specific) / one skipped / one xfailed. No new failing IDs on the final repeat. The preceding run also failed `test_repeating_a_different_paint_changes_the_cached_movie` once: 218 decoded channel differences, peak 8. It passed alone and in 60 repetitions each for Blood and Cairo. Raw movie input, video packet bytes and decoded first frames agreed between the two blue renders in those repetitions. **Cause unresolved**, not counted as evidence of cache correctness.
* 15 Blood tests, 2 original-adapter checks, 51 applicable main snapshot checks plus one wire-only skip, 52 on wire. Both generic wheel environments passed the main checks. Strict docs produced the same 465 examples, 19,626 video timestamps, 645 HTML pages after normalizing media hashes and 532 identical social cards. Same four example errors as Cairo. Media layout is not pixel equivalence.
* The extra coverage work costs time. Renderer-only 1080p medians, 10 warm frames, Ryzen 7700X, preview 3 → 4: moving math 8.03 → 13.38 ms serial and 3.53 → 4.37 ms on eight physical cores; dense plot 11.46 → 19.05 and 3.36 → 4.03 (Cairo 8.11); 600 dots 2.41 → 2.92 and 1.78 → 1.96. Trefoil 39.15 → 39.28 and 8.68 → 8.54. All 26 new serial/parallel benchmark digests match. The cost is a reason to investigate active-edge work, **not** to silently change the review thresholds.

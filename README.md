# Bloodflow

[![Installed wheel](https://github.com/behackl/manim-bloodflow/actions/workflows/test.yml/badge.svg)](https://github.com/behackl/manim-bloodflow/actions/workflows/test.yml)

Bloodflow is an experimental CPU renderer for [Manim Community](https://github.com/ManimCommunity/manim), written in [Blood](https://blood-lang.org). It draws Manim's scene snapshots into RGBA frames. Manim still runs the scene, advances the animation and writes the movie.

![A seven-lobed spirograph, a metallic trefoil wound with a glowing filament, and two intersecting translucent surfaces](docs/gallery.webp)

[Vector paths](examples/spirograph.py) · [Lighting and bloom](examples/knot.py) · [Translucent surfaces](examples/preview.py)

In the last picture, the two sheets repeatedly swap which one is in front. Bloodflow sorts their transparent layers at each sample rather than picking a drawing order for whole faces. No GPU is required.

**Research preview for trusted scenes.** Bloodflow draws its own pixels and doesn't fall back to Cairo. Expect differences, particularly at antialiased edges. Unsupported features can raise errors. See [what works and what doesn't](#scope) and [how fast it is](#how-fast-is-it).

## Why Blood?

Bloodflow started as an experiment in drawing Manim scenes in a terminal. The terminal is gone, but one question stuck: how far can a software renderer written in a new systems language go on an ordinary multicore CPU?

Blood compiles the rasterizer, mesh pipeline, lighting and compositing to native code. Its worker pool can split a frame across CPU cores. Python turns Manim snapshots into drawing commands and hands the finished frames back to Manim.

## Which Manim do I need?

For a first render, use `--extra host` as shown below. It installs a tested Manim revision with the snapshot API Bloodflow needs.

| Manim | `Scene(renderer=Blood())` | `--renderer=bloodflow` |
| --- | :---: | :---: |
| PyPI 0.22.1 or 0.30.0a1 | No | No |
| [Pinned `host` revision](https://github.com/ManimCommunity/manim/commit/055931a096e04edc2da0238bfe3d2faef9f6dbac) | Yes | No |
| [Renderer discovery branch (PR #5288)](https://github.com/ManimCommunity/manim/pull/5288) | Yes | Yes |

The pinned revision also reports version 0.22.1. The version string alone won't tell you whether snapshots are available.

## Render your first scene

Start in a fresh checkout. You'll need [uv](https://docs.astral.sh/uv/), Manim's [system dependencies](https://docs.manim.community/en/stable/installation.html) and **Blood 0.0.25 or newer**. We recommend [Blood 0.0.30](https://github.com/anomalyco/blood/releases/tag/v0.0.30). Blood is still in pre-alpha: newer compilers are welcome but may introduce breaking changes. Installing a wheel doesn't require a compiler.

On Linux and macOS, extract the compiler archive and add its directory to `PATH`, keeping `share/` and `std-store/` next to `blood`.

- **Linux x86-64:** use Clang 16 or newer. On Ubuntu 24.04, install `clang pkg-config libcairo2-dev libpango1.0-dev`. If Blood warns about your Clang version, use `BLOOD_CC` to select another compiler; we tested with Clang 22.1.8.
- **Apple Silicon:** use macOS 15 or newer and native arm64 Python and Blood, not Rosetta. Install the Command Line Tools with `xcode-select --install` and run `brew install pkg-config cairo pango`. Blood 0.0.30 requires Apple Clang 17+ or upstream Clang 18+. Check with `clang --version`.
- **Windows x86-64 (experimental):** follow [Blood's Windows prerequisites](https://github.com/anomalyco/blood/blob/v0.0.30/docs/windows-bootstrap.md#what-you-need) for LLVM, Visual Studio Build Tools and the Windows SDK. Extract the Windows zip and add its `bin` directory to `PATH`, keeping `share/` alongside `bin/`.
- **Linux ARM64 (unverified):** Blood 0.0.30 requires Clang 18 or newer.

From the repository root (in PowerShell, activate with `.venv\Scripts\Activate.ps1` instead of `source`):

```sh
blood --version
uv sync --python 3.12 --extra host
source .venv/bin/activate
manim -ql examples/spirograph.py Spirograph
```

This renders a short movie without TeX. For the other pictures, run `python examples/knot.py` for the trefoil in `media/` and `python examples/preview.py` for four PNGs in the current directory.

If you use `uv run`, include `--extra host` there too. If you already have compatible Manim in another environment, activate it and run `uv pip install .` to build just Bloodflow without replacing Manim.

## Use it in your own scene

The example above passes a `Blood` factory to the scene constructor. Each scene gets its own renderer. You can also keep the scene independent of Bloodflow and choose the renderer when you run it:

```python
from manim import Circle, Create, Scene


class Example(Scene):
    def construct(self):
        self.play(Create(Circle()))


if __name__ == "__main__":
    from manim_bloodflow import Blood

    Example(renderer=Blood(parallel=True)).render()
```

Save this as `scene.py` and run `BLOOD_THREADS=4 python scene.py` (in PowerShell, `$env:BLOOD_THREADS = "4"; python scene.py`). The `__main__` block only runs when you execute the file directly. With the Manim CLI, the same scene uses whichever renderer Manim selects.

### Selecting Bloodflow from the Manim CLI

**Requires Manim with [renderer discovery](https://github.com/ManimCommunity/manim/pull/5288).** The pinned `host` extra supports the Python example above, but not CLI selection.

With discovery, your scene doesn't need to import Bloodflow. Manim finds `Blood.from_config` through the installed `manim.renderers` entry point. Run these commands in the environment where you installed both packages:

```sh
manim -ql --renderer=bloodflow scene.py Example
BLOOD_THREADS=8 manim -ql --renderer=bloodflow --renderer-option parallel=true scene.py Example
manim -s --renderer=bloodflow --renderer-option samples=4 examples/preview.py Glass
```

To make this the default for a project, put the following in `manim.cfg`:

```ini
[CLI]
renderer = bloodflow

[renderer.bloodflow]
parallel = true
samples = 4
```

Repeat `--renderer-option KEY=VALUE` to override individual settings. Use `true` or `false` for booleans. A scene that explicitly passes a factory, like `Spirograph`, takes precedence over CLI selection.

## Options

The names are the same in `Blood(...)` and `manim.cfg`.

| Option | Python default | Effect |
| --- | --- | --- |
| `parallel` | `False` | Enable native workers. Set `BLOOD_THREADS` before starting Python. The count includes the caller. |
| `shared_edges` | `False` | Resolve adjacent solid vector paints together to reduce seams. Disables reuse of flattened pixel layers. |
| `samples` | `1` | Use `4` for finer mesh silhouettes and depth-tested strokes. Independent of shared edges. |
| `bloom` | `0.0` | HDR mesh glow intensity. Requires an opaque background. |
| `threshold`, `levels` | `1.0`, `5` | Bloom threshold and number of pyramid levels (1–12). |
| `reinhard` | `False` | Tone-map the mesh layer before drawing vector overlays. |

## Scope

- **2D:** cubic paths, compound fills, cap and join styles, gradients, affine images and fields, point stamps, and secondary camera views.
- **3D:** depth-tested triangles, near clipping, perspective-correct textures, lighting, translucent layers, face outlines and fixed overlays. With a perspective camera and a mesh, `set_sort_by_depth(True)` also supports opaque round strokes and convex planar fills.
- **Not supported:** nested views, background image files, perspective-warped images, non-depth-tested meshes, arbitrary 3D path fills or general vector interleaving within a depth pass. No interactive OpenGL window.

On the [paired frame audit](docs/AUDIT.md), the default renderer differed from Cairo beyond Manim's strict tolerance in 205 of 233 cases. That count includes small coverage differences and scenes with different depth ordering. It isn't a count of crashes, nor a claim of visual equivalence. The [rendering notes](docs/RENDERING.md) explain the algorithms and trade-offs. Bloodflow uses private Manim helpers for projection, paints, lighting and reuse; changes upstream can break the adapter.

## How fast is it?

![At 1080p, eight-thread Bloodflow leads single-thread Cairo on the trefoil, sphere, dots, moving math and dense plot. Cairo wins on the translucent cube.](docs/timings.svg)

We timed **renderer calls** on the same scenes, excluding scene updates, snapshot creation and video encoding. The bars compare eight Bloodflow threads with Cairo pinned to one logical CPU. The table includes single-thread Bloodflow too.

| Scene at 1080p | Cairo | Bloodflow · 1 thread | Bloodflow · 8 threads |
| --- | ---: | ---: | ---: |
| Trefoil | 255.09 ms | 38.62 ms | **8.32 ms** |
| Sphere (64 × 48) | 116.99 ms | 23.09 ms | **4.60 ms** |
| 600 dots | 13.19 ms | 2.50 ms | **1.85 ms** |
| Moving math | 18.86 ms | 9.02 ms | **3.55 ms** |
| Dense plot | 8.04 ms | 6.22 ms | **2.27 ms** |
| Translucent cube | **1.92 ms** | 32.41 ms | 4.94 ms |

**Why does the cube flip the result?** Cairo shades six faces at their centers and paints them back to front. Bloodflow computes lighting and depth for both the front and back surfaces at each covered sample. Per-sample depth matters when surfaces intersect, but a convex cube has no such intersections. On the trefoil, Cairo has thousands of faces to turn into paths. The two renderers don't produce identical pictures.

Medians over ten frames after two warm-ups on a Ryzen 7 7700X, Linux x86-64, Blood 0.0.28, generic CPU wheel. [Measurement notes](docs/AUDIT.md#after-preview-8) · [Run the benchmarks](#benchmarks)

## Development

[CI](https://github.com/behackl/manim-bloodflow/actions/workflows/test.yml) tests the minimum Blood version on Linux and the recommended version on Linux, Apple Silicon and Windows x86-64. A separate Linux run each Monday tries the latest release. To run that check manually, select **Run workflow** and enable **Test only the latest Blood release on Linux**.

```sh
(cd blood && blood check && blood lint && blood test --release)
uv sync --extra host --reinstall-package manim-bloodflow  # after native edits or compiler changes
BLOOD_THREADS=4 .venv/bin/python -m pytest -q
.venv/bin/ruff check && .venv/bin/ruff format --check
uv build
```

`uv build` builds a source distribution and then a wheel from it. The wheel contains the Python adapter and one freshly built generic-CPU shared library. Installing the wheel doesn't require Blood. Nothing is published to PyPI.

To test a local wheel in another environment, start with a single wheel in `dist/`:

```sh
uv venv --python 3.12 /tmp/bloodflow-test
wheel=$(realpath dist/*-py3-none-*.whl)
uv pip install --python /tmp/bloodflow-test/bin/python "manim-bloodflow[host] @ file://$wheel"
/tmp/bloodflow-test/bin/manim -ql examples/spirograph.py Spirograph
```

On Linux inspect `uvx auditwheel show dist/*-linux_*.whl` before distribution; repair to the reported platform floor, not a guessed one.

### Benchmarks

From an activated environment in the repository root (the 2D suite needs LaTeX and dvisvgm):

```sh
python -m benchmarks.bench_scenes --width 1920 --frames 10 --parallel --stages
python -m benchmarks.bench_scaling --workers 1 8 --cairo --save /tmp/scaling.json
python -m benchmarks.bench_scaling --workers 1 8 --suite 2d --shared-edges
```

`--stages` separates snapshot extraction, Python preparation and native calls. The scaling harness measures renderer calls only, checks Bloodflow output digests outside the timer and runs each pool size in a fresh process. Don't combine large pools with many parallel scene jobs.

## License

MIT. See [LICENSE](LICENSE) and [third-party notices](licenses/) for Manim and the Blood runtime.

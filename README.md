# Bloodflow

An experimental CPU renderer for [Manim Community](https://github.com/ManimCommunity/manim), written in [Blood](https://blood-lang.org). Bloodflow converts Manim snapshots to RGBA frames. Manim handles the CLI, scene execution, images and movies. No GPU or Rust build is required.

**Research preview for trusted scenes.** Bloodflow draws its own pixels; unsupported features raise an error rather than falling back to Cairo. Manim still needs its usual dependencies, including Cairo and Pango. This is not a pixel-identical replacement for Cairo.

## Run from source

Tested on Linux x86-64 with Python 3.12. Install Manim's system prerequisites and [uv](https://docs.astral.sh/uv/). Put the **Blood 0.0.26** compiler from the [release archive](https://github.com/anomalyco/blood/releases/tag/v0.0.26) on `PATH`, keeping its `share/` and `std-store/` alongside it. Blood 0.0.25 also works. No compiler is needed when installing a prebuilt wheel.

**Apple Silicon:** use macOS 15 or newer, Xcode Command Line Tools (`xcode-select --install`), and native arm64 Python and Blood (not Rosetta). Install the Manim build prerequisites with `brew install pkg-config cairo pango`. Check `blood --version` in the same shell you use for `uv sync`. After switching Blood versions, add `--reinstall-package manim-bloodflow` to the sync command below to rebuild the native library.

```sh
uv sync --python 3.12 --extra host
source .venv/bin/activate
manim -ql examples/spirograph.py Spirograph       # short 2D movie, no TeX
manim -s examples/spirograph.py Spirograph        # final frame
python examples/preview.py                        # four PNGs, no TeX
BLOOD_THREADS=8 python examples/knot.py --movie --parallel
```

The `host` extra installs **unmodified upstream Manim** at [055931a09](https://github.com/ManimCommunity/manim/commit/055931a096e04edc2da0238bfe3d2faef9f6dbac). That commit and the older PyPI release both identify as 0.22.1, but the latter lacks the snapshot API. Use a fresh environment. When using `uv run`, include `--extra host` as well. If you already have compatible Manim installed, `pip install .` builds just the companion package without replacing your host.

### Use from Python or the Manim CLI

```python
from manim import Circle, Create, Scene
from manim_bloodflow import Blood


class Example(Scene):
    def __init__(self, **kwargs):
        kwargs.setdefault("renderer", Blood(parallel=True))
        super().__init__(**kwargs)

    def construct(self):
        self.play(Create(Circle()))
```

Save as `scene.py` and run `manim -ql scene.py Example`, or call `Example(renderer=Blood()).render()` from Python. `Blood` is a factory; each scene gets its own `BloodRenderer`. Upstream's `--renderer` option currently accepts built-ins only. Bloodflow does not patch the CLI or register a slug.

| Option | Default | Effect |
| --- | --- | --- |
| `parallel` | `False` | Use a native worker pool. Set `BLOOD_THREADS` **before** launching Python; the count includes the caller. |
| `shared_edges` | `False` | Joint coverage for adjacent solid vector paints. Better seams, but static pixel caches are disabled. |
| `samples` | `1` | Use `4` for finer mesh silhouettes and depth-tested strokes. Independent of shared edges. |
| `bloom` | `0.0` | HDR mesh glow intensity. Requires an opaque background. |
| `threshold`, `levels` | `1.0`, `5` | Bloom threshold and number of pyramid levels. |
| `reinhard` | `False` | Tone-map the mesh layer before vector overlays. |

## Scope

- Cubic paths, compound fills, cap and join styles, gradients, affine images and fields, point stamps, and secondary camera views.
- Depth-tested triangles, near clipping, perspective-correct texture sampling, lighting, translucent layers, face outlines and fixed overlays. With a perspective camera and a mesh, `set_sort_by_depth(True)` also supports opaque round strokes and convex planar fills.
- Not supported: nested views, background image files, perspective-warped images, non-depth-tested meshes, arbitrary 3D path fills or general vector interleaving within a depth pass. Gradients, images and round distance strokes interrupt shared coverage. No interactive OpenGL window.
- Private Manim helpers for projection, paints, lighting and reuse are the main compatibility risks. The Python/native packet formats are private too.

See [rendering internals](docs/RENDERING.md) and [the frame audit](docs/AUDIT.md) for numerical probes, remaining differences, performance and reproduction instructions.

## Development

```sh
(cd blood && blood check && blood lint && blood test --release)
uv sync --extra host --reinstall-package manim-bloodflow  # rebuild after native edits
BLOOD_THREADS=4 .venv/bin/python -m pytest -q
.venv/bin/ruff check && .venv/bin/ruff format --check
uv build  # sdist, then a host-platform wheel built from the sdist
```

The wheel contains the Python adapter and one generic-CPU shared library. The build hook never bundles a pre-existing development binary. In a separate environment, install a local wheel with its compatible host:

```sh
uv venv --python 3.12 /tmp/bloodflow-test
wheel=$(realpath dist/*-py3-none-*.whl)  # start with an empty dist/ before uv build
uv pip install --python /tmp/bloodflow-test/bin/python "manim-bloodflow[host] @ file://$wheel"
/tmp/bloodflow-test/bin/manim -ql examples/spirograph.py Spirograph
```

On Linux inspect `uvx auditwheel show dist/*-linux_*.whl` before distribution; repair to the reported platform floor, not a guessed one. Apple Silicon has been tried locally; Linux ARM64 is unverified. Windows is not supported. Nothing is published to PyPI.

### Benchmarks

From the activated environment in the repository root (the 2D suite needs LaTeX and dvisvgm):

```sh
python -m benchmarks.bench_scenes --width 1920 --frames 10 --parallel --stages
python -m benchmarks.bench_scaling --workers 1 8 --cairo --save /tmp/scaling.json
python -m benchmarks.bench_scaling --workers 1 8 --suite 2d --shared-edges
```

`--stages` separates snapshot extraction, Python preparation and native calls. The scaling harness measures renderer calls only, checks output digests outside the timer and runs each pool size in a fresh process. Don't combine large pools with many parallel scene jobs.

## License

MIT. See [LICENSE](LICENSE) and [third-party notices](licenses/) for Manim and the Blood runtime.

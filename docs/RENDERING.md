# From snapshots to pixels

1. `BloodRenderer.render(nodes, config)` consumes `RNode` snapshots, not live mobjects. Python prepares paths, camera-space meshes, material parameters and lights. It reuses vertex normals and index data by geometry version, applying wire-format mesh transforms after the cache lookup. A cached `ctypes` binding uses `bf_draw_v1` for frames, `bf_over_v1` for suffixes and `bf_patch_v1` for bounded redraws over initialized saved pixels. The native call borrows the packet and draws directly into a new NumPy array owned by the returned `PixelFrame`. Native drawing, saved layers and secondary views use premultiplied RGBA8. Only the public frame is converted in place to straight RGBA8 by `bf_straight_v1` on non-opaque backgrounds. The original background color is preserved even at zero opacity; otherwise unpremultiplication is limited by 8-bit precision. There is no Cairo draw or pipe readback.
2. `raster.blood` draws a vector underlay. `fields.blood` supports flat in-scene color fields and affine images via the same coverage masks. Images use nearest, bilinear or Pillow transform bicubic (Keys a = −1) sampling on premultiplied texels.
3. `mesh.blood` clips indexed triangles to the near plane, projects them, and bins them into 32×32 pixel tiles. The tile records the winning triangle, depth and perspective-correct weights for each sample. Later submissions win exact depth ties; interpolation uses depth differences from a vertex so constant-Z faces tie regardless of triangulation. Transformed mesh normals are normalized before interpolation; singular transforms rebuild them from placed vertices. Visibility runs in four horizontally adjacent f64 lanes. Only the winners are shaded: four at a time on the same triangle or the same lit mesh, individually across mixed materials and silhouettes. At the default roughness of 0.5 the specular exponent is exactly 30; a six-multiply chain replaces general `pow`. This preserves the lighting equation but can change the last bits of intermediate doubles. At 4× the same depth tile is reused for four rotated sample positions. Without bloom, 1× writes directly to the destination and 4× resolves within each tile. Only bloom requires a full-size HDR image and coverage plane. An sRGB lookup table locates the nearest 8-bit level using one threshold comparison, with a scalar fallback at ties.
4. Mesh shading follows the experimental branch's double-sided Lambert + normalized Blinn–Phong approximation with metallic, roughness, emission, ambient and inverse-square point lights. It is not a full physically based renderer. Unlit meshes and scenes without lights show the base color. `bloom.blood` extracts excess visible radiance, downsamples and reconstructs a multi-scale glow, then resolves to sRGB with optional Reinhard tone mapping. An occluded emitter cannot contribute to bloom; visible light can spread across silhouettes. This is a screen effect, not indirect lighting.
5. The final path/image overlay, including fixed-in-frame labels, stays out of bloom and tone mapping. `Blood()` defaults to one sample per pixel, bloom off and no tone mapping.

**Camera views:** each secondary target has its own cache and renders the snapshots the frame builder supplies. Views resolve by source UID; copies share a picture, not placement. Subviews do not recurse. The image sampler takes premultiplied subframes directly. Changing or removing a camera must not leave a cached picture behind.

**Mixed 3D:** with a perspective camera and a mesh present, `set_sort_by_depth(True)` paths enter the same depth pass. `depth_path.blood` subdivides cubics in camera space (even a screen-straight curve can bow in depth). Solid opaque round strokes become clipped screen-space capsules with perspective-correct depth. A single convex planar control polygon can fill via a triangle fan. Fixed labels and ordinary overlays remain in the vector pass. Thin depth-tested strokes use the mesh sampling rate; prefer `samples=4`. Without a mesh the original path painter stays in use.

**Points:** legacy `PMobject` / `RPoints` uses ordered square footprints with per-point RGBA, source-over and reference-size scaling. Parallel bands receive just the intersecting stamps in submission order. This isn't the newer wire-branch `RPointCloud` with splats, density ramps or impostors.

**Transparency and outlines:** `layers.blood` uses per-sample front-to-back depth peeling on affected tiles. It reuses the visibility kernel with an exclusive (depth, submission ID) ceiling. Resolve each layer in linear light and stop when no sample needs a deeper layer. The nearest opaque surface stops transmission; bloom only sees the visible weighted radiance. Ordinary opaque tiles keep their one-pass path. No frame-sized fragment lists or fixed maximum layer count, but deep overlap can be expensive. A translucent shared triangle edge is half-open so it is not blended twice. Outlines follow the projected polygon edges, clipped to their face; triangulation diagonals and new near-plane cuts are not stroked. Unlike OpenGL's front-layer-only convention for one translucent mesh, hidden sides can contribute through front faces here. The resolved mesh layer uses the existing premultiplied RGBA8 compositing boundary with the 2D underlay.

**Mesh placement and textures:** fixed meshes draw unlit, each with a fresh depth buffer at the appropriate position in the vector list. Camera-facing meshes follow their projected anchor but stay unrotated and share world depth. A mesh texture replaces vertex RGB: UVs use those same interpolation lanes, including at the near plane. The layered path filters RGBA8 bilinearly at each visible sample, decodes sRGB before lighting, and multiplies texture and interpolated vertex opacity.

**Stroke styles:** in 2D `AUTO` matches Cairo (butt caps, miter joins). Explicit round caps with round joins use the original distance fast path. Other styles construct one nonzero-winding stroke outline before compositing. Background and foreground can differ. The miter limit is ten radii. Butt and square caps use the true limiting tangent of the terminal cubic, skipping collapsed segments.

**Shared edges:** `Blood(shared_edges=True)` resolves consecutive solid vector fills and outlined strokes together. This avoids translucent seams and overdraw where multiple paths meet within a pixel. Gradients, images, fields, points, round/round distance strokes and mesh layers split batches. It gives up pixel-prefix and damage reuse; leave it off for fast redraws over static content. See [measurements and remaining issues](AUDIT.md).

**Limits:** one contiguous group of depth-tested, in-scene primitives. No non-depth-tested meshes, non-round depth-tested strokes, arbitrary 3D path fills, perspective-warped images, `RPointCloud` or background images. Bloom requires an opaque background. Native work is single-threaded by default; see the opt-in parallel path below. Returned frames never alias cached pixels. Maximum side 8192, maximum 2²⁴ pixels. This is a research prototype for trusted inputs, not a production dependency.

## Single-threaded 2D fast path

- Path batches define each visible color field once per grid ID and corner mapping, then reference it by one-based slot and draw-time opacity. Opacity scales the filtered premultiplied sample, not the texture. Quantizing the grid before the fade can change rounding relative to earlier builds. Each saved prefix, suffix, underlay and overlay is self-contained. No field reference can enter the damage cache or outlive the native call.
- The adapter retains converted field texels by `grid_id` across consecutive frames, but rebuilds each batch’s mapping, slots and draw opacities. It computes the view once per batch, caches packed solid colors by value, and skips tolerance-based subpath splitting when all adjacent anchors are exactly equal. It still sends fresh geometry for moving objects.
- `raster.blood` sorts flattened edges by their top once per path. Each scanline visits just its active edges. Rows split at vertex heights into up to eight bands, preserving thin strips even next to sloped edges. Slopes add a regular four- or eight-interval grid. Crowded rows with more than eight vertex bands use eight samples across the occupied height instead. Crowded crossing lists are stably scattered into 256 x bins before sorting within each bin. Bands share a sorted crossing list but have independent winding counts; coverage is weighted by band height. Between crossings the coverage is constant: blend whole horizontal runs and integrate fractional coverage at the boundaries. Strokes union segment coverage in one reusable row, evaluating four distances at a time.
- `spans.blood` writes eight RGBA pixels per SIMD block for long, fully covered runs. Solid fills use packed integer source-over. Gradient runs split at stops; opaque ramps advance in 8.24 fixed point, while translucent ones use floating-point interpolation and read the destination. Near rounding ties, the block is recomputed with the scalar f64 sampler. Short runs and fractional edges retain scalar paths. This uses SIMD on a single thread, not parallel tiles.
- The 2D path no longer needs a second full-frame output, a full-frame `f64` coverage plane, or a list of covered pixel indices. At 1080p the coverage row is 15 KiB instead of 15.8 MiB. The snapshot adapter can retain one private image for reuse.
- For path/image-only frames the adapter uses the same `PrefixMemo`, node keys and view keys as the Cairo adapter. The unchanged leading drawing is saved privately; later frames draw over a fresh copy. Unchanged small command packets after a moving node can still be reused, but are rasterized in painter order. Keyless snapshots are never reused. Mesh frames bypass and clear this cache.
- For path-only scenes with a few changing slots in front of **or behind** many static paths, the adapter can save the drawing *without* those slots instead of a prefix. It copies that clean image, clears the movers' current bounding rectangles to the background, and replays all intersecting commands, including the movers, in their original order. Cubic control hulls plus stroke and antialias padding give conservative bounds. No old position to erase, no alpha compositing of pre-flattened translucent foregrounds. A changed static key, order or view invalidates the plan. This is a heuristic (at most eight moving slots, at least twelve trailing static paths), not a general damage tracker. Initial construction and frequent invalidations are more expensive than steady-state reuse.
- Solid, unlit, unstroked paths in a flat scene can pass the native f64 point array directly in a packet. Blood handles contour breaks, projection and rounding instead of making several small NumPy arrays per glyph. The general encoder still handles other paints and projections. Small crossing lists use insertion sort and the stroke SIMD tail overlaps the preceding block; taking maximum coverage makes the overlap idempotent.
- Long, fully covered axis-aligned image and field spans precompute horizontal taps and keep four horizontally filtered rows in a ring. Both separable and general affine filtering use RGBA SIMD lanes and the same tap calculations and compositor. The direct affine filter preserves row-major accumulation and corrects half-byte rounding; it also resolves ambiguous rounding in separable spans. No intermediate clamping. The image adapter skips premultiplication for opaque sources but still sends the grid on placement changes.

## Native parallel rendering and scaling

The default `Blood()` draws on the caller. Opt in with `Blood(parallel=True)` or `--parallel` on the trefoil and scene benchmark CLIs. The C ABI entry `bf_parallel_v1` provides `std.tasks.PoolTasks` in Blood. `BLOOD_THREADS` controls the process-wide pool at initialization, **including** the caller. Set it before launching Python; it isn't a per-renderer knob. Unset means the runtime chooses based on available CPUs. Don't oversubscribe a machine by combining large pools with many scene processes.

```sh
BLOOD_THREADS=8 python examples/knot.py --benchmark --parallel --width 1920 --samples 4
python -m benchmarks.bench_scaling --workers 1 2 4 8 16 --cairo --save /tmp/scaling.json
python -m benchmarks.bench_scaling --workers 1 8 16 --width 3840 --frames 5 --suite 3d --cairo
```

- **3D:** project and bin once. `par_for_chunks_mut` dynamically distributes disjoint horizontal rows of tiles. Each job has local winners and scratch; all see the same immutable geometry, tile indices, lighting and sRGB table. Mesh order and tie-breaking are unchanged. Bloom writes disjoint strips of HDR radiance + coverage instead of RGBA. Join before downsampling, between pyramid levels and before final compositing. Tiny levels run serially. Vector underlay and overlay stay serial.
- **2D:** flatten and sort once. Workers read the same ordered command list and packet. Each owns its 32-row output band and scanline scratch, rejecting commands by vertical extent. Only buffer indices are rebased; sampling stays in global pixel coordinates. Excessive command/edge storage falls back to streaming. Prefix copies and bounded patch redraws remain serial; they are already small.
- **Other changes:** track separate dirty rectangles, coalescing when the union is no more expensive in area. Mesh colors, normals, index bytes and premultiplied images can survive placement or camera changes by snapshot slot version. This is adapter caching, **not** persistent native geometry: moving images and meshes still cross the ABI. At interior seams, SIMD shading can now gather four interpolated samples from different triangles of the same mesh. Every 24 tested triangles within a tile, refresh a conservative lower bound on its winning depths. A miss prevents rejection; never skip ties. Disable the triangle depth bound on poorly conditioned projections.

## Native input

The internal `bloodflow-terminal` executable lives next to the installed `terminal.py`. The `bloodflow play` command uses only the raw frame mode. In live playback both Manim renderers supply a frame through the same private `_RunListener` hook. For a still we use `Manager.evaluate` and the public image API. Python premultiplies the resulting straight RGBA against black and sends one small terminal-resolution frame per update. A frozen wait is drawn once, then held for its requested duration. Manim itself doesn't need to know about ANSI cells.

The executable has no Blood package dependencies. It accepts either a vector
stream or raw RGBA frames on standard input:

```text
bloodflow-terminal [--vector] COLS ROWS braille|blocks|plain|rgba [LEFT TOP]
```

Dimensions are `2*COLS` by `4*ROWS` dots. Raw frames are RGBA8, top row
first, no padding, RGB already composited. `rgba` writes the premultiplied
pixels rather than terminal text. With no offsets text output consists of
whole newline-terminated rows. Supplying zero-based `LEFT TOP` enables
absolute cursor positioning and differential updates. The producer controls
timing and terminal setup/cleanup.

`--vector` takes a sequence of length-prefixed `BFC1` packets (little-endian,
no padding). This is a private experiment, not the WGPU wire format.

```text
frame    := u32 payload_bytes, payload                   # max 64 MiB
payload  := "BFC1", background RGBA8, path*
path     := u32 contours, f32 back_width, f32 stroke_width,
            point gradient_start, point gradient_end,
            paint back, paint fill, paint stroke, contour[contours]
paint    := u32 stops, RGBA8[stops]                      # 0 = disabled
contour  := u32 curves, point start, (point c1, point c2, point end)[curves]
point    := f32 x, f32 y                                 # dots from top left
```

The **contour** marker `0xfffffffb` enables shared solid coverage through the end of this vector list. A **contour** prefix `0xfffffffc` introduces four style bytes (background cap,
background join, foreground cap, foreground join) before the ordinary path
record. Cap codes: round 0, butt 1, square 2. Join codes: round 0, bevel 1,
miter 2. The library accepts an unframed `BFC1` payload, or `BFM3`: magic, background,
u32 layer count, then for each layer: length-prefixed underlay paths,
camera/effects header (including zoom), lights and meshes. The final overlay
is a vector list to EOF. Each layer starts with empty depth. `mesh.py` and `mesh_layer` define its private
little-endian layout. Vertices carry nine f32s (position, normal, linear RGB);
triangles carry three local u32 indices. The mesh flags word uses bit 0 for
lighting, bit 1 for an extra f32 alpha per vertex and bit 2 for outlined
polygons. Bit 3 replaces linear RGB with two f32 UVs and inserts the texture
(width, height as u32, straight RGBA8) before the vertex list. Bit 4 means
camera-facing mesh; do not project its points a second time. With bit 2 set, the index section begins with polygon count and size (two u32) and width (f32), then one linear RGBA (4 f32) and the boundary indices (u32) per polygon. The original triangles follow, each with a fourth u32 giving its zero-based polygon index. Outlining must not change the fill triangulation. The special mesh vertex count
`0xffffffff` encodes a depth path instead: cubic count (u32), stroke width
in pixels (f32, zero for fill), linear RGB (3 f32), four camera-space XYZ
triples per cubic (f32). A **contour** count of `0xfffffffd` encodes legacy
points: count and side in pixels (u32), then one projected pixel XY pair
(f32) and straight RGBA8 per point. Either format can use the special
paint count `0xffffffff` followed by grid width, height, filter (u32), two
rows of an affine pixel-to-texel transform (six f32s), then premultiplied
RGBA8 texels. A **contour** count of `0xfffffffe` defines one such grid
before its first use. A **paint** count of `0xfffffffd` references it by
one-based slot (u32) and opacity (f64 in [0,1]). Slots are local to the
current path stream. The special **contour** count `0xffffffff` instead starts a
raw solid fill: curve count (u32), X/Y scales, X/Y offsets and join tolerance
(five f64s), RGBA8 and four XYZ f64 triples per curve. `bf_patch_v1` accepts
background RGBA8 and four u32 bounds (left, top, exclusive right, exclusive
bottom) followed by paths. There is no compatibility guarantee between builds.

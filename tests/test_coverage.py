"""Independent oracle: exact area for axis-aligned rectangles on an eighth grid."""

import numpy as np

from manim_bloodflow import native


def test_joint_rectangles():
    rng = np.random.default_rng(20261228)
    n = 8
    for sample in range(128):
        h = int(rng.choice([1, 3, 7, 33, 65]))
        w = int(rng.choice([1, 4, 11]))
        bg = rng.integers(0, 256, 4)
        bg[3] = [0, 255][sample % 2]
        packet = bytearray(b"BFC1" + bytes(bg.tolist()) + bytes.fromhex("fbffffff"))
        img = np.zeros((h * n, w * n, 4), float)
        if bg[3]:
            img[:] = bg
        for _ in range(rng.integers(1, 16)):
            x0, x1 = sorted(rng.integers(-n, n * (w + 1) + 1, 2))
            y0, y1 = sorted(rng.integers(-n, n * (h + 1) + 1, 2))
            color = rng.integers(0, 256, 4)
            color[3] = rng.choice([0, 127, 255, 255, 255, 255, 128, 64, 76])
            p = np.array([[x0, y0], [x0, y1], [x1, y1], [x1, y0], [x0, y0]]) / n
            if rng.integers(2):
                p = p[::-1]
            # Four straight cubics; endpoints duplicated for the handles.
            native.append_path(
                packet,
                np.repeat(p, 4, axis=0)[2:-2],
                [(0, 16)],
                0,
                0,
                (0, 0, 0, 0),
                [b"", bytes(color.tolist()), b""],
            )
            box = img[max(0, y0) : max(0, y1), max(0, x0) : max(0, x1)]
            alpha = color[3] / 255
            color[3] = 255
            box[:] = box * (1 - alpha) + alpha * color
        # All subcells are either fully covered or fully outside. Round only
        # after averaging premultiplied samples, with a guard for exact ties.
        expected = np.floor(img.reshape(h, n, w, n, 4).mean(axis=(1, 3)) + 0.5000000001)
        for parallel in (False, True):
            actual = native.draw(w, h, packet, parallel=parallel)
            np.testing.assert_array_equal(actual, expected, err_msg=f"sample {sample}")

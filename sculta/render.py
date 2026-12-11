"""プレビュー画像を描く（numpy だけの小さなソフトウェアレンダラー）。

斜め上の前と後ろから見た2枚を横に並べた PNG を返す。
"""

from __future__ import annotations

import math
import struct
import zlib

import numpy as np

from .export import _rgb, triangulate
from .shape import Shape

_BG = np.array([0.96, 0.96, 0.95])
_LIGHT = np.array([-0.35, 0.55, 0.76])
_LIGHT = _LIGHT / np.linalg.norm(_LIGHT)


def _view_matrix(azimuth: float, elevation: float) -> np.ndarray:
    """Z が上の世界を、画面（x 右・y 上・z 手前）に向ける回転。"""
    a, e = math.radians(azimuth), math.radians(elevation - 90)
    rz = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
    rx = np.array([[1, 0, 0], [0, math.cos(e), -math.sin(e)], [0, math.sin(e), math.cos(e)]])
    return rx @ rz


def _rasterize(tris: np.ndarray, shade: np.ndarray, size: int, color: np.ndarray) -> np.ndarray:
    """画面座標の三角形 (m,3,3) を z バッファで塗る。"""
    img = np.tile(_BG, (size, size, 1))
    depth = np.full((size, size), -np.inf)
    for (p0, p1, p2), s in zip(tris, shade):
        xs, ys = (p0[0], p1[0], p2[0]), (p0[1], p1[1], p2[1])
        x0, x1 = max(int(min(xs)), 0), min(int(max(xs)) + 1, size - 1)
        y0, y1 = max(int(min(ys)), 0), min(int(max(ys)) + 1, size - 1)
        if x0 > x1 or y0 > y1:
            continue
        area = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1])
        if abs(area) < 1e-12:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        w0 = ((p1[0] - gx) * (p2[1] - gy) - (p2[0] - gx) * (p1[1] - gy)) / area
        w1 = ((p2[0] - gx) * (p0[1] - gy) - (p0[0] - gx) * (p2[1] - gy)) / area
        w2 = 1 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        z = w0 * p0[2] + w1 * p1[2] + w2 * p2[2]
        region = depth[y0 : y1 + 1, x0 : x1 + 1]
        hit = inside & (z > region)
        region[hit] = z[hit]
        img[y0 : y1 + 1, x0 : x1 + 1][hit] = color * s
    # 輪郭線: 奥行きが大きく跳ぶところを暗くする
    filled = np.isfinite(depth)
    d = np.where(filled, depth, depth[filled].min() - 1 if filled.any() else 0)
    jump = np.zeros_like(filled)
    span = (d.max() - d.min()) or 1.0
    for axis in (0, 1):
        g = np.abs(np.diff(d, axis=axis)) > span * 0.02
        if axis == 0:
            jump[1:] |= g
            jump[:-1] |= g
        else:
            jump[:, 1:] |= g
            jump[:, :-1] |= g
    img[jump] = img[jump] * 0.35
    return img


def _downsample(img: np.ndarray, k: int) -> np.ndarray:
    h, w, c = img.shape
    return img.reshape(h // k, k, w // k, k, c).mean(axis=(1, 3))


def _png(img: np.ndarray) -> bytes:
    a = (np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)
    h, w, _ = a.shape
    raw = b"".join(b"\0" + a[y].tobytes() for y in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def preview_png(shape: Shape, size: int = 480, color="#d9822b") -> bytes:
    """前（右手前・斜め上）と後ろ（左奥・斜め上）から見た2枚を並べた PNG。"""
    w, d, h = shape.size
    mesh = triangulate(shape, tolerance=max(max(w, d, h) / 400, 0.01), angular=0.4)
    tri_world = mesh.vertices[mesh.triangles]
    rgb = np.array(_rgb(color))
    ss = 2  # 2 倍で描いて縮める（ギザギザを減らす）
    panels = []
    b = np.array(shape.bbox)
    center = (b[:3] + b[3:]) / 2
    radius = np.linalg.norm(tri_world.reshape(-1, 3) - center, axis=1).max() or 1.0
    for az in (-35, 145):
        r = _view_matrix(az, 30)
        p = (tri_world - center) @ r.T
        n = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
        n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
        shade = 0.38 + 0.62 * np.abs(n @ _LIGHT)
        scale = size * ss * 0.46 / radius
        scr = np.empty_like(p)
        scr[..., 0] = size * ss / 2 + p[..., 0] * scale
        scr[..., 1] = size * ss / 2 - p[..., 1] * scale
        scr[..., 2] = p[..., 2]
        panels.append(_downsample(_rasterize(scr, shade, size * ss, rgb), ss))
    gap = np.tile(_BG, (size, 4, 1)) * 0.9
    return _png(np.concatenate([panels[0], gap, panels[1]], axis=1))

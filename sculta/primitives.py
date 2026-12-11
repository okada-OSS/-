"""形のはじまり。どれも原点を中心に置かれる。"""

from __future__ import annotations

from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCone,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakeSphere,
    BRepPrimAPI_MakeTorus,
)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

from .shape import Shape, ScultaError


def _positive(**kw):
    for k, v in kw.items():
        if not isinstance(v, (int, float)) or v <= 0:
            raise ScultaError(f"{k} は 0 より大きい数にしてください（{v!r} が来ました）。")


def _z_axis(h: float) -> gp_Ax2:
    return gp_Ax2(gp_Pnt(0, 0, -h / 2), gp_Dir(0, 0, 1))


def box(x: float, y: float | None = None, z: float | None = None) -> Shape:
    """箱。box(20) なら 20mm の立方体。"""
    y = x if y is None else y
    z = x if z is None else z
    _positive(x=x, y=y, z=z)
    return Shape(BRepPrimAPI_MakeBox(gp_Pnt(-x / 2, -y / 2, -z / 2), x, y, z).Shape())


def cylinder(r: float, h: float) -> Shape:
    """円柱（Z 方向に立つ）。r は半径。"""
    _positive(r=r, h=h)
    return Shape(BRepPrimAPI_MakeCylinder(_z_axis(h), r, h).Shape())


def sphere(r: float) -> Shape:
    """球。"""
    _positive(r=r)
    return Shape(BRepPrimAPI_MakeSphere(r).Shape())


def cone(r1: float, r2: float, h: float) -> Shape:
    """円すい台。下の半径 r1、上の半径 r2（0 でとがる）。"""
    _positive(r1=r1, h=h)
    if r2 < 0:
        raise ScultaError("r2 は 0 以上にしてください。")
    return Shape(BRepPrimAPI_MakeCone(_z_axis(h), r1, r2, h).Shape())


def torus(R: float, r: float) -> Shape:
    """ドーナツ。R は中心の輪の半径、r は太さの半径。"""
    _positive(R=R, r=r)
    if r >= R:
        raise ScultaError("torus は r を R より小さくしてください。")
    return Shape(BRepPrimAPI_MakeTorus(R, r).Shape())

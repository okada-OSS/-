"""Shape: 1行の式でつなげられる、変更不可の立体。

すべてのメソッドは新しい Shape を返すので、
    box(40, 30, 20).fillet(3).shell(2).cut(z=5)
のようにそのままつなげられる。
"""

from __future__ import annotations

import math
from typing import Iterable

from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer, BRepFilletAPI_MakeFillet
from OCP.BRepGProp import BRepGProp
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
from OCP.BRepOffset import BRepOffset_Skin
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakePrism
from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Line, GeomAbs_Plane
from OCP.GProp import GProp_GProps
from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SHELL, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS, TopoDS_Shape


class ScultaError(RuntimeError):
    """形をつくれなかったときに出るエラー。原因の手がかりをメッセージに含める。"""


# 「top」などの名前と、軸＋向きの対応
_ALIASES = {
    "top": ">Z", "bottom": "<Z",
    "right": ">X", "left": "<X",
    "back": ">Y", "front": "<Y",
}
_AXES = {"X": 0, "Y": 1, "Z": 2}
_TOL = 1e-4


def _parse_selector(sel: str) -> tuple[str, int]:
    """'>Z' / '<X' / '|Z' / 'top' を (種類, 軸番号) にする。"""
    s = _ALIASES.get(sel.strip().lower(), sel.strip().upper())
    if len(s) != 2 or s[0] not in "<>|" or s[1] not in _AXES:
        raise ScultaError(
            f"選び方 {sel!r} がわかりません。'>Z' '<Z' '|Z' や "
            f"{', '.join(repr(k) for k in _ALIASES)} が使えます。"
        )
    return s[0], _AXES[s[1]]


def _bbox(shape: TopoDS_Shape) -> tuple[float, ...]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    if box.IsVoid():
        return (0.0,) * 6
    lo, hi = box.CornerMin(), box.CornerMax()
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())


def _subshapes(shape: TopoDS_Shape, kind) -> list[TopoDS_Shape]:
    """重なりなしで部分形状を集める（同じ辺が2つの面から見えても1回だけ）。"""
    out: list[TopoDS_Shape] = []
    seen: dict[int, list[TopoDS_Shape]] = {}
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        s = exp.Current()
        exp.Next()
        bucket = seen.setdefault(hash(s), [])
        if not any(s.IsSame(o) for o in bucket):
            bucket.append(s)
            out.append(s)
    return out


def _check(shape: TopoDS_Shape, what: str) -> TopoDS_Shape:
    if shape is None or shape.IsNull():
        raise ScultaError(f"{what} の結果が空になりました。")
    if not _subshapes(shape, TopAbs_SOLID):
        raise ScultaError(f"{what} の結果が立体になりませんでした。")
    if not BRepCheck_Analyzer(shape).IsValid():
        # 許容差の小さなずれで「壊れている」と判定されることがあるので、まず直してみる
        from OCP.ShapeFix import ShapeFix_Shape

        fix = ShapeFix_Shape(shape)
        fix.Perform()
        shape = fix.Shape()
    if not BRepCheck_Analyzer(shape).IsValid():
        raise ScultaError(
            f"{what} の結果の形が壊れています。数値（半径や厚み）を小さくしてみてください。"
        )
    return shape


def _clean(shape: TopoDS_Shape) -> TopoDS_Shape:
    """ブーリアン演算で細かく割れた面をまとめる。"""
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
    u.Build()
    return u.Shape()


class Shape:
    """Sculta の立体。直接つくらず box() や cylinder() から始める。"""

    __slots__ = ("_s",)

    def __init__(self, occ_shape: TopoDS_Shape):
        self._s = occ_shape

    # ------------------------------------------------------------------ 情報
    @property
    def occ(self) -> TopoDS_Shape:
        """中身の OpenCascade の形（もっと細かいことをしたいとき用）。"""
        return self._s

    @property
    def volume(self) -> float:
        """体積（mm³）。"""
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(self._s, props)
        return props.Mass()

    @property
    def area(self) -> float:
        """表面積（mm²）。"""
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(self._s, props)
        return props.Mass()

    @property
    def bbox(self) -> tuple[float, float, float, float, float, float]:
        """外枠 (xmin, ymin, zmin, xmax, ymax, zmax)。"""
        return tuple(round(v, 6) for v in _bbox(self._s))

    @property
    def size(self) -> tuple[float, float, float]:
        """外枠の大きさ (幅, 奥行き, 高さ)。"""
        b = self.bbox
        return (round(b[3] - b[0], 6), round(b[4] - b[1], 6), round(b[5] - b[2], 6))

    @property
    def is_valid(self) -> bool:
        return BRepCheck_Analyzer(self._s).IsValid()

    def __repr__(self) -> str:
        w, d, h = self.size
        return f"<Shape {w:g}×{d:g}×{h:g} mm, 体積 {self.volume:.6g} mm³>"

    # ------------------------------------------------------------ 選ぶ
    def _edges(self, sel: str | None) -> list:
        edges = [TopoDS.Edge(e) for e in _subshapes(self._s, TopAbs_EDGE)]
        if sel is None:
            return edges
        kind, axis = _parse_selector(sel)
        lo, hi = _bbox(self._s)[axis], _bbox(self._s)[axis + 3]
        out = []
        for e in edges:
            b = _bbox(e)
            if kind == ">" and b[axis] > hi - _TOL:
                out.append(e)
            elif kind == "<" and b[axis + 3] < lo + _TOL:
                out.append(e)
            elif kind == "|":
                c = BRepAdaptor_Curve(e)
                if c.GetType() == GeomAbs_Line:
                    d = c.Line().Direction()
                    if abs((d.X(), d.Y(), d.Z())[axis]) > 1 - 1e-6:
                        out.append(e)
        if not out:
            raise ScultaError(f"{sel!r} にあたる辺が見つかりません。")
        return out

    def _faces(self, sel: str) -> list:
        kind, axis = _parse_selector(sel)
        if kind == "|":
            raise ScultaError("面は '>Z' '<Z' や 'top' 'bottom' で選んでください。")
        b0 = _bbox(self._s)
        out = []
        for f in (TopoDS.Face(x) for x in _subshapes(self._s, TopAbs_FACE)):
            s = BRepAdaptor_Surface(f)
            if s.GetType() != GeomAbs_Plane:
                continue
            n = s.Plane().Axis().Direction()
            n = [n.X(), n.Y(), n.Z()]
            if f.Orientation() == TopAbs_REVERSED:
                n = [-v for v in n]
            b = _bbox(f)
            if kind == ">" and n[axis] > 1 - 1e-6 and b[axis] > b0[axis + 3] - _TOL:
                out.append(f)
            elif kind == "<" and n[axis] < -1 + 1e-6 and b[axis + 3] < b0[axis] + _TOL:
                out.append(f)
        if not out:
            raise ScultaError(f"{sel!r} にあたる平らな面が見つかりません。")
        return out

    # ------------------------------------------------------- 角を落とす
    def fillet(self, r: float, edges: str | None = None) -> "Shape":
        """角を丸める。edges で '>Z'(上の辺) '|Z'(縦の辺) などに絞れる。"""
        if r <= 0:
            return self
        mk = BRepFilletAPI_MakeFillet(self._s)
        for e in self._edges(edges):
            mk.Add(r, e)
        try:
            mk.Build()
            ok = mk.IsDone()
        except Exception:  # OCC は失敗時に例外を投げることもある
            ok = False
        if not ok:
            raise ScultaError(f"fillet({r}) ができませんでした。半径を小さくしてみてください。")
        return Shape(_check(mk.Shape(), f"fillet({r})"))

    def chamfer(self, d: float, edges: str | None = None) -> "Shape":
        """角を斜めに削る（面取り）。"""
        if d <= 0:
            return self
        mk = BRepFilletAPI_MakeChamfer(self._s)
        for e in self._edges(edges):
            mk.Add(d, e)
        try:
            mk.Build()
            ok = mk.IsDone()
        except Exception:
            ok = False
        if not ok:
            raise ScultaError(f"chamfer({d}) ができませんでした。寸法を小さくしてみてください。")
        return Shape(_check(mk.Shape(), f"chamfer({d})"))

    # ------------------------------------------------------- 中を空ける
    def shell(self, t: float, open: str | Iterable[str] | None = None) -> "Shape":
        """中を空けて厚み t の殻にする。

        open を指定するとその面を取り除いて口を開ける（例: open='top' でコップ）。
        指定しなければ、外からは見えない空洞になる。
        """
        if t <= 0:
            raise ScultaError("shell の厚みは 0 より大きくしてください。")
        sels = [open] if isinstance(open, str) else list(open or [])
        for sel in sels:
            self._faces(sel)  # 先に、選んだ面があるか確かめる
        name = f"shell({t})"

        # 1. 内側に t だけ縮めた形（空洞）をつくる
        mk = BRepOffsetAPI_MakeOffsetShape()
        try:
            mk.PerformByJoin(self._s, -t, 1e-4, BRepOffset_Skin, True, False, GeomAbs_Arc)
            ok = mk.IsDone()
        except Exception:
            ok = False
        if not ok:
            raise ScultaError(f"{name} ができませんでした。厚みを小さくしてみてください。")
        inner = mk.Shape()
        if not _subshapes(inner, TopAbs_SOLID):
            ms = BRepBuilderAPI_MakeSolid()
            for sh in _subshapes(inner, TopAbs_SHELL):
                ms.Add(TopoDS.Shell(sh))
            inner = ms.Solid()
        cavity = Shape(inner)
        if cavity.volume < 0:  # 向きが裏返っていたら直す
            inner.Reverse()
        if not (0 < cavity.volume < self.volume):
            raise ScultaError(f"{name}: 厚みが大きすぎて空洞ができません。")

        # 2. 外の形から空洞を引く（閉じた殻）
        hollow = self._boolean(BRepAlgoAPI_Cut, cavity, name, clean=False)

        # 3. 口を開ける: 空洞の同じ側の面を外へ押し出して、壁を突き抜ける
        #    （OCC の MakeThickSolid は角を丸めた形で許容差が崩れ、あとの cut が壊れるため使わない）
        for sel in sels:
            kind, axis = _parse_selector(sel)
            d = [0.0, 0.0, 0.0]
            d[axis] = (t * 2 + 1) * (1 if kind == ">" else -1)
            for f in cavity._faces(sel):
                plug = BRepPrimAPI_MakePrism(f, gp_Vec(*d)).Shape()
                hollow = hollow._boolean(BRepAlgoAPI_Cut, Shape(plug), name, clean=False)
        return Shape(_check(_clean(hollow._s), name))

    # ------------------------------------------------------------- 切る
    def cut(
        self,
        other: "Shape | None" = None,
        *,
        x: float | None = None,
        y: float | None = None,
        z: float | None = None,
        keep: str = "below",
    ) -> "Shape":
        """切る。

        - cut(ほかの形)        : その形のぶんをくり抜く（引き算）
        - cut(z=10)            : 高さ10の平面で切って、下側を残す
        - cut(x=0, keep='above'): x=0 で切って、+X 側を残す
        """
        planes = [(i, v) for i, v in enumerate((x, y, z)) if v is not None]
        if other is not None and planes:
            raise ScultaError("cut には、形か x=/y=/z= のどちらか一方だけを渡してください。")
        if other is not None:
            return self._boolean(BRepAlgoAPI_Cut, other, "cut")
        if len(planes) != 1:
            raise ScultaError("cut には、形か x=/y=/z= のどれか1つを渡してください。")
        if keep not in ("below", "above"):
            raise ScultaError("keep は 'below'（小さい側）か 'above'（大きい側）です。")

        axis, v = planes[0]
        b = _bbox(self._s)
        pad = max(b[3] - b[0], b[4] - b[1], b[5] - b[2], 1.0)
        lo = [b[i] - pad for i in range(3)]
        hi = [b[i + 3] + pad for i in range(3)]
        # 残さない側を覆う大きな箱をつくって引く
        if keep == "below":
            lo[axis] = v
            hi[axis] = max(v, b[axis + 3]) + pad
        else:
            hi[axis] = v
            lo[axis] = min(v, b[axis]) - pad
        blade = BRepPrimAPI_MakeBox(gp_Pnt(*lo), gp_Pnt(*hi)).Shape()
        name = f"cut({'xyz'[axis]}={v:g}, keep={keep!r})"
        return self._boolean(BRepAlgoAPI_Cut, Shape(blade), name)

    def _boolean(self, op, other: "Shape", name: str, clean: bool = True) -> "Shape":
        if not isinstance(other, Shape):
            raise ScultaError(f"{name} には Shape を渡してください（{type(other).__name__} が来ました）。")
        mk = op(self._s, other._s)
        mk.Build()
        if not mk.IsDone():
            raise ScultaError(f"{name} ができませんでした。")
        result = mk.Shape()
        if not _subshapes(result, TopAbs_SOLID):
            raise ScultaError(f"{name} をしたら何も残りませんでした。")
        if clean:
            result = _clean(result)
        return Shape(_check(result, name))

    # --------------------------------------------------- 足す・重なり
    def union(self, other: "Shape") -> "Shape":
        """足し合わせる。a + b と同じ。"""
        return self._boolean(BRepAlgoAPI_Fuse, other, "union")

    def intersect(self, other: "Shape") -> "Shape":
        """重なった部分だけ残す。a & b と同じ。"""
        return self._boolean(BRepAlgoAPI_Common, other, "intersect")

    __add__ = union
    __or__ = union
    __and__ = intersect

    def __sub__(self, other: "Shape") -> "Shape":
        return self.cut(other)

    # --------------------------------------------------------- 動かす
    def _transformed(self, trsf: gp_Trsf) -> "Shape":
        return Shape(BRepBuilderAPI_Transform(self._s, trsf, True).Shape())

    def move(self, x: float = 0, y: float = 0, z: float = 0) -> "Shape":
        """平行移動する。"""
        t = gp_Trsf()
        t.SetTranslation(gp_Vec(x, y, z))
        return self._transformed(t)

    def rotate(self, x: float = 0, y: float = 0, z: float = 0) -> "Shape":
        """原点まわりに回す（度）。X→Y→Z の順に回す。"""
        s = self
        for deg, d in ((x, (1, 0, 0)), (y, (0, 1, 0)), (z, (0, 0, 1))):
            if deg:
                t = gp_Trsf()
                t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*d)), math.radians(deg))
                s = s._transformed(t)
        return s

    def scale(self, f: float) -> "Shape":
        """原点を中心に f 倍する。"""
        if f <= 0:
            raise ScultaError("scale は 0 より大きい数にしてください。")
        t = gp_Trsf()
        t.SetScale(gp_Pnt(0, 0, 0), f)
        return self._transformed(t)

    def mirror(self, plane: str = "x") -> "Shape":
        """'x' なら YZ 平面（x=0）で鏡に映す。"""
        axis = _AXES.get(plane.upper())
        if axis is None:
            raise ScultaError("mirror には 'x' 'y' 'z' のどれかを渡してください。")
        n = [0, 0, 0]
        n[axis] = 1
        t = gp_Trsf()
        t.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*n)))
        return self._transformed(t)

    def on_floor(self) -> "Shape":
        """底を z=0 に合わせ、XY の中心を原点にそろえる（3Dプリント向け）。"""
        b = _bbox(self._s)
        return self.move(-(b[0] + b[3]) / 2, -(b[1] + b[4]) / 2, -b[2])

    # ---------------------------------------------------------- 書き出す
    def export(self, *paths: str, **options) -> "Shape":
        """拡張子に合わせて書き出す: .stl .3mf .glb .step/.stp

        いくつでも渡せる: shape.export("a.stl", "a.glb", "a.step")
        options: tolerance=0.05 (mm), angular=0.3 (rad), color="#d9822b"（GLB・3MF の色）
        書き出したあとも同じ形を返すので、式の最後にそのまま置ける。
        """
        from .export import export

        if not paths:
            raise ScultaError("書き出すファイル名を渡してください（例: 'part.stl'）。")
        for p in paths:
            export(self, p, **options)
        return self

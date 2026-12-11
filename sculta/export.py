"""書き出し: STL / 3MF / GLB / STEP。"""

from __future__ import annotations

import json
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from .shape import Shape, ScultaError

DEFAULT_COLOR = "#d9822b"


@dataclass
class Mesh:
    """三角形の集まり。vertices は (n,3)、triangles は (m,3)、normals は頂点ごと。"""

    vertices: np.ndarray
    triangles: np.ndarray
    normals: np.ndarray

    def welded(self, digits: int = 6) -> "Mesh":
        """同じ位置の頂点を1つにまとめ、つぶれた三角形を除く（3MF 用）。"""
        key = np.round(self.vertices, digits)
        uniq, inverse = np.unique(key, axis=0, return_inverse=True)
        tris = inverse.reshape(-1)[self.triangles]
        ok = (tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 0] != tris[:, 2])
        return Mesh(uniq, tris[ok], np.zeros_like(uniq))


def triangulate(shape: Shape, tolerance: float = 0.05, angular: float = 0.3) -> Mesh:
    """B-rep を三角形に分ける。tolerance は表面からのずれの上限（mm）。"""
    occ = shape.occ
    BRepTools.Clean_s(occ)
    BRepMesh_IncrementalMesh(occ, tolerance, False, angular, True)

    verts, tris, norms = [], [], []
    offset = 0
    exp = TopExp_Explorer(occ, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        exp.Next()
        loc = TopLoc_Location()
        poly = BRep_Tool.Triangulation_s(face, loc)
        if poly is None:
            continue
        trsf = loc.Transformation()
        pts = np.array(
            [poly.Node(i).Transformed(trsf).Coord() for i in range(1, poly.NbNodes() + 1)],
            dtype=np.float64,
        )
        t = np.array(
            [poly.Triangle(i).Get() for i in range(1, poly.NbTriangles() + 1)], dtype=np.int64
        ) - 1
        if face.Orientation() == TopAbs_REVERSED:
            t = t[:, [0, 2, 1]]
        # 面ごとに頂点法線を三角形の法線の平均でつくる（面の中はなめらか、境目はくっきり）
        fn = np.cross(pts[t[:, 1]] - pts[t[:, 0]], pts[t[:, 2]] - pts[t[:, 0]])
        vn = np.zeros_like(pts)
        for k in range(3):
            np.add.at(vn, t[:, k], fn)
        length = np.linalg.norm(vn, axis=1, keepdims=True)
        vn = np.divide(vn, length, out=np.zeros_like(vn), where=length > 0)

        verts.append(pts)
        norms.append(vn)
        tris.append(t + offset)
        offset += len(pts)

    if not tris:
        raise ScultaError("三角形に分けられませんでした（形が空かもしれません）。")
    return Mesh(np.vstack(verts), np.vstack(tris), np.vstack(norms))


def _rgb(color) -> tuple[float, float, float]:
    if isinstance(color, str):
        c = color.lstrip("#")
        if len(c) == 3:
            c = "".join(ch * 2 for ch in c)
        if len(c) != 6:
            raise ScultaError(f"色 {color!r} は '#rrggbb' の形で書いてください。")
        return tuple(int(c[i : i + 2], 16) / 255 for i in (0, 2, 4))
    r, g, b = color
    return (float(r), float(g), float(b))


# ---------------------------------------------------------------- STL
def write_stl(mesh: Mesh, path: Path) -> None:
    """バイナリ STL（mm）。"""
    v = mesh.vertices[mesh.triangles].astype(np.float32)  # (m,3,3)
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    length = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, length, out=np.zeros_like(n), where=length > 0)
    rec = np.zeros(
        len(v), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")]
    )
    rec["n"] = n
    rec["v"] = v
    with open(path, "wb") as f:
        f.write(b"sculta".ljust(80, b" "))
        f.write(struct.pack("<I", len(v)))
        f.write(rec.tobytes())


# ---------------------------------------------------------------- 3MF
def write_3mf(mesh: Mesh, path: Path, color=DEFAULT_COLOR) -> None:
    """3MF（mm）。頂点をつなげた閉じたメッシュで書くので、スライサーでそのまま使える。"""
    m = mesh.welded()
    r, g, b = _rgb(color)
    hexcolor = "#%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))
    vtx = "".join(f'<vertex x="{x:.6g}" y="{y:.6g}" z="{z:.6g}"/>' for x, y, z in m.vertices)
    tri = "".join(f'<triangle v1="{a}" v2="{b_}" v3="{c}"/>' for a, b_, c in m.triangles)
    model = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        '<metadata name="Application">Sculta</metadata>'
        "<resources>"
        f'<basematerials id="1"><base name="sculta" displaycolor="{hexcolor}"/></basematerials>'
        '<object id="2" type="model" pid="1" pindex="0">'
        f"<mesh><vertices>{vtx}</vertices><triangles>{tri}</triangles></mesh>"
        "</object></resources>"
        '<build><item objectid="2"/></build></model>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)


# ---------------------------------------------------------------- GLB
# Sculta は Z が上・mm、glTF は Y が上・m なので変換する。
_Z_UP_TO_Y_UP = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64)


def write_glb(mesh: Mesh, path: Path, color=DEFAULT_COLOR, unit: float = 0.001) -> None:
    """GLB（glTF 2.0 バイナリ、Y が上、メートル）。unit=1 にすると mm のまま書く。"""
    pos = (mesh.vertices @ _Z_UP_TO_Y_UP.T * unit).astype(np.float32)
    nrm = (mesh.normals @ _Z_UP_TO_Y_UP.T).astype(np.float32)
    idx = mesh.triangles.astype(np.uint32).reshape(-1)

    pos_b, nrm_b, idx_b = pos.tobytes(), nrm.tobytes(), idx.tobytes()
    binary = pos_b + nrm_b + idx_b
    binary += b"\0" * (-len(binary) % 4)

    r, g, b = _rgb(color)
    gltf = {
        "asset": {"version": "2.0", "generator": "Sculta"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": path.stem}],
        "meshes": [{
            "name": path.stem,
            "primitives": [{
                "attributes": {"POSITION": 0, "NORMAL": 1},
                "indices": 2,
                "material": 0,
            }],
        }],
        "materials": [{
            "name": "sculta",
            "pbrMetallicRoughness": {
                "baseColorFactor": [r, g, b, 1.0],
                "metallicFactor": 0.0,
                "roughnessFactor": 0.6,
            },
        }],
        "buffers": [{"byteLength": len(binary)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(pos_b), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_b), "byteLength": len(nrm_b), "target": 34962},
            {"buffer": 0, "byteOffset": len(pos_b) + len(nrm_b), "byteLength": len(idx_b), "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()},
            {"bufferView": 1, "componentType": 5126, "count": len(nrm), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": len(idx), "type": "SCALAR"},
        ],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    total = 12 + 8 + len(js) + 8 + len(binary)
    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(js), b"JSON"))
        f.write(js)
        f.write(struct.pack("<I4s", len(binary), b"BIN\0"))
        f.write(binary)


# ---------------------------------------------------------------- STEP
def _quiet_occ() -> None:
    """OpenCascade が標準出力に流す転送ログを止める。"""
    from OCP.Message import Message, Message_Gravity

    printers = Message.DefaultMessenger_s().Printers()
    for i in range(1, printers.Size() + 1):
        printers.Value(i).SetTraceLevel(Message_Gravity.Message_Fail)


def write_step(shape: Shape, path: Path) -> None:
    """STEP AP214（mm）。三角形ではなく正確な曲面のまま書く。"""
    _quiet_occ()
    Interface_Static.SetCVal_s("write.step.schema", "AP214")
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    w = STEPControl_Writer()
    if w.Transfer(shape.occ, STEPControl_AsIs) != IFSelect_RetDone:
        raise ScultaError("STEP に変換できませんでした。")
    if w.Write(str(path)) != IFSelect_RetDone:
        raise ScultaError(f"{path} に書き込めませんでした。")


# ---------------------------------------------------------------- まとめ
FORMATS = (".stl", ".3mf", ".glb", ".step", ".stp")


def export(
    shape: Shape,
    path,
    *,
    tolerance: float = 0.05,
    angular: float = 0.3,
    color=DEFAULT_COLOR,
    unit: float = 0.001,
) -> Path:
    """拡張子を見て書き出す。"""
    p = Path(path)
    ext = p.suffix.lower()
    if ext not in FORMATS:
        raise ScultaError(
            f"{p.name}: 拡張子 {ext or '(なし)'} には対応していません。"
            f"{' '.join(FORMATS)} のどれかにしてください。"
        )
    p.parent.mkdir(parents=True, exist_ok=True)
    if ext in (".step", ".stp"):
        write_step(shape, p)
        return p
    mesh = triangulate(shape, tolerance, angular)
    if ext == ".stl":
        write_stl(mesh, p)
    elif ext == ".3mf":
        write_3mf(mesh, p, color)
    else:
        write_glb(mesh, p, color, unit)
    return p

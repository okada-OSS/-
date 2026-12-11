import json
import math
import struct
import zipfile
from collections import Counter
from xml.etree import ElementTree as ET

import pytest

from sculta import ScultaError, box, cone, cylinder, sphere, torus
from sculta.cli import main


def approx(a, b, rel=1e-6):
    return a == pytest.approx(b, rel=rel)


# ------------------------------------------------------------ 形をつくる
def test_box_is_centered():
    b = box(40, 30, 20)
    assert approx(b.volume, 24000)
    assert b.bbox == (-20, -15, -10, 20, 15, 10)


def test_cube_shorthand():
    assert approx(box(10).volume, 1000)


def test_primitives_volume():
    assert approx(cylinder(5, 10).volume, math.pi * 25 * 10)
    assert approx(sphere(3).volume, 4 / 3 * math.pi * 27)
    assert approx(cone(3, 0, 6).volume, math.pi * 9 * 6 / 3)
    assert approx(torus(20, 5).volume, 2 * math.pi**2 * 20 * 25)


def test_bad_sizes_raise():
    with pytest.raises(ScultaError):
        box(0, 1, 1)
    with pytest.raises(ScultaError):
        torus(5, 5)


# ------------------------------------------------------------ 角を落とす
def test_fillet_all_edges_reduces_volume():
    b = box(20)
    f = b.fillet(2)
    # 12 本の辺それぞれ (r² - πr²/4) × 長さ ぶん減り、角 8 つで少し戻る
    assert f.volume < b.volume
    assert f.size == (20, 20, 20)
    assert f.is_valid


def test_fillet_vertical_edges_only():
    r, s = 2, 20
    f = box(s).fillet(r, "|Z")
    assert approx(f.volume, s**3 - 4 * (r * r - math.pi * r * r / 4) * s)


def test_chamfer_top_edges():
    d, s = 1, 20
    c = box(s).chamfer(d, "top")
    # 上の 4 辺の三角柱（d²/2 × s）を引き、角の重なり（4 × d³/3 ... の補正）を戻す
    assert c.volume < s**3
    assert approx(c.volume, s**3 - 4 * (d * d / 2) * s + 4 * d**3 / 3, rel=1e-4)


def test_unknown_selector():
    with pytest.raises(ScultaError):
        box(10).fillet(1, "sideways")


# ------------------------------------------------------------ 中を空ける
def test_shell_open_top():
    s = box(40, 30, 20).shell(2, open="top")
    assert approx(s.volume, 24000 - 36 * 26 * 18)
    assert s.size == (40, 30, 20)


def test_shell_closed():
    s = box(40, 30, 20).shell(2)
    assert approx(s.volume, 24000 - 36 * 26 * 16)


def test_shell_after_fillet():
    s = box(40, 30, 20).fillet(3).shell(2, open="top")
    assert s.is_valid
    assert 0 < s.volume < box(40, 30, 20).fillet(3).volume


def test_shell_open_both_ends():
    assert approx(box(20).shell(1, open=["top", "bottom"]).volume, 8000 - 18 * 18 * 20)


@pytest.mark.parametrize("make", [
    lambda: box(40, 30, 20).fillet(3),
    lambda: box(40, 30, 20).chamfer(3),
    lambda: cylinder(20, 40).fillet(3, "bottom"),
])
def test_shell_on_rounded_shapes_can_still_be_cut(make):
    # 回帰テスト: 角を落とした形を shell すると許容差が崩れ、そのあとの cut が壊れていた
    s = make().shell(2, open="top")
    half = s.cut(x=0)
    assert half.is_valid
    assert approx(half.volume, s.volume / 2, rel=1e-4)


# ------------------------------------------------------------ 切る
def test_cut_plane_keeps_below_by_default():
    c = box(40, 30, 20).cut(z=0)
    assert approx(c.volume, 12000)
    assert c.bbox[5] == 0


def test_cut_plane_keep_above():
    c = box(40, 30, 20).cut(x=10, keep="above")
    assert approx(c.volume, 10 * 30 * 20)
    assert c.bbox[0] == 10


def test_cut_shape_and_minus_operator():
    expected = 8000 - math.pi * 25 * 20
    assert approx(box(20).cut(cylinder(5, 30)).volume, expected)
    assert approx((box(20) - cylinder(5, 30)).volume, expected)


def test_cut_needs_exactly_one_target():
    with pytest.raises(ScultaError):
        box(10).cut()
    with pytest.raises(ScultaError):
        box(10).cut(z=0, x=0)


def test_cut_everything_raises():
    with pytest.raises(ScultaError):
        box(10).cut(z=-100)


def test_full_chain_in_one_line():
    s = box(40, 30, 20).fillet(3).shell(2, open="top").cut(z=5)
    assert s.is_valid
    assert s.size == (40, 30, 15)


# ------------------------------------------------------------ そのほか
def test_union_intersect_and_moves():
    a = box(10)
    assert approx((a + a.move(x=5)).volume, 1500)
    assert approx((a & a.move(x=5)).volume, 500)
    assert approx(a.rotate(z=45).volume, 1000)
    assert approx(a.scale(2).volume, 8000)
    assert box(10, 20, 30).on_floor().bbox == (-5, -10, 0, 5, 10, 30)
    assert box(10).move(x=10).mirror("x").bbox[3] == -5


def test_shapes_are_immutable():
    a = box(10)
    a.fillet(1).shell(0.5).cut(z=0)
    assert approx(a.volume, 1000)


# ------------------------------------------------------------ 書き出す
@pytest.fixture(scope="module")
def cup():
    return box(40, 30, 20).fillet(3).shell(2, open="top")


def read_stl(path):
    data = path.read_bytes()
    (n,) = struct.unpack_from("<I", data, 80)
    assert len(data) == 84 + 50 * n
    return n


def test_export_stl(tmp_path, cup):
    p = tmp_path / "cup.stl"
    cup.export(p)
    assert read_stl(p) > 100


def test_export_3mf_is_closed_mesh(tmp_path, cup):
    p = tmp_path / "cup.3mf"
    cup.export(p)
    with zipfile.ZipFile(p) as z:
        assert {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"} <= set(z.namelist())
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"}
    assert root.get("unit") == "millimeter"
    tris = [
        (int(t.get("v1")), int(t.get("v2")), int(t.get("v3")))
        for t in root.iterfind(".//m:triangle", ns)
    ]
    # 閉じた立体なら、向きつきの辺 (a→b) はちょうど1回ずつ、逆向き (b→a) と対になる
    edges = Counter()
    for a, b, c in tris:
        edges.update([(a, b), (b, c), (c, a)])
    assert all(n == 1 for n in edges.values())
    assert all((b, a) in edges for a, b in edges)


def test_export_glb(tmp_path, cup):
    p = tmp_path / "cup.glb"
    cup.export(p, color="#3366cc")
    data = p.read_bytes()
    magic, version, length = struct.unpack_from("<4sII", data, 0)
    assert (magic, version, length) == (b"glTF", 2, len(data))
    jlen, jtype = struct.unpack_from("<I4s", data, 12)
    assert jtype == b"JSON"
    gltf = json.loads(data[20 : 20 + jlen])
    pos = gltf["accessors"][0]
    # Z 上・mm → Y 上・m：40×30×20 mm は x=0.04, y(高さ)=0.02, z=0.03
    size = [hi - lo for lo, hi in zip(pos["min"], pos["max"])]
    assert size == pytest.approx([0.04, 0.02, 0.03], abs=1e-6)
    assert gltf["materials"][0]["pbrMetallicRoughness"]["baseColorFactor"][:3] == pytest.approx(
        [0x33 / 255, 0x66 / 255, 0xCC / 255]
    )


def test_export_step_roundtrip(tmp_path, cup):
    from OCP.STEPControl import STEPControl_Reader

    from sculta import Shape

    p = tmp_path / "cup.step"
    cup.export(p)
    r = STEPControl_Reader()
    r.ReadFile(str(p))
    r.TransferRoots()
    back = Shape(r.OneShape())
    assert approx(back.volume, cup.volume, rel=1e-6)


def test_export_many_at_once_returns_shape(tmp_path, cup):
    names = ["a.stl", "a.3mf", "a.glb", "a.step"]
    out = cup.export(*(tmp_path / n for n in names))
    assert out is cup
    assert all((tmp_path / n).stat().st_size > 0 for n in names)


def test_export_unknown_extension(tmp_path, cup):
    with pytest.raises(ScultaError):
        cup.export(tmp_path / "cup.obj")


# ------------------------------------------------------------ CLI
def test_cli(tmp_path, capsys):
    out = tmp_path / "x.stl"
    rc = main(["box(40,30,20).fillet(3).shell(2, open='top').cut(z=5)", "-o", str(out)])
    assert rc == 0
    assert out.exists()
    assert "40 × 30 × 15 mm" in capsys.readouterr().out


def test_cli_floor(tmp_path, capsys):
    assert main(["box(10)", "--floor"]) == 0
    assert "10 × 10 × 10" in capsys.readouterr().out


def test_cli_errors_are_friendly(capsys):
    assert main(["box(10).fillet(1, 'sideways')"]) == 1
    assert main(["__import__('os')"]) == 1
    assert main(["1 + 1"]) == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert err.count("sculta:") == 3

"""コマンドラインから1行の式で使う。

    sculta "box(40,30,20).fillet(3).shell(2, open='top')" -o cup.stl -o cup.glb
"""

from __future__ import annotations

import argparse
import ast
import math
import sys

from . import __version__
from .export import FORMATS
from .primitives import box, cone, cylinder, sphere, torus
from .shape import ScultaError, Shape

# 式の中で使える名前（Python の組み込み関数は使えないようにしておく）
NAMES = {
    "box": box, "cylinder": cylinder, "sphere": sphere, "cone": cone, "torus": torus,
    "pi": math.pi, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
    "radians": math.radians, "min": min, "max": max, "abs": abs, "range": range,
    "sum": sum, "round": round,
}


_ALLOWED_NODES = (
    ast.Expression, ast.Call, ast.Attribute, ast.Name, ast.Load, ast.Constant,
    ast.keyword, ast.BinOp, ast.UnaryOp, ast.BoolOp, ast.Compare, ast.IfExp,
    ast.List, ast.Tuple, ast.Starred, ast.Subscript, ast.Slice,
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.BitAnd, ast.BitOr, ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
)


# 式の中で呼べるメソッド。export（好きな場所に書き出せてしまう）と occ（中身の OCC）は除く
METHODS = {
    "fillet", "chamfer", "shell", "cut", "union", "intersect",
    "move", "rotate", "scale", "mirror", "on_floor",
    "volume", "area", "size", "bbox",
}


def _check_syntax(tree: ast.AST) -> None:
    """形づくりに要る書き方だけを許す（_ で始まる名前や内包表記などで外へ抜けられないように）。"""
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise ScultaError(f"式の中では {type(node).__name__} は使えません。")
        if isinstance(node, ast.Attribute) and node.attr not in METHODS:
            raise ScultaError(
                f".{node.attr} は式の中では使えません。使えるのは {', '.join(sorted(METHODS))} です。"
                + ("書き出しは -o（MCP では files）で指定してください。" if node.attr == "export" else "")
            )
        if isinstance(node, ast.Name) and node.id not in NAMES:
            raise ScultaError(f"{node.id} という名前はありません。使えるのは {', '.join(NAMES)} です。")


def evaluate(expr: str) -> Shape:
    """式を評価して Shape を返す。"""
    try:
        tree = ast.parse(expr, "<sculta>", "eval")
    except SyntaxError as e:
        raise ScultaError(f"式の書き方がまちがっています: {e.msg}") from None
    _check_syntax(tree)
    try:
        result = eval(compile(tree, "<sculta>", "eval"), {"__builtins__": {}}, dict(NAMES))
    except ScultaError:
        raise
    except SyntaxError as e:
        raise ScultaError(f"式の書き方がまちがっています: {e.msg}") from None
    except (NameError, TypeError, ValueError, AttributeError) as e:
        raise ScultaError(f"式を評価できません: {e}") from None
    if not isinstance(result, Shape):
        raise ScultaError(f"式の結果が形ではありません（{type(result).__name__}）。")
    return result


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="sculta",
        description="1行の式で立体をつくり、STL・3MF・GLB・STEP に書き出す。",
        epilog="例: sculta \"box(40,30,20).fillet(3).shell(2, open='top')\" -o cup.stl -o cup.step",
    )
    ap.add_argument("expr", help="形をつくる式。'-' なら標準入力から読む")
    ap.add_argument("-o", "--out", action="append", default=[], metavar="FILE",
                    help=f"書き出すファイル（何度でも指定可）: {' '.join(FORMATS)}")
    ap.add_argument("--tolerance", type=float, default=0.05,
                    help="三角形にするときの細かさ mm（小さいほどなめらか、既定 0.05）")
    ap.add_argument("--color", default="#d9822b", help="GLB・3MF の色（既定 #d9822b）")
    ap.add_argument("--floor", action="store_true",
                    help="書き出す前に底を z=0、XY 中心を原点にそろえる")
    ap.add_argument("--version", action="version", version=f"sculta {__version__}")
    args = ap.parse_args(argv)

    expr = sys.stdin.read() if args.expr == "-" else args.expr
    try:
        shape = evaluate(expr.strip())
        if args.floor:
            shape = shape.on_floor()
        w, d, h = shape.size
        print(f"大きさ {w:g} × {d:g} × {h:g} mm / 体積 {shape.volume:,.2f} mm³")
        for path in args.out:
            shape.export(path, tolerance=args.tolerance, color=args.color)
            print(f"書き出し → {path}")
        if not args.out:
            print("（-o でファイル名を渡すと書き出します）")
    except ScultaError as e:
        print(f"sculta: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

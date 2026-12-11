"""MCP サーバーから別プロセスで呼ばれ、式を評価して書き出す。

OpenCascade はまれに落ちる（segfault）ことがあるので、サーバー本体とは
プロセスを分けておく。標準入力で JSON を受け取り、標準出力に JSON を返す。
"""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

from .cli import evaluate
from .shape import ScultaError


def run(req: dict) -> dict:
    shape = evaluate(req["expression"].strip())
    if req.get("on_floor"):
        shape = shape.on_floor()
    color = req.get("color") or "#d9822b"
    written = []
    for path in req.get("files", []):
        shape.export(path, tolerance=req.get("tolerance", 0.05), color=color)
        written.append({"path": path, "bytes": Path(path).stat().st_size})
    out = {
        "ok": True,
        "size": shape.size,
        "bbox": shape.bbox,
        "volume": shape.volume,
        "area": shape.area,
        "valid": shape.is_valid,
        "files": written,
    }
    if req.get("preview", True):
        from .render import preview_png

        out["png"] = base64.b64encode(preview_png(shape, color=color)).decode()
    return out


def main() -> None:
    req = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        out = run(req)
    except ScultaError as e:
        out = {"ok": False, "error": str(e)}
    except Exception as e:  # 想定外でも、理由を返して終わる
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))


if __name__ == "__main__":
    main()

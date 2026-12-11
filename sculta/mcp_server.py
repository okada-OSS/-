"""Sculta の MCP サーバー（Claude デスクトップアプリなどから使う）。

    sculta-mcp            # stdio で起動（Claude デスクトップが自動で起動する）
    sculta-mcp --install  # Claude デスクトップの設定ファイルに登録する

書き出し先は環境変数 SCULTA_OUTPUT_DIR（既定: ドキュメント/Sculta）の中だけ。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .export import FORMATS

TIMEOUT = int(os.environ.get("SCULTA_TIMEOUT", "180"))

GUIDE = """\
Sculta の式（Python の式、1行）で 3D の形をつくる。単位は mm、形はどれも原点が中心。

はじまりの形: box(x, y, z) / box(a), cylinder(r, h), sphere(r), cone(r1, r2, h), torus(R, r)
角を落とす : .fillet(r, edges=None), .chamfer(d, edges=None)
             edges は '>Z'(いちばん上) '<Z'(いちばん下) '|Z'(Z と平行) や
             'top' 'bottom' 'front' 'back' 'left' 'right'。省略するとすべての辺。
中を空ける : .shell(t) で閉じた空洞、.shell(t, open='top') で口を開ける、open=['top','bottom'] で筒
切る       : .cut(z=10) 平面で切って下を残す / .cut(x=0, keep='above') / .cut(形) または a - b でくり抜く
そのほか   : a + b（足す）, a & b（重なり）, .move(x,y,z), .rotate(x=,y=,z=)（度）, .scale(f), .mirror('x')
使える数学 : pi sqrt sin cos tan radians min max abs round sum range

例: box(40,30,20).fillet(3).shell(2, open='top').cut(z=15)
コツ: くり抜く形は元の形より長くする（面がぴったり重なると不安定）。
      fillet が失敗したら半径を、shell が失敗したら厚みを小さくする。
"""


def _documents() -> Path:
    """「ドキュメント」フォルダ。Windows では OneDrive に移されていることがあるので OS に聞く。"""
    if platform.system() == "Windows":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5（ドキュメント）
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def output_dir() -> Path:
    env = os.environ.get("SCULTA_OUTPUT_DIR")
    d = Path(env).expanduser() if env else _documents() / "Sculta"
    d.mkdir(parents=True, exist_ok=True)
    return d.resolve()


def _resolve(name: str, base: Path) -> Path:
    """書き出し先を出力フォルダの中に限る。"""
    p = Path(name).expanduser()
    p = (p if p.is_absolute() else base / p).resolve()
    if p != base and base not in p.parents:
        raise ValueError(f"{name}: 書き出せるのは {base} の中だけです。ファイル名だけを渡してください。")
    if p.suffix.lower() not in FORMATS:
        raise ValueError(f"{name}: 拡張子は {' '.join(FORMATS)} のどれかにしてください。")
    return p


def call_worker(req: dict) -> dict:
    """別プロセスで式を評価する。落ちたり止まったりしてもサーバーは生き残る。"""
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "sculta.worker"],
            input=json.dumps(req, ensure_ascii=False).encode("utf-8"),
            capture_output=True,
            timeout=TIMEOUT,
            # Windows で黒いコンソール窓が一瞬開かないようにする
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"{TIMEOUT} 秒たっても終わらなかったので止めました。形を単純にしてみてください。"}
    if proc.returncode != 0 or not proc.stdout:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        return {
            "ok": False,
            "error": "形の計算中に計算エンジンが止まりました（OpenCascade の不具合のことが多い）。"
            "半径や厚みを少し変えると通ることがあります。" + (f" 詳細: {' / '.join(tail)}" if tail else ""),
        }
    return json.loads(proc.stdout.decode("utf-8"))


def _summary(res: dict) -> str:
    w, d, h = res["size"]
    b = res["bbox"]
    lines = [
        f"大きさ {w:g} × {d:g} × {h:g} mm",
        f"外枠 x {b[0]:g}〜{b[3]:g}, y {b[1]:g}〜{b[4]:g}, z {b[2]:g}〜{b[5]:g} mm",
        f"体積 {res['volume']:,.2f} mm³ / 表面積 {res['area']:,.2f} mm²",
    ]
    if not res["valid"]:
        lines.append("注意: 形の検査で問題が見つかりました。")
    for f in res["files"]:
        lines.append(f"書き出し → {f['path']}（{f['bytes']:,} バイト）")
    return "\n".join(lines)


def build_server():
    from mcp.server.mcpserver import Image, MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer(
        name="sculta",
        title="Sculta",
        instructions=(
            "1行の式で 3D の形をつくり、STL・3MF（3Dプリンター）、GLB（ゲーム・Web）、"
            "STEP（CAD）に書き出す。まず preview_shape で形と寸法を確かめ、"
            "よければ make_shape で書き出す。\n\n" + GUIDE
        ),
    )

    def _run(req: dict) -> list:
        res = call_worker(req)
        if not res.get("ok"):
            raise ToolError(res.get("error", "不明なエラー"))
        out: list = [_summary(res)]
        if res.get("png"):
            out.append(Image(data=base64.b64decode(res["png"]), format="png"))
        return out

    @server.tool(description="式で形をつくり、寸法と体積、前と後ろから見たプレビュー画像を返す（ファイルは書き出さない）。\n\n" + GUIDE)
    def preview_shape(expression: str, color: str = "#d9822b") -> list:
        return _run({"expression": expression, "color": color, "files": []})

    @server.tool(
        description=(
            "式で形をつくり、ファイルに書き出す。files に拡張子つきのファイル名を並べる"
            "（.stl .3mf .glb .step）。書き出し先は Sculta の出力フォルダ。"
            "on_floor=True で底を z=0 にそろえる（3Dプリント向け）。"
            "tolerance は三角形の細かさ mm（小さいほどなめらか）。\n\n" + GUIDE
        )
    )
    def make_shape(
        expression: str,
        files: list[str],
        on_floor: bool = False,
        color: str = "#d9822b",
        tolerance: float = 0.05,
    ) -> list:
        if not files:
            raise ToolError("files に書き出すファイル名を1つ以上渡してください（例: ['cup.stl']）。")
        base = output_dir()
        try:
            paths = [str(_resolve(f, base)) for f in files]
        except ValueError as e:
            raise ToolError(str(e)) from None
        return _run({
            "expression": expression, "files": paths, "on_floor": on_floor,
            "color": color, "tolerance": tolerance,
        })

    @server.tool(description="Sculta の出力フォルダの場所と、そこにあるファイルの一覧を返す。")
    def list_outputs() -> str:
        base = output_dir()
        files = sorted(
            (p for p in base.rglob("*") if p.is_file() and p.suffix.lower() in FORMATS),
            key=lambda p: p.stat().st_mtime, reverse=True,
        )
        lines = [f"出力フォルダ: {base}"]
        for p in files[:100]:
            t = datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            lines.append(f"{p.relative_to(base)}  {p.stat().st_size:,} バイト  {t}")
        if not files:
            lines.append("（まだファイルはありません）")
        return "\n".join(lines)

    return server


# ---------------------------------------------------------- 設定ファイルに登録
def claude_desktop_config() -> Path:
    system = platform.system()
    if system == "Windows":
        return Path(os.environ["APPDATA"]) / "Claude" / "claude_desktop_config.json"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    return Path.home() / ".config" / "Claude" / "claude_desktop_config.json"


def server_entry(out_dir: str | None = None) -> dict:
    entry = {"command": sys.executable, "args": ["-m", "sculta.mcp_server"]}
    if out_dir:
        entry["env"] = {"SCULTA_OUTPUT_DIR": str(Path(out_dir).expanduser().resolve())}
    return entry


def install(config: Path | None = None, out_dir: str | None = None) -> Path:
    """Claude デスクトップの設定に sculta を足す。ほかの設定はそのまま残し、元のファイルは .bak に残す。"""
    config = config or claude_desktop_config()
    data = {}
    if config.exists():
        text = config.read_text(encoding="utf-8")
        data = json.loads(text) if text.strip() else {}
        shutil.copy2(config, config.with_name(config.name + ".bak"))
    data.setdefault("mcpServers", {})["sculta"] = server_entry(out_dir)
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return config


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sculta-mcp", description="Sculta の MCP サーバー")
    ap.add_argument("--install", action="store_true", help="Claude デスクトップの設定ファイルに登録する")
    ap.add_argument("--print-config", action="store_true",
                    help="設定ファイルに貼る JSON を表示するだけ（ファイルは変えない）")
    ap.add_argument("--output-dir", help="書き出し先フォルダ（--install / --print-config と一緒に使う）")
    args = ap.parse_args(argv)
    snippet = json.dumps({"mcpServers": {"sculta": server_entry(args.output_dir)}}, ensure_ascii=False, indent=2)
    if args.print_config:
        print(snippet)
        return 0
    if args.install:
        path = install(out_dir=args.output_dir)
        print(f"登録しました → {path}")
        print(f"書き出し先 → {args.output_dir or output_dir()}")
        print("Claude デスクトップアプリを完全に終了して（タスクトレイからも）、もう一度開いてください。")
        print()
        print("ツールが出てこないときは、Claude の 設定 → 開発者 → 構成を編集 で開いたファイルに、")
        print("次の内容が入っているか確かめてください（Microsoft Store 版の Python は書き込み先が変わることがあります）:")
        print(snippet)
        return 0
    build_server().run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())

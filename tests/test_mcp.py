import asyncio
import base64
import json
import os
import sys

import pytest

from sculta import ScultaError
from sculta import mcp_server
from sculta.cli import evaluate


# ------------------------------------------------------------ 式の制限
@pytest.mark.parametrize("expr", [
    "().__class__.__base__.__subclasses__()",
    "box(10).export('/tmp/evil.stl')",
    "box(10).occ",
    "[c for c in range(3)]",
    "(lambda: box(1))()",
    "open('x')",
])
def test_unsafe_expressions_are_blocked(expr):
    with pytest.raises(ScultaError):
        evaluate(expr)


def test_normal_expressions_still_work():
    s = evaluate("(box(20) - cylinder(5, 30)).fillet(1, '>Z').move(*[1, 2, 3]).cut(z=box(4).size[2])")
    assert s.is_valid


# ------------------------------------------------------------ 書き出し先
def test_resolve_stays_inside_output_dir(tmp_path):
    assert mcp_server._resolve("a/b.stl", tmp_path) == tmp_path / "a" / "b.stl"
    for bad in ["../x.stl", str(tmp_path.parent / "x.stl"), "x.exe"]:
        with pytest.raises(ValueError):
            mcp_server._resolve(bad, tmp_path)


# ------------------------------------------------------------ 別プロセス
def test_worker_timeout(monkeypatch):
    monkeypatch.setattr(mcp_server, "TIMEOUT", 3)
    res = mcp_server.call_worker({"expression": "box(sum(range(10**12)))", "files": []})
    assert res["ok"] is False and "止めました" in res["error"]


def test_worker_crash_is_reported(monkeypatch):
    # 計算エンジンが落ちた（異常終了した）場合も、サーバーは理由を返して生き残る
    real = mcp_server.subprocess.run

    def crash(cmd, **kw):
        return real([sys.executable, "-c", "import os; os._exit(139)"], **kw)

    monkeypatch.setattr(mcp_server.subprocess, "run", crash)
    res = mcp_server.call_worker({"expression": "box(1)", "files": []})
    assert res["ok"] is False and "止まりました" in res["error"]


# ------------------------------------------------------------ 設定ファイルへの登録
def test_install_keeps_other_servers(tmp_path):
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}))
    mcp_server.install(cfg, out_dir=str(tmp_path / "out"))
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["theme"] == "dark"
    assert data["mcpServers"]["other"] == {"command": "x"}
    entry = data["mcpServers"]["sculta"]
    assert entry["command"] == sys.executable
    assert entry["args"] == ["-m", "sculta.mcp_server"]
    assert entry["env"]["SCULTA_OUTPUT_DIR"].endswith("out")
    assert (tmp_path / "claude_desktop_config.json.bak").exists()


def test_install_creates_new_config(tmp_path):
    cfg = tmp_path / "Claude" / "claude_desktop_config.json"
    mcp_server.install(cfg)
    assert "sculta" in json.loads(cfg.read_text(encoding="utf-8"))["mcpServers"]


# ------------------------------------------------------------ 実際に MCP でつなぐ
def test_stdio_end_to_end(tmp_path):
    mcp = pytest.importorskip("mcp")
    from mcp.client.stdio import stdio_client

    async def run():
        params = mcp.StdioServerParameters(
            command=sys.executable,
            args=["-m", "sculta.mcp_server"],
            env=dict(os.environ, SCULTA_OUTPUT_DIR=str(tmp_path)),
        )
        async with stdio_client(params) as (r, w):
            async with mcp.ClientSession(r, w) as s:
                await s.initialize()
                names = {t.name for t in (await s.list_tools()).tools}
                assert names == {"preview_shape", "make_shape", "list_outputs"}

                res = await s.call_tool("make_shape", {
                    "expression": "box(40,30,20).fillet(3).shell(2, open='top')",
                    "files": ["cup.stl", "cup.step"],
                    "on_floor": True,
                })
                assert not res.is_error
                text = res.content[0].text
                assert "40 × 30 × 20 mm" in text and "z 0〜20" in text
                png = base64.b64decode(res.content[1].data)
                assert png.startswith(b"\x89PNG")

                bad = await s.call_tool("make_shape", {"expression": "box(10)", "files": ["../x.stl"]})
                assert bad.is_error

    asyncio.run(run())
    assert (tmp_path / "cup.stl").stat().st_size > 0
    assert (tmp_path / "cup.step").stat().st_size > 0
    assert not (tmp_path.parent / "x.stl").exists()

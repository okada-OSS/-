# Sculta

**箱をつくる → 角を落とす → 中を空ける → 切る。** それを 1 行の式でつなぐだけで形ができる。

```python
from sculta import box

box(40, 30, 20).fillet(3).shell(2, open="top").cut(x=0).export("cup.stl")
```

![box → fillet → shell → cut](docs/steps.png)

できた形は、拡張子を変えるだけでどの形式にも書き出せる。

| 形式 | 使いみち | 中身 |
|---|---|---|
| `.stl` | 3Dプリンター | バイナリ STL（mm） |
| `.3mf` | 3Dプリンター | 頂点をつなげた閉じたメッシュ（mm）・色つき |
| `.glb` | ゲーム・Web | glTF 2.0 バイナリ（Y が上・メートル）・色つき |
| `.step` / `.stp` | CAD | 三角形にせず、正確な曲面のまま（AP214・mm） |

```python
box(40, 30, 20).fillet(3).shell(2, open="top").export("cup.stl", "cup.3mf", "cup.glb", "cup.step")
```

## インストール

```bash
pip install -e .          # 形状カーネルに OpenCascade（cadquery-ocp-novtk）を使う
pip install -e ".[mcp]"   # Claude デスクトップアプリから使うなら
pip install -e ".[test]"  # テストも走らせるなら
```

Python 3.11 以上。ディスクは 500MB ほど使う（ほとんどが OpenCascade）。

## Claude デスクトップアプリから使う

Sculta は MCP サーバーとして動くので、Claude デスクトップアプリのチャットで
「角の丸い 40×30×20 の小物入れを STL で」と頼むだけで、形をつくってファイルに書き出せる。
Claude は書き出す前に、前と後ろから見たプレビュー画像を見て形を確かめられる。

### Windows での入れ方（PowerShell・管理者権限はいらない）

```powershell
python --version                       # 3.11〜3.14 なら OK（python.org 版がおすすめ）
python -m venv $HOME\sculta-env
& $HOME\sculta-env\Scripts\pip install "sculta[mcp] @ https://github.com/okada-OSS/-/archive/refs/heads/claude/gracious-allen-6picar.zip"
& $HOME\sculta-env\Scripts\sculta-mcp --install
```

最後のコマンドが Claude デスクトップの設定ファイル（`%APPDATA%\Claude\claude_desktop_config.json`）に
Sculta を足す。ほかの設定はそのまま残し、元のファイルは `.bak` として残る。
そのあと **Claude デスクトップアプリをタスクトレイからも完全に終了して** 開き直すと、ツールに「sculta」が出る。

- 書き出し先は `ドキュメント\Sculta`。変えたいときは `sculta-mcp --install --output-dir D:\3d` のようにする。
  Sculta が書き出せるのはこのフォルダの中だけ。
- ツールが出てこないときは、Claude の **設定 → 開発者 → 構成を編集** で開いたファイルに、
  `sculta-mcp --print-config` が表示する内容が入っているか確かめる
  （Microsoft Store 版の Python だと、書き込み先が別の場所に変わることがある）。
- macOS・Linux も同じ手順（パスを `~/sculta-env/bin/...` に読み替える）。

### Claude が使えるツール

| ツール | すること |
|---|---|
| `preview_shape` | 式から形をつくり、寸法・体積と、前と後ろから見たプレビュー画像を返す（書き出さない） |
| `make_shape` | 形をつくって `.stl` `.3mf` `.glb` `.step` に書き出す。`on_floor` で底を z=0 にそろえる |
| `list_outputs` | 出力フォルダの場所と、書き出したファイルの一覧 |

形の計算は毎回別のプロセスで行うので、OpenCascade が落ちたり止まったり（180 秒で打ち切り）しても
サーバーは生き残り、Claude に理由が返る。

式の中で使えるのは Sculta の関数とメソッド、それに簡単な数学だけ。`_` で始まる名前や `open`、
ファイルを好きな場所に書く `.export()` などは使えないようにしてある。

## コマンドラインから（Claude Code から使うとき）

```bash
sculta "box(40,30,20).fillet(3).shell(2, open='top')" -o cup.stl -o cup.glb -o cup.step
```

```
大きさ 40 × 30 × 20 mm / 体積 6,798.47 mm³
書き出し → cup.stl
書き出し → cup.glb
書き出し → cup.step
```

| オプション | 意味 |
|---|---|
| `-o FILE` | 書き出すファイル。何度でも指定できる |
| `--floor` | 書き出す前に底を z=0、XY の中心を原点にそろえる（3Dプリント向け） |
| `--tolerance 0.05` | 三角形にするときの細かさ（mm）。小さいほどなめらか |
| `--color '#d9822b'` | GLB・3MF の色 |

式の中では下の関数と `pi` `sqrt` `sin` `cos` などが使える。Python の組み込み関数（`open` や `__import__`）は使えない。

## 使える操作

すべて新しい形を返すので、いくらでもつなげられる。元の形は変わらない。
形はどれも **原点を中心** に置かれる（単位は mm）。

### はじまりの形

| 関数 | 形 |
|---|---|
| `box(x, y, z)` / `box(a)` | 箱 / 立方体 |
| `cylinder(r, h)` | 円柱（Z 方向） |
| `sphere(r)` | 球 |
| `cone(r1, r2, h)` | 円すい台（`r2=0` でとがる） |
| `torus(R, r)` | ドーナツ |

### 角を落とす

| メソッド | |
|---|---|
| `.fillet(r)` | すべての角を丸める |
| `.fillet(r, "|Z")` | 縦の辺だけ丸める |
| `.chamfer(d, "top")` | 上の辺だけ斜めに削る |

辺の選び方: `">Z"`（いちばん上）`"<Z"`（いちばん下）`"|Z"`（Z と平行）。X・Y も同じ。
`"top"` `"bottom"` `"front"` `"back"` `"left"` `"right"` という名前でも書ける。

### 中を空ける

| メソッド | |
|---|---|
| `.shell(t)` | 厚み t の殻にする（外から見えない空洞） |
| `.shell(t, open="top")` | 上の面を取って口を開ける（コップ・ケース） |
| `.shell(t, open=["top", "bottom"])` | 上下を抜いて筒にする |

### 切る

| メソッド | |
|---|---|
| `.cut(z=10)` | 高さ 10 の平面で切って下側を残す |
| `.cut(x=0, keep="above")` | x=0 で切って +X 側を残す |
| `.cut(cylinder(5, 30))` / `a - b` | 形のぶんをくり抜く |

### そのほか

| | |
|---|---|
| `a + b` / `.union(b)` | 足す |
| `a & b` / `.intersect(b)` | 重なった部分だけ残す |
| `.move(x, y, z)` `.rotate(x=, y=, z=)` `.scale(f)` `.mirror("x")` | 動かす（角度は度） |
| `.on_floor()` | 底を z=0 にそろえる |
| `.volume` `.area` `.size` `.bbox` `.is_valid` | 調べる |

## 例

```bash
# 角の丸いスマホスタンドの台
sculta "box(80,60,10).fillet(4,'|Z').fillet(2,'top') - box(70,12,20).move(y=10,z=8)" -o stand.3mf --floor

# ペン立て
sculta "cylinder(35,100).fillet(5,'bottom').shell(2.5, open='top')" -o pen.stl --floor

# ゲーム用のアイテム
sculta "(sphere(20) & box(30)).fillet(2)" -o gem.glb --color '#3fa7d6'
```

## しくみ

形は OpenCascade の B-rep（境界表現）で持っている。三角形に分けるのは STL・3MF・GLB に書き出すときだけなので、
STEP には丸みが正確な曲面のまま残り、CAD でそのまま寸法を測ったり編集したりできる。

失敗したときは `ScultaError` が出て、何がだめだったかと、どう直せばよいかを日本語で伝える。

## テスト

```bash
pytest
```

体積が計算どおりになるか、3MF が閉じたメッシュになっているか（スライサーで穴あきエラーが出ないか）、
GLB の向きと単位、STEP を読み戻したときに体積が一致するか、などを確かめている。

---
name: sculta
description: 3Dの形（3Dプリント用のSTL・3MF、ゲームやWeb用のGLB、CAD用のSTEP）をつくってほしいと頼まれたときに使う。Scultaの1行の式で形をつくり、書き出す。
---

# Sculta で形をつくる

1. 形を1行の式にする。原点中心・単位 mm。
   - はじまり: `box(x,y,z)` `cylinder(r,h)` `sphere(r)` `cone(r1,r2,h)` `torus(R,r)`
   - 角を落とす: `.fillet(r, edges)` `.chamfer(d, edges)`（edges: `'>Z'` `'<Z'` `'|Z'` `'top'` など、省略で全部）
   - 中を空ける: `.shell(t)` / `.shell(t, open='top')`
   - 切る: `.cut(z=10)` `.cut(x=0, keep='above')` `.cut(形)` または `a - b`
   - ほか: `a + b` `a & b` `.move()` `.rotate(x=,y=,z=)`（度）`.scale()` `.mirror('x')`
2. コマンドで書き出す。拡張子で形式が決まる。3Dプリント用なら `--floor` をつける。
   ```bash
   sculta "box(40,30,20).fillet(3).shell(2, open='top')" -o out/cup.stl -o out/cup.step --floor
   ```
3. 表示された大きさと体積が頼まれた寸法と合っているか確かめてから、ファイルを渡す。

## つまずいたとき

- `fillet` が失敗する: 半径がいちばん短い辺の半分より大きい。小さくする。
- `shell` が失敗する: 厚みが大きすぎる（いちばん薄いところの半分以上）。小さくする。
- 引き算で穴が貫通しない: くり抜く形を元の形より長くする（面がぴったり重なると不安定）。

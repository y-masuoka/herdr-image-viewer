---
name: show-images
description: Show images (screenshots, generated charts, rendered pages) to the user. Use whenever you create or capture an image the user should look at — it puts the image in the chat (visible on mobile) and, inside herdr, opens a thumbnail/zoom viewer in a side pane.
---

# 画像をユーザーに見せる

ユーザーはターミナル（herdr）で作業していることがあり、ターミナルの Claude Code には画像が表示されない。
一方でスマホの Claude アプリからセッションを見ることもあり、そちらではチャット内に画像が表示される。
見せたい画像を作ったら、次の両方を行う。

## 1. チャットに出す（常に行う）

見せたい画像を Read ツールで読み込み、チャット上に画像として表示されるようにする。
複数枚あれば1枚ずつすべて読み込む。

## 2. herdr のペインに出す（環境変数 `HERDR_ENV=1` のときだけ）

`herdr-img`（このプラグインの `bin/` に入っていて PATH に通っている）で、右の分割ペインにビューアを開く。

- 複数枚: `herdr-img --split <フォルダ or 画像1 画像2 ...>`（サムネイル一覧で開く）
- 1枚だけ: `herdr-img --split <画像>`（拡大表示で開き、同じフォルダの画像は左右キーで移動できる）

ルール:

- パスは絶対パスで渡す。撮った画像はなるべく1つのフォルダにまとめ、フォルダごと渡す
- ビューアは1タブに1つ。`herdr-img` は同じタブに残っている前のビューアを自動で閉じてから開く
- ビューアはユーザーが `q` で閉じる。開いたあと、ユーザーが閉じるのを待たない
- 開いたあと、どの画像を出したかと画像の絶対パスをチャットに書く
- `herdr-img` が失敗したとき（herdr 側のプラグイン `image-viewer` が未インストールなど）は、
  `chafa -f kitty <画像>` を隣のペインで実行して代わりにする。どちらも無理なら 1. のチャット表示だけでよい

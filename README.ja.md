# herdr-image-viewer

[![Tests](https://github.com/y-masuoka/herdr-image-viewer/actions/workflows/tests.yml/badge.svg)](https://github.com/y-masuoka/herdr-image-viewer/actions/workflows/tests.yml)

[English](README.md) | 日本語

![デモ: シェルの横にサムネイル一覧が開き、画像の拡大・切り替え・スクロールをしている様子](docs/demo.gif)

[herdr](https://herdr.dev) のペインで画像を見るためのビューアと、Claude Code に「作った画像をユーザーに見せる」手順を教えるスキルのセットです。

- サムネイル一覧を右の細い分割ペインに表示
- クリック / Enter でタブ全体に拡大、←→ で前後の画像へ
- 縦長のスクショはスクロール・ズームできる（↑↓/ホイール、+/-、0 で全体、w で横幅）
- クリック / Esc で一覧に戻る、q で閉じる
- ビューアを開いた元のペインを閉じると、ビューアも一緒に閉じる

Kitty graphics を使うので、外側のターミナルは Ghostty / kitty / WezTerm など Kitty graphics 対応のものが必要です（macOS のターミナル.app は非対応）。
画像の変換に `sips` を使うため、今のところ macOS 専用です。

## インストール

### 1. herdr プラグイン（ビューア本体）

```sh
herdr plugin install y-masuoka/herdr-image-viewer
```

Claude Code プラグイン（下記）を入れると、Claude からは `herdr-img` が自動で使えます。
自分のシェルからも `herdr-img` を使いたい場合は PATH に置いてください（任意）。

```sh
ln -s "<インストール先>/bin/herdr-img" ~/.local/bin/herdr-img
```

### 2. Claude Code プラグイン（スキル）

Claude Code で次を実行します。

```
/plugin marketplace add y-masuoka/herdr-image-viewer
/plugin install herdr-image-viewer@herdr-image-viewer
```

`show-images` スキルが入り、Claude がスクショなどを作ったときに

1. 画像をチャットに表示する（スマホの Claude アプリから見られる）
2. herdr の中で動いているときは、隣のペインにビューアを開く

の両方を行うようになります。

## 使い方

```sh
herdr-img --split <フォルダ>          # フォルダ内の画像をサムネイル一覧で（右に分割）
herdr-img --split <画像>              # 1枚を拡大表示で（同じフォルダの画像は ←→ で移動）
herdr-img --split <a.png> <b.png>     # 指定した画像だけ
herdr-img --down <フォルダ>           # 下に分割
herdr-img --last                     # 前回の画像をもう一度
```

### 環境変数

| 変数 | 内容 |
| --- | --- |
| `HERDR_IMG_PLACEMENT` | 既定の開き方（`overlay` / `split`） |
| `HERDR_IMG_SPLIT_SHRINK` | 一覧表示時に分割ペインを縮める量（既定 0.2） |
| `HERDR_IMG_CROP=sips` | 拡大表示の切り出しを Kitty の範囲指定ではなく sips で行う（表示が崩れる環境向け） |

## 開発

```sh
herdr plugin link .                                        # この作業フォルダをプラグインとして使う
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests
```

テストに追加のパッケージは要りません。偽のターミナルと偽の `herdr` コマンドを使うので、動いている herdr には触りません。

## ライセンス

MIT

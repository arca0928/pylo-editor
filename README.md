# pylo-editor

A TUI text editor written in Python.

## Description

pylo-editor はターミナル上で動作するシンプルなテキストエディターです。
冬休み(2025/12-2026/01)中の自主学習目的で、snaptoken氏による [kilo-tutorial](https://github.com/snaptoken/kilo-tutorial/tree/v1.0.0beta11) を参考にして作成しました。
以下の機能を実装しています。

- テキストファイルの編集、保存機能
- C言語のシンタックスハイライト
- シンプルなインクリメンタル検索
- 新規ファイルを作成したときのウェルカムスクリーン
- 簡素なステータスバー

### テキストファイルの編集、保存機能

コマンドラインから実行したときの引数としてファイルを与えるとテキストファイルとして開けます。
例: `uv run src/main.py sample.txt`

![sample](assets/text-io.png)

### C言語のシンタックスハイライト

C言語のファイルを編集するときに、各キーワードなどが強調して表示されます。
シンタックスハイライトが使用されているかはステータスバー右下を見ることで判断できます。

![syntax-highlight](assets/syntax-highlight.png)

### インクリメンタル検索

`Ctrl-F`を押下するとステータスバー左下が`Search: (Use ESC/Arrows/Enter)`に変更され、検索モードに入ります。
ここで検索したい文字列を入力すると、ヒットしたテキストが青で強調表示され、矢印キーで移動できます。

![i-search](assets/i-search.png)

### ウェルカムスクリーン

コマンドライン引数にファイルを指定せずに起動するとウェルカムスクリーンが表示されます。

![welcome-screen](assets/welcome-screen.png)

### ステータスバー

開いているファイル名や総行数、ファイルタイプや現在の行、列数が最下部に表示されています。

![status-bar](assets/status-bar.png)
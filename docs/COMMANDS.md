# コマンドリファレンス

[README](../README.md) · [設定とデータソース](CONFIGURATION.md) · [運用手順](OPERATIONS.md)

## Discordのスラッシュコマンド

設定された日誌チャンネルで実行します。照会結果、確認画面、操作結果は実行者だけに表示されます。手動通知の送信を確定すると、日誌チャンネルに投稿されます。表示の見本は [Discord表示サンプル](DISPLAY_EXAMPLES.md) にあります。

| コマンド | オプション | 入力例と動作 |
| --- | --- | --- |
| `/today` | なし | `/today` で今日の担当と回収状況を表示。登校日で担当が未確定の場合は、その日の担当を保存する |
| `/next` | なし | `/next` で自分の次の担当日と同じ組の担当者を表示。今日または運用開始日のうち遅い日から90日間を検索する |
| `/schedule` | `date` は任意。`YYYY-MM-DD` または `YYYY/MM/DD` | `/schedule` で今日、`/schedule date:2026-10-16` で指定日の時間割を表示。`source = "myid"` で利用できる |
| `/remind` | `kind` は必須。朝または昼を選択 | `/remind` の `kind` で「朝の通知（担当者へのメンション）」または「昼の通知（全員へのメンション）」を選ぶ。当日の確認画面を表示する管理者用コマンド |

「今日」は `[notifications].timezone` の現地日付です。`/next` は在籍中の名簿に照合できた本人を対象に、授業日程と保存済みの担当を使って計算します。取得した日程はキャッシュします。未来の担当は予定として表示し、時間割に変更があれば前後する場合があります。

`/schedule date:2026/10/16` のようにスラッシュ区切りでも日付を指定できます。時間割には時限・時刻・科目・教室・担当教員を表示し、休講を明示します。対象日の日程上書きに `dailyPlan` があればその一覧を使い、それ以外は MyiD に問い合わせます。授業詳細は表示にだけ使います。[日程上書きの設定例](CONFIGURATION.md#日程上書きファイルに授業の詳細を登録する場合)

### `/remind` の操作例

1. `/remind` を選び、`kind` の候補から朝か昼を選択します。
2. 日付・担当・本文・メンション先を確認し、3分以内に「送信する」を押します。送信を取りやめる場合は「キャンセル」を押します。
3. 投稿結果を確認します。回収は定時通知と共通の「回収しました」ボタンで記録します。

手動通知は当日の未回収の登校日が対象です。予定時刻の前後や定時通知の送信後にも、確認を経て追加で送れます。昼を選ぶと `@everyone` に通知します。当日が巡回の起点日で、保存済みの担当と設定上の最初の組が異なる場合は「担当を訂正して送信」が表示されます。[手動送信の運用手順](OPERATIONS.md#12-管理者が通知を手動送信する)

## 運用サーバーのコマンド

`./bot.sh` は CentOS 7 向け同梱版の入口です。以下の例は設置先のディレクトリで実行します。`check`、`preview`、`members`、`test` は、開発用 Python から `python -m remind_bot` に置き換えて実行することもできます。

| コマンド | 内容 |
| --- | --- |
| `./bot.sh start` | 本番Botをバックグラウンドで起動。ログは `data/bot.log` に出力 |
| `./bot.sh stop` | 本番Botを停止 |
| `./bot.sh status` | プロセスの稼働を確認。Discordへの接続状態は今回の起動後のログで確認 |
| `./bot.sh run` | 現在の端末で本番Botを起動。`Ctrl+C` で停止 |
| `./bot.sh doctor` | 依存ライブラリ、設定、DiscordへのHTTPS・WebSocket接続、日程取得を確認。対象日は今日と運用開始日のうち遅い方 |
| `./bot.sh check` | 設定を読み、対象日の登校日判定と担当番号を表示 |
| `./bot.sh preview` | `check` と同じ判定で通知本文を表示。昼の本文は未回収時に送る内容の見本 |
| `./bot.sh members` | Discordに接続し、名簿とサーバーメンバーの照合結果を表示 |
| `./bot.sh test` | 設定先のチャンネルにメンションなしのテスト投稿を1件送り、ボタンの受信と表示の更新を確認 |
| `./bot.sh unit-tests` | 一時データと通信の代用品で自動テストを実行 |
| `./bot.sh version` | 同梱の Python のバージョンを表示 |

### `check` と `preview` のオプション

| オプション | 既定値と用途 | 実行例 |
| --- | --- | --- |
| `--date YYYY-MM-DD` | 省略時は設定タイムゾーンの今日。未来日や過去日を指定できる | `./bot.sh check --date 2026-10-19` |
| `--fresh` | 保存済みの日程キャッシュと担当を使わず、設定と取得先の日程から再計算 | `./bot.sh check --date 2026-10-19 --fresh` |
| `--config PATH` | 既定は `config.toml`。別の設定を読み込む | `./bot.sh preview --config examples/config.demo.toml --date 2026-10-15` |

通常の `check` と `preview` は、設定先のSQLiteを読み取り専用で開き、保存済みの日程・担当をメモリへコピーして計算します。DBがまだない場合と `--fresh` を指定した場合は、空の一時DBを使います。どちらも確認結果を端末に表示します。`--fresh` を指定しても `overrides_file` の対象日は上書きファイルが優先されます。

`/next` が表示した日付の担当を確認するときは、通常の `check --date` を使います。現在の取得先の日程で再計算した担当も見たいときは、同じコマンドに `--fresh` を追加します。

`--config` は `members`、`test`、Pythonから直接実行する `python -m remind_bot run` でも使えます。指定したファイルの隣の `.env` を読み、名簿・日程ファイル・DBの相対パスもその設定ファイルを基準に解決します。`./bot.sh start`、`./bot.sh run`、`./bot.sh doctor` は設置先の `config.toml` を使います。

### `members` と `test` のオプション

- **`./bot.sh members --save`** は、照合できたDiscord IDと表示名を設定先の名簿CSVに書き込みます。列の変更があれば元のCSVを `backups/` に保存します。Botを停止してから実行し、照合結果を確認後に起動します。[名簿更新の手順](OPERATIONS.md#5-名簿discord名の変更)
- **`./bot.sh test --duration 60`** は、テスト投稿の「回収テスト」を最大60秒待ちます。指定範囲は1〜900秒で、既定は300秒です。通常のBotを停止してから実行します。ボタンの記録はテスト投稿内で完結します。[テストの手順](OPERATIONS.md#4-確認テスト用コマンド)

## 開発用PCから学校サーバーを更新する

WindowsのVS Codeで「ターミナル」→「タスクの実行」を開きます。**公開: 日誌リマインダーボット（学校サーバー）** はテスト後に更新を転送・適用します。**日誌リマインダーボット: 更新パッケージの作成** は `dist/` にアーカイブを作成します。

PowerShellから実行する場合は、プロジェクトのルートで次のコマンドを使います。

| コマンド | 用途 |
| --- | --- |
| `.\deployment\update_school.ps1` | `deployment/connection.local.json` に従って学校サーバーを更新 |
| `.\deployment\update_school.ps1 -Action pull` | **取得**。設定・認証情報・名簿・日程・日誌DBを `server.local/current/` に取り込む |
| `.\deployment\update_school.ps1 -Action check` | **確認**。PCで編集した設定を検査し、変更したファイル名を表示。SSH・外部APIへの接続なし |
| `.\deployment\update_school.ps1 -Action push` | **反映**。取得後の競合を確認し、変更した設定を反映。日誌DBは転送しない |
| `.\deployment\update_school.ps1 -PrepareOnly` | 接続設定なしで更新アーカイブとSHA-256を作成 |
| `.\deployment\update_school.ps1 -ConnectionFile 'C:\private\bot-connection.json'` | 別の非公開の接続設定ファイルを使って更新。パスは架空の例 |

初回の設定同期に先立ってコードを公開します。[接続設定](DEVELOPMENT.md#サーバーへ反映する) と [取得から反映までの手順](SERVER_SYNC.md) を確認してください。公開ソースZIPの作成は [公開手順](PUBLICATION.md#公開用zipを作る) にあります。

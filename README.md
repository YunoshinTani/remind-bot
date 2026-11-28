# クラス日誌リマインダー

登校日ごとにクラス日誌の当番を割り当て、Discordで通知するBotです。朝は当番にメンションし、昼は未回収の場合に `@everyone` で知らせます。「回収しました」ボタンで、最初に押した人と時刻を記録します。提出リマインドも設定できます。

## Discordで使う

| 入力例 | 動作 |
| --- | --- |
| `/today` | 今日の担当と回収状況を表示 |
| `/next` | 自分の次の担当日と、同じ組の担当者を表示 |
| `/schedule date:2026-10-16` | MyiDモードで指定日の時間割を表示。日付を省くと今日の時間割を表示 |
| `/remind` | 管理者が朝か昼を選び、確認画面から日誌チャンネルに手動通知 |

日誌チャンネルで実行すると、照会結果は本人だけに表示されます。詳しいオプションとサーバー側のコマンドは [コマンドリファレンス](docs/COMMANDS.md)、返信や通知の見本は [Discord表示サンプル](docs/DISPLAY_EXAMPLES.md) にあります。

## 日程の取得先を選ぶ

`config.toml` の `[calendar].source` で、通知と当番計算に使う日程を選びます。

- `file` は、JSONファイルに登校日・休校日を記入して運用します。
- `http` は、独自のGET APIから日付ごとの登校日と通知時刻を取得します。
- `myid` は、MyiDの授業と休講情報から登校日を判定します。Discordの `/schedule` も利用できます。

手入力の行事・休校は日付ごとに上書きできます。方式ごとのTOML、JSON、認証の例は [データソースの設定](docs/CONFIGURATION.md#時間割の形式) にあります。

## セットアップと運用

本番設定は運用サーバーの `config.toml`、名簿は `roster.csv`、認証情報は `.env` で管理します。当番・回収・通知の記録はSQLiteに保存します。開発用PCでは `examples/` の架空データを使えます。

### 手順書

| 確認したいこと | 文書 |
| --- | --- |
| 初めて導入する | [初期設定](docs/START_HERE.md) · [CentOS 7での構築・更新](docs/CENTOS7.md) |
| 日程・通知・名簿の設定を調べる | [設定リファレンス](docs/CONFIGURATION.md) |
| コマンドと入力例を調べる | [コマンドリファレンス](docs/COMMANDS.md) |
| Botを起動・停止する、設定を変更する | [運用手順](docs/OPERATIONS.md) |
| コードを変更・検証する | [開発ガイド](docs/DEVELOPMENT.md) · [構成ガイド](docs/STRUCTURE.md) · [動作確認](docs/TEST_RESULTS.md) |
| 音声用ライブラリを追加する | [追加手順](docs/VOICE_LIBRARIES.md) |
| GitHubへの反映・公開用ZIP | [公開手順](docs/PUBLICATION.md) |

## PCで表示を確認する

Python 3.11以降の [開発環境](docs/START_HERE.md#2-新しいpcのpython環境を用意する) を用意し、プロジェクトのルートから実行します。`preview` はサンプル日誌の通知文を端末に表示します。

```powershell
.\.venv\Scripts\python.exe -m remind_bot preview --config examples/config.demo.toml --date 2026-10-15
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

## 学校サーバーにコードを反映する

WindowsのVS Codeで「ターミナル」→「タスクの実行」→ **公開: 日誌リマインダーボット（学校サーバー）** を選びます。PCでのテスト後、コードを転送してサーバー側で更新・再起動します。接続設定やPowerShellからの実行方法は [開発ガイド](docs/DEVELOPMENT.md#サーバーへ反映する) にあります。

## 公開情報について

掲載している氏名・名簿・時間割は説明用の架空データです。導入先固有の情報が必要な場合は、開発者へDiscordのDMでお問い合わせください。公開リポジトリやIssueで設定例を共有する場合は、架空の値を使ってください。

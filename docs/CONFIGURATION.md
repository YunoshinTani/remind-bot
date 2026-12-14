# 設定とデータソースのリファレンス

[README](../README.md) · [コマンド](COMMANDS.md) · [ディレクトリ構成](STRUCTURE.md)

設定値と時間割データの形式を確認するための文書です。新規構築の順序は [初期設定](START_HERE.md)、稼働中の変更操作は [運用手順](OPERATIONS.md) を参照してください。

## 設定ファイル

設定の全項目は [config.example.toml](../config.example.toml)、環境変数の名前は [.env.example](../.env.example) にあります。例の時刻・日付・人数は仮の値です。

| ファイル・項目 | 設定するもの |
| --- | --- |
| `.env` | `DISCORD_TOKEN`、時間割APIの認証情報 |
| `config.toml` の `[discord]` | サーバー・通知先チャンネルのID、名前からの照合の有効化 |
| `[rotation]` | 名簿のパス、巡回の起点日、最初の組番号 |
| `[notifications]` | タイムゾーン、通知時刻、回収期限、回収・提出場所、提出通知の有効化、通知の猶予・判定間隔 |
| `[calendar]` | 日程の取得方法、ファイル・URL、通信時間制限、再取得間隔、日程上書きファイル |
| `[calendar.fields]` | 汎用GET応答の項目名の対応 |
| `[storage]` | データベースの保存先 |
| `roster.csv` | 出席番号、氏名、DiscordユーザーID、在籍状態、Discord上の名前 |

設定内の相対パスは、**`config.toml` が置かれたフォルダ**を基準に解決します。本番設定はSSHで直接編集するか、[VS Codeの設定タスク](SERVER_SYNC.md) で取得した `server.local/current/` を編集して反映します。通常のコード更新では本番設定を上書きしません。表示だけを試すときは、仮データの `examples/config.demo.toml` を使えます。

`start_date` 以降で最初の登校日を、`first_pair` に指定した組が担当します。組番号は対象外の人を除く前の番号です。1は出席番号1・2番、2は3・4番です。一人が `active=false` の組は、もう一人だけで担当します。全員が対象外の組は巡回から外れます。[名簿CSVの例](../examples/roster.example.csv)

### 通知と回収の設定

| `[notifications]` の項目 | 内容 |
| --- | --- |
| `timezone` | 通知時刻や「今日」の基準。既定は `Asia/Tokyo` |
| `morning_time`・`lunch_time` | 朝・昼の既定の通知時刻。`HH:MM` で指定 |
| `lunch_end_time` | 昼の通知に表示する回収期限。既定は `12:50` |
| `dismissal_enabled`・`dismissal_time` | 提出リマインドの有効化と既定時刻。有効化の既定は `false`。時刻は `HH:MM` で指定 |
| `pickup_location`・`submission_location` | 回収場所と提出場所。1〜200文字の1行で指定。既定は「担当教員の部屋の前」 |
| `grace_minutes`・`poll_seconds` | 定時通知の猶予（既定5分）と通知判定の間隔（既定20秒）。判定間隔は猶予時間以内に設定 |

例えば `morning_time = "08:10"` と `grace_minutes = 5` を設定すると、08:10から08:15になる前までが朝通知の送信時間帯です。昼の通知時刻に達した時点でも朝の送信時間帯は終了します。回収期限は本文に表示する時刻で、ボタンでの回収記録は当日中に行えます。[時刻・通知先の変更手順](OPERATIONS.md#6-通知時刻通知先の変更)

## Discordと名簿の設定

[Developer Portal](https://discord.com/developers/applications) でアプリケーションと Bot を作成し、対象サーバーに追加します。インストール時のスコープは `bot` と `applications.commands` を指定します。

日誌チャンネルで次の権限を与えてください。

- チャンネルを見る
- メッセージを送信
- メッセージ履歴を読む
- `@everyone`、`@here` とすべてのロールにメンション

名前からの照合では **Server Members Intent を ON** にしてください。管理者権限、Message Content Intent は使用しません。[Discord のメンバー一覧取得仕様](https://github.com/discord/discord-api-docs/blob/main/developers/resources/guild.mdx#list-guild-members)

回収ボタンは、日誌チャンネルを見られるサーバーメンバーなら誰でも押せます。代理回収にも対応し、最初に押した人の ID と時刻を記録します。

### 表示名からメンションする

`resolve_members=true` では、`01-氏名` というサーバーニックネーム・表示名・ユーザー名を名簿と完全一致で照合し、実際の `<@ユーザーID>` に変換して送信します。番号だけで推測しません。重複した名前や一致しない人は警告し、通知には出席番号と名簿の氏名を表示します。もう片方を照合できる場合は通常どおりメンションします。両方を照合できない場合も氏名付きの通知を送ります。昼の全体通知でも未照合の担当者は氏名を表示します。

例外的なユーザー名は、名簿の `discord_name` 列で追加できます。名簿に保存した `discord_id` は名前より優先します。照合は最長5分間キャッシュします。

同期・氏名変更の操作は [運用手順の「名簿・Discord名の変更」](OPERATIONS.md#5-名簿discord名の変更) を参照してください。

`--save` は氏名・休学状態・未解決の行を保持します。一部が未解決でも、照合できた分は保存します。通常のBotを停止して実行し、保存後に再起動してください。

Bot が `@everyone` を送信しても、受信側の通知設定によって通知の出方は変わります。サーバーの既定通知設定は導入先の運用方針に合わせて手動で設定してください。[Discord のメンション仕様](https://docs.discord.com/developers/resources/message#allowed-mentions-object)

## 時間割の形式

`config.toml` の `[calendar].source` で、通知と当番計算に使う日程の取得先を選びます。

| `source` | 取得する内容 | 用途 | `/schedule` |
| --- | --- | --- | --- |
| `"file"` | JSONファイルの日付・登校日・時刻 | 手入力で運用する場合やPCでの表示確認 | 対象外 |
| `"http"` | 日付ごとのGET APIが返す登校日・時刻 | 独自の時間割サービスとつなぐ場合 | 対象外 |
| `"myid"` | MyiDの授業一覧・休講・授業時刻 | MyiDの時間割から当番を計算する場合 | 授業詳細を表示 |

いずれの方式でも、`overrides_file` に対象日の記録があれば、その日の通知と当番計算には上書きファイルを優先します。設定を切り替えるときは既存の `[calendar]` を編集します。各例のTOMLはこの節に書く部分です。

### 共通で設定できる項目

| 項目 | 既定値 | 動作 |
| --- | --- | --- |
| `overrides_file` | 空欄 | 指定したJSONで日付ごとに登校日や時刻を上書き。設定前にファイルを作成する。空欄で無効 |
| `timeout_seconds` | `10` | HTTP取得時の通信タイムアウト。秒単位の正の整数 |
| `refresh_seconds` | `300` | `http` と `myid` の日程キャッシュを使う時間。秒単位の正の整数 |

`file` と日程上書きJSONは判定のたびに読みます。`http` と `myid` の今日・未来のデータは `refresh_seconds` の間再利用します。過去の日付では、対象日以降に取得したキャッシュを再利用します。未来の予定として取得したデータしか残っていない過去日は、取得し直します。

日程が欠けている場合や、APIに接続できない場合、不正な応答を受けた場合は判定を保留します。運用開始日から対象日までの日程が必要です。APIで過去の日程を取得できない場合は、確認済みの日程を上書きファイルに追加します。[運用時の対応](OPERATIONS.md#7-休校行事時間割変更への対応)

### ファイルで登校日を設定する場合

`config.toml` と同じフォルダに `calendar.json` を置く例です。`file` の既定値も `calendar.json` です。

```toml
[calendar]
source = "file"
file = "calendar.json"
```

`calendar.json` の `days` に、運用開始日から照会対象までの全日付を1日1件ずつ記載します。

```json
{
  "days": [
    {"date": "2026-10-15", "is_school_day": true},
    {"date": "2026-10-16", "is_school_day": true, "lunch_time": "12:00"},
    {"date": "2026-10-17", "is_school_day": false}
  ]
}
```

`date` は `YYYY-MM-DD` の文字列、`is_school_day` は `true` または `false` です。土日・祝日・長期休暇は `false` として明示し、土日に登校する日は `true` を指定します。`/next` の検索に使う将来の日程も用意します。より長い例は [calendar.example.json](../examples/calendar.example.json) にあります。

各日の `morning_time`、`lunch_time`、`dismissal_time` は任意で、`HH:MM` で指定します。省略時は `[notifications]` の設定時刻を使います。登校日の朝の時刻は昼の通知と授業終了の両方より前に設定します。午前中だけの授業日も `dismissal_time` に終了時刻を指定できます。

### MyiD APIを使う場合

MyiDの時間割GET URLを `url` に設定します。次の `?memberId=example` は書式の例です。自分の時間割を取得できるURLのクエリ全体を使います。

```toml
[calendar]
source = "myid"
url = "https://myid-app.net/app/mobile_myid/v3/study-plan/get-class-plan-daily-list?memberId=example"
```

URL全体をダブルクォートで囲みます。`https://` の後に続くパスの区切りは `/` です。Botはリクエストごとに `startDayTos` と `endDayTos` を対象の日付または期間に書き換えます。形式は `YYYY/MM/DD` です。ほかのクエリ項目はその設定値を使います。`/next` の計算では最大28日分ずつ取得します。

MyiDの時間割リクエストがセッション認証を使う場合は、運用サーバーの `.env` に次の3項目を設定します。

| 環境変数 | リクエストヘッダーの値 |
| --- | --- |
| `MYID_AUTHORIZATION` | `Authorization` の値全体。先頭の `Basic ` も含める |
| `MYID_MOBILE_SESSION_KEY` | `mobilesessionkey` の値 |
| `MYID_SECURITY_ID` | `securityid` の値 |

`.env` の記入例です。プレースホルダーを対応する値に置き換えます。

```dotenv
MYID_AUTHORIZATION="Basic <AuthorizationのBase64部分>"
MYID_MOBILE_SESSION_KEY="<mobilesessionkeyの値>"
MYID_SECURITY_ID="<securityidの値>"
```

この認証方式では `TIMETABLE_API_TOKEN` は空欄で構いません。両方を設定した場合は、MyiDのセッション認証が優先されます。3項目は上のHTTPS時間割エンドポイントに送信します。セッションが失効した場合は有効な値に更新します。設定後は `./bot.sh doctor` で日程取得を確認してからBotを再起動します。[認証エラー時の手順](OPERATIONS.md#myid-apiの認証エラーが続く場合)

#### セッションキーを自動取得する場合

Botで利用を許可されているMyiDのログイン資格情報を持っている場合は、運用サーバーの `.env` に `MYID_LOGIN_FILE="myid-login.local.json"` を追加します。`MYID_AUTHORIZATION` と `MYID_SECURITY_ID` には引き続き時間割GETのヘッダー値を設定します。自動取得では `MYID_MOBILE_SESSION_KEY` は空欄で構いません。

`config.toml` と同じフォルダに `myid-login.local.json` を作成します。次の値は記入例です。`clientType` は正常に成功したログインのURLクエリの値、`headers` はそのログインPOSTのヘッダー値、`body` はそのリクエストのJSON本文です。`systemCd` など、ログイン側の値が時間割URLと異なる項目もログイン本文の値を使用します。

```json
{
  "clientType": "ログインのclientTypeの値",
  "headers": {
    "authorization": "Basic ログイン用AuthorizationのBase64部分",
    "securityid": "ログイン用securityidの値",
    "x-requested-by": "ログイン用x-requested-byの値"
  },
  "body": {
    "id": "ログインのid",
    "password": "ログインのpassword欄の値",
    "isMobile": true,
    "organizationCd": "所属コード",
    "systemCd": "",
    "tenantCd": "テナントコード",
    "tenantId": "テナントID",
    "processMode": 0,
    "memberCd": "会員コード",
    "memberId": "会員ID"
  }
}
```

`myid-login.local.json` と `.env` は `chmod 600` で保護します。MyiDを初めて利用する際にログインし、レスポンスの `MobileSessionKey` を `data/myid-session.sqlite3` に保存します。Botと `doctor` は同じキーを再利用します。時間割GETがHTTP 401を返した場合はキーを更新してGETを1回再試行します。ログイン試行は同じ設定で5分間に1回までです。

設定後は `./bot.sh doctor` で確認し、Botを再起動します。`doctor` は対象日の日程上書きを優先します。日程上書きを使っている場合は、再起動後に `dailyPlan` を上書きしていない日を `/schedule` で照会すると、MyiDへの接続を確認できます。

ログイン設定ファイルとセッション用DBには認証情報が含まれます。PCからは [自動ログインの設定手順](SERVER_SYNC.md#myidの自動ログインを有効にする) でログイン設定だけを更新できます。セッション用DBはサーバーで管理します。SMS認証や認証コードの再発行が必要になった場合は、学校の案内に従ってください。手動方式に戻す場合は、`MYID_LOGIN_FILE` を空欄にし、有効な `MYID_MOBILE_SESSION_KEY` を設定します。

応答の `dailyPlan` に対象日で `isCanceled` が `false` の授業が1件以上あれば登校日とします。`dailyPlan` が空、または対象日の全授業が休講であれば、当番の巡回を進めない日として扱います。授業がない学校行事は `overrides_file` で登校日にできます。[MyiDの応答例](../examples/myid-response.example.json)

朝と昼は設定の `morning_time` と `lunch_time` に従います。`dismissal_enabled = true` の場合、休講を除いた授業のうち、最も遅い `endTime` を提出リマインドの時刻に使います。[通知時刻の変更手順](OPERATIONS.md#6-通知時刻通知先の変更)

### GET API を使う場合

```toml
[calendar]
source = "http"
url = "https://example.invalid/timetable?date={date}"
timeout_seconds = 10
refresh_seconds = 300
```

`{date}` を `YYYY-MM-DD` に置き換えて、1日ずつGETします。例えば `2026-10-15` のリクエストには次のようなJSONを返します。

```json
{"date": "2026-10-15", "is_school_day": true}
```

`date` はリクエストした日付と一致させ、`is_school_day` はJSONの真偽値で返します。`morning_time`、`lunch_time`、`dismissal_time` は任意です。時刻は `HH:MM` で、指定した日の通知に反映します。Bearer認証を使う場合は `.env` の `TIMETABLE_API_TOKEN` にトークンの値を設定します。[時刻を含む応答例](../examples/timetable-response.example.json)

次のような入れ子の応答には、`config.toml` の `[calendar.fields]` で `data.lunch_start` のようにドット区切りのキーを指定します。

```json
{"data": {"date": "2026-10-15", "school_day": true, "lunch_start": "12:00"}}
```

```toml
[calendar.fields]
date = "data.date"
is_school_day = "data.school_day"
lunch_time = "data.lunch_start"
```

`[calendar.fields]` はキーの対応付けに使います。日付形式の変換や授業配列から登校日を求める処理が必要な場合は、API側でこのJSON形式にそろえるか、`remind_bot/calendar.py` のアダプターを調整します。

### 日程上書きファイルに授業の詳細を登録する場合

既存の `[calendar]` に `overrides_file = "calendar-overrides.json"` を追加し、上書きする日付だけを `days` に記載します。通知・当番計算だけを上書きする場合は、ファイル方式と同じ `date`、`is_school_day`、任意の時刻項目を使います。

`source = "myid"` で `/schedule` の表示も上書きする場合は、対象日に `dailyPlan` を追加します。授業がない日は `"dailyPlan": []` を指定できます。`dailyPlan` を省いた日の授業詳細は MyiD から取得します。

```json
{
  "days": [
    {
      "date": "2026-10-19",
      "is_school_day": true,
      "dismissal_time": "10:10",
      "dailyPlan": [
        {
          "classDate": "2026-10-19",
          "period": 1,
          "startTime": "08:40",
          "endTime": "10:10",
          "subjectName": "科目A",
          "isCanceled": false
        }
      ]
    }
  ]
}
```

`classDate` は外側の `date` と同じ日付、`isCanceled` は真偽値を指定します。実施する授業の `startTime` と `endTime` は `HH:MM` または `HH:MM:SS` です。`period`、`subjectName`、`facilityName`、`lecturerName` は任意です。通知と当番の計算には外側の `is_school_day` と時刻項目を使います。提出通知の時刻も変える場合は、外側の `dismissal_time` に終了時刻を指定します。

## 保存する情報と判定の方針

- `[storage].database` で指定したSQLiteに、日程キャッシュ・確定した担当・回収記録・送信履歴を保存します。
- 当日の担当は一度確定すると保存され、日程変更で自動的に入れ替わりません。
- 通知には設定した猶予時間があり、期限を過ぎた古い通知は送信しません。送信直前に記録し、通信結果が不明な場合は自動再送を止めます。
- APIエラーや欠けた日程から登校日・休校日を推測せず、判定を保留します。
- `/next` は時間割と保存済みの担当から予定を表示し、取得した日程をキャッシュします。
- `/schedule` は授業詳細を表示専用に取得します。保存する日程は通知・当番計算用の登校日判定と時刻です。
- `check` と `preview` は保存済みの日程・担当をメモリにコピーして確認します。取得先の日程だけで再計算するには `--fresh` を使います。[オプションと実行例](COMMANDS.md#check-と-preview-のオプション)

日常の確認方法、回収期限後の動作、バックアップ、起点の変更は [運用手順](OPERATIONS.md) にまとめています。データの配置は [構成ガイド](STRUCTURE.md)、テストの実行は [開発ガイド](DEVELOPMENT.md#自動テストの構成) を参照してください。

# 音声用ライブラリの警告をなくす

[READMEへ戻る](../README.md) · [CentOS 7の手順](CENTOS7.md)

`PyNaCl is not installed` と `davey is not installed` は、Bot起動時にそれぞれ1回だけ出る警告です。同じ時刻の行がログに残っているだけなら、増え続けていません。時刻が変わって何度も出る場合は、Botや確認コマンドの起動が繰り返されていないか確認します。

ライブラリを追加すると今後の警告は出なくなりますが、使用容量は数MB増えます。容量節約のための変更ではありません。日誌Botで音声を使う設定や、音声チャンネルへの接続は追加しません。

## PCで追加パッケージを作る

プロジェクトのルートから実行します。

```powershell
.\.venv\Scripts\python.exe -X utf8 deployment/build_voice.py
```

`dist/voice-libs-centos7.tar.gz` とその `.sha256` を作ります。対象は同梱版と同じCPython 3.11・Linux x86_64・glibc 2.17です。`requirements.lock` に固定したPyNaCl・davey・cffi・pycparserをまとめ、設定・名簿・DB・トークン・Python本体は含めません。システムへのインストールやサーバー上でのビルドは不要です。

新しく作る同梱版にもこれらを含めます。通常のコード更新は `vendor/` を更新しないため、既存サーバーには下記の追加操作が必要です。

## PCから転送する

既存の非公開接続設定を使う例です。パスワードは通常のSSH画面に入力します。

```powershell
$botConnection = Get-Content -LiteralPath .\deployment\connection.local.json -Raw | ConvertFrom-Json
scp .\dist\voice-libs-centos7.tar.gz .\dist\voice-libs-centos7.tar.gz.sha256 "$($botConnection.destination):$($botConnection.remote_root)/"
if ($LASTEXITCODE -ne 0) { throw '転送に失敗しました。SSH接続を確認してから再実行してください。' }
ssh $botConnection.destination
```

SFTPで2ファイルを設置先へアップロードしても構いません。接続先の値や本番設定を公開する必要はありません。

## サーバーで追加する

まず、Botを動かしたまま別フォルダに展開して読み込みを確認します。各コマンドが成功してから次へ進みます。

```sh
cd ~/remind-bot-centos7 &&
tr -d '\r' < voice-libs-centos7.tar.gz.sha256 | sha256sum -c - &&
mkdir -p updates &&
voice_dir=$(mktemp -d updates/voice-XXXXXXXX) &&
tar -xzf voice-libs-centos7.tar.gz -C "$voice_dir" &&
PYTHONPATH="$PWD/$voice_dir/vendor:$PWD/vendor" PYTHONUTF8=1 ./python/bin/python3 -s "$voice_dir/check_voice.py"
```

`VOICE OK` が出た場合だけ、同じSSH画面で続けて実行します。各ブロックは途中で失敗すると、それ以降を実行しません。最初の確認で失敗した場合は、既存のBot・ライブラリは変更されていません。ログインし直した場合は、展開と確認からやり直してください。

旧版のWindows用ビルダーは `.sha256` をCRLF改行で生成していました。上記では余分なCR文字を除いて検証するため、旧版のファイルにも対応します。チェックサム検証を省略する処理ではありません。現在のビルダーはLF改行で生成します。

```sh
test -n "${voice_dir:-}" &&
test -f "$voice_dir/check_voice.py" &&
./bot.sh stop &&
cp -a "$voice_dir/vendor/." vendor/ &&
PYTHONPATH="$PWD/vendor" PYTHONUTF8=1 ./python/bin/python3 -s "$voice_dir/check_voice.py" &&
./bot.sh start &&
./bot.sh status &&
tail -n 15 data/bot.log
```

2回目も `VOICE OK` が出てから再開してください。設定・名簿・回収記録は変更しません。既存の `vendor/` を別用途にも使っている場合は、更新前にバックアップを取ってください。

以前の警告行はログに残ります。今回の起動時刻以降に警告が出ていないことを確認します。実際のCentOS 7上での読み込みは最初の `VOICE OK` で確認してください。

## PCの開発環境にも追加する場合

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
.\.venv\Scripts\python.exe -X utf8 deployment/check_voice.py
```

新しいPCでは `pyproject.toml` の `discord.py[voice]` に従って導入されます。既存の `.venv` は上記で更新できます。

音声用依存の指定は [discord.py公式の導入手順](https://discordpy.readthedocs.io/en/stable/intro.html#installing)、対応wheelは [PyNaCl](https://pypi.org/project/PyNaCl/1.5.0/) と [davey](https://pypi.org/project/davey/0.1.7/) の配布情報を参照しています。

## SSH接続前に切断される場合

`kex_exchange_identification: read: Connection reset` が認証前に出る場合は、ファイル転送やライブラリの展開より前の接続段階で切断されています。パッケージを作り直しても、この接続エラーは解消しません。

VS CodeのSFTPなどが自動再接続を繰り返していれば一旦止め、数分置いて通常のSSH接続を1回だけ試します。既にログイン済みのSSH画面があれば、その接続は残してください。

SSHサービスの混雑・接続数の制限・ネットワーク側の遮断などが候補ですが、エラーだけでは原因を断定できません。SSHには認証前の接続数を制限する設定もあります。[OpenSSH公式の接続制限の説明](https://man.openbsd.org/sshd_config#MaxStartups)

普段のSFTPでも新しい接続ができず、時間を置いても続く場合は、運用サーバーの管理者へ発生時刻・エラー文・通常のSSH接続も失敗することを伝え、接続制限とサーバーログを確認してもらいます。トークンやパスワードは共有しません。SSH接続が復旧してから転送・追加作業を再開します。

同じPCで別アカウントも失敗し、回線を変えると成功する場合は、接続元IPの制限や通常回線の通信経路を候補として調べます。IP遮断と確定したわけではありません。管理者へ、失敗した日時・通常回線のグローバルIP・回線を変えると成功することを伝え、拒否ログとアクセス条件を確認してもらいます。

# Codex × Betterleaks

ログに紛れたトークンを、モデルに渡す前に見つけるための小さな検証用サンプルです。Codex の同期 Hook から Betterleaks v2 を呼び出します。通常の ChatGPT チャットや、PC 全体に対する送信制御は対象外です。

| どこで | 何を調べるか | 検出したとき |
| --- | --- | --- |
| `UserPromptSubmit` | 入力文の `prompt` | その入力をブロック |
| `PostToolUse` の `^Bash$` | Hook に渡されたシェルの完了結果 `tool_response` | モデル向けの結果を警告に置換。実行済みの操作は取り消せない |

**重要な制約**　Windows の Codex CLI 0.179.0 と Betterleaks 2.0.3 で、ダミーを含む入力の遮断と、完了したシェル結果の置換を確認しました。一方、**実行中のコマンドの途中出力は検査を経ずに模擬モデル API に届きました**。また、置換に成功しても CLI の `--json` 出力に元の値が含まれました。実データを使わず、CLI 出力の保存・転送は避けてください。[検証条件と結果](NOTES.md)

## 1. 手元で検査だけ試す

Python 3.10 以上、[Betterleaks v2](https://github.com/betterleaks/betterleaks/releases/tag/v2.0.3) の公式実行ファイル、Hooks 対応の Codex が必要です。Python の追加パッケージは不要です。Windows では Codex が PowerShell を使う環境が対象です。

以下は Windows x64 と GitHub CLI での導入例です。リポジトリのルートで実行します。配布元の `checksums.txt` と ZIP の SHA-256 が一致してから展開します。`.tools` は Git の管理対象外です。

```powershell
$dir = New-Item -ItemType Directory -Path .\.tools\betterleaks-2.0.3 -ErrorAction Stop
$name = 'betterleaks_2.0.3_windows_x64.zip'
gh release download v2.0.3 -R betterleaks/betterleaks -p $name -p checksums.txt -D $dir.FullName
if ($LASTEXITCODE) { throw "取得に失敗しました" }
$zip = Join-Path $dir.FullName $name
$expected = (Get-Content (Join-Path $dir.FullName checksums.txt) | Where-Object { $_.EndsWith(" $name") }) -split '\s+'
if ((Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected[0]) { throw "SHA-256 が一致しません" }
Expand-Archive -LiteralPath $zip -DestinationPath $dir.FullName -ErrorAction Stop
```

導入済みならここから始めます。別の場所に展開した場合は `$scanner` を信頼できる実行ファイルの絶対パスに変更してください。

```powershell
$scanner = (Resolve-Path .\.tools\betterleaks-2.0.3\betterleaks.exe -ErrorAction Stop).Path
& $scanner --version
python -m unittest -v
python setup_hooks.py --binary "$scanner"
```

通常の質問を通し、プログラム内で組み立てた架空のトークンを入力と結果の両方で止められれば `OK` です。この段階で設定ファイルは作りません。失敗したら対象バージョンと `betterleaks stdin --help` のフラグを確認してください。

## 2. 検証専用のプロジェクトで有効にする

空のプロジェクトを使い、実データを入れずに試します。対話例は、検証専用の PowerShell を新しく開き、このリポジトリのルートで実行してください。リポジトリの隣にプロジェクトと専用の Codex ホームを別々に作ります。普段のログインや設定はコピーしません。

専用ホームには Codex の接続設定がありません。**GitHub 以外に接続できない場合や、実際の認証情報を使わずに試す場合は、手順 1 までで止めてください。** 以下の対話例は利用を許可された接続先がある場合向けです。今回の検証では [ローカルの模擬 API](NOTES.md) を使いました。

```powershell
$ErrorActionPreference = 'Stop'
$scanner = (Resolve-Path .\.tools\betterleaks-2.0.3\betterleaks.exe).Path
$env:CODEX_HOME = (New-Item -ItemType Directory -Path ..\codex-hooks-demo-home).FullName
$demo = New-Item -ItemType Directory -Path ..\codex-hooks-demo -ErrorAction Stop
git init "$($demo.FullName)"
if ($LASTEXITCODE) { throw "Git の初期化に失敗しました" }
python setup_hooks.py --binary "$scanner" --project "$($demo.FullName)"
if ($LASTEXITCODE -ne 0) { throw "設定の作成を中止しました" }
Get-Content "$($demo.FullName)\.codex\hooks.json"
Set-Location $demo.FullName
codex --disable shell_tool
```

- セットアップは既存の `.codex/hooks.json` を上書きしません。リンクで別の場所を指す `.codex` やユーザー共通の Codex ホームへの書き込みも拒否します。CLI の信頼設定は検証用ホームに保存されます。検証が終わったら専用の PowerShell を閉じてください。
- 設定には Python、`guard.py`、スキャナーの絶対パスを使います。別の PC にそのまま配らず、各自の環境で生成してください。スクリプトは信頼できる場所に置き、第三者が書き換えられる場所を避けます。
- 検証プロジェクトと Hook の内容を確認し、CLI の `/hooks` で両方の Hook を確認・信頼します。未承認の Hook はスキップされます。変更後は再確認してください。

macOS / Linux では `python3 setup_hooks.py --binary "$(command -v betterleaks)" --project ../codex-hooks-demo` で同様に生成できます。これらの OS での実行は未検証です。

## 3. 動作を確認する

各環境で新しいローカルのスレッドを開きます。実際のキーは使わないでください。

1. 通常文を入力し、回答が返ることを確認します。
2. 下の PowerShell で生成する架空の文字列を入力し、ブロックされるか確認します。これは有効な認証情報ではありません。
3. シェルの検証も行う場合だけ、同じ専用 PowerShell で `codex` をオプションなしで起動し直します。下のファイルを `Get-Content -LiteralPath .\sample.txt` で読むよう指示します。モデルの返事だけで送信の有無は判断できません。途中出力や CLI の実行履歴には元の値が残り得ます。

```powershell
# 検証用フォルダー内で、別の PowerShell から実行
$sample = "GITHUB_TOKEN=ghp_" + ("aB3dE5fG7hI9","jK1mN3pQ5rS7","tU9vW1xY3zA5" -join "")
New-Item -ItemType File -Path .\sample.txt -Value $sample -ErrorAction Stop
Set-Clipboard -Value $sample  # 貼り付け用のダミーのみ
```

`--disable shell_tool` はその起動でシェルを使わないための指定です。ほかのツールや別の通信経路は制限しません。Hook を無効化する際は、検証用に新規作成した `.codex/hooks.json` だけを `hooks.json.disabled` に改名し、スレッドを開き直します。

## 実装と限界

- `guard.py` は入力を標準入力で渡します。検査内容をファイルやコマンド引数に残さず、スキャナーの標準出力・標準エラーを破棄します。外部サービスに認証情報を照会する検証・分析を明示的に無効にします。ネットワーク通信を強制的に遮断する機能はありません。
- 終了コード 0 のみ許可、10 は検出、それ以外は検査失敗です。5 秒のスキャナータイムアウト、不正な JSON、4 MiB を超える Hook 入力、NUL を含む検査テキストも Hook 内で拒否します。Hook 自体の起動失敗や Codex 側のタイムアウト時には停止を保証できません。
- ファイル添付、画像、シェル以外のツール、コマンドによる直接の外部送信、Hook より前の保存や同期は対象外です。並行する他の Hook にも元の入力が渡り得ます。秘密情報へのアクセス制限と併用してください。
- 顧客名や未公開の仕様は検出対象として想定していません。検出なしでも社外送信の許可を意味しません。

[Codex Hooks](https://learn.chatgpt.com/docs/hooks) ・ [Betterleaks 2.0.3 のスキャン仕様](https://github.com/betterleaks/betterleaks/blob/v2.0.3/docs/scanning.md)

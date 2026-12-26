<!-- =============================================================================
SYNWAVE-OS
Copyright (C) JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
GPL-3.0-or-later - see LICENSE
============================================================================= -->

<p align="center">
  <img src="images/SYNWAVE_BANNER.svg" alt="SYNWAVE-OS banner" width="100%">
</p>

# SYNWAVE-OS

<p align="center">
  <a href="README.md">English</a> |
  <a href="README_spa.md">Español</a> |
  <a href="README_deu.md">Deutsch</a> |
  <a href="README_fra.md">Français</a> |
  <a href="README_ita.md">Italiano</a> |
  <b>日本語</b> |
  <a href="README_zho.md">简体中文</a> |
  <a href="README_por.md">Português</a>
</p>

**演算モジュール用の Linux イメージ。サービス、更新、復旧を含みます。**

<p align="center">
  <img src="https://img.shields.io/badge/License-GPL%203.0--or--later-D90429.svg" alt="GPL-3.0-or-later">
  <img src="https://img.shields.io/badge/Language-Linux-5E656E.svg" alt="Language: Linux">
  <img src="https://img.shields.io/badge/Version-0.0.8-D90429.svg" alt="Version: 0.0.8">
  <img src="https://img.shields.io/badge/Maturity-scaffolding-0B0B0D.svg" alt="Maturity: scaffolding">
</p>

---

**現状の正直な説明:** このリポジトリは初期段階です。実装されているのは以下に挙げる内容だけで、SYNWAVE の実機で動かしたものもありません。

---

## 📋 概要

| | |
|---|---|
| バージョン | `0.0.8` |
| 成熟度 | 初期段階 |
| 技術構成 | Linux, systemd, Python |
| 対象 | 演算モジュール |
| ライセンス | GPL-3.0-or-later |
| テスト | 106 (`unittest`) |

## 📡 これは何か

演算モジュール用の Linux イメージ。サービス、更新、復旧を含みます。

SYNWAVE は、外部増幅器向けの小信号 RF 出力を持つデジタル FM（87-108 MHz）と DAB（174-230 MHz）の送信機・励振器のプロジェクトです。数値は設計目標であり、実測値ではありません。

## 🧩 アーキテクチャ

<p align="center">
  <img src="images/architecture.svg" alt="アーキテクチャ" width="100%">
</p>

他のリポジトリのサービスを組み込みます。ベースとなるディストリビューションは Debian です。

### 更新エージェント

インストーラー（`tools/install_cm5.py`）は SYNWAVE-SERVER の更新エージェント (`systemd/synwave-update.service`, `.path`, `config/update-agent.env`) を配置し、署名付きリリースをインストールできる状態にします。管理者が Studio で更新（アップロードまたは GitHub）を有効にするまで、サーバーは何も受け付けません。`manage_cm5.py updates off` はアップグレード後もエージェントのインストールを禁止し、`updates on` で元に戻します。実機では試していません。

### 演算モジュールへのインストール

`tools/install_cm5.py` は、SYNWAVE-SERVER と SYNWAVE-STUDIO の署名付きパッケージを、他のソフトウェアも動いていてよい Linux arm64 のマシンにインストールします。同じ場所に npm がある Node.js 22.13 以降と、openssl、Python 3、systemd が必要です。既定は `/usr/bin/node` です。システムの Node.js が古く、他のソフトウェアが使っている場合は、arm64 用の Node.js 22 を専用のフォルダー（例 `/opt/node22`）に展開し、`--node /opt/node22/bin/node` を指定します。インストールするユニットはそのプログラムを指し、システムの Node.js は変更されず、このオプションを付けないアップグレードでも維持されます。

```bash
python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits>          # plan only
sudo python3 tools/install_cm5.py --packages <folder> --public-host <name> --public-key <64 hex digits> --apply
```

- 書き込むのは `/opt/synwave`、`/etc/synwave`、`/var/lib/synwave-update` と `synwave-*` ユニットだけです。ユーザーは作成せず（各サービスは `DynamicUser` を使います）、ファイアウォールにも触れません。
- ポート：サーバーは `127.0.0.1:8470`、HTTPS の Studio は `8471`（`--https-port`）。同じマシンの他のソフトウェアが使うと分かっているポートは拒否します。
- `--start`（サーバー）または `--https`（サーバーと HTTPS）を指定しない限り何も起動しません。`--https-bind` でマシンのアドレスを指定するまで、HTTPS は自機でしか待ち受けません。
- アップグレードでは既存の設定と証明書を残します。`--https-bind` と `--https-port` を指定すると `web.env` のアドレスとポートを置き換えます。`--tls-cert` と `--tls-key` がない場合は自己署名証明書を作り、ブラウザーが警告を表示します。
- `SYNWAVE_DATA_DIR=/var/lib/synwave/data`（状態、ユーザー、その鍵）を設定します。初回インストールでは、マシン上で管理者トークンをランダムに作ります。`/etc/synwave/security.json` にはその SHA-256 を、`/etc/synwave/first-admin-token`（root のみ）にはトークンを保存し、画面には表示しません。そのトークンで Studio にサインインしてユーザーを作成し、ファイルを削除してください。セキュリティファイルは systemd がコピーをサーバーに渡します（`systemd/synwave-server.service.d/security.conf`）。
- `SYNWAVE_TRUST_PROXY=1` は `--https` の場合にだけ設定します。
- データを読むにはサインインが必要です。トークンなしでサーバーが応答するのは `/api/health` と `/api/info`（名前、バージョン、サービスの状態）だけです。
- 更新機能は無効のままです。

`tools/synwave_web.mjs`（ユニット `synwave-web.service`、設定 `config/web.env`）は、ビルドした Studio を HTTPS で配信し、`/api` と `/ws` をサーバーに中継します。プロキシはクライアントが送るアドレス情報を捨て、`X-Forwarded-For` を自分で設定します。サーバーは `SYNWAVE_TRUST_PROXY=1` の場合にのみこれを信用し、サインインの失敗をクライアントごとに数えます。このインストーラーは実機で実行していません。

## 🔧 現時点の内容

サーバーのサービスユニットと設定、更新エージェントのユニット（既定で無効）、演算モジュール用インストーラー、Studio 用の小さな HTTPS サーバーがあり、テスト付きです。いずれも実機では試していません。インストーラーはパッケージの検証、前のバージョンへの復帰、アンインストール、専用の Node.js の使用ができ、手順は GitHub Actions でリハーサルします（実機ではありません）。

ほかに、PCIe 経由の信号用 FPGA の Linux ドライバー（`tools/kernel/`。送信準備やミュート解除を行う呼び出しはありません）と、署名付き FPGA イメージを読み込むツール（`tools/fpga_load.py`。`--apply` がなければ計画を表示するだけです）があります。ドライバーは仮想マシン内の模擬（エミュレート）FPGA に対してのみ試し、arm64 向けにコンパイルしています。リポジトリのレジスタ値は架空の例です。演算モジュールでも FPGA でも試していません。

実機上では、パスワードや鍵を含まない読み取り専用の診断レポートを作成できます（`tools/diagnose_cm5.py`）。

更新エージェントは準備済みの状態でインストールされ、更新そのものは管理者が Studio で有効にするまでオフです。`manage_cm5.py updates off|on` で機器上での実行を禁止または許可できます。管理者は Studio からサーバーを再起動でき（インストール済みの機器ではオン、オフにできます）、RF アナライザーのサービスをオン・オフできます（新規インストールではオフです）。

演算モジュールを更新するコマンドは、最新リリースの署名付きパッケージからインストーラーを取り出し、実行前に検証します。

## 📊 プロジェクトの状況

| 項目 | 状態 |
|---|---|
| 構成、テスト、CI | 🟡 |
| 機能 | 🟡 |
| 実機での検証 | 🔴 |

🟡 着手済み、💡 予定、🔴 未実施。

## 📂 リポジトリ構成

```text
SYNWAVE-OS/
├── .github/
│       # ワークフローとテンプレート
├── config/
│       # 設定
├── docs/
│       # ドキュメントと図の元データ
├── images/
│       # バナー、アイコン、図
├── systemd/
│       # サービス定義
├── tests/
│       # テスト
├── tools/
│       # ツールと検証スクリプト
├── README.md, README_deu.md, README_fra.md, README_ita.md
│   README_jpn.md, README_por.md, README_spa.md, README_zho.md
│       # この文書の 8 言語版
├── CODE_OF_CONDUCT.md, CONTRIBUTING.md, SECURITY.md
│   SUPPORT.md
│       # 貢献、行動規範、セキュリティ、サポート
├── .gitattributes, .gitignore
│       # Git の設定
├── build-test.bat, build-test.sh, build.bat, build.sh
│   test.bat, test.sh
│       # ビルド・テスト・実行用スクリプト
├── CHANGELOG.md
│       # 変更履歴
├── LICENSE
│       # ライセンス本文
└── synwave.project.json
        # プロジェクトマニフェスト
```

<p align="center">
  <img src="images/repository-structure.svg" alt="リポジトリ構成" width="100%">
</p>

## 🚀 はじめに

リポジトリを検査してから、ビルドとテストを行います。ビルドは GitHub Actions でも実行されます。

```bash
python tools/synwave_ci_validate.py
python -m compileall -q tools tests
python -m unittest discover -s tests -v
```

## 🛡️ 安全

既定では何も送信しません。アームは設定とは別の操作で、独立したハードウェアの RF 禁止が最終決定権を持ちます。古い値や欠けた値は不明であり、正常とは扱いません。多くの国で送信には免許が必要です。

## 🔗 関連リポジトリ

**SYNWAVE** は独立したリポジトリで構成されています。それぞれに固有のバージョン、テスト、README があります。全体は次のとおりです。

* **[SYNWAVE-CORE](https://github.com/JuanenRac/SYNWAVE-CORE)** - SYNWAVE の共通モデル。他のリポジトリが土台にする契約と定義です。
* **[SYNWAVE-DOCS](https://github.com/JuanenRac/SYNWAVE-DOCS)** - SYNWAVE の公開ドキュメントと、ブランド画像と全リポジトリの README を生成するツールです。
* **[SYNWAVE-SERVER](https://github.com/JuanenRac/SYNWAVE-SERVER)** - SYNWAVE のサーバー。API、状態、オーケストレーションについてクライアントが接続する唯一の窓口です。
* **[SYNWAVE-STUDIO](https://github.com/JuanenRac/SYNWAVE-STUDIO)** - コンピューターから SYNWAVE を設定・操作する Web アプリケーションです。
* **[SYNWAVE-HMI](https://github.com/JuanenRac/SYNWAVE-HMI)** - ESP32-P4 タッチディスプレイ上の、装置のローカル操作卓です。
* **[SYNWAVE-ANDROID](https://github.com/JuanenRac/SYNWAVE-ANDROID)** - スマートフォンやタブレットから SYNWAVE を監視・操作する Android アプリです。
* **[SYNWAVE-IOS](https://github.com/JuanenRac/SYNWAVE-IOS)** - SYNWAVE を監視・操作する iPhone アプリです。Android 版を移植したものです。
* **[SYNWAVE-WATCH-ANDROID](https://github.com/JuanenRac/SYNWAVE-WATCH-ANDROID)** - 手首でアラートと簡単な状態を確認する Wear OS アプリです。
* **[SYNWAVE-MEDIA](https://github.com/JuanenRac/SYNWAVE-MEDIA)** - メディアの取り込み。符号化の前段となる入力、バッファ、リサンプリング、メタデータを担当します。
* **[SYNWAVE-ENCODER](https://github.com/JuanenRac/SYNWAVE-ENCODER)** - プロジェクトで独自開発する SYNWAVE の符号化エンジンです。
* **[SYNWAVE-MUX](https://github.com/JuanenRac/SYNWAVE-MUX)** - 放送方式ごとの多重化を担当します。対象は FM と DAB です。
* **[SYNWAVE-BROADCAST](https://github.com/JuanenRac/SYNWAVE-BROADCAST)** - 放送サービスの編成と調整。プロファイル、継続性、切り替えを扱います。
* **[SYNWAVE-CONTROL](https://github.com/JuanenRac/SYNWAVE-CONTROL)** - サービスとハードウェアの境界。抽象化、ドライバー、監視を担当します。
* **[SYNWAVE-FPGA](https://github.com/JuanenRac/SYNWAVE-FPGA)** - FPGA 設計。信号経路のリアルタイム部分とハードウェア保護を担当します。
* **[SYNWAVE-RF](https://github.com/JuanenRac/SYNWAVE-RF)** - RF 制御。プロファイル、送信許可、校正データ、テレメトリを扱います。
* **[SYNWAVE-RF-ANALYZER](https://github.com/JuanenRac/SYNWAVE-RF-ANALYZER)** - 出力信号から結合して取り出したサンプルの取得と測定を担当します。
* **[SYNWAVE-HARDWARE](https://github.com/JuanenRac/SYNWAVE-HARDWARE)** - キャリア基板の設計ファイル。変換器、クロック、小信号 RF、インターロックを含みます。
* **[SYNWAVE-PA](https://github.com/JuanenRac/SYNWAVE-PA)** - FM と DAB を分けた電力増幅段と、そのフィルター・冷却の設計です。
* **[SYNWAVE-POWER](https://github.com/JuanenRac/SYNWAVE-POWER)** - 電源、直流配電、保護、電源投入順序の設計です。
* **[SYNWAVE-FIRMWARE](https://github.com/JuanenRac/SYNWAVE-FIRMWARE)** - モジュール内のコントローラー用ファームウェアです。増幅段、電源、補助監視を対象とします。
* **SYNWAVE-OS** (このリポジトリ) - 演算モジュール用の Linux イメージ。サービス、更新、復旧を含みます。
* **[SYNWAVE-INFRA](https://github.com/JuanenRac/SYNWAVE-INFRA)** - 配布まわり。パッケージ化、署名、構成部品一覧、展開、切り戻しを担当します。
* **[SYNWAVE-TOOLS](https://github.com/JuanenRac/SYNWAVE-TOOLS)** - 開発ツール。検証、診断、ログ解析、実験室向けの補助を提供します。
* **[SYNWAVE-TEST](https://github.com/JuanenRac/SYNWAVE-TEST)** - エコシステム全体向けのシミュレーター、適合性テストベクトル、試験ベンチです。
* **[SYNWAVE-SDK](https://github.com/JuanenRac/SYNWAVE-SDK)** - SYNWAVE の公開 API を使うプログラム向けのクライアントライブラリです。
* **[SYNWAVE-UPDATER](https://github.com/JuanenRac/SYNWAVE-UPDATER)** - コンピューター上の SYNWAVE リポジトリを、コマンドラインまたは 8 言語のウィンドウから、1 プロジェクトずつ検出・インストール・更新します。

## 👤 作者

**JuanenRac (Electro Hobby 3D)** · electrohobby3d@gmail.com

## 📄 ライセンス

詳細は [LICENSE](LICENSE) (GPL-3.0-or-later).

# Caravelle BLE ZMK Firmware v0.4.0

2019年に発売された左右分割完全無線キーボード **Caravelle BLE** 向けの ZMK ファームウェアです。
純正のブートローダ環境（SoftDevice S132 v3.0.0）をそのまま活かし、**Bluetooth 経由のワイヤレス OTA (Over-The-Air) アップデート** に対応しています。

詳しい導入手順や仕様については、[README.md](https://github.com/ld50themetaler/zmk-caravelle-ble/blob/main/README.md) をご確認ください。

---

## 📦 配布ファイル（Assets）

| ファイル名 | 用途 |
| :--- | :--- |
| **`caravelle_left_central_ota.zip`** | **左手用（Central）BLE OTA アップデートパッケージ**（Nordic Secure DFU 署名済み） |
| **`caravelle_right_peripheral_ota.zip`** | **右手用（Peripheral）BLE OTA アップデートパッケージ**（Nordic Secure DFU 署名済み） |
| `caravelle_left_central.hex` / `.bin` | 左手用 ビルド成果物（`0x1F000` 配置用アプリ単体 ※単体での `mass_erase` 書き込み不可） |
| `caravelle_right_peripheral.hex` / `.bin` | 右手用 ビルド成果物（`0x1F000` 配置用アプリ単体 ※単体での `mass_erase` 書き込み不可） |

> [!IMPORTANT]
> **【過去の OTA 未対応版 ZMK を導入していた方へ】**
> 以前の OTA 未対応版（ST-Link で `mass_erase` して書き込む方式）を導入していた場合、基板から純正のソフトデバイスとブートローダが消去されています。
> 本リリースの `.bin` / `.hex` はブートローダ環境（`0x1F000` 開始）を前提としたアプリ単体ファイルのため、そのまま `0x0` 番地に書き込むと `double fault` となり起動しません。
> **必ず先に [README.md の復旧手順](https://github.com/ld50themetaler/zmk-caravelle-ble/blob/main/README.md#有線でのトラブル復旧--リカバリ-st-link-使用) で純正のソフトデバイスとブートローダを復旧してから、`_ota.zip` を用いて OTA アップデートを行ってください。**

---

## ✨ v0.4.0 の主な変更点（v0.3.0 から）

1. **ZMK 本体を最新 `main`（Zephyr 4.1）へ移行**
   - v0.3.0（Zephyr 3.5）から ZMK `main` / Zephyr `4.1.0+zmk-fixes` へ更新し、ボード定義を Zephyr 4.1 の HWMv2 形式へ移行しました。
   - Split Central の BLE コントローラ・ロックアップ修正を含む Zephyr 側の修正や、分割通信・マウスキー・ZMK Studio 周りの ZMK 側バグ修正を取り込んでいます。
   - 機能・キーマップ構成は v0.3.0 から変更ありません（ベースレイヤーは Qwerty デフォルト、Dvorak へは `USE_DVORAK_AS_DEFAULT` で切替可能）。
2. **ディープスリープの実機確認**
   - `CONFIG_ZMK_SLEEP=y`、アイドル 30 秒 → 15 分でディープスリープ、キー入力での復帰（左右とも `wakeup-source;`）を実機で確認しました。
   - 未接続アドバタイズ状態では 5 分でスリープします（一次電池向けバッテリー管理モジュール）。
3. **Prospector モジュールを v2.2.3 へ更新**
   - ステータスアドバタイズのセントラル側（LEFT）指定を明示しました。
4. **OTA 書き込みツールの改善**
   - `tools/ble_dfu_flash.py` に DfuTarg のスキャンリトライ、ページ CRC 検証とリトライ、再起動後の DFU モード離脱確認を追加しました。
5. **ZMK Studio 周りの不具合修正**
   - `&nordic_dfu` ビヘイビアに空のパラメータメタデータを公開し、ZMK Studio 上で割り当てできるようにしました。
   - `CONFIG_ZMK_KEYBOARD_NAME="Caravelle BLE"` を設定し、ZMK Studio のヘッダーメニューが表示されるようにしました。

### メモリ使用量（参考）
- 左手（Central）: Flash 約 74% / RAM 約 98%（nRF52832 の 64 KB SRAM に対して。静的割り当てのため実行時に増えることはありません）
- 右手（Peripheral）: Flash 約 53% / RAM 約 51%

---

## ⌨️ キーマップ構成

左右合計 48 キー（各手 24 キー）、5 レイヤー構成です。詳細なレイアウト図は [README.md](https://github.com/ld50themetaler/zmk-caravelle-ble/blob/main/README.md#キーマップ構成レイアウト図) をご覧ください。

- **Layer 0: Default**（Qwerty / Dvorak 切替可、`.` 長押しでマウスレイヤー）
- **Layer 1: Lower**（ファンクション・カーソル移動・IME 切替）
- **Layer 2: Raise**（数字・記号）
- **Layer 3: Adjust**（Bluetooth 切替・ワイヤレス DFU 突入 `&nordic_dfu`・ZMK Studio ロック解除）
- **Layer 4: Mouse**（カーソル移動・クリック・スクロール）

---

## 📲 ファームウェアの更新方法 (OTA)

### 方法 A: スマートフォンアプリからアップデート (公式アプリ推奨)

Nordic 公式アプリを使用すると、安定して OTA アップデートが行えます。

* **対応アプリ**: **nRF Connect for Mobile** または **nRF Device Firmware Update** (iOS / Android)
1. スマートフォンに本リリースの zip パッケージをダウンロードします。
2. キーボードを DFU モードにし（ADJUST レイヤーの `DFU` キー、または基板のタクトスイッチを押しながら電源 ON）、アプリからスキャンして `DfuTarg` に接続します。
3. DFU 画面で zip パッケージ（Distribution packet (ZIP)）を指定して転送を実行します。左右それぞれ行ってください。

### 方法 B: PC ブラウザからアップデート (Web Bluetooth) 【自己責任】

> [!WARNING]
> **【重要・自己責任について】**
> PC の Web ブラウザ経由での OTA アップデートは、Bluetooth アダプタの相性や OS 環境・ブラウザの通信切断等により転送失敗するリスクがあります。万が一起動不能（文鎮化）になった場合は、ST-Link 等の SWD ライタによる有線復旧が必要となります。必ず**自己責任**であることをご理解の上でご使用ください。

1. キーボードを DFU モードにします。デバイスが DFU 待機状態 (`DfuTarg`) になります。
2. Web Bluetooth 対応ブラウザ（Google Chrome / Microsoft Edge など）で **[Web Bluetooth DFU](https://thegecko.github.io/web-bluetooth-dfu/examples/web.html)** を開きます。
3. 「Connect」を押し、一覧から `DfuTarg` を選択して接続します。
4. 本リリースの Assets からダウンロードした zip（左手なら `caravelle_left_central_ota.zip`、右手なら `caravelle_right_peripheral_ota.zip`）を選択します。
5. 「Send」を押して転送を開始します（100% になるまで電源を切らずにお待ちください）。

---

## 🛠️ 有線リカバリについて
通常の使用や初回導入時には ST-Link は不要ですが、万が一の文鎮化やブートローダ復旧が必要な場合は、[README.md の有線復旧手順](https://github.com/ld50themetaler/zmk-caravelle-ble/blob/main/README.md#有線でのトラブル復旧--リカバリ-st-link-使用) をご参照ください。

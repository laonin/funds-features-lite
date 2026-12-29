# Proposal

## Why

目前專案已具備嚴謹的雙時間 Point-in-time（`[T-W, T)` 且 `available_at <= T`）因果計算、SQLite 快照與獨立 pandas 全量對賬核心，但資料表（`deposits` / `withdrawals`）、實體鍵（`account_id`）、數值欄位（正整數 `units`）與單一合成 Demo 流程皆寫死在引擎內，且缺乏 `pyproject.toml` 套件封裝、外部 CSV/JSONL 宣告式接入命令與跨作業系統（Windows / macOS / Linux）CI 驗證。將核心解耦為通用輕量級離線特徵與對賬套件，能讓任意業務領域（訂單、交易、登入、風控事件）直接透過 `pip install` 或單一 JSON 設定檔複用同一套因果回溯與品質稽核能力。

## What Changes

- **領域無關的宣告式 Schema 與特徵引擎**：新增 `DatasetSpec`、`TableSpec`、`ColumnSpec` 與 `FilterSpec`，支援任意事件表、自訂實體／事件 ID／雙時間欄位映射、精確型別欄位（有號 64 位元 `integer`、以 `Decimal` 精確縮放儲存的定點 `decimal`、文字 `text`）、擴充聚合（`count`、`sum`、`min`、`max`、`count_distinct`）、結構化參數綁定過濾條件（`eq`、`ne`、`in`，杜絕 SQL 注入）及可配置空窗口語義（`0` 或 `null`），並將資料集與特徵元資料持久化於 SQLite；預設 `FUNDS_DATASET` 與既有 Python API / Demo 保持 100% 向後相容。
- **標準 Python 打包與外部資料集 `build` CLI**：新增 PEP 621 `pyproject.toml`（`setuptools.build_meta`，內含 `quality.html` 套件資源與 `features-lite` 命令列入口，並保留零設定 `run.py` 啟動器），以及 `build --config <dataset.json> --out <dir>` 子命令以讀取外部 cohort 與 CSV/JSONL 事件檔完成入庫、物化與對賬報告；既有 `query`、`backfill`、`audit` 可直接讀取自訂資料庫內建元資料運作。
- **跨作業系統加固與三平台 × 四版本 CI 矩陣**：處理 Windows 檔案句柄關閉後替換、含空白或非 ASCII 路徑之唯讀 SQLite URI、非 UTF-8 終端輸出相容性，將 `.github/workflows/verify.yml` 擴充為涵蓋 Linux（Python 3.10–3.13）、Windows（Python 3.13）與 macOS（Python 3.12）的六作業矩陣，並同步更新三語說明文件（`README.md`、`README.ja.md`、`README.en.md`）。

## Capabilities

### New Capabilities

- `external-dataset-packaging`: 提供標準 PEP 621 Python 套件安裝、`features-lite` 命令列入口，以及透過宣告式 JSON 設定檔載入外部 CSV/JSONL 資料集完成建庫、快照物化與品質對賬的能力。

### Modified Capabilities

- `funds-features`: 擴充宣告式註冊表、因果物化、唯讀查詢、品質稽核與跨執行期相容性需求，支援自訂資料集表結構、精確定點數值、擴充聚合與過濾、可選空窗口 `null` 對賬語義，以及 Linux / Windows / macOS 跨平台一致性驗證，同時完整保留內建合成資金預設集與舊版呼叫介面。

## Impact

- 影響與新增檔案：`pyproject.toml`（新增）、`platform_lite/__init__.py`、`platform_lite/definitions.py`、`platform_lite/store.py`、`platform_lite/quality.py`、`platform_lite/ingest.py`（新增外部設定與 CSV/JSONL 載入模組）、`platform_lite/cli.py`、`run.py`、`tests/test_features.py`、`.github/workflows/verify.yml`、`README.md`、`README.ja.md`、`README.en.md`。
- 依賴邊界：不新增任何第三方執行期依賴（維持僅依賴 `pandas`、`numpy` 與 Python 3.10–3.13 標準庫 `sqlite3`、`decimal`、`json`、`csv`）。
- 相容性保證：`python run.py` 預設輸出（100 個合成帳號、25 個快照、15,000 個特徵值、`mismatches=0`）與既有 `initialize(db, accounts, frames, features)`、`materialize`、`lookup`、`audit` 呼叫簽章完全不變。

# Tasks

## 1. 通用資料集 Schema 與擴充特徵引擎核心

- [x] 1.1 在 `platform_lite/definitions.py` 新增 `ColumnSpec`（`integer` / 定點 `decimal` / `text` 與範圍校驗）、`TableSpec`、`DatasetSpec`（含預設 `FUNDS_DATASET`）與 `FilterSpec`（`eq` / `ne` / `in`），並擴充 `Feature` 支援 `count`、`sum`、`min`、`max`、`count_distinct`、keyword-only `measure` / `filters` / `empty_value`（`0` 或 `None`）；同步在 `tests/test_features.py` 新增識別字白名單、惡意名稱拒絕、定點 `Decimal` 轉換（拒絕 `float` 與超位小數）及舊版 `Feature` 預設相容測試，執行 `python run.py test` 驗證通過。
- [x] 1.2 擴充 `platform_lite/store.py` 支援接收可選 `dataset: DatasetSpec = FUNDS_DATASET`、持久化 `dataset_meta` 與完整 `definitions` 元資料、在 `LEFT JOIN ... ON` 內以參數綁定執行結構化過濾、支援 `empty_value=None` 的可空 `min`/`max` 查詢，以及攔截 64 位元 `SUM` 溢位（拋出 `OverflowError`）；同步更新 `platform_lite/quality.py` 以獨立 Python 整數／物件參考聚合支援自訂表、過濾、5 種聚合與可空特徵 `None == None` 對賬（非空特徵遇 `NULL` 仍報錯），在 `tests/test_features.py` 補齊自訂領域表、過濾空窗口、可空 `min`/`max`、`count_distinct`、64 位元溢位與既有 15,000 值 Demo 相容測試，執行 `python run.py test` 與 `python run.py` 驗證全部通過且 `mismatches=0`。

## 2. 標準 Python 套件打包與外部資料集 `build` CLI

- [x] 2.1 新增 PEP 621 `pyproject.toml`（`setuptools.build_meta`、`requires-python = ">=3.10"`、同步 PEP 508 `pandas`/`numpy` 依賴、包含 `platform_lite/quality.html` 套件資源與 `features-lite = "platform_lite.cli:main"` 入口）並在 `platform_lite/__init__.py` 匯出核心公開 API（`ColumnSpec`、`TableSpec`、`DatasetSpec`、`FUNDS_DATASET`、`FilterSpec`、`Feature`、`FEATURES`、`initialize`、`materialize`、`lookup`、`reader`、`audit`、`write_report`）；在臨時虛擬環境或子進程測試驗證套件匯入、HTML 模板載入與 `python run.py test` 通過。
- [x] 2.2 新增 `platform_lite/ingest.py` 解析 UTF-8 JSON 資料集設定檔與外部 CSV / JSONL 檔案（相對設定檔目錄解析路徑、CSV 以字串讀取保留前導零後再依 `ColumnSpec` 嚴格轉型），並在 `platform_lite/cli.py` 新增 `build --config <file> [--out out]` 子命令（原子發佈 SQLite 與報告，且後續 `query`、`backfill`、`audit` 無需重傳 `--config` 即可運作；錯誤輸入以結束碼 `2` 退出且不覆寫 `--out`）；在 `tests/test_features.py` 新增外部 CSV/JSONL `build` → `query` → `backfill` → `audit` 端到端測試與錯誤回滾測試，並同步更新三語說明文件（`README.md`、`README.ja.md`、`README.en.md`）補充 `pip install .`、`features-lite` 與自訂 JSON 資料集用法，執行 `python run.py test` 與 `git diff --check` 驗證通過。

## 3. 跨作業系統相容性加固與三系統 × 四版本 CI 矩陣

- [x] 3.1 加固 `platform_lite/cli.py` 與 `platform_lite/store.py` 的跨平台行為：確保所有 SQLite 讀寫連線在 `Path.replace` 前完整關閉、維持預設 rollback journal 模式避免鎖檔殘留，並加固 CLI 標準輸出在非 UTF-8 終端編碼（如 `cp950`/`cp1252`）下輸出非 ASCII 識別字或路徑時不拋出 `UnicodeEncodeError`；在 `tests/test_features.py` 新增重複覆寫發佈、含空白與非 ASCII 字元路徑之唯讀 `reader()` 查詢，以及受限編碼子進程輸出測試，執行 `python run.py test` 驗證通過。
- [x] 3.2 更新 `.github/workflows/verify.yml` 為 6 作業跨平台矩陣（`fail-fast: false`：`ubuntu-latest` × Python `3.10`/`3.11`/`3.12`/`3.13`、`windows-latest` × Python `3.13`、`macos-15-intel` × Python `3.12`），涵蓋 `run.py` 無預裝依賴引導、`pip install .` 與 `features-lite` 命令列執行、外部資料集 `build` 驗證及預設 Demo 不變量（100 帳號、25 快照、15,000 值、`mismatches=0`），執行 `openspec validate --all --strict`、`git diff --check`、`python run.py test` 與 `python run.py` 驗證本地全數通過。
- [x] 3.3 提交並推送變更至遠端分支，觸發 GitHub Actions `Verify synthetic feature store` 工作流，確認 Linux（3.10–3.13）、Windows（3.13）與 macOS（3.12）共 6 個矩陣作業全綠通過。

## Workflow follow-up

- 待 6 作業跨平台 CI 全綠且完成審查後，執行 OpenSpec 歸檔將 `generalize-feature-platform` 同步至 `openspec/specs/`。

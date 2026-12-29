# Design

## Context

見 `proposal.md` 的背景說明。現有程式庫（`platform_lite/definitions.py`、`store.py`、`quality.py`、`cli.py`）耦合了固定的兩張表名 `("deposits", "withdrawals")`、單一正整數欄位 `units`（上限 `10^12`）與僅面向內建合成資料的 CLI；此外缺少標準 `pyproject.toml` 打包配置，且 CI 僅於 `ubuntu-latest` 跑 Python 3.10–3.13。經與本機 Codex CLI 進行唯讀架構聯合審查，本設計在不引入任何新第三方執行期依賴、且不改變既有 `python run.py` Demo 輸出與公開函數簽章的前提下，將核心解耦為通用輕量級 Point-in-Time 特徵與對賬引擎。

## Goals / Non-Goals

**Goals:**
- 將資料集結構（`DatasetSpec` / `TableSpec` / `ColumnSpec`）與特徵定義（`Feature` / `FilterSpec`）完全宣告化並持久化至 SQLite，使 `query`、`backfill`、`audit` 可直接由資料庫自描述元資料運作。
- 透過有號 64 位元整數與 `Decimal` 定點縮放儲存（拒絕 IEEE-754 `float` 輸入與 64 位元溢位），保證 SQLite 快照聚合與獨立 pandas 參考對賬在任意領域資料上維持零浮點誤差。
- 提供 PEP 621 `pyproject.toml`（`features-lite` CLI + `platform_lite` 匯入）與 `build --config <json> --out <dir>` 外部 CSV/JSONL 建庫命令，同時保留 `run.py` 零設定引導啟動器。
- 在 Linux、Windows、macOS 與 Python 3.10–3.13 矩陣上自動驗證套件安裝、啟動器引導、外部資料建庫與既有 15,000 值合成 Demo。

**Non-Goals:**
- 不引入任意原始 SQL 字串表達式或自訂 UDF（所有過濾皆透過結構化白名單運算子與參數綁定執行）。
- 不新增 PyYAML / PyArrow / SQLAlchemy 等額外必選第三方依賴（維持純 `pandas` + `numpy` + Python 標準庫）。
- 不涵蓋線上串流分散式執行引擎（Flink 維持設計文件說明）。

## Decisions

1. **宣告式資料集模型與 SQLite 內部規範化映射**
   - **結構定義（`platform_lite/definitions.py`）**：
     - `ColumnSpec(name, kind="integer", scale=0, min_value=None, max_value=None)`：
       - `kind` 支援 `"integer"`（有號 64 位元整數，排除 `bool`）、`"decimal"`（`0 <= scale <= 9`，僅接受字串、`Decimal` 或 `int`，以 `Decimal` 精確乘上 `10**scale` 轉為有號 64 位元整數；若含多餘小數位或傳入 `float` 立即拒絕）、`"text"`（非空字串）。
     - `TableSpec(name, columns=..., entity_column="account_id", event_id_column="event_id", event_time_column="event_time", available_at_column="available_at")`：
       - 所有表名與內部欄位識別字強制匹配 `^[a-z][a-z0-9_]*$`，並禁止與內部保留核心欄位（`event_id`、`account_id`、`event_us`、`known_us`）衝突（外部來源檔欄位名可自由映射到上述核心欄位）。
     - `DatasetSpec(tables, entity_key="account_id")`：預設實例 `FUNDS_DATASET` 定義 `deposits` 與 `withdrawals`（各含 `ColumnSpec("units", kind="integer", min_value=1, max_value=10**12)`），使未傳入 `dataset` 的既有呼叫與 `ValidationTest.test_rejected_input` 行為 100% 不變。
   - **SQLite 儲存策略（`platform_lite/store.py`）**：
     - 各事件表在 SQLite 內部固定保留規範主鍵與索引欄位 `event_id TEXT PRIMARY KEY`、`account_id TEXT REFERENCES accounts`、`event_us INTEGER`、`known_us INTEGER CHECK(known_us >= event_us)`，其後附加該表宣告的各個 `ColumnSpec` 欄位（`INTEGER` 或 `TEXT`）。這既允許外部資料集將 `order_id`、`customer_id`、`occurred_at` 映射入庫，又讓既有測試直接對 `withdrawals` 執行 SQL 更新（如 `test_future_and_late_perturbation`）完全相容。
     - 新增元資料表 `dataset_meta`（儲存序列化後的 `DatasetSpec` JSON）並擴充 `definitions` 表欄位（新增 `measure`、`filters_json`、`empty_value`、`scale`），確保 `registry(db)`、`lookup(..., exact=True)`、`materialize` 與 `audit` 均可從單一 `.sqlite3` 檔案完整還原所有規則。

2. **擴充聚合、防注入結構化過濾與空窗口／溢位語義**
   - **聚合與空窗口（`Feature`）**：
     - 在既有位置參數 `(name, table, window_s, agg, version=1)` 之後新增 keyword-only 參數：`*, measure=None, filters=(), empty_value=0`。
     - 支援 `agg`：`count`（計算匹配事件數，`measure` 可省略）、`sum`、`min`、`max`、`count_distinct`（可作用於 `integer`、`decimal` 或 `text` 欄位）。舊版呼叫未指定 `measure` 且目標表含 `units` 時自動預設 `measure="units"`。
     - `empty_value`：`count`、`count_distinct`、`sum` 固定為 `0`；`min` 與 `max` 預設為 `0`（維持舊版 Demo 與 `test_empty_and_unavailable` 完全相容），並允許顯式設為 `None`（代表空窗口輸出 SQL `NULL` / JSON `null`）。
   - **防注入過濾（`FilterSpec(column, op, value)`）**：
     - 僅允許 `op` 為 `"eq"`、`"ne"`、`"in"`（非空 tuple/list），欄位必須存在於所屬 `TableSpec.columns` 且值通過該 `ColumnSpec` 型別轉換。
     - SQL 生成時，所有過濾條件必須放在 `LEFT JOIN "<table>" e ON ... AND e."<col>" = :f0` 子句內（**絕不可放在外層 `WHERE`**，否則無匹配事件的實體列會被過濾掉），且所有過濾值一律透過 SQLite 參數綁定傳遞。
   - **64 位元溢位與精確對賬（`store.py` & `quality.py`）**：
     - 入庫時檢查所有整數／縮放後定點數落於 `[-2**63, 2**63 - 1]`。
     - SQLite 的 `SUM()` 在超過有號 64 位元上限時會拋出 `OverflowError` 或轉型；在 `store.py` 與獨立 `quality.py`（以 Python 原生任意精度 `int` 計算參考和並檢查區間）統一檢查有號 64 位元範圍，超界時拋出 `OverflowError`。
     - `lookup()` 與 `audit()` 讀取特徵的 `empty_value` 定義：唯有當特徵顯式允許 `empty_value is None` 時，儲存值與預期值同為 `None` 才視為合法一致（且 PSI 自動忽略 `None`）；對於非空特徵（`empty_value=0`），任何 `NULL` 仍照常判定為異常（`lookup` 拋出 `ValueError("incomplete snapshot; run audit")`，`audit` 標記 `reason="null"`）。
     - 若特徵所屬欄位為 `decimal`（`scale > 0`），SQLite `snapshots.value` 內部仍存精確縮放整數以供整數級對賬，並在 `lookup()` 額外附帶或支援格式化／元資料（注意：既有 `scale == 0` 特徵在 `lookup()["features"]` 中維持輸出純 `int` 或 `None`，對 `scale > 0` 特徵則在 `lookup()` 額外提供 `scales: {feature_key: scale}` 或十進位字串表示，設計上規定 `snapshots.value` 存縮放整數、`lookup()` 的 `features` 維持精確數值且當存在 `scale > 0` 特徵時附上 `"scales"` 字典，避免浮點誤差且不影響既有輸出結構）。

3. **PEP 621 打包與宣告式外部資料集 `build` CLI**
   - **`pyproject.toml`**：採用 `setuptools.build_meta`，宣告 `name = "funds-features-lite"`、`requires-python = ">=3.10"`、與 `requirements.txt` 同步的 PEP 508 `pandas`/`numpy` 依賴、`[project.scripts] features-lite = "platform_lite.cli:main"`，並透過 `[tool.setuptools.package-data] platform_lite = ["quality.html"]` 確保安裝後離線 HTML 報告模板可用。保留 `run.py` 供未預先安裝套件的使用者一鍵引導。
   - **`platform_lite/ingest.py` 與 `cli.py build`**：
     - 新增 `build --config <path.json> [--out out]`。所有相對檔案路徑均相對於設定檔所在目錄解析。
     - 支援 `cohort`（內聯字串陣列 `["C1", "C2"]` 或 `{"path": "entities.csv"|"entities.jsonl", "column": "customer_id"}`）與 CSV / JSONL 事件表；讀取 CSV 時強制以 `dtype=str, keep_default_na=False` 載入後再依 `ColumnSpec` 做嚴格型別解析，防止 `"00123"` 前導零遺失或數值被自動轉成 `float64`。
     - 與 `demo` 共用同一套臨時目錄建置 → 關閉所有 SQLite 連線 → 替換發佈至 `--out` → 輸出對賬摘要流程；任何契約或設定錯誤皆以結束碼 `2` 退出且不污染既有 `--out`。

4. **跨作業系統相容性與六作業 CI 矩陣**
   - **Windows / macOS / Linux 細節加固**：
     - 在 `TemporaryDirectory(dir=directory)` 內確保所有 `sqlite3.Connection`（寫入與唯讀稽核）完全 `close()` 後才呼叫 `file.replace(...)`，並維持預設 rollback journal 模式（不啟用 WAL，避免殘留 `-wal`/`-shm` 鎖檔阻礙 Windows 替換）。
     - CLI 標準輸出遇到非 UTF-8 主控台編碼（如 Windows `cp950`/`cp1252`）時，確保 JSON 與訊息不會因非 ASCII 實體 ID 或路徑拋出 `UnicodeEncodeError`。
   - **CI 矩陣（`.github/workflows/verify.yml`）**：
     - 採用 6 個 `matrix.include` 作業（`fail-fast: false`）：
       - `ubuntu-latest` × Python `3.10`、`3.11`、`3.12`、`3.13`
       - `windows-latest` × Python `3.13`
       - `macos-15-intel` × Python `3.12`（避開 GitHub 託管 `macos-latest` arm64 佇列容量瓶頸）
     - 涵蓋所有 4 個 Python 次版本與 3 大作業系統：驗證 `run.py` 無預裝依賴引導（含 Ubuntu 與 Windows `Scripts/python.exe`）、`pip install --no-build-isolation .`（或標準 `pip install .`）套件安裝、`features-lite` 命令列執行、外部 JSON+CSV/JSONL `build` 流程，以及既有 100 帳號 / 25 快照 / 15,000 值 / `mismatches=0` 驗收不變量。

## Risks / Trade-offs

- **[Risk] 自訂表名或過濾欄位引入 SQL 拼接注入風險** → 所有識別字皆須通過嚴格正則 `^[a-z][a-z0-9_]*$` 與已註冊 `DatasetSpec` 白名單雙重檢查並加雙引號，所有過濾值一律使用 SQLite 參數綁定（`?` / `:param`），並以惡意識別字與注入字串單元測試驗證拒絕。
- **[Risk] 定點小數（`decimal`）若轉為 Python `float` 會在 SQLite 與 pandas 對賬時產生尾數誤差** → 全鏈路禁止 `float`，輸入以 `Decimal` 嚴格校驗小數位並轉為縮放整數（scaled `int64`）儲存與聚合，確保 SQLite 與 pandas 參考實現維持 100% 精確整數比對。
- **[Risk] 三系統 × 四版本全笛卡兒積（12 作業）會拖慢 GitHub Actions 並消耗過多 macOS/Windows runner 配額** → 採用 6 作業正交覆蓋矩陣（Ubuntu 跑滿 3.10–3.13，Windows 跑 3.13，macOS 跑 3.12），在 ~1–2 分鐘內同時覆蓋全部 Python 次版本與作業系統差異。

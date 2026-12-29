# Design

## Context

見 `proposal.md` 的背景說明。現有程式庫以 `run.py` 作為單命令啟動器，當環境缺少相容依賴時會在 `.venv` 自動建立虛擬環境並安裝 `requirements.txt`；CI（`.github/workflows/verify.yml`）目前僅於 Ubuntu 執行單一 Python 3.12 作業。經與本機 Codex CLI 獨立唯讀審計交叉核對，跨 Python 3.10–3.13 存在四處需要收斂的差異點：依賴套件於 Python 3.13 的最低可用 wheel 版本、單一 `.venv` 跨次版本混用直譯器、Python 3.11+ 放寬 `datetime.fromisoformat` 輸入格式導致 3.10 與 3.11–3.13 驗證不一致，以及品質報告與測試在跨版本／跨語系環境下的型別與編碼細節。

## Goals / Non-Goals

**Goals:**
- 在不改變任何特徵定義與 Point-in-time 語義（見 `specs/funds-features/spec.md`）的前提下，讓 Python 3.10、3.11、3.12、3.13 在「預裝依賴」與「啟動器自動建立 `.venv`」兩種路徑皆通過測試與對賬。
- 透過 GitHub Actions 四版本矩陣自動驗證單元測試、Demo 產出指標與唯讀查詢／稽核命令。

**Non-Goals:**
- 不支援 Python 2 或早於 3.10 的 Python 3 版本。
- 不要求不同 Python 次版本的 `random` 合成事件明細 CSV 位元組完全一致；驗收不變量為固定 cohort（100 帳號）、25 個快照時點、15,000 個特徵值與 `mismatches=0`。

## Decisions

1. **依賴版本邊界（Environment Markers + 保留既有相容上限）**
   - **決策**：在 `requirements.txt` 使用 PEP 508 環境標記：
     - `python_version < "3.13"`：`pandas>=2.2,<4`、`numpy>=1.26,<3`
     - `python_version >= "3.13"`：`pandas>=2.2.3,<4`、`numpy>=2.1,<3`
     並在 `run.py` 以三段版本號 `(major, minor, patch)` 同步執行相同下限與上限檢查。
   - **替代方案評估**：Codex 建議保守將上限收緊至 `pandas<3`、`numpy<2.3`。經實測本機 Python 3.12 + `pandas 3.0.3` + `numpy 2.4.6` 全量通過對賬與測試，且收緊至 `<3` 會導致已安裝 pandas 3.x 的離線環境被迫重新下載建置 `.venv`，亦違背 Issue #1「僅在解析失敗時按版本調整邊界」的最小變更原則；因此在保留 `<4` / `<3` 上限的同時，針對 Python 3.13 精確抬升最低可用 wheel 下限（`pandas>=2.2.3`、`numpy>=2.1`），而 `pip` 在 Python 3.10 會自動解析至該版本最後支援的 `pandas 2.3.x` 與 `numpy 2.2.x`。

2. **啟動器虛擬環境按 Python 次版本隔離**
   - **決策**：將 `run.py` 的自動引導環境路徑設為 `.venv/py<major><minor>`（例如 `.venv/py310`、`.venv/py313`），並以專屬環境變數標記當前已引導的直譯器路徑防止遞迴。
   - **理由**：`.gitignore` 已忽略整個 `.venv/` 目錄，子目錄隔離無需改動 Git 忽略規則，且能徹底避免在同一工作目錄切換不同 Python 版本執行 `run.py` 時誤用舊版直譯器。

3. **跨版本標準庫與型別一致性收斂**
   - **ISO 8601 時間解析**：Python 3.11+ 的 `datetime.fromisoformat` 新增支援緊湊格式（`YYYYMMDD`）與週次格式（`YYYY-Www`），而 Python 3.10 會拋出 `ValueError`。在 `platform_lite/store.py` 的 `micros()` 先以正則表達式限制標準擴充格式 `YYYY-MM-DD[T ]HH:MM:SS(.ffffff)?(Z|[+-]HH:MM(:SS)?)`，確保 3.10–3.13 接受與拒絕的時間字串集合完全一致。
   - **JSON 序列化與檔案編碼防禦**：在 `platform_lite/quality.py` 將非空 `row.value` 顯式轉為 `int(row.value)`（與 `expected` 對齊，避免不同 pandas/NumPy 版本回傳 `numpy.int64` 導致 `json.dumps` 失敗）；在 `tests/test_features.py` 補上 `read_text(encoding="utf-8")` 並明確斷言 `100` 個帳號與 `25` 個快照時點。

4. **GitHub Actions CI 四版本矩陣設計**
   - **決策**：維持 `pull_request` 與 `workflow_dispatch` 觸發及 `permissions: contents: read` 最小權限，加入 `strategy.fail-fast: false` 與 `matrix.python-version: ['3.10', '3.11', '3.12', '3.13']`，設定 `cache-dependency-path: requirements.txt`。每個矩陣作業依序驗證：(a) 預裝 `requirements.txt` 後執行 `python run.py test`、一鍵 `python run.py`、`query --exact`、`audit` 及產物計數檢查；(b) 在未安裝第三方套件的臨時隔離環境測試 `run.py` 自動引導邏輯（或以單元測試覆蓋啟動器版本判定與子目錄路徑）。

## Risks / Trade-offs

- **[Risk] 上游 `pandas 3.x` 或 `numpy 2.x` 新小版本在不同 Python 次版本間的套件解析變化** → 以 CI 四版本矩陣（`fail-fast: false`）在每次 PR 與手動觸發時獨立安裝並執行完整 15,000 值對賬，一旦任一版本出現相容性退化即可立即定位。
- **[Risk] 啟動器改用 `.venv/py<major><minor>` 後，舊有根層 `.venv` 殘留佔用磁碟** → 僅影響本機未追蹤目錄（`.venv/` 已在 `.gitignore`），不影響執行正確性，亦可在清理時直接刪除 `.venv/`。

# Proposal

## Why

目前原型僅宣告支援 Python 3.10+ 並只於 Python 3.12 單一環境測試，尚未驗證 Python 3.10–3.13 跨版本的套件解析、啟動器隔離與標準庫行為一致性（例如 Python 3.13 需 `pandas>=2.2.3` 與 `numpy>=2.1` 才具備可用 wheel，且單一 `.venv` 在切換不同 Python 次版本時會誤用舊直譯器）。建立涵蓋 Python 3.10–3.13 的相容性規範與 CI 矩陣，可確保多版本執行結果與對賬口徑完全一致（Python 2 已於 2020 年 EOL 且 pandas 早已移除支援，明確排除於範圍外）。

## What Changes

- 新增跨版本依賴邊界與啟動器檢查：針對 Python 3.10–3.12 與 Python 3.13 分別約束相容的 `pandas` / `numpy` 最低版本，並將啟動器虛擬環境按 Python `major.minor` 隔離（`.venv/py<major><minor>`），避免切換 Python 版本時誤用其他版本的直譯器。
- 統一跨版本執行期與邊界行為：在 `platform_lite/store.py` 明確校驗擴充格式 ISO 8601 時間字串（消除 Python 3.10 與 3.11+ `datetime.fromisoformat` 接受語法差異），在 `platform_lite/quality.py` 將差異樣本 `stored` 正規化為原生 `int` 以確保跨 pandas/NumPy 版本的 JSON 序列化穩定，並在 `tests/test_features.py` 顯式指定 UTF-8 讀取編碼與完整驗收計數斷言。
- 擴充 GitHub Actions CI（`.github/workflows/verify.yml`）為 Python `3.10`、`3.11`、`3.12`、`3.13` 四版本矩陣（`fail-fast: false`），同時驗證無預裝依賴時的自動引導與預裝依賴執行路徑，以及單元測試與一鍵 Demo 對賬指標。
- 同步更新三語說明文件（`README.md`、`README.ja.md`、`README.en.md`）中的已驗證 Python 版本範圍（3.10–3.13）。

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `funds-features`: 新增支援 Python 3.10–3.13 執行期相容性、按版本隔離啟動器與多版本一致性驗證需求（不改變既有 Point-in-time 因果計算語義或特徵定義）。

## Impact

- 影響檔案：`run.py`、`requirements.txt`、`platform_lite/store.py`、`platform_lite/quality.py`、`tests/test_features.py`、`.github/workflows/verify.yml`、`README.md`、`README.ja.md`、`README.en.md`。
- 不變保證：特徵定義集、Point-in-time `[T-W, T)` 且 `known_us <= T` 語義、SQLite schema，以及預設 Demo 驗收產出（100 個合成帳號、25 個快照時點、15,000 個特徵值、`mismatches=0`）均保持不變。

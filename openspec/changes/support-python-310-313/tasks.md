# Tasks

## 1. 跨版本依賴邊界與啟動器隔離

- [x] 1.1 更新 `requirements.txt` 加入 Python `<3.13` 與 `>=3.13` 的 `pandas` / `numpy` 環境標記，並修改 `run.py` 實作三段版本號判定與 `.venv/py<major><minor>` 次版本虛擬環境隔離，透過新增啟動器單元測試驗證 3.10–3.13 版本邊界與虛擬環境路徑隔離行為。
- [x] 1.2 更新三語說明文件（`README.md`、`README.ja.md`、`README.en.md`）中的已驗證 Python 版本範圍（Python 3.10–3.13），並以 `git diff --check` 確認格式與語意一致。

## 2. 跨版本標準庫與品質報告相容性收斂

- [x] 2.1 在 `platform_lite/store.py` 明確校驗擴充格式 ISO 8601 時間字串（統一 Python 3.10 與 3.11–3.13 的輸入接受邊界），並在 `platform_lite/quality.py` 將差異樣本 `stored` 正規化為原生 `int`，同步在 `tests/test_features.py` 補齊緊湊／週次時間格式拒絕測試、UTF-8 讀取編碼及 100 帳號／25 快照／15,000 特徵值／0 差異斷言，執行 `python run.py test` 驗證全部通過。

## 3. CI 四版本矩陣與多版本整合驗證

- [x] 3.1 更新 `.github/workflows/verify.yml` 為 Python `3.10`、`3.11`、`3.12`、`3.13` 矩陣（`fail-fast: false`，涵蓋啟動器引導、單元測試、一鍵 Demo、精確查詢與稽核驗收），並在本機多版本 Python（3.10–3.13）實跑 `run.py test` 與 `run.py` 驗證產出不變（100 帳號、25 快照、15,000 值、`mismatches=0`）。
- [ ] 3.2 推送變更並觸發 GitHub Actions `Verify synthetic feature store` 工作流，確認 3.10、3.11、3.12、3.13 四個矩陣作業全綠通過。

## Workflow follow-up

- 待四版本 CI 全綠且審查通過後，使用 OpenSpec 歸檔 `support-python-310-313` 並同步至 `openspec/specs/funds-features/spec.md`，最後關閉 GitHub Issue #1。

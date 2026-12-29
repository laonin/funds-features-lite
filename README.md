# Funds Features Lite

**繁體中文** | [日本語](README.ja.md) | [English](README.en.md)

用 Python、pandas、NumPy 和 SQLite 模擬加密貨幣資金安全特徵。適合驗證回溯語義、資料品質和批次／線上口徑。沒有交易所連線、憑證、鏈上地址或實際幣種。所有 SIM 帳號、事件、時間和整數單位均為虛構，無法兌換成貨幣。

## 一條命令

解壓或 clone 後進入專案根目錄，使用 Python 3.10–3.13（CI 矩陣已驗證 3.10、3.11、3.12、3.13）。

```bash
python run.py
```

Linux 若只有 python3，可改用 `python3 run.py`。已有相容 pandas 和 NumPy 時離線執行。缺少依賴時啟動器會以標準庫 venv 在專案建立按次版本隔離的 `.venv/py<major><minor>`，透過 pip 安裝 requirements.txt，首次安裝需要可用的套件來源及 venv 模組。建議在專案專用環境執行。

預設種子 73，100 個事先已知的虛構帳號。前 24 小時為預熱期，接下來每 2 小時物化一次，包含首尾共 25 個時點。6 個特徵共 15,000 個值。預期對賬 PASS，因生成器刻意模擬提現突增，漂移提醒可以同時存在。沒有自動風控決策。

| 輸出 | 用途 |
| --- | --- |
| out/deposits.csv、out/withdrawals.csv | 生成器輸出的兩張合成事件表 |
| out/features.sqlite3 | 事件、已知帳號、定義、時點和快照 |
| out/quality.html | 可在瀏覽器離線打開的報告 |
| out/quality.json | 逐特徵指標、分箱、差異樣本及驗收狀態 |

重跑 demo 會重建相同檔名的產物。可用 `python run.py demo --seed 19 --out out/experiment` 隔離實驗，其餘資料命令也支援相同的 `--out`。

## 安裝與外部資料集

在 Python 3.10+ 環境執行 `pip install .` 後，可用 `features-lite demo`、`features-lite build --config dataset.json --out custom-out`、`features-lite query <實體ID> <UTC時間> --out custom-out`、`features-lite backfill <UTC時間> --out custom-out` 和 `features-lite audit --out custom-out`。未安裝套件時也可用 `python run.py build`。資料檔相對路徑以設定檔所在目錄為基準。建庫成功後，查詢、回填與稽核直接讀取 SQLite 內的資料集及特徵定義。

`dataset.json` 範例（`orders.csv` 的欄名為 `order_id,customer_id,occurred_at,visible_at,amount`）：

```json
{
  "entity_key": "customer_id",
  "cohort": ["001", "002"],
  "tables": [{
    "name": "orders", "path": "orders.csv",
    "event_id_column": "order_id", "entity_column": "customer_id",
    "event_time_column": "occurred_at", "available_at_column": "visible_at",
    "columns": [{"name": "amount", "kind": "decimal", "scale": 2}]
  }],
  "features": [{"name": "order_total", "table": "orders", "window_s": 3600,
                "agg": "sum", "measure": "amount"}],
  "cutoffs": ["2026-01-02T00:00:00Z"]
}
```

`cohort` 亦可為 `{"path":"entities.csv","column":"customer_id"}`；事件檔支援 CSV 與 JSONL。數值欄位依宣告嚴格解析，定點數使用字串與精確整數縮放儲存；文字 ID 保留前導零。支援 `count`、`sum`、`min`、`max`、`count_distinct`，以及 `filters` 中的 `eq`、`ne`、`in`。空窗口的 `min`/`max` 可設 `"empty_value": null`。

## 查詢、回填和對賬

```bash
python run.py query SIM-0000 2026-01-03T23:30:00Z
python run.py query SIM-0000 2026-01-03T23:30:00Z --exact
python run.py backfill 2026-01-03T23:30:00Z 2026-01-03T23:45:00Z
python run.py audit
python run.py test
```

- 預設查詢選取小於或等於請求時間的最新完整時點。首次 demo 後，以上 23:30 的查詢會回傳 22:00 的快照，age_seconds 為 5400。特徵鍵形如 `withdraw_count_1h@v1`。缺列或 NULL 不會靜默混入其他時點的值。
- `--exact` 在請求時間以唯讀 SQL 按需重算。回填後同一時間兩者一致。查詢不會增加物化時點。預設模式早於首個快照或帳號未知時回報錯誤，晚於最後快照時會顯示實際時差。
- `backfill` 對現有資料集中指定時點做原子重算，完成後重做全表對賬。資料只覆蓋 2026-01-01 至 01-04 UTC 的合成事件，範圍外的精確計算僅使用庫內已有事件，無法推斷資料完整性。
- 結束碼 0 表示成功（可能有漂移提醒），1 表示對賬或測試失敗，2 表示輸入或資料庫錯誤。測試使用 unittest 和記憶體或暫存庫，不修改 demo 輸出。

## Point-in-time 語義

將決策時間記為 T，窗口秒數記為 W。使用以下三個條件的交集。窗口左閉右開，避免在決策時刻把目標事件算入特徵。

```sql
event_us >= :t - :window_us
AND event_us < :t
AND known_us <= :t
```

例如，一筆 10:02 發生、10:07 才首次可見的提現，在 10:05 回溯時不計入。10:07 若仍在窗口就計入。剛好發生於 10:07 的事件在該時刻仍排除。輸入必須帶時區，轉 UTC 整數微秒保存。首次可見時間不可早於事件時間，不能用今天重跑的時間取代歷史首次可見時間。

帳號集合必須在最早決策前已知，避免從整個未來事件表推導歷史樣本。此原型使用固定 cohort、不可變事件和固定定義集。新開戶、撤銷或更正應另存具可見時間的歷史版本。快照是當時可見資料的回放，沒有模擬特徵計算及部署延遲。如果需重現某次實際服務結果，還應保存 published_at、部署版本和服務日誌，並限制 published_at 不晚於決策時間。

## 資料契約及擴充

內建資金資料集的兩表共用 event_id（表內唯一）、account_id、event_time、available_at、units 五欄。units 為正整數測試單位，單筆上限 10^12。重複事件、無效時間、空 ID、未知帳號和無效 units 拒絕整批。超出有號 64 位範圍的總和會報錯。空窗口預設回傳 0；可空的 min／max 可回傳 null。

在 platform_lite/definitions.py 的 FEATURES 元組增加宣告，例如保留原版本並新增不同窗口的版本（名稱不要暗示錯誤窗口）。

```python
Feature("withdraw_peak", "withdrawals", 3600, "max", version=1),
Feature("withdraw_peak", "withdrawals", 7200, "max", version=2),
```

使用新輸出目錄重建示例。名稱和版本組合唯一。歷史庫讀自己的 definitions，每個值以 (account_id, asof_us, name, version) 唯一標識。新增聚合時需同步擴充 SQL 白名單、pandas 參考算法與驗收測試。

以下示範直接給兩張合成 pandas 表並指定物化時間，不依賴 CLI 生成資料庫。

```python
import sqlite3
from contextlib import closing
from platform_lite.synthetic import generate
from platform_lite.store import initialize, materialize, lookup
from platform_lite.quality import audit

cohort, frames, instants = generate(seed=9)
with closing(sqlite3.connect(":memory:")) as db:
    initialize(db, cohort, frames)
    materialize(db, instants[:3])
    print(lookup(db, cohort[0], instants[1]))
    assert audit(db)["mismatches"] == 0
```

也可以用 pd.read_csv 載入同欄位的自製合成資料，組為以 deposits、withdrawals 為鍵的字典。新庫使用 initialize 一次。請勿把私有資料、密鑰或生成資料庫提交至版本控制。

## 品質檢查

1. **空值率**以帳號 × 已登記時點 × 特徵版本為預期網格。缺列和 SQL NULL 均計入，另列 missing 缺列數。輸入契約錯誤在入庫前拒絕。
2. **漂移**以首個快照為基準、末個快照為比較。基準十分位數去重，額外保留超出基準最大值的桶，兩側每桶加 0.5 平滑。PSI 為 Σ(q−p) ln(q/p)。排除空值，單一時點或任一側無有效值時為 null。示例門檻 0.20 僅提示調查，小樣本也會觸發。報告中的分箱不參與歷史特徵計算。
3. **全量對賬**從原始事件由 pandas 獨立計算時間差、過濾和 groupby，與 SQLite 快照做全外連接，逐格整數比較。報告最多列 12 個差異樣本，總數完整。不依賴生產聚合查詢。對賬共用來源和定義，無法檢出來源本身遺漏或時點清單整體遺失，需要上游清單比對補足。
4. **規模**每時點每特徵執行一次索引範圍聚合，對賬在記憶體展開完整網格。適合小批次原型，大量歷史可按時間切分稽核。

## Flink 擴展示意（只做設計）

1. 以兩條合成事件流和一條決策時點流為輸入。入口保存不可變 event_time、available_at、來源分區及 offset。依 account_id 分區，同表 event_id 去重。保留可重放原始日誌。
2. 以首次可見時間驅動回放順序。等待所有活躍來源的可見時間 watermark 越過 T，先處理 available_at = T 的事件。使用事件時間索引窗口，保留精確邊界記錄。對 [T-W,T) 做和、計數和最大值，最大值可用有序多重集合。過晚到達而 known_us > T 的事件不得改寫 T，可在之後符合條件的窗口生效。已越過 watermark 卻標示更早可見的資料進側輸出，核查後以獨立修正版重放。
3. 定時器也要覆蓋無事件帳號。按最長窗口、允許亂序和重放需求清理狀態，避免以處理時間 TTL 提前丟棄仍可用資料。低延遲服務可讀最近已發佈快照，顯示其時間和延遲。
4. 使用 checkpoint 恢復來源 offset 和狀態。支援交易的 sink 配合 checkpoint，其他 sink 以快照主鍵冪等 upsert，整批完成後才更新線上指標，防止舊批覆蓋新批。可用 Redis 存最新值，歷史存分區表。
5. 以相同版本註冊表生成批次與串流邏輯。新版本並跑、按歷史時點抽樣回放對賬，監控延遲、缺值、漂移及差異後再切換。保留上一版本方便回滾。

## 工程約定

OpenSpec 主規格位於 openspec/specs/funds-features/spec.md，變更與歸檔位於 openspec/changes/。提交前執行 `python run.py test`、`python run.py` 和 `git diff --check`。GitHub Actions 配置只在 pull request 或手動觸發時運行，僅需讀取倉庫。沒有任何發佈或交易權限。

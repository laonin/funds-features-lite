# Funds Features Lite

**語言 / 言語 / Language**: [繁體中文](#繁體中文) | [日本語](#日本語) | [English](#english)

---

## 繁體中文

用 Python、pandas、NumPy 和 SQLite 模擬加密貨幣資金安全特徵。適合驗證回溯語義、資料品質和批次／線上口徑。沒有交易所連線、憑證、鏈上地址或實際幣種。所有 SIM 帳號、事件、時間和整數單位均為虛構，無法兌換成貨幣。

### 一條命令

解壓或 clone 後進入專案根目錄，使用 Python 3.10+（已測試 3.12）。

```bash
python run.py
```

Linux 若只有 python3，可改用 `python3 run.py`。已有相容 pandas 和 NumPy 時離線執行。缺少依賴時啟動器會以標準庫 venv 在專案建立 .venv，透過 pip 安裝 requirements.txt，首次安裝需要可用的套件來源及 venv 模組。建議在專案專用環境執行。

預設種子 73，100 個事先已知的虛構帳號。前 24 小時為預熱期，接下來每 2 小時物化一次，包含首尾共 25 個時點。6 個特徵共 15,000 個值。預期對賬 PASS，因生成器刻意模擬提現突增，漂移提醒可以同時存在。沒有自動風控決策。

| 輸出 | 用途 |
| --- | --- |
| out/deposits.csv、out/withdrawals.csv | 生成器輸出的兩張合成事件表 |
| out/features.sqlite3 | 事件、已知帳號、定義、時點和快照 |
| out/quality.html | 可在瀏覽器離線打開的報告 |
| out/quality.json | 逐特徵指標、分箱、差異樣本及驗收狀態 |

重跑 demo 會重建相同檔名的產物。可用 `python run.py demo --seed 19 --out out/experiment` 隔離實驗，其餘資料命令也支援相同的 `--out`。

### 查詢、回填和對賬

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

### Point-in-time 語義

將決策時間記為 T，窗口秒數記為 W。使用以下三個條件的交集。窗口左閉右開，避免在決策時刻把目標事件算入特徵。

```sql
event_us >= :t - :window_us
AND event_us < :t
AND known_us <= :t
```

例如，一筆 10:02 發生、10:07 才首次可見的提現，在 10:05 回溯時不計入。10:07 若仍在窗口就計入。剛好發生於 10:07 的事件在該時刻仍排除。輸入必須帶時區，轉 UTC 整數微秒保存。首次可見時間不可早於事件時間，不能用今天重跑的時間取代歷史首次可見時間。

帳號集合必須在最早決策前已知，避免從整個未來事件表推導歷史樣本。此原型使用固定 cohort、不可變事件和固定定義集。新開戶、撤銷或更正應另存具可見時間的歷史版本。快照是當時可見資料的回放，沒有模擬特徵計算及部署延遲。如果需重現某次實際服務結果，還應保存 published_at、部署版本和服務日誌，並限制 published_at 不晚於決策時間。

### 資料契約及擴充

兩表共用 event_id（表內唯一）、account_id、event_time、available_at、units 五欄。units 為正整數測試單位，單筆上限 10^12。重複事件、無效時間、空 ID、未知帳號和無效 units 拒絕整批。請保持窗口和在 SQLite 有號 64 位範圍內。無事件時 count、sum 和 max 一律回傳 0。空值表示缺漏，不代表零次。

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

### 品質檢查

1. **空值率**以帳號 × 已登記時點 × 特徵版本為預期網格。缺列和 SQL NULL 均計入，另列 missing 缺列數。輸入契約錯誤在入庫前拒絕。
2. **漂移**以首個快照為基準、末個快照為比較。基準十分位數去重，額外保留超出基準最大值的桶，兩側每桶加 0.5 平滑。PSI 為 Σ(q−p) ln(q/p)。排除空值，單一時點或任一側無有效值時為 null。示例門檻 0.20 僅提示調查，小樣本也會觸發。報告中的分箱不參與歷史特徵計算。
3. **全量對賬**從原始事件由 pandas 獨立計算時間差、過濾和 groupby，與 SQLite 快照做全外連接，逐格整數比較。報告最多列 12 個差異樣本，總數完整。不依賴生產聚合查詢。對賬共用來源和定義，無法檢出來源本身遺漏或時點清單整體遺失，需要上游清單比對補足。
4. **規模**每時點每特徵執行一次索引範圍聚合，對賬在記憶體展開完整網格。適合小批次原型，大量歷史可按時間切分稽核。

### Flink 擴展示意（只做設計）

1. 以兩條合成事件流和一條決策時點流為輸入。入口保存不可變 event_time、available_at、來源分區及 offset。依 account_id 分區，同表 event_id 去重。保留可重放原始日誌。
2. 以首次可見時間驅動回放順序。等待所有活躍來源的可見時間 watermark 越過 T，先處理 available_at = T 的事件。使用事件時間索引窗口，保留精確邊界記錄。對 [T-W,T) 做和、計數和最大值，最大值可用有序多重集合。過晚到達而 known_us > T 的事件不得改寫 T，可在之後符合條件的窗口生效。已越過 watermark 卻標示更早可見的資料進側輸出，核查後以獨立修正版重放。
3. 定時器也要覆蓋無事件帳號。按最長窗口、允許亂序和重放需求清理狀態，避免以處理時間 TTL 提前丟棄仍可用資料。低延遲服務可讀最近已發佈快照，顯示其時間和延遲。
4. 使用 checkpoint 恢復來源 offset 和狀態。支援交易的 sink 配合 checkpoint，其他 sink 以快照主鍵冪等 upsert，整批完成後才更新線上指標，防止舊批覆蓋新批。可用 Redis 存最新值，歷史存分區表。
5. 以相同版本註冊表生成批次與串流邏輯。新版本並跑、按歷史時點抽樣回放對賬，監控延遲、缺值、漂移及差異後再切換。保留上一版本方便回滾。

### 工程約定

OpenSpec 變更位於 openspec/changes/add-funds-features。提交前執行 `python run.py test`、`python run.py` 和 `git diff --check`。GitHub Actions 配置只在 pull request 或手動觸發時運行，僅需讀取倉庫。沒有任何發佈或交易權限。

---

## 日本語

Python、pandas、NumPy、SQLite を使って暗号資産の資金セキュリティ特徴量をシミュレートする軽量プロトタイプです。ポイントインタイム（Point-in-time）のバックフィル意味論、データ品質、バッチ／オンライン間の一致性検証に適しています。取引所への接続、認証情報、オンチェーンアドレス、実通貨は一切含みません。すべての SIM アカウント、イベント、時刻、整数単位は架空のものであり、実際の通貨に換金することはできません。

### ワンコマンド実行

展開または clone 後にプロジェクトのルートディレクトリへ移動し、Python 3.10 以上（3.12 で動作確認済み）で実行します。

```bash
python run.py
```

Linux で `python3` のみ利用できる場合は `python3 run.py` を使用してください。互換性のある pandas と NumPy がすでに導入されている場合はオフラインで実行されます。依存パッケージが不足している場合、ランチャーは標準ライブラリの `venv` でプロジェクト内に `.venv` を作成し、`pip` 経由で `requirements.txt` をインストールします（初回インストール時には利用可能なパッケージソースおよび `venv` モジュールが必要です）。プロジェクト専用の環境での実行を推奨します。

デフォルトのシード値は 73、事前に既知の架空アカウント数は 100 です。最初の 24 時間はウォームアップ期間とし、その後 2 時間ごとにマテリアライズして両端を含む計 25 時点を生成します。6 特徴量で合計 15,000 個の特徴量値が出力されます。突合検証（reconciliation）は PASS となる想定ですが、ジェネレーターが意図的に出金スパイクを模倣しているため、ドリフト警告が同時に発生することがあります。自動リスク制御の意思決定は行いません。

| 出力ファイル | 用途 |
| --- | --- |
| out/deposits.csv、out/withdrawals.csv | ジェネレーターが出力する 2 つの合成イベントテーブル |
| out/features.sqlite3 | イベント、既知アカウント、特徴量定義、時点、スナップショット |
| out/quality.html | ブラウザでオフライン閲覧できる品質レポート |
| out/quality.json | 特徴量別の指標、ビニング、差分サンプル、検証ステータス |

demo を再実行すると同名ファイルが再生成されます。実験を分離したい場合は `python run.py demo --seed 19 --out out/experiment` を指定でき、他のデータコマンドも同様に `--out` に対応しています。

### クエリ・バックフィル・突合検証

```bash
python run.py query SIM-0000 2026-01-03T23:30:00Z
python run.py query SIM-0000 2026-01-03T23:30:00Z --exact
python run.py backfill 2026-01-03T23:30:00Z 2026-01-03T23:45:00Z
python run.py audit
python run.py test
```

- デフォルトのクエリは、要求時刻以下の最新かつ完全なスナップショット時点を選択します。初回 demo 後に上記の `23:30` を照会すると `22:00` のスナップショットが返り、`age_seconds` は `5400` になります。特徴量キーは `withdraw_count_1h@v1` の形式です。欠損行や NULL に対して他時点の値が暗黙に混入することはありません。
- `--exact` は要求時刻に対して読み取り専用 SQL でオンデマンド再計算を行います。バックフィル後は同一時刻で両者が一致します。クエリはマテリアライズ時点を追加しません。デフォルトモードで初回スナップショットより前の時刻や未知のアカウントを指定するとエラーとなり、最終スナップショットより後の時刻では実際の遅延（age）が表示されます。
- `backfill` は既存データセット内の指定時点をアトミックに再計算し、完了後に全テーブルの突合検証を再実行します。合成イベントの対象期間は 2026-01-01〜01-04 UTC のみであり、範囲外の `--exact` 計算は DB 内の既存イベントのみを使うためデータ完全性は保証できません。
- 終了コードは `0` が成功（ドリフト警告ありを含む）、`1` が突合検証またはテスト失敗、`2` が入力またはデータベースエラーです。テストは `unittest` とインメモリ／一時 DB を使用し、demo 出力を変更しません。

### Point-in-time セマンティクス

意思決定時刻を T、ウィンドウ秒数を W とし、以下 3 条件の積集合を使用します。左閉右開区間とすることで、意思決定時刻ちょうどに発生した対象イベントの特徴量リークを防ぎます。

```sql
event_us >= :t - :window_us
AND event_us < :t
AND known_us <= :t
```

たとえば 10:02 に発生し 10:07 に初めて可視となった出金は、10:05 時点のバックフィルには含まれません。10:07 時点でウィンドウ内にあれば含まれ、10:07 ちょうどに発生したイベントはその時点では引き続き除外されます。入力時刻はタイムゾーン付きが必須で、UTC の整数マイクロ秒として保存されます。初回可視時刻（`available_at`）はイベント発生時刻（`event_time`）より前であってはならず、再実行時の現在時刻で過去の初回可視時刻を上書きしてはいけません。

アカウント集合は最も早い意思決定時刻より前に確定している必要があり、将来のイベントテーブル全体から過去サンプルを逆算してはなりません。本プロトタイプは固定コホート、不変イベント、固定定義セットを採用しています。新規口座開設・取消・訂正などは可視時刻付きの履歴バージョンとして別保存すべきです。スナップショットはその時点で可視だったデータの再生であり、特徴量計算やデプロイ遅延は模倣していません。実際のサービング結果を厳密に再現するには、`published_at`、デプロイバージョン、サービングログも併せて保存し、`published_at <= T` で制約する必要があります。

### データ契約と拡張

2 つのテーブルは `event_id`（テーブル内一意）、`account_id`、`event_time`、`available_at`、`units` の 5 列を共有します。`units` は正整数のテスト単位で、1 件あたり上限 `10^12` です。重複イベント、不正な時刻、空 ID、未知のアカウント、不正な `units` が含まれる場合、バッチ全体が拒否されます。ウィンドウ合計は SQLite の符号付き 64 ビット整数範囲内に収めてください。イベントがない場合、`count`・`sum`・`max` はすべて `0` を返します。`NULL` は欠損を表し、0 回を意味しません。

`platform_lite/definitions.py` の `FEATURES` タプルに定義を追加できます。たとえば既存バージョンを残しつつ別ウィンドウのバージョンを追加する場合（名称が誤ったウィンドウ長を示唆しないよう注意）：

```python
Feature("withdraw_peak", "withdrawals", 3600, "max", version=1),
Feature("withdraw_peak", "withdrawals", 7200, "max", version=2),
```

新しい出力ディレクトリでサンプルを再構築してください。`name` と `version` の組み合わせは一意です。既存 DB は自身の `definitions` を参照し、各値は `(account_id, asof_us, name, version)` で一意に識別されます。新しい集約関数を追加する場合は、SQL ホワイトリスト、pandas リファレンス実装、受け入れテストを同時に拡張してください。

以下は CLI を使わず、2 つの合成 pandas DataFrame とマテリアライズ時点を直接渡す例です。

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

同一スキーマの自作合成データを `pd.read_csv` で読み込み、`deposits` と `withdrawals` をキーとする辞書として渡すことも可能です。新規 DB に対して `initialize` は 1 回だけ呼び出してください。プライベートデータ、シークレット、生成されたデータベースファイルをバージョン管理にコミットしないでください。

### 品質チェック

1. **欠損率（Null 率）**：`アカウント数 × 登録済み時点数 × 特徴量バージョン数` を期待グリッドとし、欠損行と SQL `NULL` の両方を計上するとともに、欠損行数 `missing` を別途出力します。入力契約違反は取り込み前に拒否されます。
2. **ドリフト（PSI）**：最初のスナップショットを基準（baseline）、最後のスナップショットを比較対象とします。基準の十分位数から重複を除き、基準最大値を超えるオーバーフローバケットを追加した上で、両側の各バケットに 0.5 を加えて平滑化します。PSI は `Σ(q−p) ln(q/p)` で算出します。欠損値は除外され、時点が 1 つしかない場合や片側に有効値がない場合は `null` になります。サンプル閾値 `0.20` は調査の目安に過ぎず、小標本でも発火し得ます。レポートのビニングは履歴特徴量の計算には影響しません。
3. **全量突合検証（Reconciliation）**：生イベントから pandas により時間差・フィルタ・groupby を独立に再計算し、SQLite スナップショットと完全外部結合してセル単位で整数比較します。レポートには差分サンプルを最大 12 件掲載し、総件数は完全に出力します。本番 SQL 集約には依存しません。ただしソースと定義を共有するため、上流ソース自体の欠落や時点リスト全体の消失は検知できず、上流マニフェストとの照合で補完する必要があります。
4. **スケール**：時点ごと・特徴量ごとにインデックス範囲集約を 1 回実行し、突合検証はメモリ上に全グリッドを展開します。小規模バッチのプロトタイプ向けであり、大規模履歴データでは時間単位に分割して監査してください。

### Flink 拡張設計（設計案のみ）

1. 2 本の合成イベントストリームと 1 本の意思決定時点ストリームを入力とします。取り込み口で不変の `event_time`、`available_at`、ソースパーティション、offset を保持し、`account_id` でキー分割、同一テーブルの `event_id` で重複排除しつつ、リプレイ可能な生ログを保管します。
2. 初回可視時刻（`available_at`）を基準にリプレイ順序を制御します。すべてのアクティブソースの可視時刻 watermark が T を超えるのを待ち、`available_at = T` のイベントを先に処理します。イベント時刻インデックス付きウィンドウで厳密な境界レコードを保持し、`[T-W, T)` の合計・件数・最大値（順序付きマルチセット等）を算出します。遅延到着して `known_us > T` となるイベントは T を書き換えず、後続の条件を満たすウィンドウでのみ有効とします。watermark 通過後に過去の可視時刻を持つデータはサイドアウトプットへ送り、確認後に独立した修正版としてリプレイします。
3. タイマーはイベントが発生していないアカウントも網羅する必要があります。状態クリーンアップは最長ウィンドウ長、許容アウトオブオーダー、リプレイ要件に基づいて設計し、処理時間ベースの TTL で有効データを誤って早期破棄しないようにします。低レイテンシ配信では最新の公開済みスナップショットを読み取り、スナップショット時刻と遅延を明示します。
4. チェックポイントでソース offset と状態を復元します。トランザクション対応 sink はチェックポイントと連動させ、非対応 sink はスナップショット主キーによる冪等 upsert を行い、バッチ全体完了後にのみオンライン参照ポインタを切り替えて古いバッチによる上書きを防ぎます。最新値は Redis、履歴はパーティションテーブル等に格納できます。
5. 同一のバージョンレジストリからバッチとストリーミング双方のロジックを生成します。新バージョンを並行稼働させ、過去時点のサンプリングリプレイで突合検証を行い、遅延・欠損・ドリフト・差分を監視した上で切り替え、ロールバック用に前バージョンを保持します。

### 開発規約

OpenSpec の変更記録は `openspec/changes/add-funds-features` にあります。コミット前に `python run.py test`、`python run.py`、`git diff --check` を実行してください。GitHub Actions ワークフローは pull request または手動実行時のみ動作し、リポジトリの読み取り権限のみを使用します。公開権限や取引権限は一切ありません。

---

## English

A lightweight prototype built with Python, pandas, NumPy, and SQLite to simulate cryptocurrency fund-safety features. It is designed for validating point-in-time backfill semantics, data quality gates, and batch/online parity. There are no exchange connections, credentials, on-chain addresses, or real currencies. All `SIM` accounts, events, timestamps, and integer units are synthetic and cannot be redeemed for currency.

### One Command

After extracting or cloning the repository, navigate to the project root and run with Python 3.10+ (tested on 3.12):

```bash
python run.py
```

On Linux systems where only `python3` is available, run `python3 run.py`. When compatible pandas and NumPy versions are already installed, execution runs offline. If dependencies are missing, the launcher creates `.venv` inside the project via the standard-library `venv` module and installs `requirements.txt` via `pip` (first-time setup requires an accessible package index and the `venv` module). Running inside a project-dedicated environment is recommended.

The default run uses seed `73` and `100` pre-known synthetic accounts. The first 24 hours serve as a warm-up period, followed by materialization every 2 hours for `25` instants inclusive of both endpoints, producing `15,000` values across `6` features. Full reconciliation is expected to `PASS`; drift alerts may appear concurrently because the synthetic generator intentionally simulates withdrawal spikes. No automated risk decisions are taken.

| Output | Purpose |
| --- | --- |
| out/deposits.csv, out/withdrawals.csv | Two synthetic event tables generated by the simulator |
| out/features.sqlite3 | Events, known accounts, definitions, instants, and materialized snapshots |
| out/quality.html | Standalone offline HTML quality report |
| out/quality.json | Per-feature metrics, bins, mismatch samples, and acceptance status |

Rerunning the demo overwrites artifacts with the same filenames. Use `python run.py demo --seed 19 --out out/experiment` to isolate experiments; all other data commands accept the same `--out` option.

### Query, Backfill, and Reconciliation

```bash
python run.py query SIM-0000 2026-01-03T23:30:00Z
python run.py query SIM-0000 2026-01-03T23:30:00Z --exact
python run.py backfill 2026-01-03T23:30:00Z 2026-01-03T23:45:00Z
python run.py audit
python run.py test
```

- Default `query` selects the latest complete materialized instant at or before the requested timestamp. After the initial demo run, the `23:30` query above returns the `22:00` snapshot with `age_seconds` equal to `5400`. Feature keys follow the format `withdraw_count_1h@v1`. Missing rows or SQL `NULL`s are never silently mixed with values from other instants.
- `--exact` recomputes features on demand via read-only SQL at the requested timestamp. After `backfill`, default `query` and `--exact` match at that timestamp. Queries never add materialized instants. Default mode returns an error if the timestamp precedes the first snapshot or the account is unknown, and displays the actual lag if the timestamp is after the latest snapshot.
- `backfill` atomically recomputes the specified instants against the existing dataset and reruns full-table reconciliation afterward. Synthetic events cover `2026-01-01` through `01-04` UTC only; `--exact` queries outside this range compute over stored events only and cannot infer upstream data completeness.
- Exit code `0` indicates success (drift alerts allowed), `1` indicates reconciliation or test failure, and `2` indicates input or database error. Tests use `unittest` with in-memory or temporary databases and do not modify demo outputs.

### Point-in-Time Semantics

Let decision time be `T` and window duration in seconds be `W`. Features aggregate events matching the intersection of the three conditions below. The half-open interval `[T - W, T)` prevents leaking the target event at decision time into its own feature vector.

```sql
event_us >= :t - :window_us
AND event_us < :t
AND known_us <= :t
```

For example, a withdrawal that occurs at `10:02` and first becomes visible at `10:07` is excluded when backfilling `10:05`, and included at `10:07` if still within the window. An event occurring at exactly `10:07` remains excluded at `10:07`. Input timestamps must be timezone-aware and are persisted as UTC integer microseconds. `available_at` must not precede `event_time`, and historical `available_at` timestamps must never be overwritten with today's rerun timestamp.

The account cohort must be known prior to the earliest decision time to avoid deriving historical samples from future event tables. This prototype assumes a fixed cohort, immutable events, and a fixed definition set. Account openings, cancellations, or corrections should be stored as separate historical versions with visibility timestamps. Snapshots replay what was visible at `T` without modeling compute or deployment latency; reproducing real serving outcomes additionally requires storing `published_at`, deployment version, and serving logs with `published_at <= T`.

### Data Contract and Extensibility

Both tables share five columns: `event_id` (unique per table), `account_id`, `event_time`, `available_at`, and `units`. `units` are positive integer test units capped at `10^12` per event. Duplicate events, invalid timestamps, empty IDs, unknown accounts, or invalid `units` cause the entire batch to be rejected. Keep window sums within SQLite's signed 64-bit integer range. When no events fall in a window, `count`, `sum`, and `max` return `0`; `NULL` indicates missingness rather than zero events.

Add declarations to the `FEATURES` tuple in `platform_lite/definitions.py`—for instance, keeping the original version while adding a new version with a different window (avoid embedding misleading window sizes in the feature name):

```python
Feature("withdraw_peak", "withdrawals", 3600, "max", version=1),
Feature("withdraw_peak", "withdrawals", 7200, "max", version=2),
```

Rebuild the example in a fresh output directory. `(name, version)` pairs must be unique. Historical databases read their own `definitions` table, and each value is uniquely identified by `(account_id, asof_us, name, version)`. Adding new aggregation types requires updating the SQL whitelist, pandas reference logic, and acceptance tests together.

The example below feeds two synthetic pandas DataFrames and target instants directly into the library without invoking the CLI:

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

You can also load custom synthetic data with matching columns via `pd.read_csv` into a dictionary keyed by `deposits` and `withdrawals`. Call `initialize` once per new database. Never commit private data, secrets, or generated databases to version control.

### Quality Checks

1. **Null Rate**: Uses `accounts × registered instants × feature versions` as the expected grid. Both missing rows and SQL `NULL` values are counted, with missing row counts reported separately as `missing`. Input contract violations are rejected before ingestion.
2. **Drift (PSI)**: Compares the last snapshot against the first snapshot as baseline. Baseline deciles are deduplicated with an extra overflow bin above the baseline maximum, and `+0.5` smoothing is applied to every bin on both sides. PSI is computed as `Σ(q−p) ln(q/p)`. Nulls are excluded; PSI is `null` if only one instant exists or either side has no valid values. The sample threshold `0.20` is an investigation signal only and can trigger on small samples. Report bins do not participate in historical feature computation.
3. **Full Reconciliation**: Independently computes time deltas, filtering, and groupby in pandas directly from raw events, performs a full outer join against SQLite snapshots, and compares every cell as integers. The report lists up to `12` mismatch samples while recording the exact total count. It does not rely on production SQL aggregations. Because reconciliation shares raw inputs and definitions, it cannot detect upstream source omissions or dropped instant lists; complement it with upstream manifest checks.
4. **Scale**: Runs one indexed range aggregation per instant per feature and expands the full grid in memory during reconciliation. Well-suited for small-batch prototypes; partition audits by time window for large histories.

### Flink Extension Sketch (Design Only)

1. Ingest two synthetic event streams and one decision-instant stream. Preserve immutable `event_time`, `available_at`, source partition, and offset at ingress; key by `account_id`, deduplicate by `event_id` per table, and retain replayable raw logs.
2. Drive replay order by visibility time (`available_at`). Wait until the visibility-time watermark across all active sources passes `T`, processing `available_at = T` events first. Maintain event-time-indexed windows with exact boundary records to compute `[T - W, T)` sums, counts, and maximums (e.g., via an ordered multiset). Late-arriving events with `known_us > T` must never rewrite `T` and only take effect in later qualifying windows. Records arriving past the watermark with earlier visibility timestamps go to a side output for inspection and replay as an independent corrective version.
3. Register timers covering zero-event accounts as well. Base state cleanup on maximum window length, allowed out-of-orderness, and replay requirements rather than processing-time TTLs that could prematurely evict valid data. Low-latency serving can read the latest published snapshot while exposing snapshot time and staleness.
4. Use checkpoints to recover source offsets and operator state. Pair transactional sinks with checkpoints; for non-transactional sinks, perform idempotent upserts keyed by snapshot primary key and advance the online serving pointer only after the full batch completes to prevent stale overwrites. Store latest values in Redis and historical snapshots in partitioned tables.
5. Generate both batch and streaming logic from the same versioned feature registry. Shadow-run new versions, reconcile via sampled historical replay, monitor latency, null rate, drift, and mismatches before cutover, and retain the previous version for rollback.

### Engineering Conventions

The OpenSpec change lives under `openspec/changes/add-funds-features`. Before committing, run `python run.py test`, `python run.py`, and `git diff --check`. GitHub Actions runs only on pull requests or manual dispatch with read-only repository permissions; there are no publishing or trading permissions.

# Handoff：連結層重做——重驗跑完（11/09 16:50），resolution 已重掃建議 20，地圖重建等額度

> 產出時間：2026-11-08 10:40
> 接續上一份（2026-11-08 10:14）：.vibe/handoff/archive/2026-11-08-1014.md
> 沒有 push。
> 第 3 步已快轉合回 master（13:19）：1e54e56 程式、d165ae9 文件；worktree 與分支已刪。master 最後 commit d165ae9。
> 前後端 13:51 改用 `start-ai-note.bat` 開成獨立視窗（經 explorer 啟動，父進程鏈不經過任何 Claude 會話），會話關了照跑；關掉「AI NOTE - Backend」那個 cmd 視窗才會停。之前前一個會話的 preview 一關，重驗在 564 則停了兩小時。進度在 DB，不會丟。

## ✅ 這次完成了什麼

- 確認重驗正常：10:21 蓋戳 133 則、10:40 284 則，約 6 秒一則，零錯誤、熔斷沒開。11,276 則要約 18 小時後端開機時間。沒去動 `relink_concurrency`。
- **第 3 步程式（commit 1e54e56）**，全部在 worktree 寫，沒碰 `E:\AI NOTE\backend`（dev server reload 會把重驗踢掉）：
  - 暖啟動：`leiden_clusterer.cluster_two_level(initial_domain=, initial_subtopic=)`，`initial_membership()` 把上一版 `leiden_assignments` 重排成 leidenalg 的起點（值要在 0～n-1，輸出會重新編號，所以 `_carry_over_names` 保留）。`leiden_rebuild._compute_assignments` 預設 `warm_start=True`。
  - 邊權重 = strength + `leiden_tag_weight` × 標籤 Jaccard（`dedup_key` 正規化）。
  - config 三個新旋鈕：`leiden_coarse_resolution` 1.0、`leiden_fine_resolution` 2.0、`leiden_tag_weight` 1.0。rebuild／shadow／apply 腳本預設讀 config，加 `--tag-weight`、`--cold`。
  - `app/services/ai/leiden_metrics.py`：純函式 ARI、搬家比例、大小分布。
  - `scripts/leiden_resolution_scan.py` 重寫：用正式邊載入，印領域層表＋(領域, 子題) 配對表（成熟中位、住巨型 ≥72、換種子 ARI）。3 秒跑完。
  - `scripts/linking_metrics.py` 新：審查報告「做完怎麼驗」六項一次算完、旁邊放 2026-11-07 基準線、抽 30 條 0.60～0.70 帶新驗證邊成表（`--out` 寫 markdown）。2.5 秒跑完。
  - 測試 296 → 308 綠。文件：tuning.md「Leiden 分群參數」節、design.md 6.1 維護流程、審查報告「第 3 步」執行紀錄。
- 真實 DB 唯讀量到的中途值（重驗 2.3%）：換種子 ARI 冷啟動 0.728 → 暖啟動 0.930；重切 vs 上一版地圖，冷啟動搬家 20～23%、暖啟動 11～12%。暖啟動把漂移砍一半，是這步主效果。標籤權重在半驗證的圖上差異落在噪音內，先留 1.0。
- 子題 resolution 中途掃描：fine 3.0～4.0 看起來像甜蜜點（住巨型 67～70%、ARI 0.88～0.91），2.0 偏粗；正式選值等重驗完重掃。

## 🚧 還沒做完 / 待決定

- ~~分支還沒合回 master~~ 已合併（13:19，後端當時沒開、沒有 reload 風險）。
- **重驗歸零後的執行順序**（都在 backend 目錄、用 `.venv/Scripts/python -X utf8`）：
  1. ~~合併~~ 已做。後端若沒開先啟動。
  2. `scripts/leiden_resolution_scan.py`（唯讀）挑 `leiden_fine_resolution`，必要時 `--fine-list 2.5,3,3.5,4,5` 細掃；領域層 1.0 大概不用動。
  3. 寫進 `~/.ainote/config.json`：`leiden_fine_resolution`（與 `leiden_coarse_resolution`、`leiden_tag_weight` 若要改）。
  4. `scripts/leiden_rebuild_shadow.py` 先看一次報告（暖啟動 ARI、搬家、領域數），OK 再 `scripts/leiden_maintain.py` 真的重建＋命名新社群。
  5. `scripts/linking_metrics.py --out ../docs/linking_metrics_<日期>.md` 對基準線，30 條抽樣給多米填人眼判定。
- **卡 task_c1599e1a**（多米未決）：analyzer 與 Leiden 命名也關 extended thinking，先量再改。
- 第 4 步（清理）未動：舊質心叢集 `threshold.py` 從 ingest 拿掉、`backfill_relink.py` 等一次性 script 刪掉、`QueueStrip.tsx` 死元件要不要刪。
- 從上一份帶過來、仍未動：1.1.9 未出、`tauri.conf.json` 還是 1.1.8、閘門 2～5、Special Elite、工具列 1280 折兩排。dedup／relink／thinking／第 3 步都還沒進任何安裝檔。
- worktree step3-leiden 與分支已刪。舊的 `.claude/worktrees/intelligent-shannon-5f1963`（detached）是之前留的，可清。
- 這份 HANDOFF 已隨分支合進 master；13:21 補記合併與重啟，另一個 commit。
- 教訓：會話 preview 開的後端會跟著會話死。要讓重驗整夜跑就用 `start-ai-note.bat` 或桌面 app；從會話裡開 bat 要經 explorer 啟動（`Start-Process explorer.exe "...start-ai-note.bat"`），才不會掛在會話底下。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 第 3 步程式可以在重驗跑的時候寫，但**重建要等重驗歸零**（半驗證的圖切出來只是過渡態）。
- 暖啟動是預設行為不是旋鈕；`--cold` 只給對照用。
- resolution 進 config、重掃一次後固定；不要每週跟著掃。
- 標籤權重預設 1.0 留著，不因中途噪音去動；重驗完若在穩定圖上仍看不出差異，才考慮設 0 省一次 join。
- 掃描與驗收腳本都唯讀、都幾秒跑完，隨時可跑；shadow rebuild 因 fallback 每則一次向量查詢要 3～4 分鐘。
- 上一份的決策全部沿用（架構不換、門檻只管召回、全域錯誤走熔斷、`max_thinking_tokens=0` 只給結構化小任務、Leiden 維護等重驗）。

## 📂 下個會話最重要的檔案

- `docs/linking_audit_2026-11-07.md` ← 報告＋三步執行紀錄＋「做完怎麼驗」＋中途數字
- `backend/app/services/ai/leiden_clusterer.py`（`initial_membership`）、`leiden_rebuild.py`（`_load_prior`、`weight_edges`、`_resolve_params`）、`leiden_metrics.py`
- `backend/scripts/leiden_resolution_scan.py`、`linking_metrics.py`、`leiden_rebuild_shadow.py`、`leiden_maintain.py`
- `backend/app/config.py`（`leiden_*` 三個 property）
- `docs/tuning.md`（Leiden 分群參數節）、`docs/design.md`（6.1 維護）
- 重驗相關仍是：`connector.py`、`queue_manager.py`（`_relink_worker`）、`scripts/relink_kickoff.py`

## ✅ 2026-11-09 17:30 現況：重驗跑完，地圖還沒重建

- 重驗 16:50 歸零（硬跑，08:53 起關讓路），收尾程式已自動把 `draft_pause_on_usage_warning` 拿掉（回預設 true）。`~/.ainote/tools/` 可刪。七天額度 94%，11/14 14:00 重置。
- 重驗後：邊 63,781 條全部驗證過、零驗證邊 259 則（2.3%，基準 31%）、度數 ≤2 13.9%（基準 38%）。全量在 `docs/linking_metrics_2026-11-09.md`，30 條抽樣等多米填人眼判定。
- resolution 已重掃：**建議 `leiden_fine_resolution` = 20**（住巨型配對 85% → 33%，成熟中位 25 則）；領域 1.0、標籤權重 1.0 不動。細節在審查報告「第 2 步重驗完成」節。**config 還沒寫。**
- **重建還沒做**：要 LLM 命名約 8 個領域＋70 個子題＋同名重命名，命名還開著 extended thinking（一次 8～9 千 token），額度 94% 時先不做。多米未決要不要等 11/14。
- ⚠️ 地雷：後端**重啟時**若有 ready 筆記不在地圖裡（現在有 1 則）就會自動跑維護＝重建＋命名，用當下 config 的 resolution。11/14 前重啟後端會吃額度。要擋就把 config `leiden_auto_maintain_hours` 暫設 0。

## ⏭️ 下一步從哪繼續

1. 多米決定重建時機（建議 11/14 14:00 額度重置後）。若先擋自動維護，config `leiden_auto_maintain_hours` 設 0，重建後改回 168。
2. 重建：config 寫 `"leiden_fine_resolution": 20` → `scripts/leiden_rebuild_shadow.py` 看報告 → `scripts/leiden_maintain.py`（重建＋命名）。可考慮先處理卡 task_c1599e1a（命名關 thinking），命名成本降到二十分之一。
3. 重建後 `scripts/linking_metrics.py --out ../docs/linking_metrics_<日期>.md` 看「目前地圖」那幾列（住巨型、fallback）是否到目標。
4. 多米填 `docs/linking_metrics_2026-11-09.md` 的 30 條人眼判定。
5. 第 4 步清理（舊質心路徑、一次性 script、`~/.ainote/tools/`）。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- leidenalg 的 `initial_membership` 值超過 n-1 會直接丟 `Value cannot exceed length of list`，所以才有重排；非連續舊編號不能直接餵。
- 我第一版 ARI 測試的期望值手算錯（寫 0.2857，正確是 1/6），實作沒錯。
- shadow 對照跑兩次數字會差一點（0.676 vs 0.695），是重驗一直在改圖，不是 bug。
- 掃描表「領域數 1,082」包含一千多個 <5 則的小碎片，正式流程會折進大領域，看「最大／中位」比看領域數有意義。
- 會話中沒重啟後端、沒改 config.json、沒碰 master 工作區（除了最後覆蓋 HANDOFF.md）。

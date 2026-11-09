# Handoff：連結層重做——第 3 步程式已合進 master，重驗背景跑中（13:19 重啟後接續），重建等它歸零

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

## ⏸️ 2026-11-09 08:35 現況

- 重驗 7,977 / 11,276（71%），剩 3,299 則。11/09 04:09 起停住：Claude 七天額度到 80% 警戒（allowed_warning, seven_day），`draft_pause_on_usage_warning` 讓路，照設計不是故障。額度 11/14 14:00 重置後自動續跑；後端 bat 視窗要開著。
- 讓路判準看的是後端最後一次 LLM 呼叫的額度快照，重驗停了就不會再更新，所以重置前不會自己恢復。
- **08:53 多米決定硬跑完**：config 加 `draft_pause_on_usage_warning: false`（備份 `~/.ainote/config.json.bak-forcerelink-20261109-085334`），08:54 重驗恢復，當時額度 81%。自動生成文章、舊叢集草稿、自動命名都是關的，燒額度的只有重驗。
- 收尾程式 `~/.ainote/tools/restore_usage_guard.py`（「AI NOTE - restore usage guard after relink」視窗，經 explorer 啟動）每 5 分鐘查一次，重驗歸零或到 11/14 14:00 就把那個 key 拿掉（回預設 true）並結束，log 在同資料夾 `restore_usage_guard.log`。視窗被關掉就要手動把 key 拿掉。收尾完 `~/.ainote/tools/` 可刪。
- 風險：撞到七天上限的話，互動用的 Claude Code 也會被鎖到 11/14 14:00；重驗那時會自己冷卻，不會報錯。

## ⏭️ 下一步從哪繼續

1. 看重驗：`curl http://127.0.0.1:8000/api/v1/notes/stats` 的 `relink_pending`，或 SQL `select count(*) from notes where linking_version = 2`（目標 11,276）。後端沒開就 `cd backend && .venv/Scripts/python -X utf8 run_dev.py`。
2. 還沒歸零：什麼都不用做；想先看中途數字就在 worktree 跑 `scripts/linking_metrics.py`（唯讀）。
3. 歸零後照上面「重驗歸零後的執行順序」1→5。
4. 多米填 30 條人眼判定；誤連明顯少於舊 backfill 邊才算第 2 步驗收過。
5. 之後第 4 步清理、卡 task_c1599e1a。

## 🗑️ 這次會話的雜訊（下次別重新討論）

- leidenalg 的 `initial_membership` 值超過 n-1 會直接丟 `Value cannot exceed length of list`，所以才有重排；非連續舊編號不能直接餵。
- 我第一版 ARI 測試的期望值手算錯（寫 0.2857，正確是 1/6），實作沒錯。
- shadow 對照跑兩次數字會差一點（0.676 vs 0.695），是重驗一直在改圖，不是 bug。
- 掃描表「領域數 1,082」包含一千多個 <5 則的小碎片，正式流程會折進大領域，看「最大／中位」比看領域數有意義。
- 會話中沒重啟後端、沒改 config.json、沒碰 master 工作區（除了最後覆蓋 HANDOFF.md）。

# Handoff：連結層重做四步全部完成（11/09），剩 30 條人眼判定

> 產出時間：2026-11-09 19:45
> 接續上一份：.vibe/handoff/archive/2026-11-08-1040-step3.md（第 3 步程式＋重驗過程）
> 分支 master，沒有 push。
> 前後端：清理後用 `start-ai-note.bat`（經 explorer）重開的兩個獨立視窗，不綁 Claude 會話。只重開後端可用 `~/.ainote/tools/start-backend.bat`。

## ✅ 這次完成了什麼

- **第 2 步全庫重驗跑完**（11/09 16:50）。04:09 撞七天額度 80% 警戒讓路，多米決定硬跑，暫關 `draft_pause_on_usage_warning`；收尾程式 `~/.ainote/tools/restore_usage_guard.py` 歸零時自動把 key 拿掉（已確認 config 沒有這個 key 了）。
- **resolution 重掃**：圖變 6.4 萬條驗證邊，子題 2.0 太粗（85% 住巨型配對）；暖啟動模擬顯示每週重建只搬 1～2% 筆記，穩定度不再限制選值。多米的 config 寫 `leiden_fine_resolution: 20`（程式預設仍 2.0）。
- **第 3 步地圖重建**（11/09 17:59～19:28）：`scripts/leiden_maintain.py`，新命名 78、同名重命名 504，零錯誤、零殘留同名。備份：`~/.ainote/config.json.bak-leidenres-20261109-175856`、`~/.ainote/data/leiden-map.bak-20261109-175856.db`（舊地圖兩張表）。
- **驗收全過**（`docs/linking_metrics_2026-11-09.md`）：零驗證邊 31%→2.3%、度數 ≤2 38%→13.9%、fallback 24%→6.5%、換種子 ARI 0.722→0.956（暖啟動）、住巨型配對 83%→37%、成熟配對中位 27 則。領域 82→38、子題配對 224→631。
- `linking_metrics.py` 抽樣起點改固定常數 `RELINK_STARTED_UTC`（重驗跑完後舊算法會把三月的舊邊算進來）。
- 量測時改 `backend/scripts/` 讓 dev 後端重載卡死兩小時，已殺樹重啟；教訓寫進 `docs/lessons_learned.md` 和記憶。

## 🚧 還沒做完 / 待決定

- **30 條人眼判定**：`docs/linking_metrics_2026-11-09.md` 最後一欄留白給多米填（✅／⚠️／❌）。Claude 看過一輪沒看到明顯誤連。
- ~~卡 task_c1599e1a~~ **已做（11/09 晚）**：analyzer、Leiden 命名、撞名重命名都傳 `max_thinking_tokens=0`，先量後改，快 5～10 倍、token 少 20～90 倍，品質相當（數字在 tuning.md）。命名提示詞加「概括多數筆記共同的主題」＋`_clean_name`；名字轉繁體改 `zh-tw`，既有 13 個「社羣／峯」名字已修。測試 308→314。後端已重開載入新程式。
- 量測時看到有子題裡裝著一堆沒標題、只有 mp.weixin 連結的筆記（例：原名「創意決策與表達系統」那群），這類筆記品質低，之後可考慮當 junk 處理，未動。
- 七天額度：重建前 94%，重建後後端剛重啟、快照歸零看不到；11/14 14:00 重置。
- **第 4 步清理已做（11/09 晚，還原點 499df8b）**：
  - Stage 2 的舊質心歸群（`process_note._run_cluster_and_threshold`）在 `legacy_draft_auto_trigger` 關著時直接跳過，新筆記不再建舊叢集；`threshold.py` 本身留著，穩定一陣子再刪。
  - 刪掉 5 支一次性腳本：`backfill_relink.py`（純向量補邊，跑了會塞回假連結）、`connection_sparsity_diag.py`、`leiden_pair_names_migrate.py`、`backfill_draft_meta.py`、`run_rebuild_now.py`。刪了死元件 `QueueStrip.tsx`。`~/.ainote/tools/restore_usage_guard.*` 已刪，`start-backend.bat` 留著。
  - 舊 worktree `intelligent-shannon-5f1963` 已移除。**出包**：它的 `frontend/node_modules` 是連到主專案 `frontend/node_modules` 的 junction，`git worktree remove` 順著連結刪掉主專案 71 個套件和 `.bin`。已拆 junction、`npm ci` 照 lockfile 重裝（只缺其他平台專用的 9 個 optional，正常）、tsc 過、前後端用 bat 重開、筆記頁實測正常。教訓進 lessons_learned 與記憶。
  - `.claude/worktrees/` 底下還有 `bold-bun-80b2a8`、`laughing-spence-d94ba7`、`quizzical-banach-81c442` 三個不在 `git worktree list` 裡的殘留資料夾，**可能也有 node_modules junction**，沒碰。要清的話先 `cmd /c rmdir <資料夾>\frontend\node_modules`（只拆連結），再刪資料夾。
  - 測試 314→316、tsc 過。
- 從更早帶過來、仍未動：1.1.9 未出、`tauri.conf.json` 還是 1.1.8、閘門 2～5、Special Elite、工具列 1280 折兩排。dedup／relink／thinking／暖啟動都還沒進任何安裝檔。出版時要想：其他使用者的庫小，resolution 預設 2.0 留著；`LINKING_VERSION` 升到 2 會讓他們升級後也全庫重驗（小庫幾分鐘）。

## 📌 關鍵決策（下次別再爭論）

- 地圖穩定靠暖啟動，resolution 只看粗細；多米的庫子題 20、領域 1.0、標籤權重 1.0。不要每週重掃。
- 額度讓路預設維持開；這次硬跑是一次性決定，已改回。
- 後端要長跑就用 bat／`start-backend.bat` 經 explorer 開，不用會話 preview。
- 後端開著時改 `backend/` 下任何檔案（含 scripts、tests）都預期要重啟。
- 先前的決策沿用：架構不換、門檻只管召回、全域錯誤走熔斷、`max_thinking_tokens=0` 只給結構化小任務、重驗沒跑完不重建地圖。

## 📂 下個會話最重要的檔案

- `docs/linking_audit_2026-11-07.md`（報告＋三步執行紀錄＋驗收表）、`docs/linking_metrics_2026-11-09.md`（重建後指標＋抽樣）
- `backend/app/services/ai/leiden_rebuild.py`、`leiden_clusterer.py`、`leiden_metrics.py`、`leiden_name.py`（命名／同名重命名，已關 thinking）
- `backend/scripts/linking_metrics.py`、`leiden_resolution_scan.py`、`leiden_maintain.py`
- `docs/tuning.md`（Leiden 分群參數）、`docs/lessons_learned.md`

## ⏭️ 下一步從哪繼續

1. 多米填 30 條人眼判定；誤連多就回頭看 `BATCH_VERIFY_PROMPT`。
2. （可選）只有連結、沒標題的低品質筆記要不要當 junk。
3. （可選）舊叢集整條路徑（`threshold.py`、supercluster worker、`/clusters` API）穩定一陣子後真的刪掉。
4. 打包 1.1.9 前把連結層重做寫進 RELEASE 注意事項。

## 🗑️ 雜訊（別重新討論）

- metrics 報告「冷啟動換種子 ARI 0.639」比基準低不是退步：圖密了一倍，冷啟動本來就不穩；正式流程走暖啟動 0.956。
- 維護輸出「subtopics: 236」是子題編號數，地圖上的子題配對是 631。
- `~/.ainote/tools/restore_usage_guard.log` 是收尾程式的紀錄，16:50 那行就是改回讓路的證據。

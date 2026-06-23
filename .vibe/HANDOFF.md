# Handoff：導入 Leiden 兩層聚類取代質心貪婪分群（Plan A 回補 + Plan B 階段 0–3b 完成，3c 待決）

> 產出時間：2026-06-24 06:44
> 前一會話最後狀態，給下一個會話接續用

## ✅ 這次完成了什麼

- **起因**：比對 GitHub `safishamsi/graphify` 後，確認可借鏡 Leiden 社群偵測改善 SeedNote 的聚類碎片化
- **Plan A 連結回補**：診斷出 50% note 是孤兒（根因＝connector 只在進來時連一次、單向、不回補），寫 `backfill_relink.py` 回補 15224 條邊，孤兒 3690→735，圖密度 ×4
- **階段 0**：`leiden_clusterer.py` 純函式兩層 Leiden + 7 個 smoke test（`tests/test_leiden_clusterer.py`）全過
- **階段 1**：`leiden_rebuild.py` shadow rebuild（唯讀），孤兒/小領域用 pgvector 質心 fallback 補歸
- **階段 2（Option C 平行層）**：新表 `leiden_assignments` / `leiden_communities`，`use_leiden_clustering` feature flag，graph.py flag 開時改用 Leiden 領域上色。**完全不碰舊 cluster/SuperCluster/draft**
- **階段 3a 命名**：`leiden_name.py` 自動命名，139 社群全有可讀名字（例：銷售文案與人性心理、時間複利投資智慧、AI協作與人性優勢）
- **階段 3b 治本**：`leiden_maintain.py` 週期性維護（回補孤兒→重建→命名新社群）+ persist_rebuild 名稱 carry-over（穩定狀態維護幾乎免 LLM，實測一輪僅 2 次新命名 vs 133）；config `leiden_auto_maintain_hours`（預設 0）+ queue_manager Stage 5 worker

成果：**2883 個碎片群 → 52~58 個有名字的領域 + 81 子題**，孤兒自動修復、命名自動沿用，全程非破壞、flag 預設關。

## 🚧 還沒做完 / 待決定

- **階段 3c（draft 搬到 Leiden 層）— 尚未做，刻意暫停**。把 draft 觸發從舊質心 cluster 換成 Leiden 領域/子題。這是動心臟、最不可逆的一步。
  - 卡在「該不該現在做」：Claude 建議先讓 Leiden 在 graph view 實跑 1~2 週驗證分群品質，再動 draft。使用者尚未在真實 graph view 用過。
  - 做的話也要走 Option C：平行觸發路徑 + flag，不碰舊 draft 觸發邏輯。

## 📌 關鍵決策（這次定下來的，下次別再爭論）

- 走 **Option C 平行層**，不取代舊資料（draft 有外鍵會斷鏈，全砍重建不可逆）
- 領域用 **coarse resolution = 1.0**、子題 fine = 2.0；小領域（<5則）折進最近大領域
- 孤兒/小領域用 **pgvector 質心 fallback** 補歸最近大領域錨點
- 回補維持 **門檻 0.65 + top-6**（比使用者正式 0.72 鬆，使用者同意保留以利 Leiden 召回）
- 名稱 **carry-over**（成員多數舊名繼承），避免每次維護重燒 LLM
- `max_connections_per_note` 已由 3 改 **6**（config.json）

## 📂 下個會話最重要的檔案

- `backend/app/services/ai/leiden_clusterer.py` — 純函式兩層 Leiden（核心演算法）
- `backend/app/services/ai/leiden_rebuild.py` — shadow/persist rebuild + 名稱 carry-over
- `backend/app/services/ai/leiden_maintain.py` — 週期性維護（治本）
- `backend/app/services/ai/leiden_name.py` — 自動命名
- `backend/app/models/leiden.py` — 平行層兩張表
- `backend/app/api/v1/graph.py` — `_leiden_coloring`（flag 開時生效）
- `docs/plan_b_leiden_migration.md` — 完整設計文件（含 3c 計畫）
- `backend/scripts/` — 全部 PoC/工具：leiden_poc / leiden_resolution_scan / connection_sparsity_diag / backfill_relink / leiden_rebuild_shadow / leiden_rebuild_apply / leiden_name_apply / leiden_maintain

## ⏭️ 下一步從哪繼續

**先進入「實際使用驗證」階段，不要直接做 3c：**

1. 在 `~/.ainote/config.json` 設 `"use_leiden_clustering": true`，重啟 backend
2. 在 graph view 用幾天，確認 52~58 個領域分得夠好
3. 滿意 → 設 `"leiden_auto_maintain_hours": 168`（每週自動維護，免重啟，最多 1 小時內生效）
4. 驗證 1~2 週、Leiden 品質穩定後 → **才開始階段 3c**（draft 搬 Leiden 層，走 Option C 平行觸發 + flag）

手動重跑分群：`cd backend && .venv/Scripts/python -X utf8 scripts/leiden_maintain.py`

## 🗑️ 這次會話的雜訊（下次別重新討論）

- 一度用 coarse=0.5，領域太寬（最大 1000+ 則、中位 2 則碎片尾巴）→ 已改 1.0 定案，別退回 0.5
- backfill 第一次 apply 撞 race condition（背景 pipeline 同時寫）→ 已加 `ON CONFLICT DO NOTHING` 解決
- 程式碼預設值（threshold 0.65、skip_verification True）與使用者實際 config（0.72、false）不同 → 已釐清，以 config.json 實際值為準
- 使用者與 Claude **並行開發、自己也會 commit**（如 04a6691 領域鳥瞰圖、9a26e71 自訂 API 引擎）→ 提交前先 `git status`，別重複 add

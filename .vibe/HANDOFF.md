# Handoff：Plan B Leiden 全做完(0–3b)+ graph view 大改造；3c 草稿測試失敗待除錯

> 產出時間：2026-07-01 04:56
> 前一會話最後狀態，給下一個會話接續用。上一份在 .vibe/handoff/archive/2026-06-24-0644.md

## ⚠️ 最重要：下一步從這裡開始

**3c（Leiden 子題生草稿）的小批測試失敗了，要先除錯：**
- 跑 `scripts/leiden_draft_trigger.py --apply --limit 3` → **0 篇草稿、輸出 0 bytes、進程死掉沒留錯誤，還留 18 個 claude.exe 殭屍**
- 機制本身 dry-run 完全 OK（66 子題符合門檻），問題出在 `--apply` 實際呼叫 ai_generate 時
- **除錯步驟**：
  1. 先清殭屍：`Get-Process claude | Stop-Process -Force`
  2. 用 unbuffered + 單 1 篇重跑看真錯誤：
     `cd backend && .venv/Scripts/python -X utf8 -u scripts/leiden_draft_trigger.py --apply --limit 1`
  3. 懷疑點：standalone script 呼叫 claude-agent-sdk 時的 event loop / circuit breaker / SDK init timeout（命名時曾踩過一次 "Control request timeout: initialize"）。對照 leiden_name.py（同樣走 run_once，那支成功了）找差異
  4. 修好後生 3 篇 → 打開 drafts 頁跟舊 cluster 草稿比品質 → 決定要不要全做（66 篇會燒不少 token）

## ✅ 這次會話完成了什麼（都已 commit 在 master）

- **Plan B 階段 0–3b 全做完**（Leiden 取代質心貪婪聚類，走 Option C 平行層、非破壞）
  - 0 純函式模組 + smoke test；1 shadow rebuild + 孤兒/小領域 fallback；2 平行層 + flag + graph 上色；3a 命名（139 社群）；3b 週期維護 + 名稱 carry-over
- **重跑 coarse=0.8**（領域更合併，銷售文案類併成 1087 則大領域）
- **graph view 大改造**：
  - 縮放/平移/縮放鈕；標籤改 hover 才顯示（消文字牆）；半徑 sqrt 縮放
  - view 切換：全部 / 孤島(0連結) / 樞紐(連結最多)；全域 degree
  - **局部圖譜**：點節點→看它+1-hop 鄰居，可逐層聚焦，有開筆記/返回鈕
  - **節點右鍵選單**：文章圖→開啟文章(`/drafts/{id}`)，筆記圖→開筆記+聚焦局部圖
  - **/domains 改讀 Leiden 領域**（51 領域泡泡，大小=筆記數，邊=跨領域連結數）
- **背景處理暫停開關** `processing_paused`（config flag，免重啟）
- **3c 機制建好**（leiden_draft.py + leiden_draft_trigger.py，dry-run 證明可跑）

## 📌 關鍵決策（別再爭論）

- Leiden 走 **Option C 平行層**，不碰舊 cluster/draft
- 領域 **coarse=1.0→0.8**（使用者要更合併）、子題 fine=2.0；小領域<5折進大領域
- 名稱 **carry-over**（穩定狀態維護幾乎免 LLM）
- graph 全局圖是門面，真價值在「Leiden 分群餵 draft(3c)」+ 孤島/樞紐/局部圖工具用
- 草稿生成要花 token → 先小批測品質再決定全做

## 📂 下個會話最重要的檔案

- `backend/app/workers/tasks/leiden_draft.py` ← 3c 生成器（要除錯的對象）
- `backend/scripts/leiden_draft_trigger.py` ← 觸發 runner（--apply --limit N）
- `backend/app/services/ai/leiden_{clusterer,rebuild,name,maintain}.py` ← Leiden 核心
- `backend/app/api/v1/graph.py` ← /data(view) /local /domains + _leiden_coloring
- `backend/scripts/leiden_maintain.py` ← 手動維護(回補+重建+命名)
- `frontend/app/graph/page.tsx` ← 縮放/局部圖/右鍵選單
- `docs/plan_b_leiden_migration.md` ← 完整設計
- 記憶：`project_leiden_clustering_poc.md` 有完整階段紀錄

## 🔧 目前環境狀態

- Docker postgres + redis：本會話有拉起（新視窗請先確認還在：`docker compose -f docker/docker-compose.yml ps`，沒在就 `up -d postgres redis`）
- backend/frontend：本會話跑著但會話結束可能已停。啟動：backend 走 `run_dev.py`（不可直接 uvicorn，需 ProactorEventLoop）；frontend `npm run dev`（port 3000 被佔→自動 3200）
- config.json：`use_leiden_clustering=true`、`processing_paused=true`、`max_connections_per_note=6`、`leiden_auto_maintain_hours=0`(關)
- 啟用 Leiden 上色已生效；要恢復處理筆記把 processing_paused 改 false

## ⏭️ 下一步指令（給新視窗）

1. 讀這份 .vibe/HANDOFF.md
2. 清殭屍 claude.exe → 用 `-u --limit 1` 重跑 3c 抓錯（見上方「最重要」）
3. 修好 → 生 3 篇 → 比品質 → 決定 3c 全做或調顆粒度
4. 若不碰 3c：可挑做 graph #2(領域成熟→輸出訊號) 或恢復背景處理

## 🗑️ 雜訊（別重議）

- git reflog 一度看似我的 commit 被 reset 掉，已查證 `b56cdae` 是現在 HEAD 祖先，**全部工作都在 master，沒丟**。editor/retrieval 的 commit 疊在我的工作之上，共存
- coarse 0.5 太寬、backfill race、預設值 vs 實際 config 不符——都已解決

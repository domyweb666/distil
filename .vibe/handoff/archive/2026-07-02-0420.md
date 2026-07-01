# Handoff：風格潤稿 feature 全做完(前後端+commit)，未跑真實 stack 實測

> 產出時間：2026-07-02 04:20
> 前一會話最後狀態，給下一個會話接續用。上一份（Leiden 3c 待除錯）在 .vibe/handoff/archive/2026-07-01-0456.md

## ⚠️ 最重要：下一步從這裡開始

**風格潤稿功能已 code-complete 並 commit（`b514917`），但完全沒跑真實 stack 實測。** 下一步是端到端跑一輪：

1. 確認 Docker：`docker compose -f docker/docker-compose.yml ps`，沒在就 `up -d postgres redis`
2. **重啟 backend**（走 `run_dev.py`，不可直接 uvicorn）→ `init_db()` 的 `create_all` 會自動建 `writing_styles` 表，新路由才生效
3. frontend `npm run dev`（port 3000 被佔會自動 3200）
4. 開 `/writing-styles` → 新增 → 貼幾篇文稿 → 「儲存並訓練」→ 看進度%跟畫像合不合理 → 命名
5. 到 `/drafts` 選一篇 → 點「風格潤飾」→ 選風格 → 看改寫品質、來源區塊有沒有被弄壞、原文有沒有存進版本可還原

**若實測出問題的可疑點**：train/apply-style 都是**同步等 LLM**（走 `run_once`），Windows 上 standalone/同步呼叫 claude-agent-sdk 曾踩過 event loop / SDK init timeout（見上一份 handoff 的 3c 坑）。但這次是走 FastAPI 進程內（ProactorEventLoop 已在 run_dev.py patch），跟 standalone script 不同，理論上沒事——若卡住先查這裡。

## ✅ 這次會話完成了什麼（都已 commit 在 master：`b514917`）

- **風格潤稿功能，前後端全套**。流程：貼文稿 → Claude 萃取風格畫像 → 顯示「抓到幾成%」+ 缺什麼 → 命名 → 草稿一鍵「風格潤飾」重寫成該聲音，原文存版本可還原
- 後端新增：`models/writing_style.py`、`schemas/writing_style.py`、`services/ai/writing_style_prompts.py`、`services/ai/writing_style_service.py`、`api/v1/writing_styles.py`、`db/migrations/versions/0005_writing_styles.py`
- 後端改動：`config.py`（3 旋鈕）、`main.py`（註冊 router）、`models/__init__.py`、`api/v1/drafts.py`（`apply-style` endpoint + `_split_sources`）、`docs/tuning.md`（7.6 節）
- 前端新增：`app/writing-styles/page.tsx`、`components/drafts/StyleRefineDialog.tsx`
- 前端改動：`lib/api.ts`（writingStyles + applyStyle + 型別）、`Sidebar.tsx`（導航）、`app/drafts/page.tsx`（潤飾按鈕+mutation+dialog）
- 靜態驗證通過：後端 import + 路由註冊 + `_split_sources` 單測；前端 `tsc --noEmit` 零錯誤

## 📌 關鍵決策（別再爭論）

- **進度%不是真訓練**：`readiness = 0.5×min(100,樣本字數/3000×100) + 0.5×Claude信心分`（信心分＝Claude 回報「特徵夠不夠鮮明」）。目標字數 `writing_style_target_chars` 可調
- **train + apply-style 都走同步 endpoint**（前端長 timeout+loading），刻意不碰背景 worker 狀態機（危險區 #2）
- **潤飾只改正文，來源筆記區塊原封不動**：後端 `_split_sources` 複製前端 `splitDraftContent` 的切法，保護 `[n]` 註腳與 note id
- 潤飾模型用 `draft_model`（Sonnet 4.6），不降 Haiku——風格改寫吃品質（使用者拍板）
- 潤飾 prompt 內建 `ANTI_AI_VOICE_RULES` 當底線，目標風格畫像優先
- 本機不用手動跑 migration，`create_all` 自動建表；0005 給正式環境對齊

## 📂 下個會話最重要的檔案

- `backend/app/services/ai/writing_style_service.py` ← 萃取畫像/算進度/潤飾核心（`compute_readiness`、`polish_draft`）
- `backend/app/services/ai/writing_style_prompts.py` ← 萃取+潤飾 prompt
- `backend/app/api/v1/writing_styles.py` ← CRUD + /train
- `backend/app/api/v1/drafts.py` ← `apply_style` endpoint + `_split_sources`（來源切分）
- `frontend/app/writing-styles/page.tsx` ← 風格管理頁
- `frontend/components/drafts/StyleRefineDialog.tsx` ← 草稿潤飾 dialog
- `docs/tuning.md` 7.6 節 ← 旋鈕與進度公式說明

## 🚧 還有一條更早的待辦線（別忘了）

上一會話的 **Leiden 3c（子題生草稿）除錯還沒做完** — 完整脈絡在 `.vibe/handoff/archive/2026-07-01-0456.md`。跟本次風格潤稿無關，是獨立的另一條線，要接可從那份 handoff 的「最重要」段開始。

## 🔧 目前環境狀態

- config.json 沿用上會話：`use_leiden_clustering=true`、`processing_paused=true`（背景處理暫停中，風格潤稿不受影響，因為是同步 API 不靠 worker）、`max_connections_per_note=6`
- backend/frontend：本會話沒有拉起實測，狀態未知，新視窗要自己啟動
- 未跑過任何 DB migration；`writing_styles` 表要等 backend 重啟 `create_all` 才會生出來

## ⏭️ 下一步指令（給新視窗）

1. 讀這份 .vibe/HANDOFF.md
2. 拉起 stack（docker → backend run_dev.py → frontend）
3. 走一遍：/writing-styles 訓練一個風格 → /drafts 潤飾一篇 → 檢查品質/來源區塊/版本還原
4. 有 bug 就修；沒問題可考慮加「從現有筆記/草稿選樣本」（第一版沒做，只有貼文字+上傳檔）

## 🗑️ 雜訊（別重議）

- 訓練「進度%」要不要用真 fine-tune —— 不用，LLM 沒法 fine-tune，已定案用代理指標
- 潤飾要不要走背景 worker + SSE —— 不用，同步 endpoint 更簡單且避開 worker 狀態機
- 樣本來源第一版只做「貼文字 + 上傳 .md/.txt」，「從筆記/草稿選」延後

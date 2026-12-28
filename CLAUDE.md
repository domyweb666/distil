# CLAUDE.md — Distil / AI NOTE

> 這份文件是給 **Claude Code** 讀的員工手冊。啟動時會預先載入。  
> 使用者偏好簡潔、快速迭代、勇敢去做，不喜歡過度解釋。

---

## 專案定位

**Distil (AI NOTE)** — 個人知識管理系統。使用者把零散筆記（文字、PDF、網頁、YouTube 轉錄）餵給它，系統自動：抽取語義 → 聚類 → 跨領域連結 → 在概念成熟時產出結構化草稿（draft）。

核心資料流：`Note → Cluster → SuperCluster → Draft / LearningPath`

---

## Tech Stack 快照

- **Backend**：FastAPI + Python 3.10+ + SQLAlchemy 2.0 (aiosqlite)
- **DB**：SQLite + sqlite-vec（單檔 `~/.ainote/data/ainote.db`，向量 OpenAI 1536 維或本機 768 維，一個庫只能一種）。
  2026-07-12 從 PostgreSQL+pgvector 遷來（為打包桌面版）；schema 真相在 `init_db`
  （create_all + 手動 ALTER 兜底），alembic 是 PG 時代遺跡、不再使用。
  向量欄位與 similarity()/greatest() 註冊都在 `app/db/vector_sqlite.py`。
- **LLM**：
  - Anthropic Claude（透過 `claude-agent-sdk` CLI，非 Messages API 直連）
- **語意引擎（embedding）二選一**：OpenAI `text-embedding-3-small`，或本機 `gte-multilingual-base`
  （onnxruntime，免金鑰，使用者按了才下載）。切換流程見 `services/ai/embedding_switch.py`。
  OpenAI 金鑰另外也用於 podcast 轉錄
- **Queue**：in-process asyncio workers（不是 Celery）+ circuit breaker
- **Frontend**：Next.js 14 App Router + TypeScript + Tailwind + React Query v5
- **SSE**：即時通知用 Server-Sent Events

---

## 目錄地圖

```
backend/                  # FastAPI 主體
  app/
    api/v1/              # REST endpoints
    models/              # SQLAlchemy ORM
    services/ai/         # ← AI 邏輯核心（analyzer/connector/draft/supercluster）
    workers/             # ← async 背景 worker + queue_manager
    db/, schemas/, config.py
frontend/                 # Next.js 14 正式版
frontend-legacy/          # 🔴 舊版，untracked，不要碰
docker/                   # 🔴 PG 時代遺跡（已遷 SQLite，不再需要 Docker）
autoresearch/             # 獨立子系統
```

---

## 核心指令

```bash
# 一鍵啟動（Windows）
start-ai-note.bat

# 拆開跑（不需要 Docker——DB 是 SQLite 單檔）
cd backend && .venv/Scripts/python -X utf8 run_dev.py   # ← Windows 必須走 run_dev.py，不要直接 uvicorn
cd frontend && npm run dev

# DB schema：啟動時 init_db 自動處理（create_all + ALTER 兜底），沒有 migration 指令
# 一次性 PG→SQLite 資料搬遷（已於 2026-07-12 執行過）：scripts/migrate_pg_to_sqlite.py
```

- Backend API docs：<http://127.0.0.1:8000/docs>
- Frontend：<http://localhost:3200>（port 3000 被本機保留，dev server 固定走 3200）

---

## 寫作風格（禁止 AI 味）

本專案產出任何「給人讀的中文文稿」（README、`docs/*.md`、教學文、PR 描述、使用者面對的錯誤訊息與文案、對話中的文稿草稿）前，**必須先讀並遵守** `~/.claude/skills/domi-longform-to-notion/references/anti-ai-voice.md`。AI 味一票否決。

不適用：程式碼、commit message、技術 log、純結構性清單、API 規格表。

---

## 風格鐵律

1. **Async-first**：所有 DB / LLM / HTTP 呼叫都用 `async`。禁止同步 DB session。
2. **LLM 呼叫統一入口**：新的 Claude 邏輯一律透過 `backend/app/services/ai/claude_code_client.py` 的 `run_once()`，**不要直接 `from anthropic import ...`**。這層負責 token 計帳、失敗重試、circuit breaker。
3. **Embedding 成本敏感**：short note（< 100 字）會跳過 Claude analyzer 直接走規則式。不要拿掉這條優化。
4. **Model ID 不要硬寫**：所有模型名稱透過 `config.py` 的 `analyzer_model` / `connector_model` / `draft_model` 取得。詳見下方「危險區 #3」。

---

## 🔴 危險區（動前先問我）

1. **`frontend-legacy/`** — 舊版代碼，untracked。不是現役，不要讀也不要改。
2. **四個 worker 之間的狀態交接**（`workers/queue_manager.py` + `tasks/*.py`）— Note 的 status 機器是 `pending → processing → linking_pending → ready / error / junk`，跨 worker 改狀態時要整段看過。
3. **`config.py` 的 `_LEGACY_MODEL_MARKERS` 與 `_normalize_anthropic_model`** — 舊用戶的 config.json 還存著 `claude-3-5-haiku-20241022` 這類已下架 ID，這段是自動升級邏輯。**絕對不要刪**，只能加新的 legacy marker。
4. **`analyzer.py` 的 3000 字截斷**（commit 42dcf84）— 降低 concept 稀釋。不要放寬回 4000。
5. **`skip_connector_llm_verification` 預設 True** — 省錢但會產生假連結。改動預設值前請先討論。

---

## 📋 使用者自訂工作守則（Workflow Rules）

這三條由使用者親自訂定，優先級高於一般開發習慣：

### 規則 1：重大變更前先備份到 git

動手之前先：
```bash
git status                                    # 確認工作區狀態
git add -A && git commit -m "backup before <變更描述>"   # 建立還原點
```

**觸發場景**：
- 跨多檔的重構（> 3 個檔案）
- 資料庫 migration（新增 / 修改 Alembic 檔）
- 刪除既有功能或整個檔案
- 升級核心套件版本（FastAPI、SQLAlchemy、Next.js、claude-agent-sdk）

**不需要觸發**：單檔 bug fix、加註解、小 typo。

### 規則 2：修改前先確認測試能跑

**現實狀況**（2026-07-11 更新）：測試套件在 `backend/tests/`，約 95 個 pytest，全部是不需 DB / 不需真 LLM 的 smoke test，約 10 秒跑完：

```bash
cd backend && .venv/Scripts/python -X utf8 -m pytest tests/ -q
```

這條規則實際執行為：
- 動到 AI pipeline（`services/ai/*`）、worker（`workers/*`）、threshold 邏輯（`config.py` 的 property）之前 → **先跑一次全套測試確認基準是綠的**；改完再跑一次
- 新增這三類邏輯 → 跟著補對應的 smoke test（照 `tests/` 現有慣例：monkeypatch 掉 DB 與 LLM，只測純邏輯）
- 若變更面積極小（改單一函式的一行）→ 至少手動跑一次 `uvicorn` 啟動 + 打一個 API endpoint 驗證
- 若使用者說「這次先跳過測試」→ 遵從，但在變更後的 summary 明確標註 "未測試" 以利 review

### 規則 3：動態規則管理

發現以下情況時，**主動建議**使用者擴充 `docs/` 下的文檔，而非只在對話中提一次：

- 同類型錯誤出現第二次 → 建議寫進 `docs/lessons_learned.md`
- 新增了一個常用指令或工作流 → 建議補進 `CLAUDE.md` 的「核心指令」
- 發現新的 threshold / 成本旋鈕 → 建議更新 `docs/tuning.md`
- 有跨多檔的架構決策 → 建議更新 `docs/design.md`
- 規則文檔類別不夠用（例如開始有前端規範需求）→ 建議新建 `docs/frontend.md` 之類

**動態規則意思是**：這套 scaffolding 不是刻在石頭上的，你有權建議演進。但**新建或大幅修改前先問使用者一聲**，不要靜默變動。

---

## 升級路徑（未來）

規則 1、2 目前是「軟約束」（Claude 自覺遵守）。若某天 Claude 忘記了第三次，就改寫到 `.claude/settings.json` 的 hooks，讓 harness 在 Edit/Write/Bash 前強制攔截 — 那時再找使用者討論。

---

## 搭配文檔

- [`docs/design.md`](docs/design.md) — 系統架構、資料流、狀態機
- [`docs/RELEASE.md`](docs/RELEASE.md) — 桌面版出包 SOP 與踩坑（出新版先讀這份）
- [`docs/tuning.md`](docs/tuning.md) — threshold / 成本旋鈕清單
- [`docs/lessons_learned.md`](docs/lessons_learned.md) — 踩坑紀錄
- [`README.md`](README.md) — 使用者導向說明（不是給 AI 看的）

# SeedNote — Cognitive Sanctuary

> **你的個人知識庫，由 AI 主動整理** — 筆記自動分析、連結、聚類，AI 發掘盲點與矛盾，讓知識越積累越豐富。
>
> **Your personal knowledge base, actively organized by AI** — notes are automatically analyzed, connected, and clustered. The AI surfaces blind spots and contradictions, growing smarter as your knowledge grows.

[![License: BSL 1.1](https://img.shields.io/badge/License-BSL%201.1-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-green.svg)](https://python.org)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg)](https://nextjs.org)
[![Claude](https://img.shields.io/badge/Powered%20by-Claude%20(Anthropic)-orange.svg)](https://anthropic.com)

---

## 目錄 / Table of Contents

- [功能特色 / Features](#功能特色--features)
- [系統架構 / Architecture](#系統架構--architecture)
- [快速開始 / Quick Start](#快速開始--quick-start)
- [設定 / Configuration](#設定--configuration)
- [技術棧 / Tech Stack](#技術棧--tech-stack)
- [授權 / License](#授權--license)

---

## 功能特色 / Features

### 🧠 三階段 AI 自動分析 / 3-Stage AI Pipeline

每篇筆記存入後，自動進入：

Every note triggers automatic:

| 階段 | Stage | 說明 |
|------|-------|------|
| Stage 1 | Analyze | Claude 萃取摘要、標籤、重要性評分 |
| Stage 2 | Connect | pgvector 語意搜尋 + Claude 驗證，找出相關筆記連結 |
| Stage 3 | Cluster | 自動聚類，觸發文章草稿生成 |

### 📝 AI 草稿生成 / AI Draft Generation

叢集達到門檻後自動生成三種分析：

When a cluster reaches threshold, three analyses are generated automatically:

- **文章草稿 (Article)** — 整合叢集筆記，生成可編輯的長文草稿
- **缺漏分析 (Gap Analysis)** — 找出該主題你尚未探索的知識盲點
- **矛盾分析 (Contradiction Analysis)** — 找出筆記間的觀點衝突與矛盾

### 💬 AI 知識助理 / AI Knowledge Assistant

右下角浮動按鈕呼叫 AI 聊天面板，基於你的筆記庫回答問題：

Floating button opens an AI chat panel — answers grounded in your own notes:

- 「幫我整理這個主題的重點」
- 「我在這個領域還有哪些盲點？」
- 「找出這些筆記的矛盾之處」
- Streaming 即時回答，附來源筆記引用
- **回饋迴圈**：好的 AI 回答可以一鍵存為筆記，回流分析 pipeline

### 🔄 知識回饋迴圈 / Knowledge Feedback Loop

受 Andrej Karpathy 的知識庫系統啟發 — AI 的回答存回筆記庫，讓知識庫越問越豐富。

Inspired by Karpathy's knowledge base approach — AI answers flow back into the note database, enriching it with each conversation.

### 📥 多格式匯入 / Multi-format Ingestion

- PDF（文字提取 + OCR 備援）
- 圖片（Tesseract OCR，支援中文）
- YouTube / Podcast（自動字幕擷取）
- 純文字 / Markdown
- API Capture（瀏覽器擴充套件 / 書籤列）

---

## 系統架構 / Architecture

```
┌─────────────────────────────────────────────────────┐
│                    Frontend (Next.js 14)              │
│  筆記 / 草稿 / 缺漏 / 矛盾 / AI Chat / 設定          │
└────────────────────┬────────────────────────────────┘
                     │ REST API + SSE Streaming
┌────────────────────▼────────────────────────────────┐
│                 Backend (FastAPI)                     │
│  ┌──────────┐  ┌──────────┐  ┌────────────────────┐ │
│  │ Ingestion│  │ AI Svc   │  │ Background Queue   │ │
│  │ Pipeline │  │ Analyzer │  │ Stage 1 → 2 → 3    │ │
│  └──────────┘  │ Connector│  └────────────────────┘ │
│                │ Drafter  │                          │
│                │ Chat RAG │                          │
│                └──────────┘                          │
└────────────────────┬────────────────────────────────┘
          ┌──────────┴──────────┐
  ┌───────▼──────┐    ┌────────▼───────┐
  │ PostgreSQL   │    │  Anthropic API  │
  │  + pgvector  │    │  + OpenAI API   │
  └──────────────┘    └────────────────┘
```

**AI 流程 / AI Flow:**
1. 筆記存入 → Stage 1 (Claude Haiku) 分析摘要與標籤
2. 嵌入向量 (OpenAI `text-embedding-3-small`) 存入 pgvector
3. Stage 2 (pgvector cosine search + Claude Haiku 驗證) 建立筆記連結
4. Stage 3 自動聚類 → Claude Sonnet 生成草稿 / 缺漏 / 矛盾分析
5. Chat RAG：向量搜尋 + ILIKE 關鍵字搜尋 → Claude Haiku 串流回答

---

## 快速開始 / Quick Start

### 前置需求 / Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/)（PostgreSQL + pgvector）
- [Python 3.11+](https://python.org)
- [Node.js 18+](https://nodejs.org)
- Anthropic API Key（[取得](https://console.anthropic.com)）
- OpenAI API Key（[取得](https://platform.openai.com)，用於嵌入向量）

### Windows 一鍵啟動 / Windows Quick Launch

```bat
# 1. 設定 API 金鑰（第一次執行）
# 前往 http://localhost:8000/api/v1/settings 或直接編輯 ~/.ainote/config.json

# 2. 雙擊啟動腳本
start-ai-note.bat
```

### 手動安裝 / Manual Setup

```bash
# 1. Clone
git clone https://github.com/domyweb666/ainote.git
cd ainote
git submodule update --init --recursive   # frontend submodule

# 2. 資料庫 / Database
cd docker
docker compose up -d postgres

# 3. 後端 / Backend
cd backend
python -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# 4. 前端 / Frontend
cd frontend
npm install
npm run dev                     # http://localhost:3000
```

### 首次設定 API 金鑰 / First-time API Key Setup

開啟設定頁 `http://localhost:3000/settings` 填入：

Open settings at `http://localhost:3000/settings` and enter:

| 欄位 | 說明 |
|------|------|
| Anthropic API Key | Claude 分析、連結、草稿生成、Chat |
| OpenAI API Key | 嵌入向量（`text-embedding-3-small`） |

> 金鑰儲存在本機 `~/.ainote/config.json`，**不會**上傳或提交至 git。
>
> Keys are stored locally at `~/.ainote/config.json` — **never** committed to git.

---

## 設定 / Configuration

所有設定可在 `/settings` 頁面調整，或直接編輯 `~/.ainote/config.json`：

All settings are configurable via `/settings` or by editing `~/.ainote/config.json`:

| 設定 | 預設值 | 說明 |
|------|--------|------|
| `analyzer_model` | `claude-haiku-4-5-20251001` | Stage 1 分析模型 |
| `connector_model` | `claude-haiku-4-5-20251001` | Stage 2 連結驗證模型 |
| `draft_model` | `claude-sonnet-4-6` | 草稿生成模型 |
| `chat_model` | `claude-haiku-4-5-20251001` | AI Chat 回答模型 |
| `connection_similarity_threshold` | `0.65` | 向量相似度門檻（連結建立） |
| `min_cluster_notes_for_draft` | `2` | 叢集觸發草稿的最少筆記數 |
| `draft_max_chars_per_note` | `2500` | 草稿 prompt 每篇筆記字元上限 |
| `skip_connector_llm_verification` | `false` | 跳過 Claude 連結驗證（省錢模式） |

---

## 技術棧 / Tech Stack

### Frontend
- **Next.js 14** (App Router) + TypeScript
- **Tailwind CSS** (Material You 色彩系統)
- **TanStack Query** (資料同步)
- **lucide-react** (圖示)

### Backend
- **FastAPI** + Python 3.11
- **SQLAlchemy 2** (async ORM)
- **PostgreSQL 16** + **pgvector** (語意搜尋)
- **asyncio** 背景工作佇列（無需 Celery/Redis）

### AI
- **Anthropic Claude** (Haiku 4.5 / Sonnet 4.6) — 分析、連結、草稿、Chat RAG
- **OpenAI** (`text-embedding-3-small`) — 嵌入向量

### 文件處理 / Document Processing
- **PyMuPDF** — PDF 解析
- **pytesseract** + **Pillow** — OCR（中英文）
- **youtube-transcript-api** / **yt-dlp** — YouTube 字幕
- **BeautifulSoup4** — 網頁擷取

---

## 截圖 / Screenshots

> *截圖和 Demo GIF 即將加入 / Screenshots and Demo GIF coming soon*

---

## 授權 / License

本專案採用 **Business Source License 1.1 (BSL 1.1)**：

This project is licensed under the **Business Source License 1.1 (BSL 1.1)**:

- ✅ 個人使用、非商業用途、開源專案 — 免費使用
- ✅ Personal, non-commercial, and open-source use — free
- ❌ 商業用途（SaaS、產品內嵌、付費服務）需取得授權
- ❌ Commercial use (SaaS, embedding in products, paid services) requires a license
- 📅 2029-01-01 自動轉為 Apache 2.0
- 📅 Converts to Apache 2.0 on 2029-01-01

商業授權洽詢 / Commercial licensing: [GitHub](https://github.com/domyweb666/ainote)

---

<p align="center">
  <sub>Built with Claude · Powered by pgvector · Inspired by how knowledge actually grows</sub>
</p>

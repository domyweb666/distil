# Distil

> **把散落的筆記變成有結構的知識** — 你只管記錄，AI 幫你整理、串連、找盲點。

> **Turn scattered notes into structured knowledge** — you capture, AI organizes, connects, and finds what you're missing.

[![License: BSL 1.1](https://img.shields.io/badge/License-BSL%201.1-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-green.svg)](https://python.org)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg)](https://nextjs.org)
[![Claude](https://img.shields.io/badge/Powered%20by-Claude%20(Anthropic)-orange.svg)](https://anthropic.com)

---

## 這是什麼？/ What is this?

你是否有過這樣的經驗：看了很多文章、做了很多筆記，但散落各處，根本不知道自己到底懂了什麼、還缺什麼？

**Distil 解決這個問題。**

你把任何來源的筆記丟進去（文字、PDF、圖片、YouTube 影片、Podcast），AI 會自動：

1. **分析每篇筆記** — 產生標題、摘要、標籤
2. **找出筆記之間的關聯** — 你三個月前寫的筆記跟今天看的文章有什麼關係？AI 幫你串起來
3. **分群整理** — 同一主題的筆記自動歸為一組
4. **幫你寫文章草稿** — 你不用從空白頁開始，AI 把同主題的筆記整合成一篇完整的初稿
5. **找出知識盲點** — 告訴你「關於這個主題，你可能還漏了什麼」
6. **發現矛盾** — 你的筆記之間有衝突的觀點嗎？AI 幫你找出來

**你還可以直接問 AI 問題**，它會翻閱你所有的筆記來回答——不是通用的 ChatGPT 回答，而是基於「你自己的知識庫」的回答。

---

## 用了會得到什麼？/ What do you get?

| 痛點 | Distil 怎麼幫你 |
|------|-------------------|
| 筆記越來越多，但沒有整理 | AI 自動加標題、摘要、標籤，不用你動手 |
| 不知道哪些筆記有關聯 | AI 自動建立筆記之間的連結，附上關聯說明 |
| 想寫文章但不知從何下手 | AI 把同主題筆記整合成文章草稿，你只需修改 |
| 不確定自己是否有知識盲點 | 「缺漏分析」告訴你這個主題你還沒涵蓋什麼 |
| 筆記之間觀點矛盾但沒發現 | 「矛盾分析」找出衝突，幫你釐清思路 |
| 想問特定問題但 ChatGPT 不知道你的脈絡 | AI 助理基於你的筆記回答，引用具體來源 |

---

## 軟體操作指南 / How to Use

### Step 1: 擷取筆記

在首頁的輸入框直接打字，按 `Ctrl+Enter` 送出。也可以點右側按鈕上傳 PDF、圖片、音檔。

想要一次匯入大量筆記？到側欄的 **匯入** 頁面，支援：
- **Notion** 匯出的 ZIP（Markdown & CSV 格式）
- **Google Keep** 從 Google Takeout 匯出的 ZIP
- 任何包含 `.txt` / `.md` / `.pdf` 的 ZIP 檔

> 匯入後每篇筆記會進入自動分析佇列，你可以在「筆記」頁面看到處理進度。

### Step 2: 等待 AI 自動分析

筆記存入後，背景自動開始三階段處理：

```
你的筆記 → [Stage 1 分析] → [Stage 2 連結] → [Stage 3 聚類]
              ↓                 ↓                 ↓
          標題/摘要/標籤    找到相關筆記       同主題歸為一組
                                                  ↓
                                          自動生成文章草稿
                                          自動產生缺漏分析
                                          自動產生矛盾分析
```

在「筆記」頁面的頂部可以看到佇列狀態：幾篇等待中、幾篇處理中、預估完成時間。

### Step 3: 查看筆記與連結

到 **筆記** 頁面，點擊任一筆記，右側面板會顯示：
- AI 產生的標題和摘要
- 自動標記的標籤（可手動增減）
- **相關筆記** — AI 找到的關聯筆記，每個都附有關聯強度和說明

你可以用頂部搜尋欄做**語意搜尋**——不只是關鍵字比對，而是理解你要找的意思。

### Step 4: 閱讀 AI 生成的草稿

到 **草稿** 頁面，查看 AI 自動整合的文章。同一個主題的筆記越多，生成的草稿越完整。

你可以：
- 直接在編輯器中修改草稿
- 不滿意的話點「重新生成」，AI 會重寫
- 改完後標記為「完成」或「封存」

### Step 5: 檢視盲點與矛盾

- **缺漏** 頁面 — 每個主題叢集的知識盲點分析。AI 會告訴你：「關於這個主題，你可能還需要了解 X、Y、Z」
- **矛盾** 頁面 — 你的筆記之間有衝突的觀點、數據不一致、邏輯矛盾

### Step 6: 跟 AI 助理對話

點擊右下角的聊天按鈕，打開 AI 對話面板。你可以問：

- 「幫我整理區塊鏈相關筆記的重點」
- 「我在機器學習這個領域還有哪些盲點？」
- 「比較我筆記中對 A 和 B 的不同看法」

AI 會搜尋你的筆記庫，引用具體的筆記來回答。好的回答可以點「存為筆記」按鈕，讓它回流到你的知識庫。

---

## 安裝與啟動 / Setup

### 一般使用者：下載桌面版

到 [Releases](https://github.com/domyweb666/distil/releases) 下載安裝檔（Windows 是 `.exe`、Mac 是 `.dmg`），照 [安裝說明](docs/INSTALL.md) 走。桌面版不需要 Docker、不需要裝 Python 和 Node.js。

### 開發者：從原始碼跑

需要準備：

| 項目 | 用途 | 取得方式 |
|------|------|----------|
| Python 3.10+ | 後端伺服器 | [下載](https://python.org) |
| Node.js 18+ | 前端網頁 | [下載](https://nodejs.org) |
| Claude Code（或 Anthropic API Key） | AI 分析與對話 | [安裝](https://claude.com/claude-code) |
| OpenAI API Key | 筆記向量化（語意搜尋用） | [申請](https://platform.openai.com) |

資料庫是 SQLite 單檔（`~/.ainote/data/ainote.db`），啟動時自動建立，不需要 Docker。

```bash
# 1. 下載專案
git clone https://github.com/domyweb666/distil.git
cd distil

# 2. 啟動後端
cd backend
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows:
# .venv\Scripts\activate
pip install -r requirements.txt
python run_dev.py

# 3. 啟動前端（另開一個終端機）
cd ../frontend
npm install
npm run dev
```

打開瀏覽器前往 **http://localhost:3200**。

> **Windows 使用者**：也可以直接雙擊 `start-ai-note.bat`，一鍵啟動全部。

### 首次設定 API 金鑰

1. 打開 http://localhost:3200/settings
2. 填入你的 **Anthropic API Key** 和 **OpenAI API Key**
3. 按「儲存」，看到綠色勾號表示設定成功

> 金鑰儲存在你的電腦 `~/.ainote/config.json`，不會上傳到任何地方。

---

## 進階設定 / Advanced Settings

在設定頁面底部有進階選項，通常不需要改，但可以微調：

| 設定 | 說明 | 預設 |
|------|------|------|
| 連結相似度門檻 | 越高 = 只有非常相關的筆記才建立連結 | 0.65 |
| 每筆記最大連結數 | 限制每篇筆記的關聯數量 | 3 |
| 跳過 AI 連結驗證 | 開啟可省 85% AI 成本，但連結品質稍降 | 關閉 |
| 叢集觸發門檻 | 概念分數達多少才自動生成草稿 | 10 |
| 最少筆記數 | 叢集內至少幾篇筆記才觸發草稿 | 2 |

---

## 系統架構 / Architecture

```
┌──────────────────────────────────────────────────┐
│              前端 Frontend (Next.js 14)            │
│  首頁 / 筆記 / 草稿 / 缺漏 / 矛盾 / AI Chat / 設定 │
└──────────────────┬───────────────────────────────┘
                   │ REST API + SSE Streaming
┌──────────────────▼───────────────────────────────┐
│              後端 Backend (FastAPI)                │
│                                                   │
│  匯入處理 → AI 分析 → 背景佇列 (Stage 1→2→3)       │
│                                                   │
└──────────────────┬───────────────────────────────┘
         ┌─────────┴─────────┐
  ┌──────▼──────┐    ┌──────▼───────┐
  │   SQLite    │    │ Claude Code  │
  │ + sqlite-vec│    │ + OpenAI API │
  └─────────────┘    └──────────────┘
```

**技術棧：** Next.js 14 + TypeScript, FastAPI + Python, SQLite + sqlite-vec, Claude (Haiku 4.5 / Sonnet 4.6), OpenAI Embeddings

---

## 授權 / License

**Business Source License 1.1 (BSL 1.1)**

- 個人使用、學習、非商業開源專案 — **免費使用**
- 商業用途（SaaS、內嵌產品、付費服務）— **需另行授權**
- 2029-01-01 自動轉為 Apache 2.0 開源授權

商業授權洽詢：[GitHub](https://github.com/domyweb666/ainote)

---

<p align="center">
  <sub>Built with Claude · Powered by pgvector · Inspired by how knowledge actually grows</sub>
</p>

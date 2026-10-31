# 筍記

> 你只管把筆記種下去。筍記幫你整理、串起來，題目熟了就長出一篇文章，一個領域長得夠多，還能編成一本書。

> Sunji: plant your notes, harvest articles and books. You capture, Sunji organizes, connects, and writes.

[![License: BSL 1.1](https://img.shields.io/badge/License-BSL%201.1-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-green.svg)](https://python.org)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg)](https://nextjs.org)

Windows 與 Mac 桌面版，資料全部放在你自己的電腦裡，一個 SQLite 檔。AI 用你自己的 Claude 或 OpenAI 帳號跑，沒有伺服器，沒有月費。

筍記以前叫 Distil（更早叫 SeedNote、AI NOTE）。從 v1.1.8 起安裝檔、捷徑、工作管理員都叫筍記；程式檔仍是 `Distil.exe`，功能一樣。裝新版時舊的 Distil 會自動移除，筆記資料不動。

![收成](docs/screenshots/01-harvest.png)

---

## 它幫你做什麼

你看書、看文章、聽 Podcast，順手記下的東西散在各處。三個月後你知道自己看過很多，卻說不出自己到底懂了什麼。筍記處理的就是這段距離。

把筆記丟進去之後，背景會自動跑這條流程：

```
種下筆記 → 分析（標題、摘要、標籤）→ 連結（找出相關的舊筆記）→ 分群（同主題歸在一起）
                                                                    ↓
                                                      題目熟了，自動長出一篇文章
                                                                    ↓
                                                一個領域的文章夠多時，編成一本書
```

你會得到：

- 每則筆記都有標題、摘要、標籤，和一排「跟它有關的其他筆記」
- 同一個主題的筆記累積到一定數量，AI 自動寫一篇文章，附上用到哪幾則筆記
- 一張知識地圖，看得出你在哪個領域累積最多、哪些還沒寫進文章
- 一個會翻你筆記的 AI 對話，回答時引用具體的那一則，而且可以把好的回答存回筆記庫
- 自己的寫作風格：餵幾篇你寫過的文章，之後長出來的文章會照你的口氣來
- 一本書：挑一個領域，AI 先排目錄，你調整順序，再逐章寫出來

---

## 四個地方

側欄只有四項，照筆記的一生排：

| 頁面 | 快捷鍵 | 做什麼 |
|---|---|---|
| 收成 | Ctrl+1 | 首頁。今天長出幾篇、最近的文章、哪些主題快熟了。底下有「編成一本書」和「出個題目寫一篇」的入口 |
| 種下 | Ctrl+2 | 所有筆記、處理進度、語意搜尋。點一則看摘要、標籤、相關筆記 |
| 長出 | Ctrl+3 | 知識地圖。領域、子題、每個子題有幾則筆記、哪些已經寫進文章 |
| 問問 | Ctrl+4 | 問任何問題，AI 翻你的筆記回答並引用來源 |

從收成點進去還有：

- 文章：AI 長出來的文章。可編輯、重新生成、用你的風格潤飾、匯出成 Word、Markdown、HTML、純文字
- 書：挑一個領域編成書。AI 排目錄，你改章節，逐章或一鍵全寫，最後加一章總結
- 主題寫作：你出題目，AI 從筆記庫找材料、給幾個切入角度，再寫成文章。可以貼外部材料進來一起用

![文章](docs/screenshots/04-drafts.png)

![書](docs/screenshots/05-books.png)

![知識地圖](docs/screenshots/03-map.png)

---

## 筆記怎麼進來

收成頁最上面那格直接打字，Ctrl+Enter 送出。或者上傳 PDF、圖片（自動 OCR）、Word，也可以貼 YouTube 或 Podcast 連結，會自動抓轉錄文字。

要搬整個筆記庫，到「種下」頁右上角的「匯入」：

- Obsidian 或 Logseq vault，直接選資料夾
- Notion 匯出的 ZIP
- Google Keep（Google Takeout）
- Evernote `.enex`
- Apple Notes 匯出的 HTML
- 任何裝著 `.md` `.txt` `.html` `.docx` `.rtf` `.pdf` 的 ZIP，巢狀 ZIP 也行

重複的內容會自動跳過，匯入完會告訴你丟掉了哪些、為什麼。

設定頁的「整合服務」可以接 Readwise 和 Notion，按一下就把新內容同步進來。

---

## 安裝

### 一般使用者

到 [Releases](https://github.com/domyweb666/distil/releases) 下載：

- Windows：`筍記_x.x.x_x64-setup.exe`
- Mac（Apple Silicon）：`筍記_x.x.x_aarch64.dmg`

不需要裝 Python、Node.js 或 Docker。裝好之後要接上你的 AI 帳號才會開始分析，步驟在 [安裝說明](docs/INSTALL.md)。

### AI 帳號

筍記本身不帶 AI，用你自己的帳號。文字分析與寫作三選一：

| 模式 | 你需要 |
|---|---|
| Claude Code | Claude Pro 或 Max 訂閱，裝好 Claude Code 並登入 |
| Codex | OpenAI 訂閱，裝好 Codex CLI 並登入 |
| 自訂 API | 任何 OpenAI 相容的 API 端點與金鑰，Gemini 也可以 |

另外一組 OpenAI API key 是必填的，用來做筆記向量化（語意搜尋與找關聯都靠它）。用量很小，一般使用一個月不到 1 美元。

金鑰存在你電腦的 `~/.ainote/config.json`，不會上傳。

### 開發者：從原始碼跑

需要 Python 3.11 以上、Node.js 20 以上。

```bash
git clone https://github.com/domyweb666/distil.git
cd distil

# 後端
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python run_dev.py

# 前端（另開終端機）
cd ../frontend
npm install
npm run dev
```

打開 <http://localhost:3200>，到設定頁接上 AI 帳號。Windows 可以直接雙擊 `start-ai-note.bat` 一鍵啟動兩邊。

資料庫是 SQLite 單檔，第一次啟動自動建好，位置在 `~/.ainote/data/ainote.db`。備份就是複製這個檔案。

---

## 架構

```
Next.js 14 前端
   │  REST + SSE
FastAPI 後端
   ├─ 匯入與去重
   ├─ 背景 worker：分析、連結、寫作、領域整理
   ├─ Leiden 社群偵測：筆記 → 子題 → 領域
   └─ 書籍策展：領域文章 → 目錄 → 逐章生成
   │
SQLite + sqlite-vec（1536 維向量，單檔）
   │
Claude Code / Codex / 自訂 API（分析與寫作）
OpenAI text-embedding-3-small（向量化）
```

更多細節：

- [docs/design.md](docs/design.md) 系統架構與狀態機
- [docs/tuning.md](docs/tuning.md) 成本與門檻旋鈕
- [docs/RELEASE.md](docs/RELEASE.md) 桌面版出包流程

---

## 授權

Business Source License 1.1。

- 個人使用、學習、非商業開源專案：免費
- 商業用途（SaaS、內嵌產品、付費服務）：需另行授權
- 2029-01-01 起自動轉為 Apache 2.0

商業授權請在這個 repo 開 issue 聯絡。

---

## 作者

[陳多米](https://github.com/domyweb666)。這是我自己整理筆記、寫文章用的工具。

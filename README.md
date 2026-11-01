# 筍記

> 你只管把筆記種下去。筍記幫你整理、串起來，題目熟了就長出一篇文章，一個領域長得夠多，還能編成一本書。

> Sunji: plant your notes, harvest articles and books. You capture, Sunji organizes, connects, and writes.

[![License: BSL 1.1](https://img.shields.io/badge/License-BSL%201.1-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11+-green.svg)](https://python.org)
[![Next.js](https://img.shields.io/badge/Next.js-14-black.svg)](https://nextjs.org)

Windows 與 Mac 桌面版。資料全部放在你自己的電腦裡，就一個 SQLite 檔。AI 用你自己的 Claude 或 OpenAI 帳號跑，沒有伺服器，沒有月費。

筍記以前叫 Distil（更早叫 SeedNote、AI NOTE）。從 v1.1.8 起 app 名稱與捷徑都叫筍記。安裝檔因為 GitHub 不收中文檔名，下載下來叫 `Sunji_…`；工作管理員裡的程式檔還是 `Distil.exe`。電腦上已經有舊版 Distil 的話直接裝新版，安裝程式會先把舊的移掉，筆記資料不會動。

![收成頁：最近長出來的文章](docs/screenshots/01-harvest.png)

---

## 目錄

- [為什麼做這個](#為什麼做這個)
- [筆記進來之後發生什麼事](#筆記進來之後發生什麼事)
- [逐頁看一遍](#逐頁看一遍)
  - [收成：首頁](#收成首頁)
  - [種下：所有筆記](#種下所有筆記)
  - [長出：知識地圖](#長出知識地圖)
  - [文章](#文章)
  - [書](#書)
  - [問問：跟筆記庫對話](#問問跟筆記庫對話)
  - [主題寫作](#主題寫作)
  - [寫作風格](#寫作風格)
- [筆記怎麼進來](#筆記怎麼進來)
- [設定與外觀](#設定與外觀)
- [安裝](#安裝)
- [從原始碼跑](#從原始碼跑)
- [架構](#架構)
- [授權](#授權)

---

## 為什麼做這個

你看書、看文章、聽 Podcast，順手記下的東西散在各處。三個月後你知道自己看過很多，卻說不出自己到底懂了什麼。

筍記處理的就是這段距離。你只負責把東西丟進去，分類、找關聯、判斷哪個題目已經夠寫一篇，這些交給它在背景做。這份 README 的截圖全部是我自己的筆記庫：一萬三千多則筆記，長出了七百多篇文章、29 本書。

---

## 筆記進來之後發生什麼事

```
種下筆記
   ↓
分析：AI 幫每則筆記下標題、寫一句摘要、貼標籤
   ↓
連結：用語意向量找出跟它相關的舊筆記
   ↓
分群：同主題的筆記歸成一個「子題」，子題再歸成「領域」
   ↓
一個子題累積到 8 則以上，就能長出一篇文章（附上用了哪幾則筆記）
   ↓
一個領域的文章夠多，可以編成一本書
```

這整條都在背景跑，你可以一邊繼續丟筆記。短於 100 字的筆記不會送去給 AI 分析，直接用規則處理，省額度。要不要讓文章自動長出來，可以在「種下」頁的開關決定；關掉時就只在你按「生成新文章」時才寫。

---

## 逐頁看一遍

側欄只有四項，照一則筆記的一生排：收成、種下、長出、問問，快捷鍵 Ctrl+1 到 Ctrl+4。任何地方按 Ctrl+K 都能叫出搜尋。

### 收成：首頁

打開筍記第一眼看到的就是這頁（上面那張大圖）。最上面那格是萬用輸入框，打字、貼網址、拖檔案進來都可以，Ctrl+Enter 送出。下面是最近長出來的文章，每張卡片底下寫著它用了幾則筆記。

再往下捲是「快長好了」：哪些子題差一兩則筆記就夠寫一篇，旁邊寫著「再種 1 則就夠寫一篇」。最底下是兩個入口，編成一本書，或自己出題目寫一篇。

![收成頁下半：快長好了、收成之後](docs/screenshots/02-harvest-bottom.png)

### 種下：所有筆記

所有筆記都在這裡，頂上會寫目前幾則、分析到哪了。搜尋框吃關鍵字，也吃一句描述，例如「講怎麼寫銷售信開頭的那幾則」，它會用語意去找。「還沒長成主題」這個分頁會列出還沒歸進任何子題的筆記。

![種下頁：筆記清單](docs/screenshots/03-notes.png)

點開一則筆記，上面是 AI 下的標題、摘要和標籤，中間是原文，往下捲是「相關筆記」，每一則都標了相似度，隔了很久、出自不同來源的筆記也會被串在一起。覺得連得不準，按「重新連結」重算。

![筆記詳情：摘要、標籤、原文與相關筆記](docs/screenshots/04-note-detail.png)

Ctrl+K 的搜尋會同時找筆記和文章。打關鍵字直接出結果，找不到的話可以按「請 AI 幫我找」，讓它用語意再翻一次。

![Ctrl+K 搜尋](docs/screenshots/05-search.png)

### 長出：知識地圖

這頁回答的是「我到底在哪些領域累積最多」。每張卡片是一個領域，裡面每一列是一個子題，綠色條是已經寫進文章的筆記比例，條的長度是這個子題在領域裡的相對大小。未滿 8 則的小子題會收在卡片底部，不會生文章。

地圖用 Leiden 社群偵測演算法分群，筆記增加後會定期重新整理，領域的劃分會跟著你的筆記長。

![長出頁：領域與子題的知識地圖](docs/screenshots/06-map.png)

### 文章

AI 長出來的文章都在這裡。左邊清單可以按類型篩選：

| 類型 | 是什麼 |
|---|---|
| 文章 | 一個子題的筆記夠多時長出來的 |
| 主題寫作 | 你自己出題目寫的 |
| 領域綜述 | 把一整個領域的文章再收成一篇總覽 |
| 缺漏 | 這個主題你的筆記還缺哪一塊 |
| 矛盾 | 你的筆記裡互相打架的說法 |
| 抽象連結 | 不同領域的筆記在講同一個道理 |

文章右上角能「改寫成我的風格」（照你訓練過的寫作風格重寫，下面會講）、看版本紀錄、只改寫選取的那段。文中的 [1] [2] 是引用標記，點了會跳到那則原始筆記。底下那格可以直接問這篇文章，或叫 AI 改某一段。改完可以匯出成 Word、Markdown、HTML 或純文字。

![文章頁：文章清單與編輯器](docs/screenshots/07-article.png)

### 書

挑一個領域，筍記先讀過這個領域的所有文章，提幾個書名、排出目錄，每一章寫上這章要讓讀者懂什麼。目錄你可以上下調順序、刪章、整份重排，確定後一章一章寫，或按「全部生成」一次寫完。寫好的章節可以單獨重新生成，整本可以匯出。

![書：目錄與逐章生成](docs/screenshots/08-books.png)

### 問問：跟筆記庫對話

問任何問題，AI 會先從你的筆記裡挑出最相關的幾則，再根據它們回答。回答裡的「筆記 1」「筆記 9」是引用，點下去就看到原文，回答最底下也會列出用到的所有筆記。好的回答可以存回筆記庫，變成一則新筆記。

![問問：AI 引用你的筆記回答](docs/screenshots/14-chat.png)

### 主題寫作

收成頁的「出個題目寫一篇」會來到這裡。你寫下想寫什麼，筍記去筆記庫找材料，給你幾個切入角度挑，再把素材整理好寫成文章。手上有新聞、別人的文章片段也可以貼進「外部材料」一起用，這些材料不會被存成筆記。

![主題寫作：提出題目、選角度、整理素材](docs/screenshots/09-write.png)

### 寫作風格

餵幾篇你自己寫過的文章，筍記會分析你的寫法，存成一個風格。之後文章頁的「改寫成我的風格」就會照這個口氣重寫。你也可以手寫幾條固定規則，例如「破折號一律前後空格」，重新訓練時這些規則會保留。右上角的百分比是它覺得自己抓到幾成，樣本不夠時會告訴你缺哪一類。

![寫作風格：樣本、固定規則與抓到幾成](docs/screenshots/10-styles.png)

---

## 筆記怎麼進來

日常最常用的是收成頁那格輸入框：打字、貼網址、拖檔案都行。PDF 和 Word 會抽出文字，圖片會跑 OCR，YouTube 或 Podcast 連結會自動抓轉錄稿。

要搬整個舊筆記庫，到「種下」頁右上角的「匯入」：

- Obsidian 或 Logseq vault，直接選整個資料夾
- Notion 匯出的 ZIP
- Google Keep（Google Takeout 匯出的 JSON）
- Evernote `.enex`
- Apple Notes 匯出的 HTML
- 任何裝著 `.md` `.txt` `.html` `.docx` `.rtf` `.pdf` 的 ZIP，ZIP 裡面再包 ZIP 也行

重複的內容會自動跳過，匯入完會列出丟掉了哪些、為什麼丟。

![匯入頁](docs/screenshots/11-import.png)

另外兩條路：

- Chrome 剪藏外掛：在網頁上劃一段文字，右鍵就存進筆記庫。筍記沒開也能剪，外掛會先暫存，等你下次打開筍記再一次補進去。安裝方法在設定頁。
- 設定頁的「整合服務」可以接 Readwise 和 Notion，按一下把新內容同步進來。

---

## 設定與外觀

設定頁最重要的是選 AI 引擎（Claude Code、Codex 或自訂 API），選好按「測試連線」，綠燈就能用。第一次用的話，設定頁最上面有「新手教學」，一頁看懂每個地方在幹嘛。

![設定：AI 引擎與色調](docs/screenshots/12-settings.png)

色調有三種：跟系統、筍肉（象牙白底）、夜筍（深色底）。選「跟系統」的話，Windows 切深色模式它就跟著切。Windows 的高對比主題也有處理。

![夜筍深色主題](docs/screenshots/13-dark.png)

---

## 安裝

### 下載安裝檔

到 [Releases](https://github.com/domyweb666/distil/releases) 下載最新版：

- Windows：`Sunji_x.x.x_x64-setup.exe`
- Mac（Apple Silicon，M1 以後的機型）：`Sunji_x.x.x_aarch64.dmg`

不用裝 Python、Node.js 或 Docker。Mac 版有 Apple 簽章和公證，下載後直接打開。Intel 晶片的 Mac 目前跑不起來。

裝好之後要接上你的 AI 帳號才會開始分析，完整步驟在 [安裝說明](docs/INSTALL.md)。

### AI 帳號

筍記本身不帶 AI，用你自己的帳號。文字分析與寫作三選一：

| 模式 | 你需要 |
|---|---|
| Claude Code | Claude Pro 或 Max 訂閱，裝好 Claude Code 並登入 |
| Codex | ChatGPT 訂閱，裝好 Codex CLI 並登入 |
| 自訂 API | 任何 OpenAI 相容的 API 端點與金鑰，DeepSeek、Gemini 都可以 |

另外要一組 OpenAI API key，用來把筆記轉成向量，語意搜尋和找相關筆記都靠它。用量很小，一般使用一個月不到 1 美元。

金鑰存在你電腦的 `~/.ainote/config.json`，不會上傳到任何地方。

### 資料放在哪

所有筆記、文章、書都在 `~/.ainote/data/ainote.db` 這一個檔案裡。備份就是複製這個檔，換電腦就是把它搬過去。解除安裝筍記不會刪掉它。

---

## 從原始碼跑

需要 Python 3.11 以上、Node.js 20 以上。

```bash
git clone https://github.com/domyweb666/distil.git
cd distil
```

後端：

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -X utf8 run_dev.py
```

前端（另開一個終端機）：

```bash
cd frontend
npm install
npm run dev
```

打開 <http://localhost:3200>，到設定頁接上 AI 帳號。Windows 可以直接雙擊 `start-ai-note.bat`，兩邊一起起來。

資料庫第一次啟動時自動建好，不用跑 migration。後端 API 文件在 <http://127.0.0.1:8000/docs>。

測試：

```bash
cd backend
python -X utf8 -m pytest tests/ -q
```

桌面版出包（PyInstaller 凍結後端 → Tauri 外殼 → GitHub Actions 出雙平台安裝檔）的流程寫在 [docs/RELEASE.md](docs/RELEASE.md)。

---

## 架構

```
Tauri 桌面外殼（開視窗、管後端進程）
   │
Next.js 14 前端（App Router + React Query）
   │  REST + SSE 即時通知
FastAPI 後端
   ├─ 匯入與去重（content hash）
   ├─ 背景 worker：分析 → 連結 → 寫作，附熔斷保護
   ├─ Leiden 社群偵測：筆記 → 子題 → 領域
   └─ 書籍策展：領域文章 → 目錄 → 逐章生成
   │
SQLite + sqlite-vec（1536 維向量，單檔）
   │
Claude Code / Codex / 自訂 API（分析與寫作）
OpenAI text-embedding-3-small（向量化）
```

更多細節：

- [docs/design.md](docs/design.md)：系統架構、資料流、筆記狀態機
- [docs/tuning.md](docs/tuning.md)：成本與門檻旋鈕
- [docs/RELEASE.md](docs/RELEASE.md)：桌面版出包流程與踩過的坑
- [docs/INSTALL.md](docs/INSTALL.md)：給使用者的安裝說明

---

## 授權

Business Source License 1.1。

- 個人使用、學習、非商業開源專案：免費
- 商業用途（SaaS、內嵌進產品、付費服務）：需要另外授權
- 2029-01-01 起自動轉為 Apache 2.0

商業授權請在這個 repo 開 issue 找我。

---

## 作者

[陳多米](https://github.com/domyweb666)。這是我自己整理筆記、寫文章用的工具。

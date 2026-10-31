# 筍記桌面版安裝說明

筍記是單機的個人知識管理工具：你把筆記丟進去，它自動整理、連結、在題目成熟時幫你長出文章，文章夠多還能編成一本書。所有資料存在你自己的電腦裡，不上傳到任何伺服器。

筍記以前叫 Distil。安裝檔、程式檔名、工作管理員裡看到的名稱目前仍是 Distil，下面提到 Distil 的地方都是指同一個程式。

AI 分析的部分用你自己的帳號跑，所以安裝分兩段：先裝 Distil 本體，再接上你的 AI 帳號。兩段都做完才能用。

---

## 安裝前你需要準備

1. 一個能做文字分析與寫作的 AI 帳號，三選一：
   - Claude 帳號（Pro 或 Max 訂閱），搭配 Claude Code。這是預設走法，下面以它為主
   - OpenAI 帳號（ChatGPT Plus 以上），搭配 Codex CLI
   - 任何 OpenAI 相容的 API 端點與金鑰，Gemini 也可以
2. 一組 OpenAI API key，給筆記向量化用。這組不管你上面選哪條路都要填。用量很小，一般使用一個月不到 1 美元

沒有這兩樣，Distil 裝得起來但筆記會一直排隊等待分析。

---

## 第一段：安裝 Distil 本體

### Windows

1. 下載 `Distil_x.x.x_x64-setup.exe`，點兩下執行
2. Windows 可能跳出藍色的「Windows 已保護你的電腦」。這是因為安裝檔沒有花錢買微軟的簽章，不是中毒。點「其他資訊」，再點「仍要執行」
3. 照安裝精靈走完，桌面會出現 Distil 圖示
4. 需要 Windows 10 以上。安裝過程若缺 WebView2 元件會自動下載，這一步需要網路

### Mac

1. 下載 `Distil_x.x.x_aarch64.dmg`，打開後把 Distil 拖進「應用程式」
2. 點兩下開啟。從 v1.1.1 起安裝檔有 Apple 簽章與公證，不會再跳「已損毀」
3. 目前只支援 Apple Silicon（M1 以後的 Mac）。2020 年以前的 Intel Mac 裝不起來

如果你裝的是 v1.1.0 以前的舊版，第一次開會被攔下來說「"Distil" 已損毀」。檔案沒壞，打開「終端機」貼這行按 Enter 就能開：

```bash
xattr -cr /Applications/Distil.app
```

第一次開啟要等 10 到 30 秒（防毒軟體會掃描一輪），之後會快很多。

---

## 第二段：接上你的 AI 帳號

### 走法一：Claude Code（預設）

Distil 透過 Claude Code 呼叫你的 Claude 訂閱。打開終端機（Windows 用「命令提示字元」，Mac 用「終端機」），照官方說明安裝：

<https://claude.com/claude-code>

裝完在終端機輸入 `claude`，第一次會開瀏覽器要你登入 Claude 帳號。登入成功後輸入 `claude --version` 有跳出版本號就完成了。

先開著 Distil 才裝 Claude Code 也沒關係，裝完不用重開，Distil 過一下會自己偵測到。

### 走法二：Codex CLI

用 OpenAI 訂閱的人走這條。終端機跑這兩行，第二行會開瀏覽器登入：

```bash
npm install -g @openai/codex
codex login
```

然後到 Distil 的「設定」，AI 模式切到「Codex」。

### 走法三：自訂 API

有自己的 API 端點（OpenAI 相容格式，Gemini 也行）就選這條。到「設定」把 AI 模式切到「自訂 API」，填入端點網址和金鑰，按「測試連線」。

### 填 OpenAI API key（三條路都要）

1. 到 <https://platform.openai.com/api-keys> 建一組 API key（`sk-` 開頭）
2. 打開 Distil → 左下角「設定」→ 貼進 OpenAI API Key 欄位 → 儲存

兩樣都接好後，Distil 左側的狀態燈會是綠色。丟一則筆記進去，一兩分鐘內狀態變成「已完成」，就是全部通了。

---

## 你的資料放在哪

整個知識庫是一個檔案：

- Windows：`C:\Users\你的帳號\.ainote\data\ainote.db`
- Mac：`~/.ainote/data/ainote.db`

備份就是複製這個檔案。換電腦就是把它放到新電腦的同一個位置。設定頁也有「備份與還原」可以直接匯出匯入。

---

## 出問題的時候

**開啟後一直轉圈超過一分鐘**。關掉重開一次。還是不行的話，暫時關閉防毒軟體的即時掃描再開一次；有些防毒會卡住第一次啟動。

**筆記一直停在「未處理」**。左側狀態燈通常會告訴你原因。最常見的是 Claude Code 沒登入（終端機跑一次 `claude` 確認）或 OpenAI key 沒填。設定頁的「測試連線」按下去會直接告訴你哪一段不通。

**視窗關了但想確認程式有沒有真的關掉**。關閉視窗（Mac 上含 Cmd+Q）時後端會一起關閉。Windows 開工作管理員、Mac 開活動監視器搜尋 ainote，沒有東西就是關乾淨了。

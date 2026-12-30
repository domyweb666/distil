# 出版 SOP：怎麼發佈新版桌面安裝檔

> 2026-07-12 第一次出包（v1.0.0）留下的流程與踩坑紀錄。
> 架構背景：後端 PyInstaller onedir（內嵌前端靜態頁，單進程）→ Tauri 外殼負責開視窗與進程管理 → GitHub Actions 出雙平台安裝檔。

---

## 出新版：四步

1. 改版號：`desktop/src-tauri/tauri.conf.json` 的 `"version"`（安裝檔檔名跟著它走）
2. commit 所有變更，推上 master
3. 打 tag 並推送：

```bash
git tag v1.0.1
git push origin v1.0.1
```

4. 等 20–40 分鐘，到 GitHub Releases 頁收兩個檔案：
   - `Sunji_x.x.x_x64-setup.exe`（Windows）
   - `Sunji_x.x.x_aarch64.dmg`（Mac，Apple Silicon）

CI 掛了的話到 Actions 頁看哪個 job 紅燈，修完重打同號 tag：`git tag -f v1.0.1 && git push -f origin v1.0.1`。

---

## 發佈前的檢查清單

- [ ] 本機測試全綠：`cd backend && .venv/Scripts/python -X utf8 -m pytest tests/ -q`
- [ ] 自己先用安裝版跑過主要流程（丟筆記 → 分析完成 → 搜尋 → 生成文章）
- [ ] `docs/INSTALL.md` 內容還是對的（下載檔名、步驟）
- [ ] Mac 版找一台實機開過一次（CI 建得出來不等於開得起來）
- [ ] repo 是 private：Release 連結外人打不開，要嘛轉 public，要嘛下載後用雲端硬碟發

---

## 本機驗證流程（不等 CI）

Windows 上可以整條在本機跑完：

```bash
# 1. 前端靜態匯出（輸出到 frontend/.next-export，不會動到 dev server 的 .next）
cd frontend && NEXT_OUTPUT=export NEXT_PUBLIC_API_URL="" npx next build

# 2. 後端凍結（產物在 backend/dist/ainote-backend/）
cd backend && .venv/Scripts/pyinstaller desktop/ainote-backend.spec --noconfirm

# 3. Tauri 安裝檔（產物在 desktop/src-tauri/target/release/bundle/nsis/）
cd desktop/src-tauri && npx @tauri-apps/cli build --bundles nsis
```

快速驗證凍結後端能不能跑（不裝安裝檔）：

```bash
cd backend && ./dist/ainote-backend/ainote-backend.exe 8712
# 另開終端機：curl http://127.0.0.1:8712/health
```

---

## 簽章與上架（2026-07-18 接線，流程詳見 `C:\Users\fcharlie\Downloads\code-signing-playbook.md`）

**Mac 簽章＋公證**：沿用 Topoi 那顆 Developer ID 憑證（同一顆可簽所有 app），材料備份在
`C:\Users\fcharlie\topoi-signing\`（私鑰弄丟＝憑證整組重辦，這個資料夾不進 git 不進雲端）。
CI 吃 6 個 repo secrets：`APPLE_CERTIFICATE` / `APPLE_CERTIFICATE_PASSWORD` /
`APPLE_SIGNING_IDENTITY` / `APPLE_ID` / `APPLE_PASSWORD`（app 專用密碼）/ `APPLE_TEAM_ID`。
secrets 沒填時 Tauri 跳過簽章、出包照常。驗證方法：mac job 的 log 搜 `Notarizing`，
要看到 `Notarizing Finished with status Accepted`——之後 dmg 下載直接開，不再需要 xattr。
（v1.1.1 於 2026-07-18 首次全通。）

首簽被退件三次才過，坑都修在 release.yml 的「Sign backend binaries」步驟裡，動它之前先懂：

1. **Tauri 只簽外殼 app 本體**，resources 裡 PyInstaller 的幾百顆 `.so`/`.dylib` 它不碰，
   但公證要求包裡每顆 Mach-O 都有 Developer ID 簽名＋timestamp → Tauri build 前自己逐顆簽
   （hardened runtime + `desktop/entitlements.plist`）
2. **Tauri 複製 resources 會把 symlink 攤平成實體檔**，攤平副本帶著不屬於自己的簽名，
   公證判 invalid → 簽章前先把「指向檔案的 symlink」換成實體副本，讓每顆拿自己的簽名
3. **`*.framework` 頂層主二進位（如 `Python.framework/Python`）codesign 簽不動**：
   會被當 bundle 又嫌結構 ambiguous → 直接刪掉，runtime 走 `Versions/` 實路徑不受影響

保險絲：簽完在 runner 上實際開後端打 `/health`（「Verify signed backend boots」步驟），
hardened runtime 若害 Python 起不來會在 CI 就紅，不會等使用者裝了 dmg 才爆。

**Windows（Microsoft Store，免買憑證）**：CI 的 Windows job 另出一顆 `distil-msix` artifact，
拿去 Partner Center 上傳交審（Store 收件後自己簽，所以本機雙擊 msix 裝不起來是正常的）。
前置：Partner Center 用「MSIX 或 PWA 應用程式」保留名稱後，把產品識別頁三值填進
`desktop/src-tauri/msix/identity.json`——沒填前 CI 自動略過這步。之後每次更新版號 +1 再交新的。
相關檔案：`desktop/src-tauri/msix/AppxManifest.template.xml`、`scripts/build-msix.ps1`
（.ps1 有中文，必須存 UTF-8 含 BOM）。

MSIX 踩過的坑：**MSIX 是 OPC 包，part name 走 URI 規則，方括號等字元不合法**——
python-docx 帶的 `default-docx-template/[Content_Types].xml` 讓 makeappx 噴 `0x8007007b`
亂碼（不說是哪個檔）。已在 PyInstaller spec 剔除該資料夾（runtime 只用 `default.docx` 單檔，
凍結版 docx 匯出實測過 OK），build-msix.ps1 也加了打包前掃描，之後再中獎會直接列出檔名。

---

## v1.0.0 踩過的坑（照著避開）

**CI 前端依賴一定用 `npm install`，不要 `npm ci`。** 同一份 package-lock.json 在本機 `npm ci --dry-run` 過、在 CI 判定不同步（@floating-ui 系列），本機和 CI 還是同一版 npm。纏鬥兩輪之後放棄同步 lockfile，改 `npm install --no-audit --no-fund` 直接過。

**Windows runner 的步驟要拆開。** 預設 shell 是 PowerShell，`run: |` 區塊裡前一行失敗它照樣跑下一行。第一輪就是 `npm ci` 掛了還繼續 `npx next build`，npx 抓了最新版 Next 16 下來，噴出完全誤導方向的 Turbopack 錯誤。一個步驟只做一件事，掛了才會停在真正的錯誤上。

**workflow 要宣告 `permissions: contents: write`**，不然最後掛 Release 附件那步會 403。

**PyInstaller 的入口不能用 `uvicorn.run("app.main:app")` 字串。** 靜態分析看不到字串 import，凍結後直接 `ModuleNotFoundError: app`。要 `from app.main import app` 後傳物件，而且要在設定完 `AINOTE_STATIC_DIR` 環境變數之後才 import。

**onnxruntime 不要用 `collect_all`。** 它會把量化工具、transformers 那些子模組一起拖進來，還會去找沒裝的 onnx 和 torch。spec 現在只收推論需要的 DLL，本機語意引擎讓後端資料夾多約 42 MB（2026-12-29 Windows 實測，整包 562 MB）。模型檔 357 MB 不進安裝檔，使用者在設定頁按了才下載。

**rebuild 前先殺掉還在跑的 exe。** dist 目錄被占用時 PyInstaller 刪不掉舊檔，會拿 PermissionError 失敗，或更陰險地讓你以為重建成功、其實跑的還是舊 exe。

**Mac 的 Actions 分鐘數是 10 倍計費**（private repo）。一輪 mac build 約 15 分鐘 = 150 分鐘額度，免費額度每月 2000 分鐘，別拿 CI 當 debug 迴圈，能本機驗的先本機驗。

**Mac 版一打開就噴「"筍記" is damaged and can't be opened」。** App 沒壞。安裝檔未簽名（沒有 Apple Developer 帳號），從網路下載會被打上 quarantine 標記，Gatekeeper 查無簽名與公證就用這句誤導訊息直接攔下。注意新版 macOS（Sonoma 後期起）對未公證 app 連「右鍵→打開」都失效了，只能走終端機：

```bash
# 先把筍記.app 拖進「應用程式」，再跑這行移除 quarantine 標記
xattr -cr /Applications/筍記.app
```

備援：開 app 被拒後到「系統設定 → 隱私權與安全性」最下面按「仍要打開」。根治只有一條路：Apple Developer Program（99 美元/年）＋ CI 加 codesign + notarization（Tauri 有現成支援），單人自用暫不花這錢。給使用者的圖文版說明在 `docs/mac-install-fix.html`。另提醒：目前只出 `aarch64.dmg`，Intel Mac 裝了也跑不起來，先問對方是不是 M 系列。

**Mac 版裝好又登入，首頁仍卡「AI 未設定」，重開機也沒用（v1.0.1 修）。** macOS 從 Finder/Dock 啟動的 GUI app 只繼承系統最小 PATH（`/usr/bin:/bin:...`），**不讀 `.zshrc`**。使用者官方 native 安裝器把 `claude` 裝在 `~/.local/bin`、又照指示把 export PATH 寫進 `.zshrc`——終端機裡一切正常，但 Distil 的後端進程拿不到那段 PATH，`shutil.which("claude")` 永遠撲空，黃卡永遠在。重開 app／重開機都無效（問題不在快取）。Windows 沒踩到是因為 npm 全域目錄本來就在使用者 PATH、GUI 會繼承。

- 臨時驗證／繞過（舊版）：從終端機啟動 app 就會繼承 shell PATH——`/Applications/筍記.app/Contents/MacOS/Distil`
- 根治：`backend/app/desktop_env.py` 的 `augment_path_for_gui()`（原本在 run_desktop.py，v1.1.1 搬家＋擴充），darwin-only 把 claude/node 常見安裝位置補進 `os.environ["PATH"]`：`~/.local/bin`、`~/.claude/local`、Homebrew 兩處、`~/.npm-global/bin`、pnpm、volta、bun，以及 nvm / fnm 的每一版 node bin（新版在前——Mac 用 nvm 裝 node 的人最多，這條漏掉就是黃卡）。啟動時跑一次，且 `claude_code_available()` / codex `resolve_command()` / `GET /env` 每次偵測前重掃——使用者開著 Distil 才裝 claude 也不用重開 app。測試在 `backend/tests/test_desktop_path_augment.py`。

**Windows 開著 Distil 才裝 Claude Code，偵測不到、要重開 app（v1.1.1 修）。** Windows GUI 進程的 PATH 是啟動當下的快照；npm / claude 安裝器改的是 registry，跑到一半的進程拿不到。修法在 `app/desktop_env.py` 的 win32 分支：每次偵測前重讀 HKCU + HKLM 的 PATH（展開 `%VAR%`），加上 `%APPDATA%\npm`（claude.cmd 所在）等已知目錄，**append 不 prepend**（別 shadow system32）。INSTALL.md 寫的「裝完不用重開」兩平台都成立了。

**系統殘留的舊 OPENAI_API_KEY 無聲蓋掉設定頁貼的新 key（v1.1.1 修）。** `get_setting` 舊行為是環境變數優先——使用者在設定頁換了 key，embedding 還是拿舊 env var 去打、401 到天荒地老，UI 完全看不出原因（2026-07 自己踩過一次）。已翻轉為 config.json 非空值優先、環境變數只當 fallback（新裝機 / dev 沒 config 時照舊可用）。測試在 `tests/test_config_setting_precedence.py`。

**雙開兩個 Distil＝兩個後端搶同一顆 SQLite、雙倍燒額度（v1.1.1 修）。** 首次啟動等防毒掃描 10–30 秒，使用者不耐煩再點一次圖示，就會有兩個後端各自選埠、同時跑 worker 處理同一批 pending 筆記。修法：`tauri-plugin-single-instance`（main.rs 第一個註冊的 plugin），第二個實例不啟動、改聚焦既有視窗。

**凍結 exe 沒有 dev 的 `-X utf8`（v1.1.1 修）。** dev 一律 `-X utf8` 起（run_dev.py 強制），但 PyInstaller 產物預設用 locale 編碼——中文 Windows 是 cp950，SDK / 第三方套件裡沒標 encoding 的 `open()` 與 stdio 都是地雷。修法：spec 的 EXE 加 `[("X utf8", None, "OPTION")]`，把 `-X utf8` 燒進 exe（PyInstaller ≥ 5.8 支援）。

**Mac 關視窗／Cmd+Q 後，claude 進程殘留在背景繼續燒額度（v1.1.1 修）。** 舊版 `kill_backend` 在非 Windows 只 `child.kill()`——殺得掉 python 本體，殺不掉它底下正在跑的 claude 子進程（變孤兒繼續跑到天荒地老）；而且 mac 使用者慣用的 Cmd+Q 走 `RunEvent::Exit`，不保證觸發 `WindowEvent::Destroyed`，連 python 都可能整個留下。修法在 `desktop/src-tauri/src/main.rs`：spawn 後端時 `process_group(0)` 自成進程組，關閉時 `killpg` 先 SIGTERM（給 uvicorn/SQLite 3 秒收尾）再 SIGKILL 整組；並在 `.run()` callback 接 `RunEvent::Exit` 兜底（`kill_backend` 內已 `take()`，重複呼叫安全）。Windows 原本的 `taskkill /T /F` 不變。注意：unix 分支在 Windows 本機 `cargo check` 不會編到，改這段要靠 CI 的 mac runner 驗。

---

**字型不要用 next/font/google（v1.1.8 修）。** 它在建置時才去 Google 抓字，GitHub 的 mac runner 抓 Noto TC 會拿到沒副檔名的網址，loader 噴 `Cannot read properties of null (reading '1')`，重跑也一樣；Windows runner 和本機都正常，所以本機驗不出來。已改用 npm 的 `@fontsource-variable/*`（layout.tsx 匯入，家族名在 globals.css 的 :root），建置不連網。要加新字型也走 fontsource，挑 variable 版，固定字重版會讓字型檔大好幾倍。

## v1.2.0：介面改版＋連結層重做第一次出包

這版裝了兩件大事，出包後要盯的東西不一樣。

**介面換成 Domy 桌面設計系統。** 代號在 `frontend/design/`，是從 `E:\domy-design` 複製來的（`frontend/scripts/sync-design.mjs`），CI 不需要那個 repo。app 圖示換成 `sunJi.svg` 那張，`desktop/app-icon.png` 是方的原圖，`icons/` 底下各尺寸是加了圓角之後才轉的（`npx @tauri-apps/cli icon` 直接吃 SVG）。Mac 的 icns 沒在實機上看過，第一次裝要看 Dock 上的圖示有沒有比別人的大一圈。README 的截圖用 `frontend/scripts/shoot-readme.mjs` 重拍。

**連結層重做第一次進安裝檔。** 去重、連結器重寫、暖啟動分群從 11 月初就在 master，但 v1.1.8 沒有。`LINKING_VERSION` 已經升版，所以使用者升級後 relink worker 會把整個筆記庫重新驗證一遍，吃的是他自己的 AI 額度。筆記少的人幾分鐘，上萬則的人要跑很久（我自己那次撞到七天額度警戒）。想停掉可以在 `~/.ainote/config.json` 寫 `"relink_enabled": false`。`leiden_fine_resolution` 程式預設還是 2.0，我自己的庫是在 config 裡另外設 20，別人不受影響。

**本機開著 dev server 時不要跑 `next build`。** 就算靜態匯出走的是 `.next-export`，這次跑完之後 dev server 送出來的頁面沒有 CSS 也沒有 JS，要停掉 dev server、刪 `frontend/.next`、重開才好。出包前要在本機驗建置，先把 dev server 關掉。

## v1.5.0：多台電腦同步

設定頁多了「多台電腦同步」。快照放使用者自己的雲端資料夾，現用的資料庫留在本機，設計見 `design.md` 7.2。沒開啟的人行為跟以前一樣。

**關閉視窗的流程改了**：有開同步時先藏視窗，寫完同步檔才結束後端，最多等 180 秒。Windows 用 debug 版殼實測過（隔離方法：設 `SUNJI_HOME`、`USERPROFILE`、`HOME` 指到暫存夾）。

**這版出包前沒驗過的**：真的經過雲端傳輸、兩台實體電腦、Mac（含 Cmd+Q）、OneDrive 以外各家的自動偵測。

## v1.4.0：支援對話

設定裡多了「支援對話」，可以直接寫訊息給多米，回覆也在同一頁看。沒按過「同意並傳送」就不連網。

**送出的東西改了，官網要一起改。** 隱私權政策在 `domyweb.org/tools/sunji/privacy/` 第 8 節，2026-12-28 已經先上線。

**裝置代碼存在 `~/.ainote/support-chat.json`**，備份檔不含它。刪掉就找不回以前的對話。

**本機打包前要重裝一次後端套件**：`httpx` 改成 `httpx[socks]`，舊的 `.venv` 沒有 `socksio`，會漏打包。

**設定頁的版本號改成建置時讀 `tauri.conf.json`**，之後不用手改。

**推 `v*` tag 會直接公開 Release，不是草稿。** 只想先試裝，到 Actions 頁手動觸發，安裝檔在 artifacts，留 7 天。

**這版出包前沒驗過的**：Mac 實機、真的 SOCKS 代理、真的注音輸入。

## v1.3.1：語意引擎可選本機模型、簡轉繁修正、換 logo

**語意引擎。** 沒填 OpenAI 金鑰的新使用者預設用本機模型，在設定頁按了才從 Hugging Face 下載 357 MB。已經有筆記的人照舊用 OpenAI，升級後不會自己換。安裝檔多包了 onnxruntime 和 tokenizers。

**升級後第一次開會重算去重指紋**（`CONTENT_HASH_VERSION` 2 → 3），一萬三千則約 7 秒，筆記內容不會動。

**簡轉繁改用 OpenCC 台灣標準。** 之前 `requirements.txt` 沒列 opencc，CI 出的安裝檔一直是走備援的 zhconv，跟本機行為不同，這版補上了。繁體的行不再送去轉換。

**這版出包前沒測過的**：本機模型在 Mac 和 8 GB 記憶體的電腦上跑起來怎樣，還有用真金鑰從本機換回 OpenAI。本機模型要 macOS 13 以上，`minimumSystemVersion` 還是 10.15，舊系統裝得起來，只是不能選本機。

**Mac job 紅燈但沒有任何 log，多半是排不到機器。** 這版第一次等了快兩小時被取消，annotation 寫 `The job was not acquired by Runner`。用 `gh run rerun <run id> --failed` 只重跑 Mac，不用重打 tag，Windows 的附件會留著。

## v1.3.0：12/09 介面改版（方向 B）

收成頁換成竹林和自動長文章狀態卡，長出頁的子題能點開看筆記，文章頁加了引用卡，問問加了引用膠囊，火柴人全站拿掉。完整清單在 `docs/ui_redesign_research_2026-12-09.md` 第七節。

**後端多兩支唯讀 API**：`GET /leiden/subtopic`（長出頁的子題抽屜）、`GET /notes/{id}/usage`（筆記用在哪幾篇文章）。資料表沒動，升級不用另外跑東西。

**導覽不會重跑**：第一步的標題改了，`TOUR_ID` 還是 `tour.v1`，看過的人升級後不會再跳一次。

**介面代號有三個新值暫時寫在 `frontend/app/globals.css` 開頭**（`--fs-lead` 16px、`--ap-text-3` 加深、焦點光暈 45%）。從 domy-design 同步代號不會蓋掉它們，但 domy-design 那邊還是舊值，之後要回去改。

**這版出包前沒在安裝版裡看過的東西**：文章匯出 PDF 走列印視窗，Mac 的 WKWebView 沒試過；捕捉框在 WKWebView 失焦的修法只在 Chromium 驗過；「文章長出來了」橫幅要真的長出新文章才會出現，改版後還沒看過它顯示的樣子。裝好之後順手看。

## v1.2.1：吉祥物與聚光燈導覽第一次出包

**升級的人第一次開會自動跑一次導覽。** 「看過」記在 `~/.ainote/config.json` 的 `coach_seen`，舊使用者沒有這個欄位，所以都會看到一次，五步，右上角可以跳過。想再看一次到「設定 → 開始使用 → 重看導覽」。要整個關掉，在 config 裡寫 `"coach_seen": ["tour.v1", "hint.polish", "hint.ripening"]`。

**這版出包前沒在安裝版裡看過的東西**：導覽在 WebView2 與 Mac 的 WKWebView 裡洞滑動順不順、引導期間 `inert` 有沒有把畫面鎖好（Chromium 驗過，WKWebView 沒有）、報讀器實際念出來的內容。裝好第一次開就會遇到導覽，順便看。

## 改名 Distil → 筍記（v1.1.8 起）：動了什麼、要盯什麼

`tauri.conf.json` 的 `productName` 改成「筍記」，另設 `mainBinaryName: "Distil"` 讓程式檔維持 `Distil.exe`（Mac 是 `筍記.app/Contents/MacOS/Distil`）。`identifier`（org.domyweb.distil）與 MSIX 的 `identity.json` 沒動：前者是單一實例鎖與視窗狀態的 key，後者是 Store 保留名，要改名得先在 Partner Center 另外保留「筍記」。

**升級舊版的機制**：Tauri 的 NSIS 用 productName 當解除安裝登錄鍵名（`HKCU\...\Uninstall\Distil`）與安裝目錄（`%LOCALAPPDATA%\Distil`），新安裝程式認不出舊安裝。`desktop/src-tauri/nsis/hooks.nsh` 的 `NSIS_HOOK_PREINSTALL` 會先讀那個舊鍵，有就靜默跑舊的 `uninstall.exe` 再清目錄與鍵；靜默模式不會動 `~/.ainote`。只處理 HKCU，因為舊版 installMode 一直是 currentUser。

**第一次出 CJK 檔名的版本要盯三件事**：
1. CI 的 Windows job 有沒有在 NSIS 階段紅燈（productName 含中文沒在 CI 跑過）。
2. Release 頁的資產名。v1.1.8 實測：GitHub 會把附件檔名裡的中文直接刪掉（變成 `_1.1.8_x64-setup.exe`），不是 percent-encode。release.yml 已加「Copy installer to ASCII filename」步驟，掛上去的是 `Sunji_x.x.x_…`；安裝後的 app 名稱仍是筍記。
3. 裝在一台已有 Distil 1.x 的機器上：裝完開始功能表與桌面只剩「筍記」一顆捷徑，`%LOCALAPPDATA%\Distil` 不在了，筆記還在。
   - 2026-11-03 實測：Release 版 1.1.8 用 `/S` 靜默安裝，裝前 hook 有移掉 Distil 1.0.0（登錄鍵、資料夾都清掉，`~/.ainote` 沒動）。但同一台 11-03 早上用介面點兩下裝的那次，舊版留著沒移，原因沒查到；之後從 Distil 升級的回報要留意，舊版還在就請對方到「設定 → 應用程式」手動移除 Distil。

## 相關檔案

| 檔案 | 作用 |
|---|---|
| `backend/run_desktop.py` | 桌面版入口（port 自選、掛前端靜態頁） |
| `backend/desktop/ainote-backend.spec` | PyInstaller 設定 |
| `desktop/src-tauri/tauri.conf.json` | 版號、視窗、打包設定 |
| `desktop/src-tauri/src/main.rs` | 外殼邏輯（spawn 後端、health 輪詢、關閉殺樹） |
| `.icon/tools/final.py`、`.icon/tools/ship.py` | app 圖示來源。改 `final.py` 的造型或色值，再跑 `python -X utf8 .icon/tools/ship.py`，桌面、前端、啟動畫面、Chrome 擴充的圖示會一起重生 |
| `.github/workflows/release.yml` | 出包 workflow |
| `docs/INSTALL.md` | 給使用者的安裝說明，發佈時隨附 |

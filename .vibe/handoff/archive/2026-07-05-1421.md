# Handoff：傻瓜化兩輪全落地 — 狀態燈/AI發現合併/preset/自動命名 + 操作動線六件套，皆已驗證

> 產出時間：2026-07-05 05:55
> 前一會話最後狀態，給下一個會話接續用。上一份（七大功能對齊）在 .vibe/handoff/archive/2026-07-04-1639.md

## ⚠️ 最重要：下一步從這裡開始

兩輪傻瓜化都做完、驗證過、commit 完（本次 handoff 後即 push）。沒有進行中的斷頭工作。下一步是幾個懸著的決策，先跟使用者確認要動哪個：

1. **DB e2e 實測**（從上一份 handoff 繼承，仍未做）：起服務實際點過 (i) 筆記頁孤島/樞紐篩選、(ii) docx 下載拖 Google Drive、(iii) 新增的修復橫幅/萬能輸入/SetupBanner。這輪只驗了 pytest + tsc + next build + 狀態燈/自動命名的 live API。
2. **寫作風格頁去留**：觀察名單。若使用者實際只用草稿頁「風格潤飾」按鈕，可降級成對話框。等使用者用一陣子再問。
3. **app 要不要多人化**（從上一份繼承，仍懸）：牽動帳號系統/資料隔離/per-user key，大地基工程。
4. **blast（影響範圍）要不要救回**（從上一份繼承，仍懸）：隨圖譜頁被砍，要救就搬去筆記頁。

## ✅ 這次完成了什麼

**第一輪：功能瘦身五件套（6fbd044..16cb4e9 + 59830c6，已 push）**
- 系統狀態燈：`GET/POST /api/v1/system/status|resume`（backend/app/api/v1/system.py）+ sidebar 燈號，黃燈一鍵解除 processing_paused/熔斷/embedding 暫停
- /gaps /contradictions /insights 三頁合併成 `/discoveries?tab=` 一頁三 tab，舊路由 next.config redirect
- 設定頁 AI 用量三檔 preset（省錢/平衡/品質）一鍵套用 7 旋鈕；density 死碼刪除
- 清死重量：dedup.py 整組、tags.py 四個無 UI 端點（unassign 補孤兒標籤清理）、圖譜殘留（drafts GET /prerequisites 等）
- 叢集維護自動化：supercluster worker 每輪先自動命名再指派（queue_manager.auto_name_unnamed_clusters），旋鈕 auto_cluster_maintenance / auto_name_batch_per_cycle，live 實測一輪命名 16+ 叢集
- CLAUDE.md 規則 2 更新（測試套件存在：backend/tests/ 50 pytest，1-2 秒跑完）

**第二輪：操作動線六件套（9236901..6db8096，本次 push）**
- 筆記頁：清理文字/批量重分析常駐按鈕 → error>0 才浮現的修復橫幅（repairAll）；工具列收成「檢視」下拉；每頁固定 50
- 叢集頁：AI 命名/重建領域按鈕刪除（自動化接手、設定頁留救援），改純瀏覽；空狀態改等待型文案
- 首頁 Capture 萬能輸入：文字/網址（YouTube 辨識→uploads/url）/拖檔（zip 等直送 bulk、md/txt→筆記、pdf/圖→單檔、docx/rtf→JSZip 打包）；刪假「標記 #tag」提示
- SetupBanner：/system/status 回報 no_ai_backend 時首頁浮出「去設定」卡
- 草稿頁空狀態改等待型文案

驗證：後端 50 pytest 全過、tsc 乾淨、next build 全綠（13 路由）。

## 📌 關鍵決策（下次別再爭論）
- **傻瓜化原則：系統自己該做的事不做成按鈕；維護 UI 只在出事時出現**
- 知識圖譜視覺層死刑定案且已砍乾淨；資料層 connections/prerequisites 保留供學習路徑
- 領域指派只吃已命名叢集（name IS NOT NULL）是硬約束，自動化靠「先命名後指派」順序守住
- frontend-legacy 的 dirty 噪音已用 `git config diff.ignoreSubmodules dirty` 靜音（本機設定）

## 📂 下個會話最重要的檔案
- backend/app/api/v1/system.py ← 狀態燈 API
- backend/app/workers/queue_manager.py ← 自動命名 pass
- frontend/components/home/Capture.tsx、SetupBanner.tsx ← 首頁新元件
- frontend/app/discoveries/page.tsx ← 三合一頁
- docs/tuning.md ← 新旋鈕說明在檔尾兩節

## 🗑️ 這次會話的雜訊（下次別重新討論）
- 知識圖譜去留、density 設定、dedup/tags 端點：全部定案並執行完畢
- curl 打不到後端排查一輪：根因是前日殭屍 python 進程佔 8000 埠（又踩一次老坑），殺 PID 即解，不是新 code 問題
- 上一份 handoff 提的「generateAnalysis() 殘留呼叫」：三頁已合併成 discoveries，該呼叫仍在（進頁 lazy-generate 一次），後端旗標控制實際行為，無需再清

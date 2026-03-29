# 版本快照（可行版本）

- **日期**：2026-03-29  
- **說明**：標記目前可正常運作之一致狀態，便於備份與還原。

## 重點變更摘要

- **Anthropic**：預設模型改為現行 API 可用 ID（分析／連結 `claude-haiku-4-5-20251001`，草稿 `claude-sonnet-4-6`），舊版 `claude-3-5-haiku-20241022` 等會自動替換，避免 404。
- **筆記流程**：建立筆記時先 `clean_text` 再入庫並標記 `text_cleaned`；`PATCH` 更新內文不再將 `text_cleaned` 設為 `False`。
- **佇列**：Stage 1 僅處理 `text_cleaned=true` 之 `pending`；草稿列表批次查詢避免 N+1。
- **前端**：`NEXT_PUBLIC_API_URL` 預設 `127.0.0.1:8000`、連線錯誤提示、草稿頁逾時與重試、字型與筆記狀態 UI；側欄／卡片按壓縮放特效已移除。
- **啟動**：`start-ai-note.bat` 提示與 API 位址說明更新。

## 上傳到 GitHub（請在本機執行）

根目錄與 `frontend` 為**兩個 Git 儲存區**（子模組）。若只有一個 GitHub 倉庫，通常將**根目錄**推上去即可；子模組需一併提交後再推送根目錄。

### 1. 在 GitHub 網頁建立空倉庫（不要勾選自動建立 README，若你要保留目前歷史）

### 2. 根目錄（主專案）

```powershell
cd "E:\AI NOTE"
git remote add origin https://github.com/<你的帳號>/<倉庫名稱>.git
git branch -M main
git push -u origin main
```

若你原本分支是 `master`，可改為：`git push -u origin master`

### 3. 若 `frontend` 要推到**另一個**倉庫（子模組）

```powershell
cd "E:\AI NOTE\frontend"
git remote add origin https://github.com/<你的帳號>/<frontend-倉庫>.git
git push -u origin main
cd "E:\AI NOTE"
git push -u origin main
```

### 4. 若希望**單一倉庫**含前端原始碼（不用子模組）

需先調整 Git 結構（例如移除 submodule、改為一般目錄），此快照檔不涵蓋該遷移步驟；可另開議題處理。

---

認證請使用 **GitHub Personal Access Token**（HTTPS）或 **SSH 金鑰**；詳見 GitHub 文件「Adding locally hosted code to GitHub」。

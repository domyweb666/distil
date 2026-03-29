# 版本快照（可行版本）

- **日期**：2026-03-29  
- **說明**：標記目前可正常運作之一致狀態，便於備份與還原。

## 重點變更摘要

- **Anthropic**：預設模型改為現行 API 可用 ID（分析／連結 `claude-haiku-4-5-20251001`，草稿 `claude-sonnet-4-6`），舊版 `claude-3-5-haiku-20241022` 等會自動替換，避免 404。
- **筆記流程**：建立筆記時先 `clean_text` 再入庫並標記 `text_cleaned`；`PATCH` 更新內文不再將 `text_cleaned` 設為 `False`。
- **佇列**：Stage 1 僅處理 `text_cleaned=true` 之 `pending`；草稿列表批次查詢避免 N+1。
- **前端**：`NEXT_PUBLIC_API_URL` 預設 `127.0.0.1:8000`、連線錯誤提示、草稿頁逾時與重試、字型與筆記狀態 UI；側欄／卡片按壓縮放特效已移除。
- **啟動**：`start-ai-note.bat` 提示與 API 位址說明更新。

## GitHub 連結（已設定 `origin`）

本機已設定遠端（依 `git config user.name` 推斷為 `domyweb666`，若錯誤請 `git remote set-url origin <正確 URL>`）：

| 目錄 | `origin` |
|------|----------|
| 專案根 `E:\AI NOTE` | `https://github.com/domyweb666/ainote.git` |
| 子模組 `frontend` | `https://github.com/domyweb666/ainote-frontend.git` |

根目錄已含 `.gitmodules`，指向上述 frontend 倉庫。

### 你還要在 GitHub 網頁做的兩件事

1. 建立**空倉庫** `domyweb666/ainote-frontend`（不要勾 README / .gitignore，避免衝突）。  
2. 建立**空倉庫** `domyweb666/ainote`。

### 推送順序（HTTPS 需 Personal Access Token 當密碼）

```powershell
cd "E:\AI NOTE\frontend"
git push -u origin master

cd "E:\AI NOTE"
git push -u origin master
```

若 GitHub 預設分支是 `main`，可先：`git branch -M main` 再 `git push -u origin main`（根目錄與 frontend 各做一次）。

### 若 GitHub 帳號不是 domyweb666

```powershell
cd "E:\AI NOTE"
git remote set-url origin https://github.com/<帳號>/ainote.git
cd frontend
git remote set-url origin https://github.com/<帳號>/ainote-frontend.git
```

並編輯根目錄 `.gitmodules` 內的 `url` 為同一帳號下的 `ainote-frontend` 網址，再 `git add .gitmodules && git commit --amend` 或新提交後推送。

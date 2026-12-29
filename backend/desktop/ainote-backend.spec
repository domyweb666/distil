# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec：把 FastAPI 後端（含前端靜態檔）凍結成 onedir 執行檔。

建置（在 backend/ 下，且 frontend 已先做過靜態匯出）：
    cd frontend && NEXT_OUTPUT=export NEXT_PUBLIC_API_URL="" npx next build
    cd backend  && .venv/Scripts/pyinstaller desktop/ainote-backend.spec --noconfirm

產物：backend/dist/ainote-backend/（onedir——啟動快、防毒誤殺率低；
Tauri 以資源目錄整包帶走，不用 onefile 的每次解壓）。

collect_all 的對象都是有原生 DLL 或資料檔、PyInstaller 靜態分析抓不全的套件：
- sqlite_vec：vec0 extension DLL
- igraph / leidenalg：C 核心
- zhconv：簡繁字典
- claude_agent_sdk：動態載入的內部模組
"""
import os

from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs, collect_submodules

datas, binaries, hiddenimports = [], [], []
for pkg in ("sqlite_vec", "igraph", "leidenalg", "zhconv", "claude_agent_sdk"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

hiddenimports += collect_submodules("uvicorn")
hiddenimports += ["aiosqlite", "tokenizers"]

# 本機語意模型：只要推論核心。collect_all 會把 onnxruntime.tools / quantization /
# transformers 一起拖進來（多約 20 MB，還會去找沒裝的 onnx、torch）
binaries += collect_dynamic_libs("onnxruntime")
hiddenimports += ["onnxruntime", "onnxruntime.capi.onnxruntime_pybind11_state"]

_here = os.path.dirname(os.path.abspath(SPECPATH)) if os.path.isfile(SPECPATH) else SPECPATH
_backend = os.path.abspath(os.path.join(_here))
_frontend_out = os.path.abspath(os.path.join(_here, "..", "..", "frontend", ".next-export"))

# 前端靜態匯出：打進 frontend_out/，run_desktop._resolve_static_dir 會找到它
if os.path.isdir(_frontend_out):
    datas += [(_frontend_out, "frontend_out")]
else:
    raise SystemExit(f"缺前端靜態匯出：{_frontend_out}\n先跑 NEXT_OUTPUT=export npx next build")

# 支援對話要送實際版本號，唯一來源是 tauri.conf.json（support_chat._app_version 讀它）
_tauri_conf = os.path.abspath(os.path.join(_here, "..", "..", "desktop", "src-tauri", "tauri.conf.json"))
datas += [(_tauri_conf, "app-meta")]

a = Analysis(
    [os.path.join(_here, "..", "run_desktop.py")],
    pathex=[os.path.abspath(os.path.join(_here, ".."))],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "onnxruntime.tools", "onnxruntime.quantization",
              "onnxruntime.transformers", "sympy", "torch", "onnx"],
    noarchive=False,
)

# python-docx 的 default-docx-template/ 是解開的模板資料夾，runtime 不用
# （Document() 只讀 templates/default.docx 單檔）。裡面的 [Content_Types].xml
# 方括號在 MSIX（OPC）part name 不合法，makeappx 直接拒收，所以整夾剔除。
a.datas = [d for d in a.datas if "default-docx-template" not in d[0]]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    # 與 dev 對齊：run_dev 一律 -X utf8 起，凍結版也要，否則中文 Windows（cp950）上
    # SDK / 第三方套件裡沒標 encoding 的 open() 與 stdio 全踩 locale 地雷
    [("X utf8", None, "OPTION")],
    exclude_binaries=True,
    name="ainote-backend",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="ainote-backend",
)

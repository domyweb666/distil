# 把 tauri build 出的 Distil 打成 Microsoft Store 上架用的 MSIX（抄自 Topoi，改 Distil）。
# Store 收件後會自己簽章，這裡不簽（所以本機直接雙擊這顆 msix 會裝不起來，是正常的）。
#
# 與 Topoi 的差異：Distil 的 exe 旁邊要帶 PyInstaller 後端整包（backend/ainote-backend/），
# main.rs 用 resource_dir()（= exe 所在目錄）找 backend/，所以 layout 也照這個相對位置擺。
#
# 用法：
#   先照 docs/RELEASE.md 本機驗證流程跑完前端匯出 + PyInstaller + tauri build
#   powershell -File scripts/build-msix.ps1     # 輸出到 desktop/src-tauri/target/msix/
#
# -IdentityPath 供測試時指定別的 identity 檔，平常不用帶。
param(
  [string]$IdentityPath = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$tauriDir = Join-Path $root 'desktop/src-tauri'
if (-not $IdentityPath) { $IdentityPath = Join-Path $tauriDir 'msix/identity.json' }

$identity = Get-Content $IdentityPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($identity.identityName -like 'FILL_*') {
  Write-Host 'identity.json 還是佔位值 — 先從 Partner Center 的 Product Identity 頁抄三個值進來。本次略過 MSIX。'
  exit 0
}

$conf = Get-Content (Join-Path $tauriDir 'tauri.conf.json') -Raw -Encoding UTF8 | ConvertFrom-Json
# Store 要求四段數字版號，tauri 是三段，補 .0
$version = "$($conf.version).0"

# Tauri v2 的 target/release 產物叫 Cargo bin 名（distil-desktop.exe），
# bundle 階段才改名 productName；兩種都找，拿到哪個就用哪個
$exe = @(
  (Join-Path $tauriDir 'target/release/distil-desktop.exe'),
  (Join-Path $tauriDir 'target/release/Distil.exe'),
  (Join-Path $tauriDir 'target/x86_64-pc-windows-msvc/release/distil-desktop.exe'),
  (Join-Path $tauriDir 'target/x86_64-pc-windows-msvc/release/Distil.exe')
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) { throw '找不到 Distil 的 exe，先跑 tauri build' }

$backendDist = Join-Path $root 'backend/dist/ainote-backend'
if (-not (Test-Path (Join-Path $backendDist 'ainote-backend.exe'))) {
  throw "找不到 $backendDist\ainote-backend.exe — 先跑 PyInstaller（見 docs/RELEASE.md 本機驗證流程）"
}

$makeappx = Get-ChildItem 'C:\Program Files (x86)\Windows Kits\10\bin\10.*\x64\makeappx.exe' -ErrorAction SilentlyContinue |
  Sort-Object FullName | Select-Object -Last 1
if (-not $makeappx) { throw '找不到 makeappx.exe — 需要 Windows 10/11 SDK（GitHub windows runner 內建）' }

# 組 layout：exe + 後端整包 + Assets + 代入佔位後的 manifest
$layout = Join-Path $tauriDir 'target/msix-layout'
if (Test-Path $layout) { Remove-Item $layout -Recurse -Force }
New-Item -ItemType Directory -Path (Join-Path $layout 'Assets') | Out-Null
Copy-Item $exe $layout
Copy-Item $backendDist (Join-Path $layout 'backend/ainote-backend') -Recurse
foreach ($asset in 'StoreLogo.png', 'Square150x150Logo.png', 'Square44x44Logo.png', 'Square71x71Logo.png') {
  Copy-Item (Join-Path $tauriDir "icons/$asset") (Join-Path $layout 'Assets')
}

$manifest = Get-Content (Join-Path $tauriDir 'msix/AppxManifest.template.xml') -Raw -Encoding UTF8
$manifest = $manifest.
  Replace('{{IDENTITY_NAME}}', $identity.identityName).
  Replace('{{PUBLISHER}}', $identity.publisher).
  Replace('{{PUBLISHER_DISPLAY_NAME}}', $identity.publisherDisplayName).
  Replace('{{DISPLAY_NAME}}', $identity.displayName).
  Replace('{{EXECUTABLE}}', (Split-Path $exe -Leaf)).
  Replace('{{VERSION}}', $version)
Set-Content -Path (Join-Path $layout 'AppxManifest.xml') -Value $manifest -Encoding utf8

# MSIX 是 OPC 包，part name 走 URI 規則：方括號等字元不合法，makeappx 只會
# 噴 0x8007007b 亂碼不說是哪個檔（上次是 python-docx 的 [Content_Types].xml）。
# 先掃一遍，中獎就列清單直接失敗。
$illegal = Get-ChildItem $layout -Recurse | Where-Object { $_.Name -match '[\[\]%#{}^`]' }
if ($illegal) {
  $illegal | ForEach-Object { Write-Host "非法檔名：$($_.FullName.Substring($layout.Length + 1))" }
  throw "layout 裡有 $($illegal.Count) 個 MSIX 不允許的檔名（上面已列出）— 通常要回 PyInstaller spec 剔除來源"
}

$outDir = Join-Path $tauriDir 'target/msix'
if (-not (Test-Path $outDir)) { New-Item -ItemType Directory -Path $outDir | Out-Null }
$out = Join-Path $outDir "Distil_${version}_x64.msix"
if (Test-Path $out) { Remove-Item $out -Force }

& $makeappx.FullName pack /d $layout /p $out /o
if ($LASTEXITCODE -ne 0) { throw "makeappx 失敗 (exit $LASTEXITCODE)" }
Write-Host "完成：$out — 拿去 Partner Center 上傳（不用簽章）"

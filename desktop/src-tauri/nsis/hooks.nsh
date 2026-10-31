; 筍記安裝程式的 NSIS hook（tauri.conf.json → bundle.windows.nsis.installerHooks）
;
; 為什麼需要：v1.1.7 以前 productName 是 "Distil"。Tauri 的 NSIS 用 productName 當
; 解除安裝登錄鍵名與安裝目錄（%LOCALAPPDATA%\Distil），改成「筍記」之後新安裝程式
; 認不出舊安裝，會留下兩套程式、兩顆捷徑。所以裝前先找舊鍵，有就靜默跑它的
; uninstall.exe（Tauri 的解除安裝器靜默模式不會動 ~/.ainote 的資料）。
; 只處理 HKCU：舊版 installMode 一直是 currentUser。

!macro NSIS_HOOK_PREINSTALL
  ReadRegStr $R0 HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Distil" "InstallLocation"
  ${If} $R0 != ""
    ; 登錄值帶雙引號（"C:\Users\...\Distil"），去掉頭尾
    StrCpy $R1 $R0 1
    ${If} $R1 == '"'
      StrCpy $R0 $R0 "" 1
      StrCpy $R0 $R0 -1
    ${EndIf}
    ; 保險：資料夾名一定要是 Distil 才動它，RMDir /r 不能對著別的路徑跑
    ${GetFileName} $R0 $R2
    ${If} $R2 == "Distil"
    ${AndIf} ${FileExists} "$R0\uninstall.exe"
      DetailPrint "移除舊版 Distil：$R0"
      ; _?= 讓解除安裝器就地執行，ExecWait 才等得到它結束；此參數不能加引號（NSIS 規定）
      ExecWait '"$R0\uninstall.exe" /S _?=$R0'
      Delete "$R0\uninstall.exe"
      RMDir /r "$R0"
      DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Distil"
    ${EndIf}
  ${EndIf}
!macroend

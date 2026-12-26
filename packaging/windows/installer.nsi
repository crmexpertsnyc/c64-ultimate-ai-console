; RetroPilot AI installer: for the current user only, so Windows never asks for an administrator.
; Built by build.ps1, which passes VERSION, APP (the PyInstaller folder), OUT and ICON.
Unicode true
!include MUI2.nsh
!define NAME "RetroPilot AI"
!define EXE "RetroPilot AI.exe"
!define UNKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\RetroPilotAI"

Name "${NAME}"
OutFile "${OUT}"
RequestExecutionLevel user
SetCompressor /SOLID lzma
InstallDir "$LOCALAPPDATA\Programs\RetroPilot AI"
InstallDirRegKey HKCU "Software\RetroPilotAI" "InstallDir"
VIProductVersion "${VERSION}.0"
VIAddVersionKey "ProductName" "${NAME}"
VIAddVersionKey "FileDescription" "${NAME} Setup"
VIAddVersionKey "FileVersion" "${VERSION}"
VIAddVersionKey "LegalCopyright" "See the licenses folder"

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "Start ${NAME}"
!define MUI_COMPONENTSPAGE_SMALLDESC
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

; Ask a running copy to stop; it releases held keys and saves first. Files in use can't be replaced.
!macro StopRunning
  ${If} ${FileExists} "$INSTDIR\${EXE}"
    DetailPrint "Stopping ${NAME} if it is running..."
    ExecWait '"$INSTDIR\${EXE}" --quit' $0
    ${If} $0 <> 0
      MessageBox MB_OK|MB_ICONSTOP "${NAME} is still running. Quit it, then try again." /SD IDOK
      SetErrorLevel 2
      Abort
    ${EndIf}
  ${EndIf}
!macroend

; C64 files. RetroPilot is offered under "Open with" for each, and becomes the program for a double-click only where
; no other program has the file type (.crt, for one, is a certificate to Windows). Nothing is taken over.
!define PROGID "RetroPilotAI.C64File"
!macro EachType Do
  !insertmacro ${Do} ".prg"
  !insertmacro ${Do} ".d64"
  !insertmacro ${Do} ".d71"
  !insertmacro ${Do} ".d81"
  !insertmacro ${Do} ".g64"
  !insertmacro ${Do} ".t64"
  !insertmacro ${Do} ".tap"
  !insertmacro ${Do} ".crt"
  !insertmacro ${Do} ".p00"
!macroend
!macro AddType Ext
  WriteRegStr HKCU "Software\Classes\${Ext}\OpenWithProgids" "${PROGID}" ""
  WriteRegStr HKCU "Software\Classes\Applications\${EXE}\SupportedTypes" "${Ext}" ""
  ReadRegStr $1 HKCR "${Ext}" ""
  ${If} $1 == ""
    WriteRegStr HKCU "Software\Classes\${Ext}" "" "${PROGID}"
  ${EndIf}
!macroend
!macro RemoveType Ext
  DeleteRegValue HKCU "Software\Classes\${Ext}\OpenWithProgids" "${PROGID}"
  DeleteRegKey /ifempty HKCU "Software\Classes\${Ext}\OpenWithProgids"
  ReadRegStr $1 HKCU "Software\Classes\${Ext}" ""
  ${If} $1 == "${PROGID}"
    DeleteRegValue HKCU "Software\Classes\${Ext}" ""
  ${EndIf}
  DeleteRegKey /ifempty HKCU "Software\Classes\${Ext}"
!macroend
!macro TypesChanged
  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
!macroend

Section "${NAME} (required)" SecApp
  SectionIn RO
  SetShellVarContext current
  !insertmacro StopRunning
  ${If} ${FileExists} "$INSTDIR\${EXE}"          ; an older version of ours: remove its program files, never data
    RMDir /r "$INSTDIR\_internal"
    RMDir /r "$INSTDIR\licenses"
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "${APP}\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortcut "$SMPROGRAMS\${NAME}.lnk" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "Software\RetroPilotAI" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "DisplayName" "${NAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNKEY}" "Publisher" "${NAME}"
  WriteRegStr HKCU "${UNKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${UNKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNKEY}" "NoRepair" 1
  SectionGetSize ${SecApp} $0
  WriteRegDWORD HKCU "${UNKEY}" "EstimatedSize" $0
SectionEnd

Section "Desktop shortcut" SecDesktop
  SetShellVarContext current
  CreateShortcut "$DESKTOP\${NAME}.lnk" "$INSTDIR\${EXE}"
SectionEnd

Section "Open C64 files (.prg, .d64 ...) with ${NAME}" SecTypes
  WriteRegStr HKCU "Software\Classes\${PROGID}" "" "C64 file"
  WriteRegStr HKCU "Software\Classes\${PROGID}" "FriendlyTypeName" "C64 file"
  WriteRegStr HKCU "Software\Classes\${PROGID}\DefaultIcon" "" '"$INSTDIR\${EXE}",0'
  WriteRegStr HKCU "Software\Classes\${PROGID}\shell\open\command" "" '"$INSTDIR\${EXE}" "%1"'
  WriteRegStr HKCU "Software\Classes\Applications\${EXE}" "FriendlyAppName" "${NAME}"
  WriteRegStr HKCU "Software\Classes\Applications\${EXE}\shell\open\command" "" '"$INSTDIR\${EXE}" "%1"'
  !insertmacro EachType AddType
  !insertmacro TypesChanged
SectionEnd

Section "Uninstall"
  SetShellVarContext current
  !insertmacro StopRunning
  RMDir /r "$INSTDIR\_internal"
  RMDir /r "$INSTDIR\licenses"
  Delete "$INSTDIR\${EXE}"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"                               ; only if nothing else is in it
  Delete "$SMPROGRAMS\${NAME}.lnk"
  Delete "$DESKTOP\${NAME}.lnk"
  !insertmacro EachType RemoveType
  DeleteRegKey HKCU "Software\Classes\${PROGID}"
  DeleteRegKey HKCU "Software\Classes\Applications\${EXE}"
  !insertmacro TypesChanged
  DeleteRegKey HKCU "${UNKEY}"
  DeleteRegKey HKCU "Software\RetroPilotAI"
  ; Games, saves and settings stay unless the person says otherwise (and always stay in a silent uninstall).
  ${If} ${FileExists} "$LOCALAPPDATA\${NAME}\*.*"
    MessageBox MB_YESNO|MB_ICONQUESTION|MB_DEFBUTTON2 "Also delete your games, saves and settings?$\r$\n$\r$\n$LOCALAPPDATA\${NAME}$\r$\n$\r$\nThis can't be undone. Backups in Documents are kept either way." /SD IDNO IDNO keep
    RMDir /r "$LOCALAPPDATA\${NAME}"
    keep:
  ${EndIf}
SectionEnd

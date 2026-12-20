Unicode true
RequestExecutionLevel user
ManifestDPIAware true
!include "MUI2.nsh"
!include "x64.nsh"
!include "LogicLib.nsh"
!include "Sections.nsh"
!include "FileFunc.nsh"
!define APP "KMZ Studio"
!define VERSION "146"
!define APP_EXE "KMZ Studio.exe"
!define EXE_IN "KMZ Studio v146 Portable.exe"
!ifndef DIST
  !define DIST "..\..\dist"
!endif
!ifdef QA
  ; Use separate paths and keys for a test build, never the real associations.
  !define ROOT "Software\KMZStudio-QA-v146\"
  !define APPDIR "$EXEDIR\QA-Studio"
  !define START "$INSTDIR\QA-Start"
  !define DESK "$INSTDIR\QA-Desktop"
  OutFile "${DIST}\QA-Setup.exe"
!else
  !define ROOT "Software\"
  !define APPDIR "$LOCALAPPDATA\Programs\KMZ Studio"
  !define START "$SMPROGRAMS"
  !define DESK "$DESKTOP"
  OutFile "${DIST}\KMZ Studio v146 Setup.exe"
!endif
!define ARP "${ROOT}Microsoft\Windows\CurrentVersion\Uninstall\KMZStudio"
!define PROGID "KMZStudio.Installed.Map"
!define PROG "${ROOT}Classes\${PROGID}"
!define OPENWITH "${ROOT}Classes\.kmz\OpenWithProgids"
!define CAPS "${ROOT}KMZStudioInstalled\Capabilities"
!define REGISTERED "${ROOT}RegisteredApplications"
Name "KMZ Studio v146"
InstallDir "${APPDIR}"
BrandingText "KMZ Studio v146"
SetCompressor /SOLID lzma
SetCompressorDictSize 16
SetDatablockOptimize on
ShowInstDetails nevershow
ShowUninstDetails nevershow
VIProductVersion "146.0.0.1"
VIAddVersionKey "ProductName" "KMZ Studio"
VIAddVersionKey "ProductVersion" "146.0.0.1"
VIAddVersionKey "FileDescription" "KMZ Studio v146 Setup"
VIAddVersionKey "FileVersion" "146.0.0.1"
VIAddVersionKey "LegalCopyright" "KMZ Studio"
!define MUI_ICON "..\launcher\Studio.ico"
!define MUI_UNICON "..\launcher\Studio.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$(Welcome)"
!insertmacro MUI_PAGE_WELCOME
!define MUI_COMPONENTSPAGE_TEXT_TOP "$(ChooseComponents)"
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\${APP_EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "$(Launch)"
!define MUI_FINISHPAGE_RUN_NOTCHECKED
!define MUI_FINISHPAGE_TEXT "$(Finish)"
!insertmacro MUI_PAGE_FINISH
!define MUI_UNCONFIRMPAGE_TEXT_TOP "$(Remove)"
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "Polish"

LangString WelcomeTitle ${LANG_POLISH} "Instalacja KMZ Studio v146"
LangString WelcomeTitle ${LANG_ENGLISH} "Install KMZ Studio v146"
LangString Welcome ${LANG_POLISH} "Program zostanie zainstalowany na Twoim koncie Windows w folderze:$\r$\n$\r$\n$INSTDIR$\r$\n$\r$\nInstalator doda skrót w menu Start i opcję „Otwórz za pomocą” dla plików KMZ. Obecna aplikacja domyślna pozostanie bez zmian.$\r$\n$\r$\nPrzed aktualizacją zapisz mapy i zamknij KMZ Studio."
LangString Welcome ${LANG_ENGLISH} "KMZ Studio will be installed for your Windows account in:$\r$\n$\r$\n$INSTDIR$\r$\n$\r$\nSetup adds a Start menu shortcut and an Open with option for KMZ files. Your default app will stay unchanged.$\r$\n$\r$\nBefore updating, save your maps and close KMZ Studio."
LangString ChooseComponents ${LANG_POLISH} "Wybierz, czy chcesz mieć dodatkowy skrót na pulpicie. Kliknij Zainstaluj, aby kontynuować."
LangString ChooseComponents ${LANG_ENGLISH} "Choose whether to add a desktop shortcut, then click Install."
LangString Required ${LANG_POLISH} "KMZ Studio i skrót w menu Start"
LangString Required ${LANG_ENGLISH} "KMZ Studio and Start menu shortcut"
LangString Desktop ${LANG_POLISH} "Skrót na pulpicie"
LangString Desktop ${LANG_ENGLISH} "Desktop shortcut"
LangString MainDesc ${LANG_POLISH} "Edytor z obsługą plików KMZ w Windows. Python jest wbudowany."
LangString MainDesc ${LANG_ENGLISH} "The editor with Windows KMZ file support and a bundled Python runtime."
LangString DeskDesc ${LANG_POLISH} "Dodaje skrót do KMZ Studio na pulpicie bieżącego użytkownika."
LangString DeskDesc ${LANG_ENGLISH} "Add a KMZ Studio shortcut to your desktop."
LangString Launch ${LANG_POLISH} "Uruchom KMZ Studio"
LangString Launch ${LANG_ENGLISH} "Launch KMZ Studio"
LangString Finish ${LANG_POLISH} "KMZ Studio jest gotowe. Uruchom program z menu Start.$\r$\n$\r$\nPrzy pierwszym uruchomieniu edytor przygotuje pliki dodatku Chrome. Instrukcję znajdziesz w Ustawienia → Okna i Street View."
LangString Finish ${LANG_ENGLISH} "KMZ Studio is ready. Launch it from Start.$\r$\n$\r$\nOn first launch the editor prepares the Chrome extension files. See Settings → Windows and Street View for setup instructions."
LangString Remove ${LANG_POLISH} "Zamknij KMZ Studio. Deinstalator usunie program, jego skróty i rejestrację w Windows. Zachowa mapy, ustawienia, profile i pliki dodatku Chrome."
LangString Remove ${LANG_ENGLISH} "Close KMZ Studio. The uninstaller removes the app, its shortcuts and its Windows registration. Maps, settings, profiles and Chrome extension files are kept."
LangString Need64 ${LANG_POLISH} "KMZ Studio wymaga 64-bitowego systemu Windows."
LangString Need64 ${LANG_ENGLISH} "KMZ Studio requires 64-bit Windows."
LangString CloseApp ${LANG_POLISH} "Zamknij KMZ Studio i spróbuj ponownie."
LangString CloseApp ${LANG_ENGLISH} "Close KMZ Studio and try again."

Function .onInit
  StrCpy $LANGUAGE ${LANG_ENGLISH}
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP|MB_OK "$(Need64)" /SD IDOK
    Abort
  ${EndIf}
  SetRegView 64
  SetShellVarContext current
  StrCpy $INSTDIR "${APPDIR}"
FunctionEnd
Function un.onInit
  StrCpy $LANGUAGE ${LANG_ENGLISH}
  SetRegView 64
  SetShellVarContext current
  ReadRegStr $0 HKCU "${ARP}" "InstallLocation"
  StrCmp $0 $INSTDIR +2
  Abort
FunctionEnd

Section "$(Required)" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  ClearErrors
  File /oname=KMZStudio.new "${DIST}\${EXE_IN}"
  IfErrors failed
  IfFileExists "$INSTDIR\${APP_EXE}" 0 replace
  Delete "$INSTDIR\${APP_EXE}"
  IfErrors locked
  replace:
  Rename "$INSTDIR\KMZStudio.new" "$INSTDIR\${APP_EXE}"
  IfErrors failed
  SetOutPath "$INSTDIR\licenses"
  File "..\licenses\*.txt"
  SetOutPath "$INSTDIR"
  File /oname=LICENSE.txt "..\LICENSE"
  File "..\SERVICES.md"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  !ifdef QA
    CreateDirectory "${START}"
    CreateDirectory "${DESK}"
  !endif
  CreateShortcut "${START}\KMZ Studio.lnk" "$INSTDIR\${APP_EXE}"
  WriteRegStr HKCU "${PROG}" "" "KMZ Studio"
  WriteRegStr HKCU "${PROG}\Application" "ApplicationName" "KMZ Studio"
  WriteRegStr HKCU "${PROG}\DefaultIcon" "" '$\"$INSTDIR\${APP_EXE}$\",0'
  WriteRegStr HKCU "${PROG}\shell\open" "FriendlyAppName" "KMZ Studio"
  WriteRegStr HKCU "${PROG}\shell\open\command" "" '$\"$INSTDIR\${APP_EXE}$\" $\"%1$\"'
  WriteRegStr HKCU "${OPENWITH}" "${PROGID}" ""
  WriteRegStr HKCU "${CAPS}" "ApplicationName" "KMZ Studio"
  WriteRegStr HKCU "${CAPS}" "ApplicationDescription" "$(MainDesc)"
  WriteRegStr HKCU "${CAPS}\FileAssociations" ".kmz" "${PROGID}"
  WriteRegStr HKCU "${REGISTERED}" "KMZ Studio" "${CAPS}"
  WriteRegStr HKCU "${ARP}" "DisplayName" "KMZ Studio"
  WriteRegStr HKCU "${ARP}" "DisplayVersion" "146"
  WriteRegStr HKCU "${ARP}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${ARP}" "DisplayIcon" '$\"$INSTDIR\${APP_EXE}$\",0'
  WriteRegStr HKCU "${ARP}" "UninstallString" '$\"$INSTDIR\Uninstall.exe$\"'
  WriteRegStr HKCU "${ARP}" "QuietUninstallString" '$\"$INSTDIR\Uninstall.exe$\" /S'
  WriteRegDWORD HKCU "${ARP}" "NoModify" 1
  WriteRegDWORD HKCU "${ARP}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  WriteRegDWORD HKCU "${ARP}" "EstimatedSize" "$0"
  !ifndef QA
    System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  !endif
  Goto done
  locked:
  Delete "$INSTDIR\KMZStudio.new"
  MessageBox MB_ICONSTOP|MB_OK "$(CloseApp)" /SD IDOK
  failed:
  Abort
  done:
SectionEnd
Section "$(Desktop)" SecDesktop
  CreateShortcut "${DESK}\KMZ Studio.lnk" "$INSTDIR\${APP_EXE}"
  WriteRegDWORD HKCU "${ARP}" "DesktopShortcut" 1
SectionEnd
!insertmacro MUI_FUNCTION_DESCRIPTION_BEGIN
  !insertmacro MUI_DESCRIPTION_TEXT ${SecMain} "$(MainDesc)"
  !insertmacro MUI_DESCRIPTION_TEXT ${SecDesktop} "$(DeskDesc)"
!insertmacro MUI_FUNCTION_DESCRIPTION_END

Section "Uninstall"
  ClearErrors
  Delete "$INSTDIR\${APP_EXE}"
  IfErrors 0 unlocked
  MessageBox MB_ICONSTOP|MB_OK "$(CloseApp)" /SD IDOK
  Abort
  unlocked:
  ReadRegDWORD $0 HKCU "${ARP}" "DesktopShortcut"
  StrCmp $0 1 0 +2
  Delete "${DESK}\KMZ Studio.lnk"
  Delete "${START}\KMZ Studio.lnk"
  !ifdef QA
    RMDir "${DESK}"
    RMDir "${START}"
  !endif
  DeleteRegValue HKCU "${OPENWITH}" "${PROGID}"
  DeleteRegKey /ifempty HKCU "${OPENWITH}"
  DeleteRegKey HKCU "${PROG}"
  DeleteRegKey HKCU "${CAPS}"
  DeleteRegKey /ifempty HKCU "${ROOT}KMZStudioInstalled"
  DeleteRegValue HKCU "${REGISTERED}" "KMZ Studio"
  DeleteRegKey HKCU "${ARP}"
  !ifndef QA
    System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0, p 0, p 0)'
  !else
    DeleteRegKey HKCU "Software\KMZStudio-QA-v146"
  !endif
  Delete "$INSTDIR\licenses\Python.txt"
  Delete "$INSTDIR\licenses\Tcl-Tk.txt"
  Delete "$INSTDIR\licenses\PyInstaller.txt"
  RMDir "$INSTDIR\licenses"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\SERVICES.md"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd

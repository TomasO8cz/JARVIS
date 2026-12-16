; ORIONSetup.exe: a small Windows installer that starts the ORION install wizard (install.ps1).
; Build on Linux or Windows with NSIS 3:  makensis installer/ORIONSetup.nsi  (or installer/build_exe.sh)
; The exe holds only the bootstrap; code and models come from GitHub, or from an ORIONBundle
; folder next to the exe (USB drive), so the exe does not need rebuilding for new ORION versions.
Unicode true
SetCompressor /SOLID lzma
!include "MUI2.nsh"

!define APPNAME "ORION"
!ifndef VERSION
  !define VERSION "1.0.0"
!endif

Name "${APPNAME}"
OutFile "dist\ORIONSetup.exe"
RequestExecutionLevel user
ShowInstDetails show
InstallDir "$TEMP\ORIONSetup"
BrandingText "ORION"
!if /FileExists "orion.ico"
  Icon "orion.ico"
  !define MUI_ICON "orion.ico"
!endif

VIProductVersion "${VERSION}.0"
VIAddVersionKey /LANG=0 "ProductName" "ORION"
VIAddVersionKey /LANG=0 "FileDescription" "ORION installer"
VIAddVersionKey /LANG=0 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=0 "LegalCopyright" "MIT"

!define MUI_WELCOMEPAGE_TITLE "$(WelcomeTitle)"
!define MUI_WELCOMEPAGE_TEXT "$(WelcomeText)"
!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "$(FinishTitle)"
!define MUI_FINISHPAGE_TEXT "$(FinishText)"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_LANGUAGE "Czech"
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_RESERVEFILE_LANGDLL

LangString WelcomeTitle ${LANG_CZECH} "Instalace asistenta ORION"
LangString WelcomeTitle ${LANG_ENGLISH} "Install the ORION assistant"
LangString WelcomeText ${LANG_CZECH} "ORION je osobní asistent, který běží na tvém PC.$\r$\n$\r$\nPo kliknutí na Instalovat se otevře okno průvodce. Zeptá se na pár věcí (jméno asistenta, jestli máš Claude nebo ChatGPT; předplatné není potřeba) a pak sám nainstaluje vše potřebné. Stahuje se 10–50 GB podle počítače, takže to chvíli potrvá. Když se instalace přeruší, spusť ji znovu a naváže.$\r$\n$\r$\nInstalátor nepotřebuje práva správce. Windows se jednou zeptá, pokud necháš ORIONa spouštět jako správce (plné ovládání PC), a může se zeptat u některých programů."
LangString WelcomeText ${LANG_ENGLISH} "ORION is a personal assistant that runs on your PC.$\r$\n$\r$\nAfter you click Install, the wizard window opens. It asks a few things (the assistant's name, whether you have Claude or ChatGPT; no subscription is needed) and then installs everything itself. It downloads 10-50 GB depending on the PC, so it takes a while. If it is interrupted, run it again and it continues.$\r$\n$\r$\nThe installer needs no administrator rights. Windows asks once if you let ORION start as administrator (full PC control), and may ask for some programs."
LangString FinishTitle ${LANG_CZECH} "Průvodce skončil"
LangString FinishTitle ${LANG_ENGLISH} "The wizard has finished"
LangString FinishText ${LANG_CZECH} "ORION spustíš ikonou na ploše. Nastavení je v aplikaci ORION Hub. Když něco chybí, spusť ORIONSetup.exe znovu."
LangString FinishText ${LANG_ENGLISH} "Start ORION with the desktop icon. Settings are in the ORION Hub app. If something is missing, run ORIONSetup.exe again."
LangString Running ${LANG_CZECH} "Běží průvodce instalací v okně PowerShellu..."
LangString Running ${LANG_ENGLISH} "The install wizard runs in the PowerShell window..."
LangString Failed ${LANG_CZECH} "Průvodce skončil s chybou. Spusť instalaci znovu; podrobnosti jsou v ORION\hugginggpt\server\logs\install.log."
LangString Failed ${LANG_ENGLISH} "The wizard ended with an error. Run the install again; details are in ORION\hugginggpt\server\logs\install.log."

Var lang
Var bundle

Function .onInit
  !insertmacro MUI_LANGDLL_DISPLAY
FunctionEnd

Section "ORION"
  SetOutPath "$INSTDIR"
  File "install.ps1"
  StrCpy $lang "cs"
  StrCmp $LANGUAGE ${LANG_ENGLISH} 0 +2
    StrCpy $lang "en"
  ; an offline bundle next to the exe: E:\ORIONSetup.exe + E:\ORIONBundle\, or the exe inside the bundle
  StrCpy $bundle ""
  IfFileExists "$EXEDIR\ORIONBundle\bundle.json" 0 +2
    StrCpy $bundle "$EXEDIR\ORIONBundle"
  IfFileExists "$EXEDIR\bundle.json" 0 +2
    StrCpy $bundle "$EXEDIR"
  DetailPrint "$(Running)"
  StrCmp $bundle "" nobundle
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install.ps1" -Lang $lang -Pause -Bundle "$bundle"' $0
    Goto done
  nobundle:
    ExecWait '"$SYSDIR\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\install.ps1" -Lang $lang -Pause' $0
  done:
  StrCmp $0 "0" +2
    MessageBox MB_ICONEXCLAMATION "$(Failed)"
SectionEnd

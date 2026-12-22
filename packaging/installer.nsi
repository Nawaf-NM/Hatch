; مثبّت «Hatch» (NSIS 3). يُبنى بعد dist\hatch.exe:
;   makensis /INPUTCHARSET UTF8 packaging\installer.nsi  ->  hatch-setup.exe
; البرنامج مبني كمجلد (dist\hatch): hatch.exe + _internal
; - التثبيت للمستخدم الحالي (بدون صلاحيات مدير)، والمسار الافتراضي C:\Hatch
; - إذا فيه نسخة قديمة باسم Garage Door (C:\Garage) تنشال بعد التثبيت، والإعدادات تنتقل وحدها
; - التحديث = تشغيل المثبّت الجديد فوق القديم: نفس المسار يُقترح تلقائياً
; - ما يقفل البرنامج بالقوة: إذا كان شغال يطلب منك تقفله ثم «إعادة المحاولة»
; - الإعدادات والكاميرات وكلمات المرور (keyring) ما تنلمس، ولا عند الإزالة
Unicode true
!include "MUI2.nsh"

!ifndef VERSION
  !define VERSION "1.0"
!endif
!define APP "Hatch"
!define EXE "hatch.exe"
!define UNINST "Software\Microsoft\Windows\CurrentVersion\Uninstall\Hatch"
!define OLDREG "Software\Garage"          ; النسخة القديمة (Garage Door)

Name "${APP}"
OutFile "..\hatch-setup.exe"           ; المسارات من مجلد packaging
InstallDir "C:\Hatch"
InstallDirRegKey HKCU "Software\Hatch" "InstallDir"
RequestExecutionLevel user
SetCompressor /SOLID lzma
BrandingText "${APP} ${VERSION}"
ShowInstDetails nevershow

VIProductVersion "${VERSION}.0.0"
VIAddVersionKey /LANG=0 "ProductName" "Hatch"
VIAddVersionKey /LANG=0 "FileDescription" "Hatch garage door controller setup"
VIAddVersionKey /LANG=0 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=0 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=0 "LegalCopyright" " "

!define MUI_ICON "..\src\hatch.ico"
!define MUI_UNICON "..\src\hatch.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "تثبيت ${APP} ${VERSION}"
!define MUI_WELCOMEPAGE_TEXT "يثبّت Hatch، برنامج التحكم بباب القراج.$\r$\n$\r$\nإذا البرنامج مثبت من قبل (حتى باسمه القديم Garage Door)، يتحدث وتبقى إعداداتك وكاميراتك وتسجيل الدخول كما هي.$\r$\n$\r$\nاضغط «التالي» للمتابعة."
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "شغّل ${APP} الآن"

!insertmacro MUI_PAGE_WELCOME
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE CheckClosed
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES

!insertmacro MUI_LANGUAGE "Arabic"

; البرنامج الشغال يقفل ملفه للكتابة: نتأكد إنه مقفول قبل النسخ
!macro WAIT_CLOSED UN
Function ${UN}CheckClosed
  retry:
    ReadRegStr $1 HKCU "${OLDREG}" "InstallDir"
    StrCmp $1 "" new
    IfFileExists "$1\garage.exe" 0 new
    ClearErrors
    FileOpen $0 "$1\garage.exe" a
    IfErrors busy
    FileClose $0
  new:
    IfFileExists "$INSTDIR\${EXE}" 0 done
    ClearErrors
    FileOpen $0 "$INSTDIR\${EXE}" a
    IfErrors busy
    FileClose $0
    Goto done
  busy:
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "البرنامج شغال الآن.$\r$\n$\r$\nاقفله من أيقونته جنب الساعة ← «خروج»، ثم اضغط «إعادة المحاولة»." IDRETRY retry
    Abort
  done:
FunctionEnd
!macroend
!insertmacro WAIT_CLOSED ""
!insertmacro WAIT_CLOSED "un."

Section "البرنامج" SecMain
  SectionIn RO
  SetOutPath "$INSTDIR"
  SetOverwrite on
  RMDir /r "$INSTDIR\_internal"         ; ملفات الإصدار السابق
  File "..\dist\hatch\${EXE}"
  File /r "..\dist\hatch\_internal"
  WriteUninstaller "$INSTDIR\uninstall.exe"
  Delete "$SMPROGRAMS\باب القراج.lnk"   ; اختصارات الإصدارات السابقة
  Delete "$DESKTOP\باب القراج.lnk"
  Delete "$SMPROGRAMS\Garage Door.lnk"
  Delete "$DESKTOP\Garage Door.lnk"
  CreateShortcut "$SMPROGRAMS\${APP}.lnk" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "Software\Hatch" "InstallDir" "$INSTDIR"
  ; النسخة القديمة (Garage Door): نشيلها بمزيلها نفسه (يخلي الإعدادات)
  ReadRegStr $1 HKCU "${OLDREG}" "InstallDir"
  StrCmp $1 "" old_done
  StrCmp $1 "$INSTDIR" old_done
  IfFileExists "$1\uninstall.exe" 0 old_done
  ExecWait '"$1\uninstall.exe" /S _?=$1'
  Delete "$1\uninstall.exe"
  RMDir "$1"
  old_done:
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Garage"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\Garage"
  DeleteRegKey HKCU "${OLDREG}"
  WriteRegStr HKCU "${UNINST}" "DisplayName" "${APP}"
  WriteRegStr HKCU "${UNINST}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${UNINST}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${UNINST}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINST}" "UninstallString" '"$INSTDIR\uninstall.exe"'
  WriteRegDWORD HKCU "${UNINST}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINST}" "NoRepair" 1
SectionEnd

Section "اختصار على سطح المكتب" SecDesktop
  CreateShortcut "$DESKTOP\${APP}.lnk" "$INSTDIR\${EXE}"
SectionEnd

Function un.onInit
  Call un.CheckClosed
FunctionEnd

Section "Uninstall"
  Delete "$INSTDIR\${EXE}"
  RMDir /r "$INSTDIR\_internal"
  Delete "$INSTDIR\uninstall.exe"
  Delete "$SMPROGRAMS\${APP}.lnk"
  Delete "$DESKTOP\${APP}.lnk"
  RMDir "$INSTDIR"                       ; فقط إذا فاضي
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "Hatch"
  DeleteRegKey HKCU "${UNINST}"
  DeleteRegKey HKCU "Software\Hatch"
SectionEnd

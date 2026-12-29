; ============================================================================
; Network Automation 安装器自定义脚本（对齐 EVE-NG Lab Exam）
;
; electron-builder 默认读取 build/installer.nsh（nsis.include）。
; 目标：
;   1) NSIS 向导先检测已安装版本，明确告诉用户本次是全新安装 / 升级 /
;      同版本重装 / 降级，而不是笼统的「安装」；
;   2) 从旧版（数据库在安装目录）升级时，先把 db.sqlite3 迁到
;      %APPDATA%\Network Automation，避免覆盖安装丢失设备与配置数据。
;
; 卸载器编译阶段（BUILD_UNINSTALLER）不包含本文件的任何内容，
; 否则未引用的变量/控件会让 makensis 把 warning 当 error。
; ============================================================================
!ifndef BUILD_UNINSTALLER
!include "LogicLib.nsh"
!include "nsDialogs.nsh"
!ifmacrodef VersionCompareCall
!else
  !include "WordFunc.nsh"
!endif

!ifndef MUI_WELCOMEPAGE_INTERFACE
  !define MUI_WELCOMEPAGE_INTERFACE
  Var mui.WelcomePage
  Var mui.WelcomePage.Image
  Var mui.WelcomePage.Image.Bitmap
  Var mui.WelcomePage.Title
  Var mui.WelcomePage.Title.Font
  Var mui.WelcomePage.Text
!endif

Var naopInstalledVersion
Var naopInstalledHive
Var naopVersionRelation   ; 0=相同  1=已装版本更新  2=本安装包更新
Var naopAuthorLine

; installer.nsi 的 .onInit 末尾调用（此时 initMultiUser 已执行）
!macro customInit
  StrCpy $naopInstalledVersion ""
  StrCpy $naopInstalledHive ""
  StrCpy $naopVersionRelation "0"
  StrCpy $naopAuthorLine "原作者 Caigou · QQ 1603642770\r\n官方论坛 https://www.emulatedlab.com/forum.php\r\n官方仓库 https://github.com/NarakuEric/Network_Automation_VUE"

  ; 所有用户安装写 HKLM，仅当前用户安装写 HKCU，两处都查
  ReadRegStr $0 HKLM "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion"
  ${If} $0 != ""
    StrCpy $naopInstalledVersion $0
    StrCpy $naopInstalledHive "HKLM"
  ${Else}
    ReadRegStr $0 HKCU "${UNINSTALL_REGISTRY_KEY}" "DisplayVersion"
    ${If} $0 != ""
      StrCpy $naopInstalledVersion $0
      StrCpy $naopInstalledHive "HKCU"
    ${EndIf}
  ${EndIf}

  ${If} $naopInstalledVersion != ""
    ${VersionCompare} "$naopInstalledVersion" "${VERSION}" $naopVersionRelation

    ; 旧版数据库与配置备份位于安装目录：升级覆盖前迁移到 userData，防止数据丢失
    IfFileExists "$INSTDIR\resources\backend\db.sqlite3" 0 naopNoLegacyDb
      IfFileExists "$APPDATA\Network Automation\db.sqlite3" 0 naopMigrateDb
        Goto naopNoLegacyDb
      naopMigrateDb:
        CreateDirectory "$APPDATA\Network Automation"
        CopyFiles /SILENT "$INSTDIR\resources\backend\db.sqlite3" "$APPDATA\Network Automation\"
      naopNoLegacyDb:
    IfFileExists "$INSTDIR\resources\backend\media" 0 naopNoLegacyMedia
      IfFileExists "$APPDATA\Network Automation\media" 0 naopMigrateMedia
        Goto naopNoLegacyMedia
      naopMigrateMedia:
        CreateDirectory "$APPDATA\Network Automation\media"
        ExecWait 'xcopy "$INSTDIR\resources\backend\media" "$APPDATA\Network Automation\media\" /E /I /Y /Q' $0
      naopNoLegacyMedia:
  ${EndIf}
!macroend

; assistedInstaller.nsh 原本没有欢迎页，此宏在「安装选项」页之前插入一页
!macro customWelcomePage
  !define MUI_WELCOMEPAGE_TITLE "Network Automation 版本检测"
  !define MUI_WELCOMEPAGE_TEXT "正在检测已安装版本…"
  !define MUI_PAGE_CUSTOMFUNCTION_SHOW naopWelcomeShow
  !insertmacro MUI_PAGE_WELCOME
!macroend

Function naopWelcomeShow
  ${If} $naopInstalledVersion == ""
    ${NSD_SetText} $mui.WelcomePage.Title "全新安装 Network Automation"
    ${NSD_SetText} $mui.WelcomePage.Text "本安装包：v${VERSION}\r\n\r\n未检测到已安装版本，本次将进行全新安装。\r\n\r\n点击「下一步(N)」继续。\r\n\r\n$naopAuthorLine"
  ${ElseIf} $naopVersionRelation == "0"
    ${NSD_SetText} $mui.WelcomePage.Title "同版本重新安装"
    ${NSD_SetText} $mui.WelcomePage.Text "已安装版本：v$naopInstalledVersion\r\n本安装包：v${VERSION}\r\n\r\n版本相同，继续将重新安装（修复安装）。设备与配置数据保存在用户数据目录，不会丢失。\r\n\r\n若只是想检查更新，可直接取消并打开应用顶栏的更新中心。\r\n\r\n$naopAuthorLine"
  ${ElseIf} $naopVersionRelation == "1"
    ${NSD_SetText} $mui.WelcomePage.Title "已安装版本比本安装包更新"
    ${NSD_SetText} $mui.WelcomePage.Text "已安装版本：v$naopInstalledVersion（$naopInstalledHive）\r\n本安装包：v${VERSION}\r\n\r\n继续会把现有版本回退到 v${VERSION}，一般不需要这样做。\r\n\r\n建议取消并打开应用顶栏的更新中心检查最新版本。\r\n\r\n$naopAuthorLine"
  ${Else}
    ${NSD_SetText} $mui.WelcomePage.Title "升级到 v${VERSION}"
    ${NSD_SetText} $mui.WelcomePage.Text "已安装版本：v$naopInstalledVersion（$naopInstalledHive）\r\n本次更新到：v${VERSION}\r\n\r\n检测到旧版本，本次为升级安装，将自动覆盖旧程序；%APPDATA%\Network Automation 下的设备与配置数据会完整保留。\r\n\r\n点击「下一步(N)」开始升级。\r\n\r\n$naopAuthorLine"
  ${EndIf}
FunctionEnd
!endif

$ErrorActionPreference = "Stop"

$exePath = Resolve-Path (Join-Path $PSScriptRoot "..\release\win-unpacked\EchoSub.exe")
$iconPath = Join-Path $PSScriptRoot "..\build\icon.ico"
$desktopDir = [Environment]::GetFolderPath("Desktop")
$shortcutPath = Join-Path $desktopDir "EchoSub.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $exePath.Path
$shortcut.WorkingDirectory = Split-Path -Parent $exePath.Path
if (Test-Path $iconPath) {
    $shortcut.IconLocation = (Resolve-Path $iconPath).Path
}
$shortcut.Description = "EchoSub — 本地雙語字幕劇院"
$shortcut.Save()

Write-Output "Created desktop shortcut: $shortcutPath -> $($exePath.Path)"

# 注册番茄长篇小说每日自动提交计划任务
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File register_tasks.ps1 `
#     -ConfigPath "<WORK_DIR>\config.json" -Book demo_completed -Times "08:00,20:00" -TaskPrefix "Demo_Completed_Publish" -Startup
param(
    [Parameter(Mandatory=$true)][string]$ConfigPath,
    [Parameter(Mandatory=$true)][string]$Book,
    [string]$Times = "08:00,20:00",
    [string]$TaskPrefix = "Fanqie_Novel_Daily",
    [string]$Python = "python",
    [switch]$Startup
)

$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "long_workflow.py"
if (-not (Test-Path $script)) { throw "缺少 long_workflow.py: $script" }
if (-not (Test-Path $ConfigPath)) { throw "缺少配置文件: $ConfigPath" }
if (-not (Test-Path $Python)) { throw "缺少 Python: $Python" }

$argsLine = "--config `"$ConfigPath`" daily --book $Book"
foreach ($t in ($Times -split ",")) {
    $time = $t.Trim()
    $stamp = $time.Replace(":", "")
    $name = "${TaskPrefix}_$stamp"
    $tr = "`"$Python`" `"$script`" $argsLine"
    schtasks /Create /F /SC DAILY /ST $time /TN $name /TR $tr | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "注册失败: $name" }
}

if ($Startup) {
    $startupDir = [Environment]::GetFolderPath("Startup")
    $lnkPath = Join-Path $startupDir "$TaskPrefix.lnk"
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut($lnkPath)
    $lnk.TargetPath = $Python
    $lnk.Arguments = "`"$script`" $argsLine"
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.WindowStyle = 7
    $lnk.Save()
    Write-Host "已创建登录自启快捷方式: $lnkPath"
}

Write-Host "完成。查看任务: schtasks /Query /TN $TaskPrefix*"

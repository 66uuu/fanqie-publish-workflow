# 把番茄发布工作流备份到云端同步目录（OneDrive/坚果云/百度网盘等）
# 用法：
#   powershell -NoProfile -ExecutionPolicy Bypass -File backup_to_cloud.ps1 `
#     -TargetDir "<BACKUP_DIR>\fanqie-publish-workflow"
# 说明：自动排除 browser_profile / logs / __pycache__ / .git，不会把登录态上传。
param(
    [Parameter(Mandatory=$true)][string]$TargetDir,
    [string]$Name = "fanqie-publish-workflow"
)

$ErrorActionPreference = "Stop"
$src = $PSScriptRoot
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$stage = Join-Path $env:TEMP "$Name-$stamp"
$zip = Join-Path $env:TEMP "$Name-$stamp.zip"

New-Item -ItemType Directory -Path $stage -Force | Out-Null
robocopy $src $stage /E /XD browser_profile logs __pycache__ .git /XF *.pyc config.json | Out-Null
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip -Force
New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
$dest = Join-Path $TargetDir "$Name-$stamp.zip"
Copy-Item $zip $dest -Force
Remove-Item $stage -Recurse -Force
Write-Host "已备份: $dest"

# GitHub 方式（可选，手动执行）：
#   cd <工作流目录>
#   git init
#   git add .
#   git commit -m "fanqie publish workflow"
#   git remote add origin git@github.com:<账号>/<私有仓库>.git
#   git push -u origin main
# 注意：.gitignore 必须包含 browser_profile/、logs/、__pycache__/、*.pyc、config.json（如含隐私路径）

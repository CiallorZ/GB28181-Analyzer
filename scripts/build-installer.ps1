# 生成 GB28181 Analyzer 的 Windows 安装器（Inno Setup 6）。
# 流程：build-windows.ps1 -StageOnly 铺暂存包 -> ISCC.exe 编译 .iss ->
# 输出 build/windows/gb28181-analyzer-windows-x64-v<version>-setup.exe，
# 打印 SHA-256，成功后清理暂存包。只在 Windows 上运行。
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    # 版本与 build-windows.ps1 同源：backend/app/__init__.py 的 __version__。
    $version = & python -c "import sys; sys.path.insert(0, 'backend'); from app import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0 -or !$version) { throw 'Cannot read application version.' }
    # 铺暂存包（不打 ZIP、不删暂存目录），取 STAGE_DIR= 行。
    $stageOut = & ./scripts/build-windows.ps1 -StageOnly
    if ($LASTEXITCODE -ne 0) { throw 'Portable stage build failed.' }
    $stageDir = ($stageOut | Where-Object { $_ -match '^STAGE_DIR=' } |
        ForEach-Object { $_.Substring(10) } | Select-Object -Last 1)
    if (!$stageDir -or !(Test-Path -LiteralPath $stageDir)) { throw 'Stage directory not found.' }
    # 找 ISCC.exe：先 PATH，没有再看默认安装位。
    $iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    if (!$iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
    if (!(Test-Path -LiteralPath $iscc)) {
        throw 'Inno Setup 6 (ISCC.exe) not found. Install it: choco install innosetup -y'
    }
    & $iscc /DAppVersion=$version /DAppSrc="$stageDir" scripts/installer/gb28181-analyzer.iss
    if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compile failed.' }
    $setup = Join-Path $root "build/windows/gb28181-analyzer-windows-x64-v$version-setup.exe"
    if (!(Test-Path -LiteralPath $setup)) { throw 'Installer output not found.' }
    $digest = (Get-FileHash -LiteralPath $setup -Algorithm SHA256).Hash.ToLowerInvariant()
    Write-Output "$digest  $(Split-Path -Leaf $setup)"
    Write-Output $setup
    # 安装器不带走暂存目录：成功后清理（与 build-windows.ps1 成功路径一致）。
    Remove-Item -LiteralPath $stageDir -Recurse -Force
} finally {
    Pop-Location
}

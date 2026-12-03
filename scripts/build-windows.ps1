[CmdletBinding()]
param(
    [string] $Python = 'python',
    [switch] $BrowserOnly,
    [switch] $StageOnly
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$output = Join-Path $root 'build/windows'
$frontend = Join-Path $root 'frontend'
$name = 'GB28181-Analyzer'
# R6 图标：两个自产 exe 同用这个图标。
# 桌面壳 exe 的图标由 Rust 构建脚本（desktop/build.rs，winres）嵌入，
# 这里的 --icon 只给 PyInstaller 引擎 AnalyzerEngine.exe 用。
$icon = Join-Path $root 'desktop/icons/icon.ico'
$variant = if ($BrowserOnly) { 'browser' } else { 'desktop' }

Push-Location $root
try {
    $platform = & $Python -c "import sysconfig; print(sysconfig.get_platform())"
    if ($LASTEXITCODE -ne 0 -or $platform -ne 'win-amd64') {
        throw 'Build requires 64-bit x86 Windows Python.'
    }
    $version = & $Python -c "import sys; sys.path.insert(0, 'backend'); from app import __version__; print(__version__)"
    if ($LASTEXITCODE -ne 0) { throw 'Cannot read application version.' }

    # 版本断言（见 docs/RELEASE.md §5）：本地复现须与 CI 一致，
    # Python 3.12、Node.js 20、PyInstaller 6.19.0，任一不符即失败。
    $pyVersion = & $Python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($LASTEXITCODE -ne 0 -or $pyVersion -ne '3.12') {
        throw "Build requires Python 3.12 (found $pyVersion). See docs/RELEASE.md §5."
    }
    $nodeVersion = & node --version
    if ($LASTEXITCODE -ne 0 -or ($nodeVersion -replace '^v(\d+)\..*', '$1') -ne '20') {
        throw "Build requires Node.js 20 (found $nodeVersion). See docs/RELEASE.md §5."
    }
    $pyinstallerVersion = & $Python -c "import importlib.metadata; print(importlib.metadata.version('pyinstaller'))"
    if ($LASTEXITCODE -ne 0 -or $pyinstallerVersion -ne '6.19.0') {
        throw "Build requires PyInstaller 6.19.0 (found $pyinstallerVersion). See docs/RELEASE.md §5."
    }

    # R6 图标：图标文件不在就响亮失败，不让打包默默产出无图标的 exe。
    if (!(Test-Path -LiteralPath $icon)) {
        throw "Application icon missing: $icon."
    }

    npm.cmd --prefix $frontend ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency install failed.' }
    npm.cmd --prefix $frontend run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }

    $packArgs = @(
        '--noconfirm', '--clean', '--noupx', '--onedir', '--console',
        '--icon', $icon,
        '--name', 'AnalyzerEngine', '--paths', "$root/backend",
        '--hidden-import', 'uvicorn.loops.asyncio',
        '--hidden-import', 'uvicorn.protocols.http.h11_impl',
        '--hidden-import', 'uvicorn.lifespan.on',
        '--add-data', "$frontend/dist:frontend",
        '--distpath', "$output/app", '--workpath', "$output/work",
        '--specpath', $output, "$root/backend/windows_launcher.py"
    )
    if (!$BrowserOnly) {
        $cargo = (Get-Command cargo -ErrorAction SilentlyContinue).Source
        if (!$cargo) { $cargo = "$env:USERPROFILE/.cargo/bin/cargo.exe" }
        if (!(Test-Path -LiteralPath $cargo)) { throw "Native Shell desktop build needs Rust and Cargo." }
        & $cargo build --locked --release --manifest-path desktop/Cargo.toml
        if ($LASTEXITCODE -ne 0) { throw 'Rust build failed.' }
        $packArgs += @('--add-binary', "$root/desktop/target/release/gb28181_scan.dll;.")
    }
    & $Python -m PyInstaller @packArgs
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed.' }

    $stage = Join-Path $output ([guid]::NewGuid().ToString())
    $bundle = Join-Path $stage $name
    $engine = Join-Path $bundle 'engine'
    New-Item -ItemType Directory -Force -Path $engine | Out-Null
    Copy-Item -Path "$output/app/AnalyzerEngine/*" -Destination $engine -Recurse -Force
    if ($BrowserOnly) {
        $launcher = '@echo off' + "`r`n" + '"%~dp0engine\AnalyzerEngine.exe" %*' + "`r`n"
        Set-Content -LiteralPath (Join-Path $bundle 'Start-Analyzer.cmd') -Value $launcher -Encoding ascii -NoNewline
    } else {
        $sdk = Join-Path $output 'nsh-0.7.1'
        $nsh = Join-Path $sdk 'nsh/bin/nsh.exe'
        $sdkZip = Join-Path $output 'nsh-sdk.zip'
        $sdkSha256 = 'F09AAF5155B0C57213FBDA29CE1E82CD973694D33C745F74B94A1A966A673433'
        # S-11(b) 哈希链 sidecar：首次解压（zip 已验签）后立即算 nsh.exe
        # 的 SHA256 存 sidecar；sidecar 放 zip 同级目录（$output），不放
        # 解压目录内，否则两者可一起被改。后续构建先比对 sidecar，不符
        # 删缓存重解；sidecar 缺失视为“未校验”并告警，不静默信任。
        # 防的是“解压后、构建前，缓存目录在构建机上被动过”（本地缓存
        # 完整性），不是供应链问题——下载链仍由 zip 哈希覆盖。
        $sdkSidecar = Join-Path $output 'nsh.exe.sha256'
        # M-15：先初始化为 $false；否则脚本被点源（dot-source）复用时，
        # 残留的 $true 会导致无条件重下。
        $needSdk = $false
        if (!(Test-Path -LiteralPath $nsh)) {
            $needSdk = $true
        } elseif (Test-Path -LiteralPath $sdkZip) {
            # 缓存仍在时重算 zip 的 SHA256，对不上就删缓存重新下载。
            if ((Get-FileHash $sdkZip).Hash -ne $sdkSha256) {
                Remove-Item -LiteralPath $sdk -Recurse -Force
                Remove-Item -LiteralPath $sdkZip -Force
                $needSdk = $true
            } elseif (!(Test-Path -LiteralPath $sdkSidecar)) {
                # sidecar 缺失：解压目录未经校验（旧缓存或被删），告警后
                # 删缓存重建，不静默信任。
                Write-Warning 'NSH sidecar 缺失：解压目录未校验，删除缓存重新解压。'
                Remove-Item -LiteralPath $sdk -Recurse -Force
                $needSdk = $true
            } elseif ((Get-FileHash -LiteralPath $nsh -Algorithm SHA256).Hash -ne (Get-Content -LiteralPath $sdkSidecar -Raw).Trim()) {
                # zip 仍可信，只删解压目录、从已验 zip 重解，不用重下。
                Write-Warning 'NSH 解压目录哈希与 sidecar 不符，删除缓存重新解压。'
                Remove-Item -LiteralPath $sdk -Recurse -Force
                $needSdk = $true
            }
        } else {
            # zip 已被删：解压出的缓存不再可信，删缓存重下。
            Remove-Item -LiteralPath $sdk -Recurse -Force
            $needSdk = $true
        }
        if ($needSdk) {
            # zip 仍在且已验过时只重解，不重下。
            if (!(Test-Path -LiteralPath $sdkZip)) {
                Invoke-WebRequest 'https://github.com/longbridge/nsh/releases/download/v0.7.1/nsh-windows-x86_64.zip' -OutFile $sdkZip
                if ((Get-FileHash $sdkZip).Hash -ne $sdkSha256) { throw 'Native Shell SDK checksum mismatch.' }
            }
            Expand-Archive -LiteralPath $sdkZip -DestinationPath $sdk -Force
            # S-11(b)：解压后立即算 nsh.exe SHA256 写 sidecar，供下次比对。
            (Get-FileHash -LiteralPath $nsh -Algorithm SHA256).Hash |
                Set-Content -LiteralPath $sdkSidecar -Encoding ascii
        }
        # S-11(c) 版本探针（警告级，不阻断）：期望 `nsh --version` 输出含 0.7.1。
        # 输出格式尚未在真机核实——VM 内无可执行的 nsh.exe，只从官方 zip
        # （zip 哈希已验 F09AAF51…）解出的 nsh.exe 字符串里见到 "nsh 0.7.1
        # (f78eace)" 与 --version 选项；真机确认输出格式后，再把本探针收紧
        # 为硬断言。探针本身失败（例如 --version 行为不同）只告警，不堵构建。
        $nshVersion = & $nsh --version 2>&1 | Out-String
        if ($LASTEXITCODE -ne 0 -or $nshVersion -notmatch '0\.7\.1') {
            Write-Warning "NSH 版本探针未确认：期望输出含 0.7.1，实际为 '$($nshVersion.Trim())'。"
        }
        $oldRuntime = $env:NSH_RUNTIME
        try {
            $env:NSH_RUNTIME = "$sdk/nsh/runtime"
            & $nsh package desktop-nsh --target windows --name AnalyzerShell -o "$output/nsh-pinned"
            if ($LASTEXITCODE -ne 0) { throw 'Native Shell packaging failed.' }
        } finally { $env:NSH_RUNTIME = $oldRuntime }
        Copy-Item -LiteralPath "$output/nsh-pinned/AnalyzerShell" -Destination "$bundle/shell" -Recurse
        Copy-Item "$sdk/nsh/LICENSE-APACHE" "$bundle/shell/LICENSE-APACHE"
        Copy-Item desktop/target/release/gb28181-desktop.exe "$bundle/$name.exe" -Force
    }
    $reported = & "$engine/AnalyzerEngine.exe" --version
    if ($LASTEXITCODE -ne 0 -or $reported -ne $version) { throw 'Portable version check failed.' }
    Copy-Item -LiteralPath 'LICENSE' -Destination $bundle
    Copy-Item -LiteralPath 'docs/WINDOWS.md' -Destination "$bundle/README-Windows.md"
    if ($StageOnly) {
        # W-02: 安装器复用：只把内容铺到暂存目录，不打 ZIP、不删暂存目录。
        # 调用方（build-installer.ps1）用完自行清理。
        Write-Output "STAGE_DIR=$bundle"
        return
    }
    $suffix = if ($BrowserOnly) { "-browser" } else { "" }
    $archive = Join-Path $output "gb28181-analyzer-windows-x64-v$version$suffix.zip"
    Compress-Archive -LiteralPath $bundle -DestinationPath $archive -Force
    $digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
    $checksum = "$digest  $(Split-Path -Leaf $archive)"
    Set-Content -LiteralPath "$archive.sha256" -Value $checksum -Encoding ascii
    Write-Output $checksum
    Write-Output $archive
    # 打包成功后删除 GUID 暂存目录；失败时保留以便排障。
    Remove-Item -LiteralPath $stage -Recurse -Force
} finally {
    Pop-Location
}

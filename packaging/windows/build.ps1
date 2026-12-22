param(
    [string]$Python = "python",
    [string]$Iscc,
    [switch]$CpuOnly,
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path
$dist = Join-Path $root "dist\windows"
$work = Join-Path $root "build\windows"
$pythonExe = (Get-Command -Name $Python -CommandType Application | Select-Object -First 1).Source

function Find-InnoCompiler {
    if ($Iscc) {
        if (Test-Path -LiteralPath $Iscc -PathType Leaf) { return (Get-Item -LiteralPath $Iscc).FullName }
        return $null
    }
    $command = Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return $command.Source }
    foreach ($base in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, "$env:LOCALAPPDATA\Programs")) {
        $path = "$base\Inno Setup 6\ISCC.exe"
        if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
    }
}

$previousDirectML = $env:ATTUNE_BUILD_DIRECTML
Push-Location -LiteralPath $root
try {
    & $pythonExe -c "import sys,platform; sys.exit(0 if sys.version_info >= (3,10) and sys.maxsize > 2**32 and platform.machine() == 'AMD64' else 1)"
    if ($LASTEXITCODE) { throw "请使用 Windows x64 的 Python 3.10 或更高版本。" }
    & $pythonExe -c "from importlib.metadata import distributions; import sys; sys.exit(0 if any(d.version.startswith('6.') for d in distributions(name='pyinstaller')) else 1)"
    $missing = @()
    if ($LASTEXITCODE) { $missing += "当前 Python 环境需要 PyInstaller 6，请参阅同目录的 README.md。" }
    & $pythonExe -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('webview') and u.find_spec('clr') else 1)"
    if ($LASTEXITCODE) { $missing += "当前 Python 环境需要 pywebview（桌面窗口），请参阅同目录的 README.md。" }
    if (-not $SkipInstaller) {
        $compiler = Find-InnoCompiler
        if (-not $compiler) {
            $missing += "找不到 Inno Setup 6，请用 -Iscc 指定 ISCC.exe 的路径，或用 -SkipInstaller 只生成程序目录。"
        }
    }
    if ($missing.Count) { throw ($missing -join [Environment]::NewLine) }
    # 默认带 DirectML：有支持 DirectX 12 的显卡就用显卡，用不了自动退回 CPU。-CpuOnly 打只用 CPU 的版本。
    $env:ATTUNE_BUILD_DIRECTML = if ($CpuOnly) { "0" } else { "1" }
    $version = & $pythonExe -c "import attune; print(attune.__version__)"
    if ($LASTEXITCODE -or $version -notmatch '^\d+\.\d+\.\d+$') { throw "读取同调版本号失败。" }

    & $pythonExe -m PyInstaller --clean --noconfirm --distpath $dist --workpath $work (Join-Path $PSScriptRoot "AttunePhoto.spec")
    if ($LASTEXITCODE) { throw "PyInstaller 打包失败。" }
    $folder = Join-Path $dist "AttunePhoto"
    & $pythonExe (Join-Path $PSScriptRoot "bundle.py") $folder
    if ($LASTEXITCODE) { throw "发行文件检查失败。" }
    $app = Start-Process -FilePath (Join-Path $folder "AttunePhoto.exe") -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
    if ($app.ExitCode -ne 0) { throw "打包后的程序未通过启动自检。" }
    Write-Host "程序目录已通过检查：$folder"
    if (-not $SkipInstaller) {
        & $compiler "/DAppVersion=$version" (Join-Path $PSScriptRoot "installer.iss")
        if ($LASTEXITCODE) { throw "Inno Setup 编译失败。" }
        Write-Host "安装包已生成：$dist\AttunePhoto-$version-win-x64-setup.exe"
    }
}
finally {
    $env:ATTUNE_BUILD_DIRECTML = $previousDirectML
    Pop-Location
}

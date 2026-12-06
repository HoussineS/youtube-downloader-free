param(
    [switch]$InstallDependencies,
    [switch]$CreateDesktopShortcut,
    [switch]$BuildInstaller
)

$ErrorActionPreference = "Stop"
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $projectDir ".venv\Scripts\python.exe"
$python = if (Test-Path -LiteralPath $venvPython) { $venvPython } else { "python" }
$buildDir = Join-Path $projectDir ".build"
$packageDir = Join-Path $projectDir ".dist"
$releaseDir = Join-Path $projectDir "release"

Set-Location -LiteralPath $projectDir

New-Item -ItemType Directory -Path $releaseDir -Force | Out-Null

$iconPath = Join-Path $projectDir "assets\app_icon.ico"
if (-not (Test-Path -LiteralPath $iconPath)) {
    throw "Missing app icon: $iconPath"
}

if ($InstallDependencies) {
    & $python -m pip install --upgrade -r requirements.txt
}

& $python -m PyInstaller --noconfirm --clean --workpath $buildDir --distpath $packageDir "Youtube downloader.spec"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE."
}

$exePath = Join-Path $packageDir "Youtube downloader.exe"
if (-not (Test-Path -LiteralPath $exePath)) {
    throw "Build finished without creating '$exePath'."
}

$portablePath = Join-Path $releaseDir "Youtube downloader.exe"
Copy-Item -LiteralPath $exePath -Destination $portablePath -Force

$shortcutPath = Join-Path $releaseDir "Youtube downloader.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $portablePath
$shortcut.WorkingDirectory = (Split-Path -Parent $portablePath)
$shortcut.IconLocation = "$portablePath,0"
$shortcut.Description = "Youtube downloader"
$shortcut.Save()

if ($CreateDesktopShortcut) {
    $desktopShortcutPath = Join-Path ([Environment]::GetFolderPath("Desktop")) "Youtube downloader.lnk"
    $desktopTarget = if ($BuildInstaller) { $exePath } else { $portablePath }
    $desktopShortcut = $shell.CreateShortcut($desktopShortcutPath)
    $desktopShortcut.TargetPath = $desktopTarget
    $desktopShortcut.WorkingDirectory = (Split-Path -Parent $desktopTarget)
    $desktopShortcut.IconLocation = "$desktopTarget,0"
    $desktopShortcut.Description = "Youtube downloader"
    $desktopShortcut.Save()
    Write-Host "Desktop shortcut created: $desktopShortcutPath"
}

Write-Host "Portable app created: $portablePath"
Write-Host "Shortcut created: $shortcutPath"

if ($BuildInstaller) {
    $iscc = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if (-not $iscc) {
        $knownIsccPaths = @(
            "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
            "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
            "${env:LOCALAPPDATA}\Programs\Inno Setup 6\ISCC.exe"
        )
        $iscc = $knownIsccPaths |
            Where-Object { Test-Path -LiteralPath $_ } |
            Select-Object -First 1
    }
    if (-not $iscc) {
        throw "Inno Setup was not found. Install it from https://jrsoftware.org/isinfo.php, then run this script again with -BuildInstaller."
    }

    & $iscc "$(Join-Path $projectDir 'installer.iss')"
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup failed with exit code $LASTEXITCODE."
    }
    $installerPath = Join-Path $releaseDir "Youtube downloader Setup.exe"
    if (-not (Test-Path -LiteralPath $installerPath)) {
        throw "Inno Setup did not create '$installerPath'."
    }
    Remove-Item -LiteralPath $portablePath, $shortcutPath -Force
    Write-Host "Installer created: $installerPath"
}

# Keep PyInstaller's generated internals out of sight. The visible release
# folder contains only the user-facing result(s).
attrib +h $buildDir
attrib +h $packageDir

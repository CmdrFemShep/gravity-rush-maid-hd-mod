param([string]$Launcher)
$ErrorActionPreference = 'Stop'
try {
    $choiceFile = Join-Path $env:LOCALAPPDATA 'GravityRushMods\maid-hd\choices.json'
    if (-not $Launcher -and (Test-Path -LiteralPath $choiceFile)) {
        $choices = Get-Content -LiteralPath $choiceFile -Raw | ConvertFrom-Json
        if ($choices.port) { $Launcher = Join-Path $choices.port 'Gravity Rush Launcher.exe' }
    }
    if ($Launcher -and (Test-Path -LiteralPath $Launcher -PathType Container)) {
        $Launcher = Join-Path $Launcher 'Gravity Rush Launcher.exe'
    }
    if (-not $Launcher -or -not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        Add-Type -AssemblyName System.Windows.Forms
        $dialog = New-Object System.Windows.Forms.OpenFileDialog
        $dialog.Title = 'Choose Gravity Rush Launcher.exe from your existing PC port'
        $dialog.Filter = 'Gravity Rush Launcher|Gravity Rush Launcher.exe'
        if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 0 }
        $Launcher = $dialog.FileName
    }
    $resolvedLauncher = (Resolve-Path -LiteralPath $Launcher).Path
    if ([System.IO.Path]::GetFileName($resolvedLauncher) -ne 'Gravity Rush Launcher.exe') {
        throw 'Select the existing Gravity Rush Launcher.exe.'
    }
    $env:MAID_MOD_PORT_DIR = [System.IO.Path]::GetDirectoryName($resolvedLauncher)
    $patcherPath = Join-Path $PSScriptRoot 'patcher.py'
    & $resolvedLauncher '--script' $patcherPath '--gui'
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}

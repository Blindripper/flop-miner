param(
    [Parameter(Mandatory=$true)][string]$Pythonw,
    [Parameter(Mandatory=$true)][string]$Controller,
    [Parameter(Mandatory=$true)][string]$Config
)
$ErrorActionPreference = 'Stop'
$pythonPath = (Resolve-Path -LiteralPath $Pythonw).Path
$controllerPath = (Resolve-Path -LiteralPath $Controller).Path
$configPath = (Resolve-Path -LiteralPath $Config).Path
$startupFolder = [Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startupFolder 'FLOP Testnet Controller.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonPath
$shortcut.Arguments = '"' + $controllerPath + '" --config "' + $configPath + '"'
$shortcut.WorkingDirectory = Split-Path -LiteralPath $controllerPath
$shortcut.WindowStyle = 7
$shortcut.Description = 'Independent FLOP control; no automatic Docker or WSL start'
$shortcut.Save()
Write-Output 'Registered the controller shortcut in the current user Startup folder.'

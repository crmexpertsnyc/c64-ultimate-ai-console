<#
Builds the RetroPilot AI Windows app and, if NSIS is given, its installer. Nothing is installed or published.

  packaging\windows\build.ps1 -Python <build venv python> [-MakeNsis <makensis.exe>] [-Work <folder>]

The build venv needs:  pip install "<repo>\backend[mcp]" pyinstaller
#>
param(
  [Parameter(Mandatory)][string]$Python,
  [string]$MakeNsis = '',
  [string]$Work = (Join-Path $PSScriptRoot '..\..\build\windows')
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
New-Item -ItemType Directory -Force $Work | Out-Null
$Work = (Resolve-Path $Work).Path
function Invoke-Checked([scriptblock]$Block, [string]$What) { & $Block; if ($LASTEXITCODE) { throw "$What failed ($LASTEXITCODE)" } }

$version = [regex]::Match((Get-Content (Join-Path $root 'backend\app\version.py') -Raw), 'VERSION = "([\d.]+)"').Groups[1].Value
if (-not $version) { throw 'version not found' }
"== web UI ($version)"
$env:VITE_APP_NAME = 'RetroPilot AI'; $env:VITE_BROWSER_PLAY = 'off'
Push-Location (Join-Path $root 'frontend')
try {
  Invoke-Checked { npx tsc -b } 'type check'
  Invoke-Checked { npx vite build --outDir (Join-Path $Work 'web') --emptyOutDir --logLevel warn } 'web build'
} finally { Pop-Location; Remove-Item Env:VITE_APP_NAME, Env:VITE_BROWSER_PLAY }

'== icons, licenses, version'
Invoke-Checked { & $Python (Join-Path $PSScriptRoot 'prepare.py') $Work $version } 'prepare'

'== app'
$env:RP_WORK = $Work; $env:PYTHONPATH = Join-Path $root 'backend'
try {
  Invoke-Checked { & $Python -m PyInstaller --noconfirm --clean --log-level WARN --distpath (Join-Path $Work 'dist') `
      --workpath (Join-Path $Work 'pyi') (Join-Path $PSScriptRoot 'retropilot.spec') } 'PyInstaller'
} finally { Remove-Item Env:RP_WORK, Env:PYTHONPATH }
$app = Join-Path $Work 'dist\RetroPilot AI'
Copy-Item (Join-Path $Work 'licenses') (Join-Path $app 'licenses') -Recurse
$banned = Get-ChildItem $app -Recurse -File | Where-Object Name -Match 'ffmpeg|vice_x64|emulatorjs|\.env$|settings\.json$|\.db$'
if ($banned) { throw "files that must not ship: $($banned.FullName -join ', ')" }
$mb = [math]::Round((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
"app folder: $mb MB"

if ($MakeNsis) {
  '== installer'
  $out = Join-Path $Work "RetroPilot-AI-Setup-$version.exe"
  Invoke-Checked { & $MakeNsis /V2 /INPUTCHARSET UTF8 "/DVERSION=$version" "/DAPP=$app" "/DOUT=$out" "/DICON=$(Join-Path $Work 'app.ico')" `
      (Join-Path $PSScriptRoot 'installer.nsi') } 'NSIS'
  "installer: $out ($([math]::Round((Get-Item $out).Length / 1MB, 1)) MB)"
  "SHA-256: $((Get-FileHash $out).Hash)"
}

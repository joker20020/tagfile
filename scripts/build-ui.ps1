param([string]$SerpensSource = (Join-Path $PSScriptRoot '../../serpens'))

$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot
$sdk = Join-Path $repo 'src-serpens/sdk'
$bridge = Join-Path $SerpensSource 'examples/notes/sdk/bridge.js'
New-Item -ItemType Directory -Force $sdk | Out-Null
Copy-Item -LiteralPath $bridge -Destination $sdk
npm.cmd --prefix (Join-Path $repo 'desktop') run build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

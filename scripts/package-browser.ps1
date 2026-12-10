param([string]$Go = 'go')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$compiler = (Get-Command $Go -CommandType Application).Source
$version = (Get-Content (Join-Path $root 'package.json') -Raw | ConvertFrom-Json).version
$release = Join-Path $root 'release'
$stage = Join-Path ([IO.Path]::GetTempPath()) ("clippo-browser-" + [guid]::NewGuid())
Push-Location $root
try {
  npm.cmd run build -- --mode browser-portable
  if ($LASTEXITCODE) { throw 'Browser build failed' }
  New-Item $stage -ItemType Directory | Out-Null
  Copy-Item -LiteralPath 'packaging/browser/main.go' -Destination $stage
  Copy-Item -LiteralPath 'dist' -Destination $stage -Recurse
  $licenses = Join-Path $stage 'dist/licenses'
  Copy-Item -LiteralPath 'LICENSE' -Destination (Join-Path $licenses 'ClippO.txt')
  Copy-Item -LiteralPath (Join-Path (& $compiler env GOROOT) 'LICENSE') -Destination (Join-Path $licenses 'Go.txt')
  New-Item $release -ItemType Directory -Force | Out-Null
  $binary = Join-Path $release "ClippO_${version}_windows-amd64-browser.exe"
  Push-Location $stage
  try {
    if ((& $compiler env GOOS) -ne 'windows' -or (& $compiler env GOARCH) -ne 'amd64') {
      throw 'Set GOOS=windows and GOARCH=amd64 for this package'
    }
    & $compiler build -trimpath '-ldflags=-s -w' -o $binary main.go
    if ($LASTEXITCODE) { throw 'Launcher build failed' }
    Write-Output $binary
  } finally { Pop-Location }
} finally {
  Pop-Location
  if (Test-Path -LiteralPath $stage) {
    $resolved = (Resolve-Path -LiteralPath $stage).Path
    if ((Split-Path $resolved -Parent) -eq [IO.Path]::GetTempPath().TrimEnd('\') -and (Split-Path $resolved -Leaf) -match '^clippo-browser-[0-9a-f-]{36}$') {
      Remove-Item -LiteralPath $resolved -Recurse -Force
    }
  }
}

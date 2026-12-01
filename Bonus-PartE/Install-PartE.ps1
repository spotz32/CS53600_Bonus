<#
.SYNOPSIS
  Installs the LaTeX compiler used to build the Part E report, summary and slides.

.DESCRIPTION
  Downloads Tectonic 0.17.0 (a self-contained LaTeX engine) into .\tools if it is not
  already there. Tectonic fetches the LaTeX packages it needs on the first build, so
  the first build requires internet access. No other software is needed.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$tools = Join-Path $PSScriptRoot 'tools'
$exe = Join-Path $tools 'tectonic.exe'
if (Test-Path -LiteralPath $exe) {
    Write-Host "Tectonic already installed: $exe"
} else {
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $url = 'https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/tectonic-0.17.0-x86_64-pc-windows-msvc.zip'
    $zip = Join-Path $tools 'tectonic.zip'
    Write-Host "Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $zip
    Expand-Archive -LiteralPath $zip -DestinationPath $tools -Force
    Remove-Item -LiteralPath $zip
    if (-not (Test-Path -LiteralPath $exe)) { throw "tectonic.exe not found after extracting $url" }
}
& $exe --version
Write-Host 'Part E is installed. Build the PDFs with .\Build-PartE.ps1' -ForegroundColor Green

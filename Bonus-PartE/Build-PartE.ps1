<#
.SYNOPSIS
  Builds main.pdf (report), submission-summary.pdf and presentation.pdf.

.DESCRIPTION
  Uses only files inside this folder (LaTeX sources, acmart.cls, references.bib,
  figures\ and evidence\). Run .\Install-PartE.ps1 once first.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$exe = Join-Path $PSScriptRoot 'tools\tectonic.exe'
if (-not (Test-Path -LiteralPath $exe)) { throw 'Tectonic is missing. Run .\Install-PartE.ps1 first.' }
Push-Location $PSScriptRoot
try {
    foreach ($doc in 'main', 'submission-summary', 'presentation') {
        Write-Host "Building $doc.pdf" -ForegroundColor Cyan
        # Tectonic prints informational notes on stderr; judge success by exit code.
        $ErrorActionPreference = 'Continue'
        & $exe "$doc.tex" 2>&1 | ForEach-Object { "$_" }
        $ErrorActionPreference = 'Stop'
        if ($LASTEXITCODE -ne 0) { throw "$doc.tex failed to build ($LASTEXITCODE)" }
    }
} finally { Pop-Location }
Write-Host 'Built main.pdf, submission-summary.pdf and presentation.pdf' -ForegroundColor Green

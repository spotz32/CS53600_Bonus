[CmdletBinding()]
param([Parameter(Mandatory)][string]$Output, [Parameter(Mandatory)][int]$WorkerId, [string]$Runtime = 'computer only')
$Host.UI.RawUI.WindowTitle = "K-fold study - $Runtime"
Write-Host "RUNTIME: $Runtime | paired original-only and augmented training" -ForegroundColor Cyan
Write-Host "Results: $Output"
Write-Host 'Closing this progress window will not stop the worker.'
$lastTask = ''
$watchStart = Get-Date
while ($true) {
    $progressPath = Join-Path $Output 'progress.json'
    if (Test-Path -LiteralPath $progressPath) {
        $status = Get-Content -LiteralPath $progressPath -Raw | ConvertFrom-Json
        $done = [int]$status.completed_fits
        $total = [int]$status.total_fits
        $percent = [int](100 * $done / $total)
        $description = "$($status.state) | $done / $total fits | $($status.mode) | $($status.task)"
        $elapsed = ((Get-Date) - $watchStart).TotalSeconds
        $newFits = $done - [int]$status.reused_fits
        if ($newFits -gt 0) { $description += (' | ETA ~{0:N1} min' -f ($elapsed / $newFits * ($total - $done) / 60)) }
        Write-Progress -Activity "Paired k-fold validation ($Runtime)" -Status $description -PercentComplete $percent
        if (($description.Split('|')[0..3] -join '|') -ne $lastTask) {
            $lastTask = $description.Split('|')[0..3] -join '|'
            Write-Host "$(Get-Date -Format HH:mm:ss) $description"
        }
        if ($status.state -in @('completed','failed','interrupted','cancelled')) {
            Write-Progress -Activity "Paired k-fold validation ($Runtime)" -Completed
            if ($status.error) { Write-Host $status.error -ForegroundColor Red }
            Write-Host "Final state: $($status.state). Results: $Output"
            break
        }
    }
    if (-not (Get-Process -Id $WorkerId -ErrorAction SilentlyContinue)) {
        Write-Host 'Worker exited. Check progress.json and worker.stderr.log.' -ForegroundColor Yellow
        break
    }
    Start-Sleep -Seconds 2
}

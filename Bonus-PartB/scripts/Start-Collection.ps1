[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$PhoneIp,
    [ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Participant = 'p01',
    [ValidatePattern('^[a-zA-Z0-9_-]+$')][string]$Session = 's01',
    [ValidateRange(5, 300)][int]$Seconds = 30,
    [string]$StartLabel = 'open_palm',
    [ValidateSet('RIGHT', 'LEFT', 'NEITHER', 'BOTH')][string]$StartHand = 'RIGHT'
)

$ErrorActionPreference = 'Stop'
$Host.UI.RawUI.WindowTitle = 'Part B - Gesture Collection'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$collector = Join-Path $PSScriptRoot 'collect.py'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run Setup-PartB.ps1 first.' }

$poses = @(
    @('open_palm', 'Stop: all five fingers extended and spread.'),
    @('closed_fist', 'All fingers curled into a fist.'),
    @('thumbs_up', 'Fist with only the thumb pointing toward the TOP of the video.'),
    @('thumbs_down', 'Fist with only the thumb pointing toward the BOTTOM of the video.'),
    @('peace', 'Index and middle fingers extended; remaining fingers curled.'),
    @('pointing_up', 'Only index finger extended toward the TOP of the video.'),
    @('ok_sign', 'Thumb and index form a circle; other three fingers extended.'),
    @('rock_horns', 'Index and little finger extended; thumb tucked.'),
    @('i_love_you', 'Thumb, index, and little finger extended.'),
    @('three_fingers', 'Index, middle, and ring extended; thumb and little finger tucked.'),
    @('four_fingers', 'Index through little finger extended; thumb tucked.'),
    @('unknown', 'Poses outside the eleven named signals; avoid making a valid signal.')
)
$takes = @(
    foreach ($pose in $poses) {
        foreach ($hand in @('RIGHT', 'LEFT')) {
            [pscustomobject]@{ Label = $pose[0]; Hand = $hand; Instruction = $pose[1] }
        }
    }
    [pscustomobject]@{ Label = 'no_hand'; Hand = 'NEITHER'; Instruction = 'Keep both hands out of view; show ordinary backgrounds.' }
    [pscustomobject]@{ Label = 'multiple_hands'; Hand = 'BOTH'; Instruction = 'Keep both hands visible in the glasses camera.' }
)

$startIndex = -1
for ($index = 0; $index -lt $takes.Count; $index++) {
    if ($takes[$index].Label -eq $StartLabel -and $takes[$index].Hand -eq $StartHand) {
        $startIndex = $index
        break
    }
}
if ($startIndex -lt 0) { throw "No collection take matches $StartLabel / $StartHand." }
$takes = @($takes[$startIndex..($takes.Count - 1)])

Write-Host "Gesture collection: $Participant / $Session" -ForegroundColor Cyan
Write-Host "Source: http://${PhoneIp}:8081/stream"
Write-Host 'Keep Part A running. Use its live display to position your hand.'
Write-Host 'Each take saves labeled landmarks and image snapshots, not a video file.'
Write-Host 'Nothing is recorded until you press Enter for a take.' -ForegroundColor Green
Write-Host 'Existing samples in the same participant/session/label are appended.'
Write-Host 'For the next distinct session, rerun with -Session s02 (then s03, etc.).'

$number = $startIndex
$total = $startIndex + $takes.Count

foreach ($take in $takes) {
    $number++
    $displayLabel = if ($take.Label -eq 'open_palm') { 'Stop' } else { $take.Label -replace '_', ' ' }
    Write-Host "`nTake $number/${total}: $displayLabel - $($take.Hand) hand(s)" -ForegroundColor Cyan
    Write-Host $take.Instruction
    Write-Host "Keep the pose for $Seconds seconds; slowly vary distance and angle."
    do {
        $choice = Read-Host 'Enter = start after 5 seconds; S = skip; Q = quit'
    } while ($choice -notin @('', 's', 'q'))
    if ($choice -eq 'q') { return }
    if ($choice -eq 's') { continue }
    & $python $collector --phone-ip $PhoneIp --participant $Participant `
        --session $Session --label $take.Label --seconds $Seconds `
        --countdown 5 --save-images
    if ($LASTEXITCODE -ne 0) { throw "Collection failed for $($take.Label). Review the error before continuing." }
    Write-Host 'Take finished. Check the saved-sample count above; review images before training.' -ForegroundColor Green
}
Write-Host "`nSession prompts finished. Review data/raw/$Participant/$Session for missing or mislabeled takes." -ForegroundColor Cyan

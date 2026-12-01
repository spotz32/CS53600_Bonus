<#
.SYNOPSIS
  Runs Part D's device-free regression tests with Android Studio's JDK.

.DESCRIPTION
  - LinkControllerTest: adaptive pacing, congestion window, RTT and tier logic.
  - TapSequenceTest: glasses triple-tap recognition toggle.
  - StreamReceiverTakeoverTest: replays the Part C failure (sender goes silent with a
    half-open socket, then reconnects). Part A delivered 0 of 20 frames afterwards;
    Part D must switch to the new connection and deliver all 20.
#>
[CmdletBinding()]
param([int]$Port = 15536)
$ErrorActionPreference = 'Stop'
$jbr = 'C:\Program Files\Android\Android Studio\jbr\bin'
if (-not (Test-Path (Join-Path $jbr 'javac.exe'))) { throw "Android Studio JDK not found at $jbr" }
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path ([System.IO.Path]::GetTempPath()) "partd-tests-$PID"
New-Item -ItemType Directory -Force -Path $out | Out-Null
try {
    $common = Join-Path $root 'stream-common\src'
    $sources = Get-ChildItem (Join-Path $common 'main\java'), (Join-Path $common 'test\java') -Recurse -Filter *.java |
        Where-Object Name -ne 'GestureForestParityTest.java' | ForEach-Object FullName
    & (Join-Path $jbr 'javac.exe') -d $out @sources
    if ($LASTEXITCODE -ne 0) { throw 'stream-common compilation failed' }
    foreach ($test in 'edu.purdue.cs536.smartglass.link.LinkControllerTest',
                      'edu.purdue.cs536.smartglass.protocol.TapSequenceTest') {
        Write-Host "== $test" -ForegroundColor Cyan
        & (Join-Path $jbr 'java.exe') -cp $out $test
        if ($LASTEXITCODE -ne 0) { throw "$test failed" }
    }

    $rx = Join-Path $root 'phone-receiver\src\main\java\edu\purdue\cs536\smartglass\receiver'
    $rxOut = Join-Path $out 'rx'
    & (Join-Path $jbr 'javac.exe') -d $rxOut `
        (Join-Path $common 'main\java\edu\purdue\cs536\smartglass\protocol\StreamProtocol.java') `
        (Join-Path $rx 'StreamReceiver.java') (Join-Path $rx 'LatestFrame.java') `
        (Join-Path $root 'phone-receiver\src\test\java\edu\purdue\cs536\smartglass\receiver\StreamReceiverTakeoverTest.java')
    if ($LASTEXITCODE -ne 0) { throw 'receiver test compilation failed' }
    Write-Host '== StreamReceiverTakeoverTest' -ForegroundColor Cyan
    & (Join-Path $jbr 'java.exe') -cp $rxOut edu.purdue.cs536.smartglass.receiver.StreamReceiverTakeoverTest $Port
    if ($LASTEXITCODE -ne 0) { throw 'StreamReceiverTakeoverTest failed' }
} finally {
    Remove-Item -Recurse -Force -LiteralPath $out -ErrorAction SilentlyContinue
}
Write-Host 'All Part D regression tests passed.' -ForegroundColor Green

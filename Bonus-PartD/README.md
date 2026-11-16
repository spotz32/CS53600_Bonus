# CS 536 Bonus Project — Part D: A smoother live stream

Part D is a copy of the Part A streaming system (glasses sender, phone receiver, laptop
relay) with one enhanced aspect: **the smoothness of the live video**. That covers how the
stream behaves when Wi-Fi drops and returns, and how many frames per second reach the
viewer (10 → up to 30 FPS).
The change is driven by the first Part C capture (`data/capture 1`, 40 completed runs on a
5 GHz hotspot, 2026-11-15).

## Problem found in Part C

| Condition (runs) | Part A result |
|---|---|
| Normal (20) | 8.8 FPS median against a 10 FPS target; 1.33 Mbps; essentially no stalls |
| Glasses Wi-Fi off 3×5 s (8) | **Video froze at the first outage and never returned** — 0 of 24 outages recovered; ~555 frames per 210 s run (2.6 FPS overall) |
| Phone Wi-Fi off 3×5 s (6) | Video returned **10.4 s (median)** after Wi-Fi was restored; ~48 s of stalls and ~36 lost frames per run |
| Both off (6) | Video returned 10.7 s (median) after restore |

Root causes, confirmed from the device logs:

1. **Half-open socket on the phone.** When the glasses lose Wi-Fi, no FIN/RST reaches the
   phone. The Part A receiver served one connection at a time with a blocking `read()` and no
   timeout, so it waited on the dead socket forever. The glasses did reconnect (e.g. at
   121 s), but that connection sat unread in the accept backlog. The phone kept reporting
   `Glasses connected | Adaptive GOOD` for the remaining 145 s.
2. **Sender hang.** Once the unread connection's TCP buffers filled, the sender blocked in
   `write()`. Its 5 s watchdog ran on the UI thread and closed the *buffered* stream, whose
   `flush()` waited behind the blocked writer, so the watchdog hung as well. The sender
   log stops at 137 s.
3. **Blind adaptation.** The tier controller used socket-write time, which reads 0–1 ms
   until the kernel buffer is full. It never stepped down before a hard failure.
4. **Slow recovery.** Reconnect backoff was 1/2/4/8/15 s, each reconnect restarted at POOR
   (320x240, 3 FPS) and took ~11 s to climb back to GOOD. Together these account for the
   ~10 s recovery.
5. **Pacing.** The `now - last < 100 ms` gate on a 30 Hz camera skipped whole camera
   periods, giving 8.8 FPS instead of 10.

## Enhancement

Protocol v3 adds per-record **acknowledgements from the phone** and **sender heartbeats** on
the existing TCP connection. The transport is built on them. Details are in
[docs/STREAM-PROTOCOL.md](docs/STREAM-PROTOCOL.md).

| Part D mechanism | Fixes |
|---|---|
| Phone: newest connection wins; 3 s read timeout | 1 |
| Glasses: liveness = no ACK for 2.5 s; close at the socket, off the UI thread | 2 |
| Glasses: ≤ 3–5 frames in flight; adapt on ACK RTT, window saturation and encode time | 3 |
| Glasses: reconnect after 0/0.25/0.5/1/2 s; Android network callbacks fail fast and retry immediately; resume at GOOD with a 1 s probe to HIGH | 4 |
| Glasses: deadline pacing with 12 ms slack | 5 |
| Phone: status reports `STALLED` with frame age; windowed FPS | Misleading status during freezes |
| Glasses: `LINK_STATS` logs RTT and an NTP-style clock offset from ACK timestamps | Capture-to-display latency was unavailable in Part C |

### Frame rate: 10 → 30 FPS

The same capture shows the Part A frame rate was set by policy, not by resources. On the
Air 2, encoding a 640x480 frame takes 9 ms median (13 ms p95) and writing it takes 1 ms. On
the Pixel 5, decoding takes 8 ms median (15 ms p95). Frames are ~19 KB, so 30 FPS needs
~4.5 Mbps. Part D therefore:

| Change | Why (Part C evidence) |
|---|---|
| New top tier HIGH: 640x480, Q60, **30 FPS**, 5-frame window; GOOD is now 15 FPS | Per-frame cost is ~10 ms of a 33 ms budget |
| Camera preview FPS range set to the highest supported (logged in `CAMERA_READY`) | Part A never set one, so auto-exposure could slow the camera |
| Tier controller also watches encode time and leaves HIGH if encoding uses > 80% of the frame interval | Keeps 30 FPS from overloading the Air 2 when it is hot or throttled |
| POOR tier halves the raw NV21 frame and encodes once | Part A encoded, decoded, scaled and re-encoded: ~17 ms vs ~9 ms |
| Phone decodes on its own thread, newest frame wins | Decode p95 is 15 ms on an idle phone and blocked the socket reader in Part A |
| Wi-Fi low-latency / high-perf lock on both devices while streaming | No-inference runs (idler phone) had slower decodes and the only 1.1 s gap-then-burst stalls, consistent with power saving |

**Why not send only changed pixels?** A head-mounted camera moves with the wearer, and
sensor noise changes every pixel, so per-pixel or per-tile deltas rarely skip much while
moving. They also force the phone to rebuild full frames for the laptop relay. The codec
that does exploit inter-frame redundancy is H.264 via `MediaCodec`, which uses motion
compensation and typically needs 5–10x fewer bits than MJPEG. Bandwidth is not what limits
the frame rate here (~4.5 Mbps at 30 FPS on 5 GHz Wi-Fi), and H.264 brings real costs:
- Encoder support on the Air 2 firmware is unverified.
- Frames can no longer be skipped at the source, because later frames depend on earlier ones.
- The laptop browser cannot show raw H.264 in an `<img>` tag.

H.264 is the next step if field runs on a congested network show 30 FPS MJPEG saturating
the link.

Changed and new code:

- `stream-common/.../protocol/StreamProtocol.java` — v3 records (FRAME, HEARTBEAT, ACK)
- `stream-common/.../link/LinkController.java` — pacing, window, RTT, liveness, tiers
  (pure Java, replaces `AdaptiveQualityController`)
- `glass-sender/.../MainActivity.java` — connection lifecycle, ACK reader, link ticker,
  network callbacks, camera FPS range, Wi-Fi lock
- `glass-sender/.../JpegEncoder.java` — single-encode NV21 half-scale for POOR
- `phone-receiver/.../StreamReceiver.java` — takeover, read timeout, ACKs
- `phone-receiver/.../MainActivity.java` — newest-frame decode thread, Wi-Fi lock, truthful status
- `phone-receiver/.../RelayHttpServer.java` — extra status fields

Unchanged: camera capture resolution, phone display, laptop MJPEG relay, gesture recognition
and its tap control.

## Compatibility with the Part C harness

Part D keeps the Part A package names, intent extras, ports, CSV log format and event names
(`FRAME_SENT`, `FRAME_RECEIVED`, `FRAME_DISPLAYED`, `CONNECTED`, `GLASSES_CONNECTED`,
`NETWORK_FAILURE`, …). It also keeps every `/status` field. So `Bonus-PartC` runs and
analyses Part D with no changes; install the Part D APKs before a capture. New
information is additive:

- `/status` gains `connected`, `lastFrameAgeMs`, `currentFps`, `build: "PartD"`, `protocolVersion`.
- Sender events gain `LINK_STATS`, `NETWORK_LOST`, `NETWORK_AVAILABLE`. `FRAME_SENT` gains
  `rtt_ewma_ms` and `inflight`.
- `APP_STARTED` records `build=PartD;protocol=3`, so each run's logs identify the build.

Both apps must be Part D (protocol v3). A Part A sender is rejected with a version error.

## Build, test, run

Prerequisites are the same as Part A (Android Studio's JBR and SDK). See
[docs/PART-A-BASELINE-README.md](docs/PART-A-BASELINE-README.md) for device and
network setup.

```powershell
# Build both APKs and run Android lint
& '.\Bonus-PartD\scripts\Start-PartD.ps1' -BuildOnly

# Build, install on both devices, start, open the laptop view
& '.\Bonus-PartD\scripts\Start-PartD.ps1' -NoRecognition
```

Run the link controller and protocol tests (no device needed):

```bash
cd Bonus-PartD/stream-common
JBR="/c/Program Files/Android/Android Studio/jbr/bin"
"$JBR/javac" -d /tmp/partd $(find src/main/java src/test/java -name '*.java' ! -name 'GestureForestParityTest.java')
"$JBR/java" -cp /tmp/partd edu.purdue.cs536.smartglass.link.LinkControllerTest
```

`phone-receiver/src/test/.../StreamReceiverTakeoverTest.java` replays the field failure on a
desktop JVM: a sender goes silent without closing (as when glasses Wi-Fi drops), then
reconnects. Its header has the run command. The Part A receiver delivered 0 of 20
post-reconnect frames. Part D switches to the new connection in about 4 ms, delivers 20 of
20, and detects a silent sender in about 3 s.

Part D reuses the Part A package names and `versionCode`. To switch builds, reinstall the
other project's APKs (`Start-PartA.ps1` or `Start-PartD.ps1`).

## Preliminary evaluation in the wild

A smaller replay of the Part C Wi-Fi condition is enough to show the effect. It uses the
same 60/80/100 s outages with 5 s each, split across glasses-only, phone-only and both.
Use a new capture folder and the same location and network as `capture 1`:

```powershell
& '.\Bonus-PartD\scripts\Start-PartD.ps1' -BuildOnly   # then install via the launcher
& './Bonus-PartC/scripts/Invoke-Session.ps1' -Action prepare `
  -Capture './data/capture 2 partD' -Repeats 1 -Seed 536 `
  -Scenario hotspot_partD -Setting '<same place, wearer and lighting as capture 1>' `
  -Network 5GHz-WiFi -Route 'Glasses -> 192.168.137.0/24 hotspot WLAN -> Pixel 5; phone relay -> laptop'
```

Compare against `capture 1` on these KPIs:

| KPI (from Part C tables) | Part A (capture 1) | Part D target |
|---|---|---|
| Outages with video recovery (`disruption_intervals.csv`) | glasses 0/24, phone 18/18, both 18/18 | all |
| `video_recovery_after_restore_ms` p50 | phone 10.4 s, both 10.7 s | ≤ 4 s (Wi-Fi rejoin time + ≤ 2 s) |
| Frames per 210 s glasses-outage run | ~555 | ≈ a normal run minus ~15–25 s of outage and recovery |
| `payload_mbps`, normal runs | 1.33 | ~3.5–4.5 (Q60 at 30 FPS) |
| Sender `encode_ewma_ms` in `LINK_STATS` at HIGH | 9 ms median at 10 FPS | stays < 26 ms, or HIGH backs off |
| `frame_rate_fps` / `rendered_fps`, normal runs | 8.8 | 25–30 (bounded by the camera's actual rate; see `CAMERA_READY`) |
| `stall_duration_total_s`, phone outages | ~48 s | ~3 × (outage + recovery) |
| Sender `rtt_ewma_ms` in `LINK_STATS` | not measurable | report distribution |

Caveats when reading the Part C tables:

- **`failure_events` is not comparable between builds.** Part D retries faster, so one outage
  logs more `CONNECT_ERROR` rows than in Part A. Use outage-based metrics (recovery time,
  recovered outages, frames) instead.
- **`stall_count` / `stall_duration_total_s` miss a freeze that lasts to the end of the run.**
  They only measure gaps between received frames, so Part A's glasses-outage runs show 0 s
  of stalls despite a 145 s freeze. Use frames or FPS for those runs, or add the tail gap in
  Part C.
- **Glasses `wlan0` byte counters reset when Wi-Fi is toggled.** Glasses uplink Mbps in
  glasses/both-outage runs (0.5–10 Mbps against 0.45 Mbps of payload) is not valid. Use
  payload Mbps.
- **The loss conditions need a `loss_backend` (Linux `tc netem` bridge) in `session.json`.**
  None was configured in `capture 1`, so all 40 loss and loss+Wi-Fi runs were skipped.

# Part D stream protocol (version 3)

The transport is still one TCP connection from the Air 2 to the phone (default port 5000).
Version 3 frames every record with a type and uses the reverse direction of the same
connection for acknowledgements. Part A (version 2) senders are rejected with a clear error.

All integers are Java `DataOutputStream` big-endian values.

## Connection preamble (glasses → phone)

| Field | Type | Value |
|---|---|---|
| magic | `int32` | `0x43533536` (`CS56`) |
| version | `int32` | `3` |

## Glasses → phone records

### FRAME (type 1)

| Field | Type | Description |
|---|---|---|
| record type | `int32` | `1` |
| JPEG length | `int32` | 1 B – 5 MiB |
| sequence | `int64` | Monotonic frame number (≥ 1); continues across reconnects |
| capture time | `int64` | Sender `System.currentTimeMillis()` |
| width, height | `int32` ×2 | Encoded JPEG size |
| rotation | `int32` | 0/90/180/270 |
| adaptive tier | `int32` | 0 = HIGH, 1 = GOOD, 2 = MODERATE, 3 = POOR |
| JPEG quality | `int32` | Android JPEG quality |
| target FPS | `int32` | Current tier frame rate |
| previous send time | `int32` | ms spent writing the preceding frame |
| JPEG | bytes | Complete JPEG |

### HEARTBEAT (type 2)

Sent when no record has been written for 500 ms (only happens when the in-flight window is
full or frames are being skipped), so a live sender is never silent for long.

| Field | Type | Description |
|---|---|---|
| record type | `int32` | `2` |
| heartbeat ID | `int64` | Negative, decreasing (−1, −2, …) |
| sender wall time | `int64` | `System.currentTimeMillis()` |

## Phone → glasses records

### ACK (type 3)

Sent for every FRAME (immediately after the JPEG bytes are read, before decoding) and every
HEARTBEAT.

| Field | Type | Description |
|---|---|---|
| record type | `int32` | `3` |
| ID | `int64` | Frame sequence or heartbeat ID being acknowledged |
| receiver wall time | `int64` | Phone `System.currentTimeMillis()` when the record was read |

## Behaviour built on the ACK channel

| Mechanism | Rule | Part A behaviour it replaces |
|---|---|---|
| In-flight window | ≤ 5 unacknowledged frames at HIGH (~165 ms of video), ≤ 3 otherwise; extra camera frames are skipped at the source | Unbounded queueing in the 128 KiB app buffer + 64 KiB socket buffer |
| Sender liveness | Oldest unacknowledged record older than 2.5 s ⇒ close socket and reconnect | 5 s "no frame sent" watchdog on the UI thread, which deadlocked behind a blocked write |
| Receiver liveness | 3 s read timeout (heartbeats keep a live sender inside it) | Blocking `read()` without timeout ⇒ half-open socket held forever |
| Connection takeover | A new sender connection closes the previous one | One connection served at a time; reconnects waited in the accept backlog |
| Adaptation | Smoothed ACK RTT, window saturation and glasses encode time (see table below) | Socket-write time, which read 0–1 ms until a failure |
| Reconnect | Delays 0, 0.25, 0.5, 1, 2 s (cap); 2 s connect timeout; Android network callbacks fail fast on Wi-Fi loss and retry at once on Wi-Fi return | Delays 1, 2, 4, 8, 15 s; 5 s connect timeout |
| Post-reconnect tier | Resume at ≤ GOOD with a 1 s probe to HIGH | Always POOR, ~11 s back to GOOD |
| Pacing | Deadline schedule with 12 ms slack | `now - last < interval` gate (8.8 FPS of 10) |
| Clock offset | Min-RTT NTP-style estimate from ACK timestamps, logged in `LINK_STATS` | Only ADB-midpoint estimates (often too uncertain for capture-to-display) |

## Adaptive tiers

Part C measured 9 ms (p95 13 ms) to encode a 640x480 frame on the Air 2, 8 ms (p95 15 ms) to
decode it on the Pixel 5, and ~19 KB per frame. A 30 FPS stream therefore fits both CPU
budgets (33 ms per frame) and needs only ~4 Mbps; Part A's 10 FPS cap was the limit.

| Tier | Encoded size | JPEG quality | Target FPS | Window | Step down when | Step up when (held 3 s, or 1 s right after reconnect) |
|---|---:|---:|---:|---:|---|---|
| HIGH | 640x480 | 60 | 30 | 5 | RTT > 120 ms, window full in last 1 s, or encode > 80% of 33 ms | — |
| GOOD | 640x480 | 65 | 15 | 3 | RTT > 200 ms, window full, or encode > 80% of 66 ms | RTT < 50 ms and encode < 60% of 33 ms |
| MODERATE | 640x480 | 50 | 8 | 3 | RTT > 350 ms, window full, or encode > 80% of 125 ms | RTT < 80 ms |
| POOR | 320x240 | 35 | 4 | 3 | — | RTT < 150 ms |

Sessions start at HIGH. Tier changes are at least 1 s apart. RTT is an EWMA (α = 0.25) of
ACK round-trip times; encode time is an EWMA (α = 0.2). POOR frames are made by halving the
NV21 buffer and encoding once (Part A encoded, decoded, scaled and re-encoded).

The phone still keeps only the latest frame for laptop clients and serves it as
`multipart/x-mixed-replace` MJPEG.

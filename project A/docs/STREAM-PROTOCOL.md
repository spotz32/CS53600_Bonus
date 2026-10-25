# Part A stream protocol

The baseline transport is one TCP connection from the Air 2 to the phone.

## Connection preamble

All integers are Java `DataOutputStream` big-endian values.

| Field | Type | Value |
|---|---|---|
| magic | `int32` | `0x43533536` (`CS56`) |
| version | `int32` | `2` |

## Repeated frame record

| Field | Type | Description |
|---|---|---|
| JPEG length | `int32` | Payload size; 1–5 MiB accepted |
| sequence | `int64` | Monotonically increasing frame number |
| capture time | `int64` | Sender `System.currentTimeMillis()` |
| width | `int32` | Encoded JPEG width |
| height | `int32` | Encoded JPEG height |
| rotation | `int32` | Applied rotation: 0/90/180/270 |
| adaptive tier | `int32` | 0=GOOD, 1=MODERATE, 2=POOR |
| JPEG quality | `int32` | Current Android JPEG quality (0–100) |
| target FPS | `int32` | Current adaptive target frame rate |
| previous send time | `int32` | Milliseconds spent writing/flushing the preceding frame |
| JPEG | bytes | Complete JPEG payload |

TCP provides ordered, reliable delivery. Its head-of-line blocking behavior under loss is reduced, but not eliminated, by sender-side frame throttling, latest-frame behavior, adaptive JPEG tiers, a small socket send buffer, a five-second send-stall watchdog, and reconnect backoff.

## Adaptive tiers

| Tier | Maximum encoded size | JPEG quality | Target FPS |
|---|---:|---:|---:|
| GOOD | 640x480 | 70 | 10 |
| MODERATE | 640x480 | 50 | 6 |
| POOR | 320x240 | 35 | 3 |

The sender maintains exponential moving averages of JPEG encode-plus-send time and socket send time. Sustained congestion moves down quickly; sustained healthy samples move up more conservatively to avoid oscillation. A network failure immediately selects POOR and schedules reconnect attempts after 1, 2, 4, 8, and then at most 15 seconds. This is application-level adaptive MJPEG, not MPEG-DASH.

The phone retains only the latest complete frame for laptop clients. Its HTTP endpoint uses `multipart/x-mixed-replace` MJPEG so an ordinary browser can display the relayed feed without a laptop application.


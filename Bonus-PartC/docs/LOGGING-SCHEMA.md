# Part C logging schema

`events.jsonl` is append-only, UTF-8, one JSON object per line. Required fields:

| Field | Meaning |
|---|---|
| `schema_version` | Schema integer, currently 1. |
| `event_id` | Globally unique UUID for duplicate detection. |
| `run_id` | Immutable run identifier. |
| `wall_time_utc` | Laptop-observed ISO-8601 UTC timestamp. |
| `monotonic_ns` | Local process monotonic time; comparable only within that boot/process. |
| `source_endpoint` | `glasses`, `phone`, `laptop`, or `operator`. |
| `source_component` | Producer such as `parta-relay`, `partb-recognizer`, or `wlan0`. |
| `event_type` | Event semantics, e.g. `metric`, `gesture_prediction`, `endpoint_error`. |
| `frame_id` | Frame/prediction sequence when available; otherwise null. |
| `metric_name`, `metric_value`, `unit` | Typed observation; unavailable values remain null/events explain why. |
| `attributes` | Event-specific metadata. |

Part B assigns every inference a `prediction_sequence` within a UUID-named
recognizer session. Its status endpoint can return all buffered events after a
sequence. Part C stores each event with its original recognition timestamp; session
changes and any buffer overrun are explicit events rather than silent data loss.

Android raw CSV is preserved unchanged with
`wall_time_ms,elapsed_ms,event,frame_id,bytes,detail`. `FRAME_RECEIVED` is not
display; `FRAME_DECODED` and `FRAME_DISPLAYED` are distinct. `FRAME_DISPLAYED`
means the bitmap was assigned to the Android UI on its main thread, not that a
camera measured physical screen scanout. Sender/receiver JPEG
bytes measure application payload. WLAN counters cover all interface traffic and
must not be added to payload bytes or across the forwarding phone as if they were
one link.

Every device-log collection is written to a new timestamped directory. Repeated
collection therefore preserves earlier copies; validation reports duplicated
device records across those copies and analysis de-duplicates them.

Clock offsets are device clock minus laptop clock, estimated with an ADB midpoint
exchange; uncertainty is half the request round-trip time. Corrected cross-device
latency is produced only when both estimates exist and their combined uncertainty
passes the configured limit. Otherwise it is unavailable. A high-speed external
camera filming a changing source and the display is the preferred validation.


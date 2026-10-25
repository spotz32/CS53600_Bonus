# Part A stream protocol

The baseline transport is one TCP connection from the Air 2 to the phone.

## Connection preamble

All integers are Java `DataOutputStream` big-endian values.

| Field | Type | Value |
|---|---|---|
| magic | `int32` | `0x43533536` (`CS56`) |
| version | `int32` | `1` |

## Repeated frame record

| Field | Type | Description |
|---|---|---|
| JPEG length | `int32` | Payload size; 1–5 MiB accepted |
| sequence | `int64` | Monotonically increasing frame number |
| capture time | `int64` | Sender `System.currentTimeMillis()` |
| width | `int32` | Encoded JPEG width |
| height | `int32` | Encoded JPEG height |
| rotation | `int32` | Applied rotation: 0/90/180/270 |
| JPEG | bytes | Complete JPEG payload |

TCP provides ordered, reliable delivery and makes the first working version easy to inspect. Its head-of-line blocking behavior under loss is a known tradeoff and a useful future comparison point, not a hidden claim of optimality.

The phone retains only the latest complete frame for laptop clients. Its HTTP endpoint uses `multipart/x-mixed-replace` MJPEG so an ordinary browser can display the relayed feed without a laptop application.


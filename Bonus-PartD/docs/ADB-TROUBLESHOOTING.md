# Air 2 deployment and ADB troubleshooting

## Current evidence

The Air 2 currently appears as an authorized ADB transport:

```text
YM00DEC8P06371 device product:ima02_air2fu model:Air2 device:ima02_air2
```

ADB reports Android 9/API 28 and ARMv7. This is direct device evidence, not an inference from the firmware name.

## Decision tree

Run:

```powershell
& ".\project A\scripts\Start-PartA.ps1" -Diagnose
```

### Windows lists only a portable/MTP device; `adb devices` has no Air 2

File transfer is working, but the firmware has not exposed an ADB USB interface. Changing the Windows ADB driver cannot authorize an interface that is not present. Do not repeatedly perform the previously unsuccessful touchpad gesture. Record:

- firmware `IMOS BU_V2/0.065`;
- the Windows Device Manager hardware IDs;
- a photo/video of Settings → About → My Glasses; and
- the diagnostic script output.

Send those items to the Purdue instructor/TA or INMO support and request the supported developer-enablement method or developer-enabled firmware for that exact build.

### Device Manager shows an ADB/unknown Android interface; `adb devices` is empty

This is a Windows driver-binding problem. Update Android SDK Platform Tools, inspect the interface hardware ID, and install the vendor-supported ADB driver. Google's OEM-driver page does not list INMO, so do not force an unrelated driver's INF onto the device without manufacturer/course guidance.

Restart ADB after correcting the driver:

```powershell
adb kill-server
adb start-server
adb devices -l
```

### `adb devices` says `unauthorized`

The USB transport and driver are working. Unlock/wake the glasses and approve the computer's RSA debugging key. If no prompt appears, disconnect/reconnect once and restart ADB. Do not confuse an unauthorized phone or another Android device with the glasses; use `adb devices -l` and the product/model fields.

### `adb devices` says `device`

Deployment is unblocked. Verify identity before installing:

```powershell
adb -s YM00DEC8P06371 shell getprop ro.product.model
adb -s YM00DEC8P06371 shell getprop ro.build.version.release
```

Expected values from the current device are `Air2` and `9`.

## Official-source boundary

INMO's public `adb.md` says to open My Glasses, long-press the temple twice to reach an ADB risk page, then long-press again to reach password entry. It does not state how `IMOS BU_V2/0.065` differs, and it does not publish an alternate activation sequence. This project therefore records the failed behavior and escalates firmware-specific enablement instead of inventing another gesture.


# CS 536 Bonus Project: Smart Glass Application

This repository contains the Android implementation for the CS 536 smart-glass bonus project.

## Current checkpoint

The `app` module is a minimal Part A application that:

- runs on Android API 26 and newer;
- identifies the device model on screen;
- keeps the display awake during testing;
- provides a focusable button for testing the INMO touchpad/DPAD input; and
- declares the camera and network permissions needed by the next Part A milestone.

## Open and run

1. Open this repository's root directory in Android Studio.
2. Wait for Gradle synchronization to finish.
3. Confirm both the INMO glasses and Android phone appear in the device selector.
4. Select one device and run the `app` configuration.
5. Repeat for the other device.

The expected screen says **Hello World!**, **Part A app is running**, and displays the device model.

## Next Part A milestone

Replace the checkpoint screen with a camera preview on the glasses. After the preview is stable, add the network sender and a separate phone-receiver module.


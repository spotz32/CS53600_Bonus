# Classroom demo script (about 3 minutes)

1. Put the Air 2, phone, and laptop on the same non-isolated hotspot. Start Part A.
   Show raw video advancing on the phone and at `http://PHONE_IP:8081`.
2. Start Part B, open `http://LAPTOP_IP:8000` on both the laptop and phone, and press
   **Start**. Point out that inference is on the laptop and Part A remains alive.
3. Start `validate_demo.py --seconds 90`. Present the 11 gestures in the README's
   exact form, holding each until stable. Include a neutral/bent pose for unknown,
   remove the hand for no-hand, then briefly show two hands.
4. Press **Pause recognition** while moving the camera: video must continue and the
   status must remain Paused. Press **Resume** and confirm a fresh result appears.
5. Briefly interrupt the network (or stop the glasses sender), confirm Disconnected
   replaces the old label, restore it, and confirm recovery.
6. Show average inference time/update rate/stability. Press **Stop** and confirm the
   frame and prediction clear.
7. Preserve the trace plus the observer's gesture order/video. The trace proves what
   the system emitted; the observer/video supplies ground truth.

Do not improvise similar poses: thumb/index/little placement is what separates the
closest classes. Use the same hand-facing direction used in the held-out test set.


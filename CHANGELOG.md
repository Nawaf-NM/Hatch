# Changelog

## 1.0.1
- A much softer, quieter sound when the door opens.
- Clearer camera messages when a stream doesn't open (camera not answering, connection refused, no route, wrong stream), instead of raw error codes.
- Camera light: on supported cameras with a spotlight, the light turns on when the door opens at night and off when it closes. A 💡 button on the camera turns it on or off by hand.
- The "door didn't move" window now clears itself if the sensor reports movement afterwards (logged, and no extra command is sent).
- Fixed a possible freeze when naming snapshots after the computer's clock went back.

## 1.0 · First release as Hatch
First public release.

- Works with Meross garage door openers (MSG100, MSG200…), not only the MSG100.
- Controls: open, close, stop, quarter and half, and 25 / 50 / 75 % after calibration. Never retries a command automatically.
- View modes: compact, tall, wide and a camera grid. Dark themes, Arabic and English.
- Tray icon, global hotkeys and a command line.
- Door monitoring: movement check, open-too-long alert, away mode, startup summary and sounds.
- Notification window with buttons ("Close now" is sent only when you click it).
- Cameras: up to 8 ONVIF / RTSP cameras, live view, zoom and recording, a snapshot with every operation, and a 10-second clip when the door is opened from outside the program.
- Activity log: icons, filters, search, duration of every opening, statistics with a per-day chart, and CSV export.
- Full backup (zip): settings, log and snapshots, without passwords.
- Windows installer (Next, folder, uninstall from Windows).

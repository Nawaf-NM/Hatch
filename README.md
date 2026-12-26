# Hatch

<p align="center"><img src="docs/hero.png" width="860" alt="Hatch: wide and compact modes"></p>

**Hatch** is a small Windows tray app that controls a garage door through a **Meross smart garage door opener** (such as the MSG100 or MSG200) and its built-in door sensor.
Open, close, stop and partial opening in one click, global hotkeys, a command line, ONVIF / RTSP cameras,
an activity log with camera snapshots and statistics, and an away mode. The interface is available in Arabic (RTL) and English, with dark themes.

> ⚠️ Meross garage openers only send a single pulse, and a repeated pulse reverses the door. **Hatch never retries a failed command.**
> Use it at your own risk: you are responsible for your door and for anyone near it.

## Screenshots
<table>
  <tr>
    <td width="36%" valign="top"><img src="docs/compact.png" alt="Compact mode"><br><sub><b>Compact:</b> fits a small corner of the screen</sub></td>
    <td valign="top"><img src="docs/wide.png" alt="Wide mode"><br><sub><b>Wide:</b> door state, recent activity and big buttons</sub></td>
  </tr>
  <tr>
    <td colspan="2"><img src="docs/cameras.png" alt="Camera grid"><br><sub><b>Camera grid:</b> door controls and up to 8 cameras side by side</sub></td>
  </tr>
</table>

## Safety first
- The opener gives **one pulse only**, and a second pulse reverses the door. Hatch **never retries a failed command** and never sends a command on its own. Even "Close now" is sent only when you click it.
- Reading the sensor never moves the door.
- No port is opened to the internet. Internal connections use `127.0.0.1` only, and cameras stay on your home network.
- Passwords (Meross and cameras) are stored only in the Windows Credential Manager (keyring). They are never written to any file, log or backup.
- No scheduling: Hatch only runs while your PC is on.

## Features
- Open, close, stop, quarter and half opening, and 25 / 50 / 75 % after calibration.
- View modes: compact, tall, wide and a camera grid. Dark themes.
- Movement check: if a command reached the device but the sensor saw no movement, Hatch warns you (and does not resend).
- Open-too-long alert, away mode and a startup summary.
- Activity log with icons, filters, search, a camera snapshot for every operation, statistics and CSV export.
- Works with most security cameras (ONVIF or RTSP), up to 8: live view, zoom, recording, and an automatic short clip.
- Camera spotlight (on supported cameras with a built-in light): turns on when the door opens at night and off when it closes, plus a 💡 button on the camera.
- Arabic and English.

## Installation
- Download `hatch-setup.exe` from [Releases](../../releases) and run it: Next → folder (default `C:\Hatch`) → Install.
- **Updating:** run the new installer over the old one. If Hatch is running, the installer asks you to quit it from the tray icon → Exit. It never force-closes it.
- Settings and passwords are kept across updates, because they are stored outside the program folder.
- Uninstall from Windows "Apps". Your settings are kept.
- Requires Windows 10 or 11 (Microsoft Edge WebView2 is already included).
- Works with Meross garage door openers (MSG100, MSG200 and other models in the same family). Hatch controls the first opener in your account; on a multi-door MSG200 it controls the first door. Tested on the MSG100.
- The first command you send opens a window asking for your Meross email and password.

## Usage
- **View modes:** switch with the small buttons at the top of the window or from the tray icon → View mode.
  - **Compact:** door state, three buttons and partial opening. Fits even small windows.
  - **Tall:** a door drawing and one large button that changes with the state (Open door / Close door). It is briefly disabled after it changes, so it is not pressed by mistake.
  - **Wide:** door state, recent operations and large Open / Close buttons labelled with their hotkeys.
  - Each mode remembers its size and position. With "Switch view mode automatically" (on by default), widening the window switches to wide, and shrinking it switches back.
- Closing the window only hides it. Quit from the tray icon menu.
- **Tray icon colour:** grey offline, green ready, orange moving, red error.
- **Stop:** Meross openers have no stop command, so Stop sends a close pulse while the door is moving.
- **Calibration:** close the door fully, click Calibrate → Start, then Done the moment the door reaches the end. The 25 %, 50 % and 75 % buttons then work, and quarter / half are derived from it. Before calibration, quarter uses the seconds field (1 to 10).
- **Quarter and half seconds:** you can set them yourself in Settings; they take priority over calibration. Leave them empty to use the calibration (25 % and 50 %).
- **Open-too-long alert:** if the sensor reports the door open for 10 minutes, an alert offers Close now, Snooze 5 minutes or Dismiss, and it disappears when the door closes. Without sensor readings, it uses the last command sent. The time is set in Settings; 0 turns it off.
- **Double-press guard:** at least one second between two commands, adjustable in Settings.
- **Movement check:** after an open or close command reaches the device, Hatch watches the sensor. If the door has not moved within the full opening time + 10 s (20 to 55 s), it shows "The door didn't move", plays a warning sound and logs it. The command is never resent.
- **Away mode:** turn it on in Settings or from the tray icon. If the door is opened by the remote, the wall button or the Meross app (not by Hatch), a loud alarm appears on top of all windows with a snapshot and a "Close now" button. An "Away mode" badge shows in the window; click it to turn the mode off.
- **Notification window:** when Hatch is hidden, alerts appear in a small window at the bottom right of the screen with buttons. A command is sent only when you click, and only once.
- **Startup summary:** on the first sensor reading, Hatch tells you when it last ran and whether the door changed while it was closed.
- **Text size:** Settings → Appearance. "Auto" scales text and buttons with the window, or choose a fixed size from 85 % to 175 %.
- **Start with Windows:** an option in Settings. Hatch starts hidden in the tray.

## Activity log
- The Log button opens a window with counters and filters (all, succeeded, failed, cancelled), search, a time range (today, week, month, all) and a type filter (commands, door sensor, camera, alerts).
- Every operation has an icon and colour by type. Failed operations have a red border; click one to see the full reason.
- Each door opening shows how long it lasted, for example "Closed after 12 min · opened 9:40 PM".
- A camera snapshot is taken after every door command and every sensor change. Thumbnails appear next to the entry and open full size on click.
- **Statistics:** openings, average and longest time open, a per-day chart, and commands by type and source.
- Export to CSV (opens in Excel), and a button for the plain-text log.

## Cameras
- **Camera grid (⊞):** from the view buttons or the tray icon. Click any camera for live video; several can stream at the same time.
- **Zoom:** the mouse wheel zooms towards the pointer (up to ×8), and dragging pans. Every camera has its own zoom.
- **Up to 8 cameras:** Settings → Cameras → "+ Add camera". Each camera has an on / off switch, a name, an IP, a port, a quality and its own sign-in.
- **A still image by default.** Click the image for live video, and click again to go back. It returns to a still image by itself after 3 minutes or when Hatch is hidden.
- **Supported cameras:** any security camera that supports **ONVIF** or provides an **RTSP** link, which covers most IP cameras on the market. Hatch is not tied to a particular brand.
- **Address:** type the camera IP (for example 192.168.1.50). Hatch finds the stream address through ONVIF; if the port is wrong, it tries the common ports and saves the one that works. A full `rtsp://` link also works.
- **Username and password:** the camera's own account, from the camera's app or its settings page. Some cameras ask you to create a separate camera account, different from your app account.
- **Camera light (💡):** for supported cameras with a built-in spotlight. Turn on "This camera has a spotlight" and enter the password of your account in the camera's app (kept only in the Windows Credential Manager). Some cameras need "Third-Party Compatibility" turned on in their app. When the door opens at night the light turns on, and it turns off when the door closes; a light you turn on by hand stays on. Night comes from sunset and sunrise at your location: enter your latitude and longitude, or leave them empty to estimate from the time zone. Light control uses the camera's local, unofficial interface, so a camera firmware update can stop it; the door keeps working either way.
- **Recording:** saved to `Videos\Hatch`. With "10-second video when the door is opened from outside the program", a short clip is recorded automatically and can be played from the log.
- Hatch finds the stream address through ONVIF. Connections stay on your home network, and frames are served locally on 127.0.0.1.

## Hotkeys
Work from any program and can be changed in Settings.

| Hotkey | Command |
|---|---|
| `Ctrl+Alt+O` | Open |
| `Ctrl+Alt+C` | Close |
| `Ctrl+Alt+S` | Stop |
| `Ctrl+Alt+Q` | Quarter open |
| `Ctrl+Alt+H` | Half open |

## Command line
```
hatch.exe open | close | stop | quarter | half
hatch.exe --hidden        start hidden in the tray
```
- If Hatch is running, the command is passed to it over `127.0.0.1` only, on port 47613.
- If it is not running, it connects, sends and exits. You must have signed in once from the window.
- Exit codes: `0` succeeded, `1` failed, `2` not sent, `3` cancelled by a newer command.

## Backup
- Settings → Backup → "Save a full backup..." creates a zip with your settings, cameras, activity log and camera snapshots, without any password.
- "Restore from backup..." merges the log and snapshots with what you already have and deletes nothing. Older `.json` backups still work.

## Files
Everything is stored in `%APPDATA%\Hatch\`:
- `settings.json`: settings. Never contains an email or a password.
- `oplog.jsonl` and `hatch.log`: the activity log (last 5000 entries).
- `snaps\`: camera snapshots for the log (last 500).
- `state.json`: the last known door state, for the startup summary.
- `ipc.token`: a secret that links the command line to the running copy.

## Building from source
```
py -m pip install -r requirements.txt
py -m pytest -q tests                        # mock Meross device, nothing is sent to a door
py src\main.py                               # run without building
packaging\build.bat                          # builds dist\hatch\hatch.exe
makensis /INPUTCHARSET UTF8 packaging\installer.nsi   # builds hatch-setup.exe (needs NSIS)
```
- GitHub Actions (`.github/workflows/build.yml`) runs the tests and builds the installer on Windows. Pushing a tag such as `v1.0` publishes the installer to Releases.
- The version number lives in `src/updater.py`, `packaging/installer.nsi` and `packaging/version_info.txt`.
- Requires `meross_iot==0.4.10.4` exactly.

## Project layout
```
src/          the program (Python modules and the web UI in src/webui)
tests/        tests with a mock Meross device
packaging/    build script, installer script and version info
docs/         screenshots
```

## Changelog
See [CHANGELOG.md](CHANGELOG.md).

## License
[MIT](LICENSE). Hatch is not affiliated with or endorsed by Meross. "Meross" is a trademark of its owner.

# Install RoboGame (game day guide)

For Ubuntu 24.04 or 26.04, with internet. You do not need to know how to code.

## 1. Install

Open a terminal (press Ctrl+Alt+T), paste this, press Enter:

```
curl -fsSL https://raw.githubusercontent.com/tommynugen/Robogame-Tommy/main/install.sh | bash
```

- It asks for your **password once** (the one you log in with). Typing shows
  nothing; that is normal. It asks nothing else.
- It takes **20 to 40 minutes** and downloads about 3 GB. Leave the laptop
  plugged in and do not close the terminal.
- It installs ROS 2, the Gazebo simulator, the Gamemaster app, the camera
  parts and the 2D sim, then adds **RoboGame Gamemaster** to the app menu
  and opens it.
- Plug in the USB webcam before you start the match (before or after the
  install, both work).

If it stops with a red message, it has saved everything it printed in
`~/robogame-install.log`. Send that file to Tommy, or run the same command
again: it carries on where it stopped.

## 2. Check it works

Open RoboGame Gamemaster from the app menu. In the app:

- **Self-test** (where the app has the button) checks the parts one by one.
  Anything red says what to fix.
- **Update** (top right) gets the newest version and restarts the app. Press
  it once the evening before, with internet.
- The **Camera** chip at the top should go green once the webcam works. The
  Vision tab shows the live camera.

## 3. Four common fixes

**Buttons say "not found".** The app was still open from before an install
or update, so it runs the old version. A yellow bar at the top says so:
press **Restart now**. If there is no bar, press **Quit** (top right) and
open RoboGame Gamemaster from the app menu again.

**Webcam permission.** The camera shows "permission denied". The installer
adds you to the `video` group, but it only counts after you **log out and log
in again**. Also close other programs using the camera (Zoom, a browser tab).

**No camera.** The Camera chip stays grey. Unplug the webcam and plug it in
again (use a port on the laptop itself, not a hub), then open the Vision tab
and pick the camera in its list. To see whether Ubuntu sees it, run
`ls /dev/video*` in a terminal: no result means a bad cable or port.

**Port in use.** The app says it cannot start because the port (8766) is
busy: an old copy is still running. Run `pkill -f robogame_gamemaster` in a
terminal, then open the app again. If that does not help, restart the laptop.

## Updating again later

Run the same install command again. It pulls the newest version and rebuilds.

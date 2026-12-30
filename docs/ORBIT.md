# Orbit HUD for Android

Install **[OrbitHUD.apk](../releases/OrbitHUD.apk)** on an Android 9 or newer phone. This is a locally signed test build. No account or cloud service is needed to pair the HUD. The phone can play all four previews, compose an SMS, start Google Maps directions and play embedded YouTube videos without the Pi.

**Upgrading to 1.5** — Install the APK over the previous Orbit app. Uninstalling first erases your saved pairing. Keep `~/.orbit-hud` and use the same Pi account. If you enabled automatic startup, run `bash install-boot.sh` in the new kit's `pi` directory to update and restart the service. Otherwise, stop the manual receiver with **Ctrl+C** and run the new `python3 orbit_pi.py`. Existing pairings work with this release.

## Connect the display

1. Copy the whole `pi` folder to the Pi, including the installer, service and updater. If starting from the kit, use the `pi` directory. The [wiring guide](../README.md#connect-the-lcd) shows the same Waveshare wiring as the standalone demos. Enable SPI with `sudo raspi-config` and reboot if needed.
2. Stop the standalone HUD or river script with **Ctrl+C**. On Raspberry Pi OS with Python 3.10 or newer, run these commands from the directory containing the Pi scripts.

   ```bash
   sudo apt update
   sudo apt install -y python3-pil python3-gpiozero python3-spidev fonts-dejavu-core tzdata openssl qrencode
   python3 orbit_pi.py
   ```

3. Join the same trusted Wi-Fi network on both devices. In Orbit, tap **Pair HUD** and paste the entire private line printed in the terminal. It contains the Pi's address, certificate fingerprint and access key, separated by spaces. If using the QR code, scan with a local QR reader and copy the decoded text into the app. Use **Pair** to test and save the connection. Pairing does not enable message forwarding or screen sharing.
4. Choose **Display → River → Play on HUD**. The preview on your phone is for direct viewing. The physical display defaults to mirrored. Use the two buttons beside Play to rotate or mirror it. In **Auto**, River fits the 0.75-inch aperture and the other modes use the full circle.

Keep the receiver running. For local weather, choose **Maps → Use GPS for weather** on your paired phone. For a fixed weather location instead, replace the sample coordinates in `python3 orbit_pi.py --lat 34.05 --lon -118.24` with your own. Add `--celsius` for °C. With coordinates, the receiver contacts Open-Meteo for weather. Without either source the clock uses Pi time and marks its sample weather as a demo. The local phone clock preview is a still image.

## Pair once

After the first successful pairing, Orbit remembers your Pi across app restarts and Pi reboots. The phone checks the connection when you return to the app and when it sends commands. If the saved address stops working, Orbit looks for the paired Pi on the same local network and saves the address after verifying the original certificate. You can tap **Paired** to check the connection or **Retry** to try again. A temporary outage keeps your pairing intact.

Both devices need to be on a local network that allows them to communicate. The default port is TCP 8765 for commands and UDP 8765 for automatic discovery. Orbit uses a fresh random challenge and keyed responses for discovery. The pairing key and display content stay out of the broadcasts. The Pi checks for address changes every five seconds when using automatic address selection. An explicit `--host` keeps the receiver bound to that address.

If the network blocks broadcasts, keep the Pi at a stable address using a DHCP reservation on your router. If you need to switch devices or replace revoked credentials, use **Paired → Forget**, then pair with the new code. Forgetting also turns off automatic forwarding in Orbit. Clearing app storage, uninstalling, deleting the Pi's identity files or using `--reset-key` requires a new pairing.

## Start automatically at boot

After enabling SPI and installing the packages above, stop any manual display script with **Ctrl+C**. From the repository root, run this once as the Pi account you use for Orbit (or run `bash install-boot.sh` from the kit's `pi` directory).

```bash
bash pi/install-boot.sh
```

The installer copies the receiver into `/opt/orbit-hud`, enables the systemd service and starts it immediately. At each boot, as soon as Linux starts the receiver and initializes the LCD, the display shows **POWER ON** in green on black for three seconds. The clock then runs even while Wi-Fi is connecting. No login or phone is needed. The same message appears on a manual receiver restart.

The startup screen uses the saved circle size and position. Like the clock, **Auto** uses full width. To keep the startup message in a 0.75-inch opening, select **0.75 in** in the app. Mirroring defaults to on for reflective optics.

To pair a new phone, run `python3 /opt/orbit-hud/orbit_pi.py --pair-code` as the same user after Wi-Fi connects. The boot service keeps pairing details out of its logs.

- Check startup with `systemctl status "orbit-hud@$USER.service"`.
- Replay the startup screen with `sudo systemctl restart "orbit-hud@$USER.service"`.
- For direct viewing, use `sudoedit /etc/default/orbit-hud` and add the line `ORBIT_OPTIONS="--no-mirror"`. You can include weather options on that same line. Restart the service after editing.
- Stop automatic startup and free the LCD for standalone scripts with `sudo systemctl disable --now "orbit-hud@$USER.service"`.
- To upgrade the installed scripts later, rerun `bash pi/install-boot.sh` from the repository root (or `bash install-boot.sh` inside the kit's `pi` directory).

## Automatic Pi updates

Running `bash pi/install-boot.sh` enables automatic updates from [maxas10/orbit on GitHub](https://github.com/maxas10/orbit). Only enable this if you trust the maintainers. People with write access to that repository can run Python code as your Pi account, including access to your Orbit pairing files. The service uses HTTPS and the selected commit ID. It does not independently verify the author's signature.

The service checks the public `main` branch about 12 seconds after launch and every five minutes. The three older ZIPs through commit `14761ec3` are the starting point. Upload a **new** kit ZIP with its `pi` folder, or commit the three receiver modules `orbit_pi.py`, `hud.py` and `voxel_river.py` together in `pi/` (the preferred layout) or the repository root. For later loose-file updates you can change just one module. Each revision should contain one complete receiver version. When multiple kits change together, the updater prefers the highest numbered suffix.

The LCD shows **UPDATE AVAILABLE** for three seconds, then **UPDATING, DO NOT UNPLUG**. The updater reads only those three modules from the kit, checks their syntax, imports the receiver and tests the startup screen. The previous receiver runs during staging. After a brief LCD restart, the new receiver must report ready within 20 seconds or the previous one restarts. Failed attempts display **UPDATE FAILED**. Pairing and layout stay under `~/.orbit-hud`. The update restarts the Pi receiver, so you may need to restart playback.

This updates the receiver only. Install new Android APKs and changes to the updater or service manually. Use `sudo journalctl -u "orbit-hud@$USER.service" -b` to inspect errors. To use a fixed version, disable the boot service as above and run `python3 orbit_pi.py` directly from your chosen kit. A manual run does not check GitHub.

## Move and resize the circle

On **Display**, drag inside the rectangular LCD preview and release to send the position to your paired Pi. Tap the arrows for single-pixel adjustments or **Center** to reset both axes. The coordinates show the offset from the middle of the LCD in pixels. Positive X moves right and positive Y moves down. Rotation and mirroring affect the artwork inside the circle. The position stays fixed on the physical panel.

The circle stays entirely on the display. At **0.75 in** it can travel 39 pixels left or right and 59 pixels up or down from center. At **Full** it spans the entire width, so you can move it up or down by 20 pixels. Choose a smaller diameter to enable more movement. If you enlarge the circle, Orbit limits the displayed position to fit. Shrinking it again restores the previous position unless you moved or centered it in the meantime.

In **Display → Circle diameter**, drag the slider to preview a size from 0.50 inches to full width in 0.01-inch steps. Release to resize the paired LCD immediately. You can also tap **0.75 in**, **1.00 in** or **Full**. The selected size applies to all demos, meeting notes, notifications, Maps cues and shared video. The surrounding pixels remain black. The thin guides appear only on the phone.

**Auto** restores the original sizes. River uses 162 pixels across and everything else uses 240 pixels. To keep the entire display inside a fixed 0.75-inch opening, select **0.75 in** instead of Auto, including when using River with notifications.

The inch setting is the size of the opening on the Waveshare LCD. The phone shows relative scale. Using the panel's 0.11655 mm pixel pitch, Orbit rounds custom sizes down to even pixel counts around the center. A 1.00-inch opening fits 216 pixels. Full uses all 240 pixels, about 1.10 inches.

The app remembers the size and position and sends both when you pair. The Pi also saves them in `~/.orbit-hud/layout.json` across restarts. Version 1.2 reads your previous diameter setting on upgrade. If sending fails, check that the updated receiver is running on the same Wi-Fi and tap the preset again or release the slider at your chosen setting.

## Text and notifications

- **Text → Show 8 sec** shows a temporary message. The display fits up to six wrapped lines and shortens longer alerts. **Scroll notes** accepts up to 6,000 characters. Control the reader with Play / pause, Back, Next, Slower and Faster.
- **Open in SMS composer** opens the phone's messaging app with a draft. Choose the recipient and confirm sending there.
- **Forward messages** is optional. The app asks for Android notification access, which can expose sensitive notifications. Enable it only if you trust the app and the paired display. Orbit filters for message-category notifications and skips group summaries and secret notifications. Android and the source app determine what text is available. This feature can show private messages on your HUD. No SMS inbox permission is requested.
- Turn each switch off to stop that forwarding. Revoke notification access in Android Settings to stop all notification access. Some phones restrict this permission for sideloaded apps. Manual text and demos work without it.

## Phone GPS and weather

Install both the Android 1.5 app and the matching Pi receiver. Enable location on your phone, open **Maps** in Orbit and grant **Precise** location while using the app when prompted. GPS reception can take longer indoors. Neither mode needs a destination or a Google API key.

- **Use GPS for weather** switches the LCD to the clock. Orbit sends the paired Pi a location rounded to two decimal places about once a minute. The Pi sends those rounded coordinates to [Open-Meteo](https://open-meteo.com/) over HTTPS to get the temperature, conditions and day or night icon. It needs internet access. Weather refreshes every 15 minutes or when the rounded position moves roughly 3 km from the last lookup. **GPS SEARCH** means the phone is waiting for a fix. **OFFLINE** means the Pi will retry the weather request in one minute.
- **Show GPS on HUD** shows latitude and longitude to five decimal places with hemisphere letters and the phone's estimated horizontal accuracy in meters when available. The same reading appears on the phone with signed coordinates. The number of decimal places does not guarantee accuracy. Without a paired Pi, **Show GPS on phone** works locally while the Maps tab is visible.
- Tap **Stop GPS weather** or **Stop GPS** to stop sharing. Starting one mode ends the other. Paired sharing continues with the app in the background. You can also stop it from the ongoing notification if Android shows it. Stop live guidance or screen sharing before starting either mode.

The coordinate view uses the paired connection and does not contact a weather service. Orbit does not save a location history. If you use the optional Pi PNG preview, its file includes whatever is on the display. After a lost connection, the coordinates disappear after four seconds and the phone weather location expires after three minutes. Stopping weather restores the Pi's configured fixed location, or **DEMO WEATHER** if none was set. The time and time zone still come from the Pi.

## Google Maps

**Upcoming turns without a key.** In Maps, enable **Maps turn arrows** and grant Android notification access. Choose Drive, Walk or Bike, enter your destination and tap **Start in Google Maps**. Start navigation in the Google Maps app. Orbit draws a 3D turn arrow for recognized English instructions and shows text for other cues. The arrow represents the next maneuver. A turn some distance ahead is not a direction to turn immediately. The [Maps URL](https://developers.google.com/maps/documentation/urls/get-started#directions-action) opens Maps and the browser fallback cannot relay app notifications.

**Continuous direction.** Enter a destination, choose Walk and tap **Live 3D route arrow**. Grant precise location and enter a [Google Routes API](https://developers.google.com/maps/documentation/routes/compute_route_directions) key for this trip. This requires your own enabled Google Cloud billing account and may incur charges. The key is held in memory for the route request. Orbit sends your starting GPS point and destination to Google, then sends the HUD an angle and remaining distance. It does not send the Pi your API key. No key is bundled.

Keep your phone flat in portrait orientation with its top pointing ahead, or upright with the back camera facing ahead. The arrow uses GPS to follow the route and the phone's compass to adjust up to four times per second. On phones without a rotation sensor, it uses movement bearing when available. Weak GPS, magnetic interference and phone alignment can affect the arrow. The arrow clears if position updates become stale. Stop it using **Stop directions** or the Orbit location notification.

Google Routes computes a separate path that can differ from the one selected in Maps. The arrow does not follow changes made inside the Maps app. Restart guidance after changing routes or moving off course. Check the destination in Maps and follow signs and actual paths. Walking and cycling routes can omit safe crossings and paths.

## YouTube and screen sharing

**Watch on HUD** opens the embedded video and asks for Android screen capture consent. Paste a YouTube video link, tap that button and approve the [Android sharing prompt](https://developer.android.com/media/grow/media-projection). Choose the entire display for the player crop if prompted. Keep the full Orbit player visible and press Play. Android can capture the entire screen. Orbit sends the visible player area, which can include overlays. The dedicated player pauses transmission while Orbit is in the background. **Watch on phone** opens just the local player.

For other apps choose **Share screen**, select an app or the entire display, then start playback in the selected app. Sound stays on the phone. Screen capture can reveal notifications and private content. Do not enter secrets while sharing. Some protected videos are black or block embedding. Use video only while stationary.

The frame count increases when Orbit gets fresh images and the receiver acknowledges them. A stationary image may be repeated to keep it visible. If Android stops supplying new frames during motion, tap **Stop sharing**, then start sharing again. Full-screen and single-app capture stalled intermittently on the test emulator. For YouTube use the dedicated **Watch on HUD** path. On loss of the stream the Pi returns to the previous HUD after three seconds. Updates take priority over video, which takes priority over navigation and message overlays.

## Troubleshooting and privacy

- The pairing line grants control of the display. Keep it private. It is stored in app-private preferences. The phone checks the Pi's certificate fingerprint before sending the key over TLS. The Pi stores the key and certificate under `~/.orbit-hud`. Use **Paired → Forget** to remove the saved connection on the phone. Restart the receiver with `--reset-key` to revoke all old codes.
- If Orbit is offline, check Wi-Fi isolation, local network permissions, the clocks on both devices and your firewall. Allow [local discovery](#pair-once) on your trusted LAN. Keep both TCP and UDP ports off the public internet.
- To test without an LCD, run `python3 orbit_pi.py --preview display.png`. This writes the latest frame to disk, including any private content you send. Use sample data in this mode. Stop the receiver with **Ctrl+C**.
- The receiver controls the LCD directly. To go back to standalone demos, stop it first.

## Build from source

Open the `android` directory in Android Studio with JDK 17 and the Android 35 SDK. Build with `./gradlew :app:assembleDebug`. Your own signing key will differ from the packaged test APK. If Android rejects a differently signed update, uninstall the old test build and pair again. Run the Python receiver tests from the repository root with `python3 -m unittest discover -s tests` (requires Pillow and OpenSSL).

The Android 1.5 GPS controls were tested on an Android 15 emulator with a simulated receiver. The Pi receiver was tested through its preview with sample coordinates and a live Open-Meteo lookup. The signed Android 1.4 build was tested on an Android 15 emulator with a simulated receiver. The embedded player delivered changing JPEG frames. General MediaProjection sharing can still freeze. Route calculations were tested with simulated positions. Live Google Routes billing, outdoor compass alignment and the physical LCD were not tested.

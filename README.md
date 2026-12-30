# Orbit HUD

Orbit pairs an Android phone with a Raspberry Pi and a 240 × 280 Waveshare LCD. Control the display, send meeting notes and messages, relay Google Maps cues, or share your screen. The app also includes local previews of the clock, reader, donut and River demos.

[Connect your display](docs/ORBIT.md#connect-the-display) · [Wiring guide](#connect-the-lcd)

In **Maps**, choose **Use GPS for weather** to show current local conditions on the clock or **Show GPS on HUD** for latitude, longitude and accuracy. [Phone GPS and weather](docs/ORBIT.md#phone-gps-and-weather) explains location sharing, updates and how to stop.

[Pair once](docs/ORBIT.md#pair-once) and Orbit remembers your Pi across restarts. If the address changes, the app can find the same Pi on your Wi-Fi.

The boot installer also enables [automatic receiver updates](docs/ORBIT.md#automatic-pi-updates) from [maxas10/orbit](https://github.com/maxas10/orbit). Only install the service if you trust that repository to run code as your Pi user.

[Enable automatic startup](docs/ORBIT.md#start-automatically-at-boot) with `bash pi/install-boot.sh` on a configured Raspberry Pi. The LCD shows **POWER ON** for three seconds, then switches to the clock while Wi-Fi connects.

In **Display**, drag the circle to position it, use the arrows for one-pixel adjustments or tap **Center**. The [size and position controls](docs/ORBIT.md#move-and-resize-the-circle) apply to all content sent through the receiver. Standalone scripts retain their original sizes.

## Standalone green HUD

This script runs on a Raspberry Pi with Python 3.10+ and the [Waveshare 1.69-inch SPI LCD](https://www.waveshare.com/1.69inch-LCD-Module.htm) (240 × 280, ST7789V2). It includes the LCD driver, a scrolling teleprompter, a 24-hour weather clock with selectable time zones, and a spinning 3D donut demo.

The HUD starts **mirrored left to right** in green on black. Use `--no-mirror` to read the LCD directly. The previews show the LCD itself. A reflection reverses the apparent direction of rotation.

| Default view | After one clockwise turn |
| --- | --- |
| ![Mirrored HUD](assets/preview.png) | ![Mirrored HUD rotated 90° clockwise](assets/preview-90.png) |

The clock, reader and donut use the **full 240-pixel diameter** of the largest circle that fits the 240 × 280 LCD. At the specified pixel pitch, that is 27.97 mm (about 1.10 inches). The circle is centered, leaving 20 black rows above and below. Rotation preserves the center and size. The preview's physical size depends on your monitor.

## Read meeting notes

![Unmirrored preview of the meeting reader](assets/reader.gif)

After setup, stop the previous HUD with **Ctrl+C**. Edit [meeting.txt](pi/examples/meeting.txt) or supply your own UTF-8 plain text file. Keep each thought in a paragraph and add a blank line for a little extra space. The reader wraps text to fit the screen. It reads your file once at startup and works offline.

```bash
python3 pi/hud.py --read pi/examples/meeting.txt --wpm 120 --paused
```

Press **Space** when you're ready to speak. Follow the bright text between the two markers. The top shows words per minute and the bottom bar shows progress. The reader stops on your final line. To use it without a reflector, add `--no-mirror`, as in the preview above.

| Key in the running terminal | Action |
| --- | --- |
| Space | Play or pause |
| B / N | Move back or forward one line, including while paused |
| + / − | Speed up or slow down by 10 words per minute |
| R | Return to the first line, keeping the current play or pause setting |
| Ctrl+C | Exit |

The speed is an average over the entire script. Choose 30–300 words per minute with `--wpm` and 14–28 pixels with `--font-size` (default 19). For manual reading, leave the reader paused and tap **N** to advance. Try `python3 pi/hud.py --demo reader` for built-in sample notes.

From a second terminal under the same user account, run `python3 pi/hud.py reader pause` or `python3 pi/hud.py reader play`. Other actions are `toggle`, `back`, `next`, `faster`, `slower`, and `restart`. From Python, use `hud.reader("pause")` after `import hud`. The usual rotation and mirroring controls work while reading.

To preview up to 12 seconds on a computer without the LCD, run the following command. The GIF loops for preview purposes. The live reader plays once.

```bash
python3 pi/hud.py --read pi/examples/meeting.txt --no-mirror --preview reader.gif
```

## Connect the LCD

Shut down and disconnect power from the Pi before wiring. Match the labels on the module to the [Waveshare wiring table](https://www.waveshare.com/wiki/1.69inch_LCD_Module). The last column gives physical pin numbers on the 40-pin header.

| LCD | Raspberry Pi | Physical pin |
| --- | --- | ---: |
| VCC | 3.3 V | 1 |
| GND | Ground | 6 |
| DIN | GPIO 10 / MOSI | 19 |
| CLK | GPIO 11 / SCLK | 23 |
| CS | GPIO 8 / CE0 | 24 |
| DC | GPIO 25 | 22 |
| RST | GPIO 27 | 13 |
| BL | GPIO 18 | 12 |

## Start the display

1. Run `sudo raspi-config`. Enable SPI under **Interface Options**, set the local time zone under **Localisation Options**, then reboot.
2. From the repository root, install the packages and try the offline demo.

   ```bash
   sudo apt update
   sudo apt install -y python3-pil python3-gpiozero python3-spidev fonts-dejavu-core tzdata
   python3 pi/hud.py --demo
   ```

3. Press **Ctrl+C** to turn off the display and stop the demo. Replace the example Los Angeles coordinates below with your own. Use negative numbers for west longitude and south latitude.

   ```bash
   python3 pi/hud.py --lat 34.05 --lon -118.24
   ```

Add `--celsius` for °C. The default is °F. The Pi sends the coordinates to [Open-Meteo](https://open-meteo.com/en/docs) every 15 minutes for current conditions. If the request fails, the clock continues and the script retries every minute. The demo uses sample weather and the real clock without sending any coordinates.

## Choose a time zone

The clock uses the Pi's local time by default. Use `--timezone` or `--tz` with an IANA time zone name. The date, time, and abbreviation or UTC offset on the divider follow the selected zone, including daylight-saving changes. Weather still follows the latitude and longitude you supply.

```bash
python3 pi/hud.py --lat 34.05 --lon -118.24 --timezone America/Los_Angeles
```

For a clock with sample weather, try `python3 pi/hud.py --demo --tz Europe/London`. Run `python3 pi/hud.py --list-timezones` to see installed zone names.

While the clock runs, open another terminal under the same user account to change zones. The change lasts until you exit the HUD and leaves the Pi's system settings alone.

```bash
python3 pi/hud.py timezone Asia/Tokyo
python3 pi/hud.py timezone UTC
python3 pi/hud.py timezone local
```

From Python, call `hud.set_timezone("Asia/Tokyo")` after `import hud`. Use `"local"` to return to the Pi's time zone.

## Sunstone Run · standalone color demo

Stop the HUD with **Ctrl+C**, then launch [voxel_river.py](pi/voxel_river.py) on the same Pi. This independent Python script uses the wiring and packages above. All artwork is generated locally.

```bash
python3 pi/voxel_river.py
```

The glider automatically follows a river through a block-built valley, lighting one instrument for each sunstone it collects. The 16-second route repeats until you press **Ctrl+C**. Add `--once` to stop after a single run.

The demo starts mirrored and fits a centered **0.75-inch (19.05 mm) opening**. It scales the scene to 162 pixels across and keeps the rest of the LCD black. For direct viewing, add `--no-mirror`. To rotate the running view, open another terminal and run `python3 pi/voxel_river.py flip 90`. The other flip commands below work too.

To watch it without the LCD, open the [animated preview](assets/river.gif). To make your own, run `python3 pi/voxel_river.py --preview river.gif` with Pillow installed. Use a `.png` filename for a still.

## Spinning donut demo

Stop the clock with **Ctrl+C** and run the offline animation.

```bash
python3 pi/hud.py --demo donut
```

![Six-second loop of the green 3D donut](assets/donut.gif)

The donut spins continuously, targeting 20 frames per second. The flip commands below work during animation. Press **Ctrl+C** to stop it. To return to the original offline weather clock, run `python3 pi/hud.py --demo`.

## Flip the running HUD

**After replacing the script, stop the old process with Ctrl+C and start it again.** A running Python process keeps the version it loaded at startup.

To check the rotation, start `python3 pi/hud.py --demo`. In a second terminal on the same Pi under the same user account, run `python3 pi/hud.py flip 90`. The little triangle above the date should move from the top to the right edge of the circle on the LCD. The command confirms the orientation after the SPI write completes. If no confirmation arrives within three seconds, check that you restarted the updated script. If you see the opposite direction through a reflector, use `-90`.

Each command changes the current view. Four clockwise quarter-turns return to the starting view.

| Command | Result |
| --- | --- |
| `python3 pi/hud.py flip 90` | Rotate 90° clockwise |
| `python3 pi/hud.py flip -90` or `python3 pi/hud.py flip 270` | Rotate 90° counterclockwise |
| `python3 pi/hud.py flip` or `python3 pi/hud.py flip 180` | Rotate 180° |
| `python3 pi/hud.py flip horizontal` | Mirror left to right |
| `python3 pi/hud.py flip vertical` | Mirror top to bottom |

You can also control the display from another Python script in the same folder.

```python
import hud

print(hud.flip(90))  # Rotate clockwise and print the SPI confirmation.
```

Use `hud.flip(-90)` to turn back, `hud.flip()` for 180°, or `hud.flip("horizontal")` and `hud.flip("vertical")` for mirrors. Changes last until the HUD exits.

To start rotated in a single terminal, run `python3 pi/hud.py --demo --flip 90`. This applies the turn to the mirrored view. For unmirrored text at the same angle, use `python3 pi/hud.py --demo --no-mirror --flip 90`.

## Preview without the LCD

Run `python3 pi/hud.py --preview sample.png` for a fixed sample with no network access. Add `--flip 90` to check the rotation. With an explicit time zone, the sample converts 14:38 UTC on December 28, 2026 to the selected zone. Supply both coordinates without `--demo` for live time and weather.

Use `python3 pi/hud.py --demo donut --preview donut.gif` for a looping animation or change the extension to `.png` for the first frame. Previews use Pillow 9.1+ and the clock and reader use DejaVu Sans Bold. Named time zones require an installed time zone database.

## Repository layout

- `pi/` — Raspberry Pi receiver, standalone HUD and River demos, boot installer, systemd service and example meeting notes
- `android/` — Android app source
- `assets/` — preview images and animations used in this guide
- `docs/` — full Android and Pi guide
- `tools/` — Pi diagnostic helper
- `tests/` — offline unit tests (run `python3 -m unittest discover -s tests`)
- `releases/` — Android APK and packaged kits

Weather data by [Open-Meteo](https://open-meteo.com/), available under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The HUD rounds the temperatures and turns the weather codes into short labels and icons.

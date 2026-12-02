# Replicator+ add-on kit

Community add-ons for the **MakerBot Replicator+** (with the Smart Extruder+), run from a
Windows PC on the same network:

- **Slice in OrcaSlicer** instead of MakerBot Print. Ready-made profiles from 0.12 mm Fine
  to 0.32 mm Ultra Fast plus vase mode, and automatic conversion to `.makerbot`.
- **Web dashboard**: live camera, status, temperatures and progress. Send prints,
  pause, resume and cancel, see real print times, and reprint recent files.
- **Z height adjustment, including live during a print** ("baby-stepping"): move the nozzle
  closer to or farther from the plate in 0.01 / 0.05 mm steps while the first layer goes down.
- **Multi-color prints** with manual filament swaps: the printer pauses at each color
  change, unloads, waits for the next color and resumes by itself.
- **Drag-and-drop printing**: drop a `.makerbot` file on `Send to printer.cmd`.

## Is this a firmware update?

Not in the flashing sense, and it doesn't need to be. MakerBot firmware files are signed,
so they can't be modified. This kit leaves the printer's firmware alone:

- The printer add-on (color changes, live Z) is a few Python files copied to the printer's
  user storage (`/home/mbmod`). It loads on top of the stock printer software.
- **Restarting the printer always starts the stock software.** The kit switches the add-on
  back on by itself (about a minute) the next time you send a print from this PC.
- If the add-on ever fails to load, the printer falls back to its stock software by itself.

Tested on firmware **2.6.2 (build 734)**, the last release for the Replicator+. Setup warns you if
yours differs.

## What you need

- A MakerBot **Replicator+** with the **Smart Extruder+**, connected to your network
  (Wi-Fi or Ethernet), and its IP address.
- A Windows 10 or 11 PC on the same network with:
  - **Python 3.8 or newer** from [python.org](https://www.python.org/downloads/)
    (tick *Add python.exe to PATH* when installing).
  - **OpenSSH Client** (built in. If Setup says it's missing: Settings → System → Optional features).
  - **OrcaSlicer 2.5** from [orcaslicer.com](https://orcaslicer.com) or its GitHub releases.
    Start it once and finish its setup wizard before running Setup. You don't need to
    pick a printer in the wizard.

## Setup (once)

1. Unzip this folder somewhere permanent, e.g. `Documents\Replicator+ kit`. OrcaSlicer runs
   the converter from here, so if you move the folder later, run
   `Install OrcaSlicer profiles.cmd` again.
2. Close OrcaSlicer and double-click **`Setup.cmd`**. It asks before each step:
   1. **Printer IP address**, saved in `printer.json`.
   2. **SSH key** for this PC, made at `%USERPROFILE%\.ssh\makerbot_rsa` if you don't have one.
   3. **Printer access.** The printer shows a prompt on its screen. **Walk over and press OK.**
      This is MakerBot's own developer method for enabling SSH. It gives this PC root access
      to the printer.
   4. **Printer add-on**, copied to `/home/mbmod`.
   5. **OrcaSlicer profiles**, installed as normal user presets.
   6. Optional **faster corners**: corner speed 25 → 35 mm/s and filament acceleration
      10 → 20 mm/s². About 8% faster in testing. Off unless you say yes.

Run Setup again whenever the printer's IP address changes. Every step is safe to repeat.

## Slicing

In OrcaSlicer pick:

- Printer: **MakerBot Replicator+**
- Filament: **Replicator+ PLA**. Use **(Ultra Fast)** with the Ultra Fast process and **(Vase)** with the Vase process.
- Process:

| Process | Use for |
|---|---|
| 0.12mm Fine | Best quality, about 2–2.5× Standard's time |
| 0.20mm Standard | Good-looking, strong parts |
| 0.28mm Draft (fast) | Prototypes, test fits |
| 0.32mm Max Speed | Fast drafts: rough surface, 10% infill |
| 0.32mm Ultra Fast | Fastest: 2 walls, 5% infill. Shape checks |
| 0.36mm Vase (hollow) | Spiral vase mode |

Then:

1. Press **Arrange** (`A`). The print must be centered on the plate.
2. **Slice**, then **Export G-code file**. A `.makerbot` file with the same name appears
   next to the `.gcode`. Send that file to the printer.

Settings to leave alone, because the converter depends on them:

- **Use relative E distances**: on.
- **Arc fitting**: off.
- **Bed origin**: center.
- **Nozzle**: 0.4 mm only.

Everything else (speeds, temperatures, infill, supports, brim) is yours to change.

Profile defaults:

- 230 °C.
- 15 mm³/s flow cap.
- **Flow ratio 1.10.** This was tuned on one printer. If your top surfaces look over-stuffed
  or ridged, try 1.00–1.05 in the filament settings.

## Printing

- **Dashboard:** double-click **`Printer dashboard.cmd`**. It opens http://localhost:8765. Keep
  the black window open while you use it.
  - To let phones and other computers on your network use it, run it with `--lan`. Anyone
    on your network can then control the printer.
- **Drag and drop:** drop a `.makerbot` file on **`Send to printer.cmd`**. Double-click it
  alone to see printer status.

The printer still asks you on its screen to confirm the build plate is clear before each
print. The print starts only after you press OK there.

## Z height (first layer)

The dashboard's **Z height** card moves the nozzle relative to the height the printer
calibrated:

- **Closer**: a smaller gap and more squish. Use it when the first layer is see-through,
  gappy or not sticking.
- **Farther**: a bigger gap and less squish. Use it when the first layer is rough or ridged,
  or the nozzle scrapes the plate.

The Replicator+ moves the plate, not the head: "Closer" raises the plate.

- **While printing,** each click takes effect within a second or two. It applies to the
  current print and is saved for later prints.
- **While idle,** the change is saved and applies when the next print starts.

Limits: 0.1 mm per click, ±1 mm in total.

Watch the first layer of your first few prints and adjust.

## Multi-color prints

1. In OrcaSlicer, add a second filament with the **+** next to *Filament*, using the same
   profile. Assign it to parts, paint with it, or add a color change at a height with the
   layer slider. Slice.
2. A prime tower appears at the front right of the plate. Keep it on the plate and clear of
   the part. Set **Flushing volumes** low (30–40 mm³): every swap fully unloads and reloads,
   so the tower only re-primes.
3. Load the filament the print **starts** with. The dashboard and the sender tell you which
   one. Then send the print.
4. At each pause the printer unloads by itself. Pull the old filament out, choose **Load** on
   the printer screen and feed in the next color. Confirm once it comes out clean. The
   print resumes 5 seconds later.

Each color change is one manual swap. Changes at a few heights (stripes, text on top) are
quick. Two colors on every layer means one swap per layer.

## Safety

- **Watch the first few prints** and be ready to cancel. The converter (mbotmake) is an
  unofficial community tool.
- `%USERPROFILE%\.ssh\makerbot_rsa` opens the printer as root. Don't share it.
- Root access is to your own printer. Changing system files beyond what this kit does can
  stop the printer from booting. The kit never touches them.

## Undo

- **Add-on off for now:** restart the printer.
- **Remove the add-on:** double-click **`Uninstall printer add-on.cmd`**. It switches the
  printer to stock software and deletes `/home/mbmod`.
- **Faster corners:** delete `/home/settings/printer_settings.json` on the printer, then restart it.
  If Setup saved a `.before-kit` copy, rename that back instead.
- **OrcaSlicer profiles:** delete the Replicator+ presets in OrcaSlicer.
- **SSH access:** remove the line ending in `replicator-plus-kit` from
  `/var/ssh/authorized_keys` on the printer. Or keep it: it does nothing without the key
  file on your PC.

## Troubleshooting

- **"No printer address set"**: run `Setup.cmd`.
- **Dashboard says it can't reach the printer**: the IP address probably changed. Run Setup
  again. A reserved address in your router stops this from happening.
- **Export fails with "the print must be centered"**: press Arrange and export again.
- **Live Z says "started without the printer add-on"**: the print was started from the
  printer's screen or a USB stick. Changes apply from the next print sent from this PC.
- **Add-on log:** `/tmp/mbmod.log` on the printer. Color-change and live-Z events appear in
  `/home/logs/kaiten/kaiten.log` as `mbpause:` and `mbzlive:`.

## What's in the folder

| Item | What it is |
|---|---|
| `Setup.cmd` | One-time setup (see above) |
| `Printer dashboard.cmd`, `dashboard/` | The web dashboard (`server.py` runs on this PC) |
| `Send to printer.cmd` | Drag-and-drop printing; double-click it for status |
| `Install OrcaSlicer profiles.cmd`, `orca-profile/` | The slicer profiles |
| `Uninstall printer add-on.cmd` | Back to stock, removes `/home/mbmod` |
| `printer-mod/` | The printer add-on: `mbpause.py` (color changes), `mbzlive.py` (live Z), `kaiten_mb.py` and `mbmod.sh` (loader and on/off switch) |
| `printer-overrides/printer_settings.json` | The optional faster-corners setting |
| `mbotmake/` | The G-code → `.makerbot` converter |
| `tools/` | Command-line versions of everything. `send_to_printer.py --help` lists the options. `print_times.py` shows real print times |
| `test/` | A 20 mm test cube and a two-color test (`color-change/tile-color1.stl` + `tile-color2.stl`, load both as one object) |

## Credits and licenses

This kit is free software under the **GNU General Public License v3.0** (see `LICENSE`).
You may use, change and share it. If you share a changed version, share its source under
the same license.

- **mbotmake** by charely6, [github.com/charely6/mbotmake](https://github.com/charely6/mbotmake).
  GPL-3.0, see `mbotmake/LICENSE`. This copy has local fixes for OrcaSlicer: relative
  extrusion, color-change pauses, clean error exits, and an on-bed check for prime
  towers. They're listed in `mbotmake/LOCAL-CHANGES.diff`.
- `tools/enable_ssh.py` is a Python port of MakerBot's `enable_ssh.sh`
  (github.com/makerbot/Birdwing-Qt).
- MakerBot and Replicator are trademarks of MakerBot Industries. This kit is unofficial and
  not affiliated with or endorsed by MakerBot.

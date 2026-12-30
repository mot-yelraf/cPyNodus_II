# Migrate a Pico 2 W from CircuitPython 9.2.8 to 11.0.1

We recommend CircuitPython 11.0.1 for new cPyNodus II setups on Pico 2 W.
This macOS procedure upgrades an existing device over USB. It
keeps a rollback copy of the deployed application and restores the device's
live configuration before the first normal boot. CircuitPython 9.2.8 is the
verified Pico 2 W baseline. The 11.0.1 build and USB staging have passed host
checks. Validate the device and its integrations before returning it to service.

Use a USB data cable, a Mac with Python 3, Git, and the Xcode Command Line
Tools, and a cPyNodus II checkout whose scripts accept
`--target pico2w --circuitpython-version 11.0.1`. Plan a maintenance window.
Take connected equipment out of service before power cycling or testing relays.
Finish any in-progress OTA transaction before starting the USB migration.

## 1. Download the images and libraries

On the board's circuitpython.org page, select **11.0.1** and the language
you want. If a newer release is featured, use **Previous Versions of
CircuitPython**. These are the English filenames for the boards in the example
below.

| Board | Files to keep | Use |
| --- | --- | --- |
| [Raspberry Pi Pico 2 W](https://circuitpython.org/board/raspberry_pi_pico2_w/) | `adafruit-circuitpython-raspberry_pi_pico2_w-en_US-11.0.1.uf2` | Copy this UF2 to the Pico 2 W BOOTSEL volume. |
| [Seeed Studio XIAO ESP32-S3 Sense](https://circuitpython.org/board/seeed_xiao_esp32_s3_sense/) | `adafruit-circuitpython-seeed_xiao_esp32_s3_sense-en_US-11.0.1.uf2` and `adafruit-circuitpython-seeed_xiao_esp32_s3_sense-en_US-11.0.1.bin` | Optional downloads for the XIAO. Its UF2 uses TinyUF2. Its BIN uses the board page's serial installer procedure. |
| [ESP32-S3-DevKitC-1-N8R8](https://circuitpython.org/board/espressif_esp32s3_devkitc_1_n8r8/) | `adafruit-circuitpython-espressif_esp32s3_devkitc_1_n8r8-en_US-11.0.1.uf2` and `adafruit-circuitpython-espressif_esp32s3_devkitc_1_n8r8-en_US-11.0.1.bin` | Optional downloads for this exact DevKit flash and PSRAM variant. |

The Pico 2 W procedure requires only its UF2. Match the board page to
`raspberry_pi_pico2_w`. The Pico W, Pico 2, and Pico 2 W Zephyr builds use
different board targets. The cPyNodus II 11.0.1 opt-in in this guide is for
`pico2w`. For XIAO installation and bootloader details, see the
[XIAO bring-up guide](xiao_esp32s3_circuitpython_bringup.md).

Save the Pico 2 W **9.2.8** UF2 from the same board page for rollback. The
filename is `adafruit-circuitpython-raspberry_pi_pico2_w-en_US-9.2.8.uf2`.
Download and extract the **Adafruit CircuitPython 11.x MPY Bundle** from
[CircuitPython Libraries](https://circuitpython.org/libraries). The build
defaults to bundle `adafruit-circuitpython-bundle-11.x-mpy-20261225`.
Use that snapshot or supply the extracted `lib/` directory of another
11.x bundle explicitly with `--lib-source` when building. The Community
Bundle is optional for this migration.

On this Mac, interpreter downloads and bundles live alongside the cPyNodus II
checkout. Keep each version's inputs available for repeat builds and rollback.

```text
~/Projects/
├── cPyNodus_II/
└── mcu_libs/
    ├── circuitPython_9.2.8/
    │   ├── adafruit-circuitpython-raspberry_pi_pico2_w-en_US-9.2.8.uf2
    │   └── libs/adafruit-circuitpython-bundle-9.x-mpy-20250314/lib/
    ├── circuitPython_10.x.x/
    │   └── mpy-cross-macos-10.3.1-arm64
    ├── circuitPython_11.x.x/
    │   ├── adafruit-circuitpython-raspberry_pi_pico2_w-en_US-11.0.1.uf2
    │   ├── adafruit-circuitpython-bundle-11.x-mpy-20261225/lib/
    │   └── optional ESP32 board-specific 11.0.1 UF2 and BIN downloads
    └── circuitpython-11.0.1/
        └── mpy-cross/build/mpy-cross
```

## 2. Build the matching host compiler and cPyNodus II

Build the **CircuitPython** compiler on the Mac from the Adafruit
`11.0.1` tag. Keep the existing compiler for 9.2.8. The `tools/huffman`
submodule is required for this source build. Run the clone command once.
If the checkout already exists, enter it directly and continue with the
submodule and build commands. [CircuitPython build documentation](https://docs.circuitpython.org/en/stable/BUILDING.html)

```sh
cd "$HOME/Projects/mcu_libs"
git clone --branch 11.0.1 --depth 1 \
  https://github.com/adafruit/circuitpython.git circuitpython-11.0.1
cd circuitpython-11.0.1
git describe --tags --exact-match HEAD
git submodule update --init tools/huffman
make -C mpy-cross
./mpy-cross/build/mpy-cross --version
```

The tag check should print `11.0.1`. The compiler should report
`CircuitPython 11.0.1` and `mpy v6.3`. A detached HEAD is expected for a
release tag. If the build reports `No module named 'huffman'`, verify that
the submodule update completed and rerun `make`.

Build before taking the device offline. From the cPyNodus II checkout:

```sh
cd "$HOME/Projects/cPyNodus_II"
scripts/nodus_mpy.sh --target pico2w --circuitpython-version 11.0.1 --clean
cat build/firmware/pico2w/11.0.1/BUILD_INFO
```

Check that `target=pico2w`, `circuitpython=11.0.1`, and
`mpy_abi=mpy v6.3` appear. Verify the compiler and library paths and
confirm `stage_libs=1`. The build creates `cpynodus_ii/` and `lib/`
under `build/firmware/pico2w/11.0.1/`. With a different checkout layout,
pass the matching executable using `--compiler` or
`MPY_CROSS_PICO2W`. If using `--lib-source`, finish the explicit build
before deployment. An automatic rebuild uses the default bundle location.

## 3. Record the baseline and back up the device

1. While the device is still in service, record the CircuitPython and Nodus
   versions, device ID, hostname, active profile, and usual filesystem mode.
   Save a serial startup log and, for MQTT profiles, capture fresh broker
   traffic for comparison.
2. Power down, open the **GP14-to-GND** jumper, leave **GP17** in its normal
   inactive state, and reconnect USB without BOOTSEL. Open GP14 selects host
   edit mode at boot. The Mac can write to `CIRCUITPY` and the Nodus
   application sees a read-only filesystem. Stop the running application with
   **Ctrl-C** in the serial console and leave it at the REPL before backing up.
3. In Finder or with `diskutil list`, identify the real mount. Use its actual
   path if macOS added a suffix. Read `boot_out.txt` and confirm the board
   and **9.2.8** before proceeding. Keep only the target board connected if
   multiple devices are hard to distinguish.

```sh
NODUS_MOUNT="/Volumes/CIRCUITPY"
cat "$NODUS_MOUNT/boot_out.txt"
umask 077
NODUS_BACKUP="$HOME/Projects/nodus-device-backups/pico2w-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$NODUS_BACKUP"
chmod 700 "$NODUS_BACKUP"
rsync -rt "$NODUS_MOUNT/" "$NODUS_BACKUP/"
rsync -rcni "$NODUS_MOUNT/" "$NODUS_BACKUP/"
find "$NODUS_BACKUP" -maxdepth 1 -type f -name '*.toml' -print
printf 'Backup directory: %s\n' "$NODUS_BACKUP"
```

The checksum dry run should show no outstanding file copies. Investigate any
copy error before flashing. The full backup preserves the original
`cpynodus_ii/`, `lib/`, root entrypoints, and recovery evidence. Check the
root `settings.toml` and all applicable `sensor_i2c.toml`,
`sensor_soil.toml`, `switch.toml`, and `automations.toml`, plus any
other live TOMLs that were present. An absent optional TOML can be intentional.
If a required live file is missing or empty, resolve that against its
nonempty `.bak` before proceeding. Record the backup path and keep it private
because settings can contain credentials. [Configuration and file recovery](configuration.md)

## 4. Flash 11.0.1 on the Pico 2 W

1. Eject `CIRCUITPY` in Finder, disconnect power, and leave GP14 open.
2. Hold **BOOTSEL**, reconnect the USB data cable, and release BOOTSEL when
   Finder shows the **RP2350** bootloader volume. Drag the Pico 2 W **11.0.1**
   UF2 onto **RP2350**. The volume disappears and the board reboots after the
   copy. [Pico 2 installation example](https://learn.adafruit.com/midi-bass-synth-stomp-box/installing-circuitpython)
3. Find the remounted `CIRCUITPY` and update `NODUS_MOUNT` if its path
   changed. Check `cat "$NODUS_MOUNT/boot_out.txt"` for **11.0.1** and
   **Pico 2 W**. A UF2 flash can leave application files in place. Whether
   the disk is empty or populated, use the backup as the source of truth for
   the migration.
4. Stop any running application with **Ctrl-C**. At the serial REPL run
   `import supervisor; supervisor.runtime.autoreload = False` and leave it
   at the prompt until deployment and configuration restoration are complete.
   If `CIRCUITPY` is missing, recheck GP14 and do a full power cycle using
   a data cable. If `RP2350` keeps returning, verify the UF2 and repeat the
   BOOTSEL copy. See the [serial console walkthrough](syllabus-lessons/03-circuitpython-and-repl.md).

A normal upgrade uses the board UF2 directly. Reserve a full flash erase
for recovery after you have verified the backup and ordinary reflashing
cannot recover the filesystem. An erase removes the device's files.

## 5. Deploy the compiled application and restore the live TOMLs

1. If the old `cpynodus_ii/` and `lib/` survived the flash, the MPY deploy
   updates them in place and removes source files that shadow the modules it
   installs. For example, it removes the old
   `lib/adafruit_register/__init__.py` after installing its 11.x MPY
   replacement. For a clean install that also clears retired modules, remove
   both directories in Finder after verifying the backup. Deploy recreates
   them. Restore any extra operator-installed libraries you need from
   CircuitPython 11.x-compatible sources. Keep the live configuration and
   other device-owned files in place.
2. In the cPyNodus II checkout, preview the deployment. Check the confirmed
   mount and the version-specific build paths. A preview that says it
   *would rebuild* is a cue to complete the build in step 2 first.

```sh
cd "$HOME/Projects/cPyNodus_II"
scripts/deploy_nodus.sh --mode drive --target "$NODUS_MOUNT" \
  --content pico2w-mpy --circuitpython-version 11.0.1 --dry-run
```

3. The operator runs the real deployment after checking the preview.
   This copies the root startup scripts, board templates, compiled package,
   and staged libraries. Keep the application stopped until the restoration
   in the next step is complete.

```sh
scripts/deploy_nodus.sh --mode drive --target "$NODUS_MOUNT" \
  --content pico2w-mpy --circuitpython-version 11.0.1
```

4. Copy the backed-up live root TOMLs to the same paths on `CIRCUITPY`.
   Use the recorded `NODUS_BACKUP` if you changed terminals. The second
   command checks each restored file against its original.

```sh
find "$NODUS_BACKUP" -maxdepth 1 -type f -name '*.toml' \
  -exec env COPYFILE_DISABLE=1 cp {} "$NODUS_MOUNT/" \;
find "$NODUS_BACKUP" -maxdepth 1 -type f -name '*.toml' -exec sh -c '
  cmp "$1" "$2/${1##*/}"
' sh {} "$NODUS_MOUNT" \;
```

   Investigate any error or difference before rebooting. If the flash cleared
   device-owned state, also restore `onboarding_state.json` and
   `ota-public-key.json` from the same device's backup if they were present
   and are still in use. Keep old journals, temporary files, backups,
   and logs in the Mac archive. A stale `switch.toml.bak` can restore a
   missing switch configuration on a writable boot. Check for these
   remnants if a configuration was intentionally absent. Confirm
   `cpynodus_ii/__init__.mpy` and the staged `lib/` are on the drive.
   `find "$NODUS_MOUNT/cpynodus_ii" -name '*.py' -print` should produce
   no output. The root startup files still use `.py`.

5. Keep the restored TOMLs in the device root. The deployed
   `boards/.../*.toml.def` files are factory templates. Run `sync`,
   eject `CIRCUITPY`, then power-cycle in the recorded operating mode.
   Ground GP14 before power-up when Nodus needs application writes (RWFS).
   In RWFS the USB serial console remains available and the USB drive is
   hidden. Use open GP14 again when you need to inspect files from the Mac.

## 6. Verify the migrated device

| Check | What to observe |
| --- | --- |
| Boot and identity | Capture serial from power-up. Confirm the 11.0.1 interpreter, the expected Nodus application version, the restored profile and hostname, the expected filesystem mode, and no traceback, unexpected safe mode, or repeated restart. |
| Wi-Fi and time | Confirm station join, the expected network address, and time synchronization if configured. Track free heap and unexpected recovery messages alongside the baseline where the logs expose them. |
| Sensors | Compare detected hardware and representative readings with the baseline. Check calibration and units, then watch at least three configured publish or update intervals. |
| MQTT | Start a broker subscription before reboot so old retained values can be distinguished from new traffic. Verify fresh device `meta`, applicable `meta/config` and `meta/switch`, heartbeat, availability, and new sensor payloads. Confirm the consumer for the active profile receives its data. MQTT profiles run headless during normal operation. |
| NodusWeb or AP | In `nodusweb`, check `/setup` and `/current-data` one request at a time at the restored hostname and port. For a separate AP check on a spare or authorized test device, connect to its AP and open `http://192.168.4.1:8000/setup`. Preserve the working settings on the migrated device. |
| Switches and local rules | Verify the configured channels and safe physical output. With approval and safe loads, run repeated paced ON/OFF actions on each channel. For MQTT, correlate fresh command IDs with ACK, result, event, state, and any deferred metadata updates. Check later availability cycles and verify persistence separately across a reboot when the filesystem is writable. For `nodusweb`, verify expected restored automation behavior. |
| Restart and reconnect | Do a controlled restart and verify stable operation resumes. If testing recovery is authorized, interrupt and restore Wi-Fi on the test device and correlate serial recovery with fresh broker traffic. |

Record timestamps, board and firmware versions, profile, filesystem mode,
serial log, and broker evidence. A successful local publish message is
insufficient evidence of broker delivery. See the [MQTT topics](mqtt.md),
[Sensorius contract](sensorius_contract.md), and [validation plan](nodus_test_plan.md)
for profile-specific checks.

For MQTT capture, use the broker and base topic from the restored
`settings.toml`. Subscribe to `<base>/<device_id>/#` and the sensor or
channel topics advertised in device metadata if they use separate IDs.
Preserve timestamps or retain flags in the capture and compare the new
messages against the serial boot time. For a read-only NodusWeb smoke test,
substitute the device's hostname and port and run each request after the
previous one has settled.

```sh
curl -fsS --max-time 15 'http://<hostname>.local:<port>/setup' -o /dev/null
curl -fsS --max-time 15 'http://<hostname>.local:<port>/current-data'
```

For later Nodus application updates, follow the
[11.0.1 OTA workflow](ota.md#pico-2-w-on-circuitpython-1101). The USB-deployed
application must already include the OTA receiver that checks the running
interpreter before it can accept an 11.0.1 package.

## 7. Roll back if needed

If startup, sensor reads, MQTT, or switching regresses, save the new logs
before making further changes. Take connected equipment out of service again.
Reopen GP14, repeat the BOOTSEL steps with the saved Pico 2 W **9.2.8** UF2,
and verify the new `boot_out.txt`. Stop at the REPL with autoreload disabled.
Replace the 11.0.1 package and library directories with the copies from the
original backup, and restore the original root startup files and board
templates from that same backup. Restore the original live TOMLs and
applicable device-specific state. Use the fresh `boot_out.txt` generated by
9.2.8 to confirm the interpreter. Eject, return the guard to its original
position, and repeat the baseline checks. Keep the migration and rollback
captures if the original failure needs investigation.

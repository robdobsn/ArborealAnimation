# camrig — GoPro rig control

Scripts to prepare and drive the two GoPros used to validate the LED map. See
[devdocs/mapping-validation/plan.md](../devdocs/mapping-validation/plan.md) and
[camera-selection.md](../devdocs/mapping-validation/camera-selection.md).

Uses the [Open GoPro](https://gopro.github.io/OpenGoPro/) Python SDK. Requires
**Python 3.12**: the Windows Bluetooth backend has no 3.13+ wheels. uv handles this
via `.python-version`.

```powershell
cd camrig
uv sync
uv run python gopro_rig.py --help
```

| Command | What it does |
|---|---|
| `scan` | List GoPros advertising over Bluetooth and their 4-character identifiers |
| `info <cam>` | Model, firmware, serial, battery, SD space |
| `configure <cam>` | Set clock, load the `TREE` preset, apply and **verify** the capture profile |
| `snapshot <cam>` | Dump every setting, status and preset (including Protune values) to `snapshots/*.json` |
| `record <cam> --seconds 5` | Test record start/stop over Bluetooth |
| `cohn-setup <cam> --ssid <wifi>` | Join the camera to the home WiFi (HERO12/13 only). Password in env var `CAMRIG_WIFI_PASSWORD` |
| `download <cam> --latest N` | Download the newest N files over the home WiFi (COHN) |

`<cam>` is `a` or `b`, as defined in [cameras.yaml](cameras.yaml).

---

## Preparing the HERO13 (camera A)

### 1. Firmware

Update to the latest firmware (GoPro Quik app, or the manual SD-card update from
gopro.com). Open GoPro features depend on firmware version.

### 2. First Bluetooth pairing with the PC

GoPros only accept a new Bluetooth connection while in **pairing mode**, and only
one controller at a time.

1. **Close GoPro Quik on your phone**, or turn off the phone's Bluetooth. The phone
   holds the camera's one Bluetooth slot.
2. If Windows has paired with this GoPro before: **Settings → Bluetooth & devices →
   remove "GoPro xxxx"**.
3. On the camera: swipe down → **Preferences → Wireless Connections → Connect Device
   → GoPro Quik App**. The camera now waits for a pairing.
4. Within about 3 minutes run:
   ```powershell
   uv run python gopro_rig.py info a
   ```
   Accept the Windows pairing prompt if one appears. After the first successful
   connection the camera remembers the PC, and pairing mode isn't needed again.

If it still fails with `Could not get GATT services: Unreachable`: power-cycle the
camera, toggle Windows Bluetooth off and on, and repeat steps 2–4. Keep the
camera within a few metres of the PC for the first pairing.

### 3. Create the `TREE` preset on the touchscreen

The Open GoPro API **cannot set** shutter, ISO, white balance or sharpness, so
these go into a custom preset that the script loads by name.

1. Swipe down → set **Controls: Pro**. Protune settings only appear in Pro.
2. In Video mode, tap the preset name → scroll to the end → **+ (Create)** → Video.
3. Set:
   | Setting | Value |
   |---|---|
   | Resolution / FPS | 4K / 30 |
   | Aspect | 16:9 |
   | Lens | **Linear** (not "+ Horizon Leveling"). Only offered once resolution/aspect are 4K 16:9; in 8:7 or 4:3 framing the lens list is limited. `configure` sets it if missing. |
   | HyperSmooth | **Off** |
   | Protune → Bit rate | High |
   | Protune → Shutter | 1/60 (adjust in the field if LEDs clip; it must not be Auto) |
   | Protune → EV comp | 0 |
   | Protune → White balance | 5500K (anything fixed; not Auto) |
   | Protune → ISO min / ISO max | **Same value**, e.g. 400 / 400 |
   | Protune → Sharpness | Low |
   | Protune → Color | Natural or Flat (avoid Vibrant) |
   | Protune → 10-bit / Log / HDR | Off |
4. Name the preset **TREE** (the name must match `preset:` in `cameras.yaml`).

Menu names vary slightly between firmware versions. What matters is that nothing
auto-adjusts: no HyperSmooth, no auto shutter/ISO/WB.

### 4. Apply and verify

```powershell
uv run python gopro_rig.py configure a     # loads TREE, applies API settings, prints a check table
uv run python gopro_rig.py snapshot a      # records the full state, incl. Protune values, for reference
uv run python gopro_rig.py record a --seconds 5
```

`configure` exits non-zero if a calibration-critical setting (resolution, lens,
HyperSmooth) is wrong. `--` rows are settings this model doesn't support;
these are harmless.

### 5. Home WiFi (COHN)

```powershell
$env:CAMRIG_WIFI_PASSWORD = "<wifi password>"
uv run python gopro_rig.py cohn-setup a --ssid "<wifi name>"
uv run python gopro_rig.py download a --latest 1
```

Use a 2.4 GHz or 5 GHz network that reaches the tree. COHN credentials are saved
to `cohn_db.json`, which is git-ignored and must not be committed.

### 6. Physical

- Mains USB-C power. Check that the camera runs (and doesn't overheat) for 60 min
  while recording with the screen off.
- A fast SD card with plenty of space (4K30 at high bit rate is roughly
  0.5 GB/min).
- A sturdy tripod mount. The camera must not move between calibration and capture.

---

## Preparing the HERO11 (camera B)

Same steps as the HERO13, with these differences:

- **No home WiFi (COHN).** Skip step 5. Control is over Bluetooth; copy
  recordings off by USB or the SD card.
- **Preset name.** The HERO11 only offers a fixed list of preset names. Create
  the preset with the step 3 values, name it **Custom**, and keep
  `preset: Custom` in `cameras.yaml`. Keep only one preset with that name.
- **Protune values are not readable.** `snapshot b` does not report shutter, ISO
  or white balance on this model, so check them on the camera: tap the preset
  name, tap the pencil next to the preset, and scroll down to **Protune**.
- `configure b` shows aspect ratio, bit rate, bit depth and profile as `--`
  (not settable on this model). Set bit rate in the preset by hand.

---

## Notes

- **Windows locale workaround.** The SDK's built-in host-WiFi driver refuses to
  start on non-en_US Windows (e.g. en_GB). camrig never puts the PC on a camera's
  own access point, so it passes a no-op adapter (`NoHostWifi` in `gopro_rig.py`).
- **Pre-HERO12 cameras** never send a COHN status, and the SDK waits 30 s for one
  on each connection attempt. `gopro_rig.py` skips that wait unless the camera's
  `transport` is `cohn`.

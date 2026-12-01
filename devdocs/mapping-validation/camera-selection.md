# Camera Selection for Mapping Validation

## Recommendation

**Use the GoPro HERO13 and the GoPro HERO11 as the pair.** Keep the DJI Osmo Action 5
and the Insta360 Ace Pro 2 as spares or extra angles. Only use the Pixel 7 if the
GoPros' remote control turns out to be unreliable.

The capture design (see [plan.md](plan.md)) does **not** need live video over
WiFi. Each camera **records locally**, and the LED pattern carries its own sync
markers, as the existing parallel-locate pattern already does. So WiFi
latency and dropped frames don't matter. Remote control is a convenience, used
for aiming, start/stop, settings and downloading. That makes the decision mainly
about:

1. Whether the camera can be **fully locked**: fixed lens mode, no stabilisation,
   manual exposure, fixed white balance.
2. Whether there is a **documented control API**, so the whole run can be
   scripted.
3. Whether **both cameras behave the same**, so one calibration and analysis
   path serves both.

## Comparison

| | GoPro HERO13 | GoPro HERO11 | DJI Osmo Action 5 | Insta360 Ace Pro 2 | Pixel 7 (phone) |
|---|---|---|---|---|---|
| Documented control API | **Open GoPro** (BLE + HTTP over WiFi and USB), Python SDK | **Open GoPro** (BLE + HTTP over WiFi and USB) | None public; DJI Mimo app only | SDK by application only; Ace Pro 2 support for WiFi/HTTP control is unclear | Third-party apps (IP Webcam, Open Camera); no unified API |
| Joins home WiFi as a client | **Yes: COHN** (Camera on Home Network) | Not listed for COHN; camera acts as its own access point | No | No | Yes |
| Lens mode suited to calibration | Linear (in-camera dewarp) | Linear | Has a dewarp mode | Has a dewarp mode | Main camera, low distortion |
| Focus | **Fixed-focus lens; no autofocus, so no hunting** | **Fixed-focus lens; no autofocus** | Believed fixed-focus (not confirmed in DJI specs) | **Autofocus**; manual focus lock unconfirmed | **Autofocus**; manual focus via Open Camera |
| Manual shutter + ISO lock | Yes (Protune) | Yes (Protune) | Yes (Pro mode) | Yes (Pro mode) | App-dependent |
| Scriptable start/stop of both cameras together | Yes (BLE) | Yes (BLE) | No; press record by hand | No; press record by hand | Yes, if an app is set up |
| Power for 1–2 h at night | USB-C passthrough | USB-C passthrough | USB-C | USB-C | USB-C |

Sources: [Open GoPro HTTP API](https://gopro.github.io/OpenGoPro/http) (lists COHN
endpoints for HERO12/HERO13 only), [Open GoPro BLE](https://gopro.github.io/OpenGoPro/ble)
(HERO11 and HERO13 supported), [Open GoPro FAQ](https://gopro.github.io/OpenGoPro/docs/faq)
(only one device can join a camera's WiFi access point at a time),
[DJI Osmo Action 5 Pro FAQ](https://www.dji.com/osmo-action-5-pro/faq) (control via
Mimo app), [Insta360 developer page](https://www.insta360.com/sdk/home) (SDK access by
application).

## Why the two GoPros

- They share the same API, settings model, file format and analysis path.
- **BLE control works for both at once.** A PC with Bluetooth can hold BLE links to
  both cameras and send shutter on/off, preset and setting commands. That avoids
  the WiFi problem below.
- The **HERO13 can join the home WiFi (COHN)**, so the PC can reach its HTTP API
  (preview, media list, download) without changing WiFi networks.
- The **HERO11** isn't listed for COHN. For HTTP access, either
  - connect the PC to the HERO11's own WiFi access point with a second WiFi adapter
    (a cheap USB dongle), or
  - use Open GoPro over USB (cable to the PC; verify on this unit's firmware), or
  - start/stop it over BLE and copy files off the SD card afterwards. This is the
    simplest option and is fine for this job.

**WiFi gotcha:** in access-point mode each GoPro is its own network, and a PC with
one WiFi adapter can only be on one network at a time. Don't plan to stream both
over AP-mode WiFi at once. Use BLE for control and COHN, USB or the SD card for files.

### Verify before buying anything

- [ ] Update both GoPros to the latest firmware.
- [ ] Use the Open GoPro Python SDK (`open_gopro`) or the BLE demo to connect to
      **both** cameras from the PC at once, and start/stop recording on each.
- [ ] Put the HERO13 on COHN and fetch its media list over HTTP.
- [ ] Decide how to get files off the HERO11: AP-mode dongle, USB, or SD card.

## The other cameras

- **DJI Osmo Action 5 / Insta360 Ace Pro 2.** Both are good cameras, but neither has
  an open control API. Because the capture design records locally against sync
  markers, they *can* still be used: press record by hand and copy files off
  later. Good uses:
  - a **third angle** (e.g. 225°) to triangulate LEDs that the 0°/90° pair can't
    both see;
  - a spare if a GoPro fails.
  Calibrate each one separately (each needs its own intrinsics file).
  **The Ace Pro 2 has autofocus.** When the tree goes dark between pattern steps
  it can hunt. Focus changes also change the lens's effective focal length, which
  invalidates the calibration. Only use it if focus can be locked; check the Pro
  mode settings on the unit.
- **Focus hunting during the original mapping videos** may itself have caused
  errors, depending on which camera filmed them: each refocus shifts the image
  slightly between cycles. The fixed-focus GoPros remove this as a variable.
- **Pixel 7.** Its main camera has a narrower field of view and lower distortion
  than action-camera wide modes. That helps accuracy, and phones are easy to
  script. Downsides: mounting, power, heat during long recordings, and
  inconsistent exposure locking across apps. Phones **autofocus and will hunt in
  the dark**, so use an app with manual focus (e.g. Open Camera: focus mode
  "Manual", set it once on the lit tree, then lock exposure too). Use as a fallback.

## Camera settings (both GoPros, identical)

These settings matter more than which camera you choose.

| Setting | Value | Why |
|---|---|---|
| Mode | Video | Recorded locally; sync comes from the LED pattern |
| Resolution / fps | 4K 30 fps (2.7K is fine if files get too big) | More pixels per LED; 30 fps is plenty for 250 ms hold steps |
| Lens | **Linear** (Horizon Leveling **off**) | Low distortion; the residual is removed by calibration |
| **HyperSmooth / stabilisation** | **OFF** | Stabilisation crops and shifts each frame, which invalidates the calibration. This is the most important setting. |
| Protune | On | Needed for manual controls |
| Focus | Nothing to set; GoPro lenses are fixed-focus | No focus hunting when the tree goes dark. Any brightness "pumping" seen is auto-exposure, fixed by the next two rows. |
| Shutter | Fixed, e.g. 1/60 s | Stops auto-exposure from "breathing" between all-on and sparse frames |
| ISO | Min = Max (e.g. 100–400) | Locks gain |
| EV comp | Fixed | |
| White balance | Fixed (e.g. 5500 K) | |
| Sharpness | Low | Avoids halos around LEDs that shift centroids |
| Bit rate | High | |
| GPS, voice control, auto power-off | Off / Off / Never | |
| Power | USB-C supply | Runs are 30–60 min |

Run the intrinsic calibration with **exactly these settings** (same resolution and
lens). Any change means recalibrating.

"""GoPro rig control for LED map validation.

Wraps the Open GoPro SDK to scan for, configure, test and download from the
cameras listed in cameras.yaml. See README.md and
devdocs/mapping-validation/camera-selection.md.

Usage (from camrig/):
    uv run python gopro_rig.py scan
    uv run python gopro_rig.py info a
    uv run python gopro_rig.py configure a
    uv run python gopro_rig.py snapshot a
    uv run python gopro_rig.py record a --seconds 5
    uv run python gopro_rig.py cohn-setup a --ssid MyWifi      (password: CAMRIG_WIFI_PASSWORD)
    uv run python gopro_rig.py download a --latest 1
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import datetime
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator

import yaml
from google.protobuf.json_format import MessageToDict
from open_gopro import WirelessGoPro
from open_gopro.models import constants, proto
from open_gopro.models.constants import settings as S
from open_gopro.network.wifi import SsidState, WifiController
from returns.pipeline import is_successful

log = logging.getLogger("camrig")

HERE = Path(__file__).resolve().parent
CAMERAS_YAML = HERE / "cameras.yaml"
COHN_DB = HERE / "cohn_db.json"

# ---------------------------------------------------------------------------
# Validation capture profile — settings the Open GoPro API can set.
# Shutter, ISO, white balance and sharpness are NOT exposed by the API; they
# live in the custom preset created on the camera (see README.md).
# Order matters: mode/format first, then lens and stabilisation.
# ---------------------------------------------------------------------------
PROFILE: list[tuple[str, Any]] = [
    ("control_mode", S.ControlMode.PRO),
    ("video_aspect_ratio", S.VideoAspectRatio.NUM_16_9),
    ("video_resolution", S.VideoResolution.NUM_4K),
    ("frames_per_second", S.FramesPerSecond.NUM_30_0),
    ("video_lens", S.VideoLens.LINEAR),
    ("hypersmooth", S.Hypersmooth.OFF),
    ("video_horizon_leveling", S.VideoHorizonLeveling.OFF),
    ("video_bit_rate", S.VideoBitRate.HIGH),
    ("bit_depth", S.BitDepth.NUM_8_BIT),
    ("profiles", S.Profiles.STANDARD),
    ("gps", S.Gps.OFF),
    ("auto_power_down", S.AutoPowerDown.NEVER),
]

# Settings whose wrong value invalidates the calibration — a mismatch here is fatal.
CRITICAL = {"video_resolution", "video_lens", "hypersmooth"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_camera(role: str) -> dict:
    cfg = yaml.safe_load(CAMERAS_YAML.read_text())
    cams = cfg.get("cameras", {})
    if role not in cams:
        raise SystemExit(f"Unknown camera '{role}'. Defined: {', '.join(cams)}")
    cam = dict(cams[role])
    cam["role"] = role
    if not cam.get("identifier"):
        raise SystemExit(
            f"Camera '{role}' has no identifier in cameras.yaml. "
            "Run `gopro_rig.py scan` and fill it in."
        )
    return cam


class NoHostWifi(WifiController):
    """Stand-in for the SDK's host WiFi driver.

    The rig never moves the PC onto a camera's access point — control is BLE
    and media comes over COHN (camera on the home network). The SDK's default
    driver also refuses to start on non-en_US Windows (e.g. en_GB) because it
    parses netsh output, so we replace it with this no-op.
    """

    def __init__(self, interface: str | None = None, password: str | None = None) -> None:
        super().__init__(interface, password)
        self._interface = "none"

    async def connect(self, ssid: str, password: str, timeout: float = 15) -> bool:
        raise RuntimeError("camrig does not join camera access points; use BLE or COHN")

    async def disconnect(self) -> bool:
        return True

    def current(self) -> tuple[str | None, SsidState]:
        return None, SsidState.DISCONNECTED

    def available_interfaces(self) -> list[str]:
        return ["none"]

    def power(self, power: bool) -> bool:
        return True

    @property
    def is_on(self) -> bool:
        return False


@contextlib.asynccontextmanager
async def _gopro(cam: dict, interface: WirelessGoPro.Interface) -> AsyncIterator[WirelessGoPro]:
    if interface == WirelessGoPro.Interface.BLE:
        # The SDK retries a missing camera for 6+ minutes (5 x 5 x 15 s); check
        # quickly first so a sleeping camera gives a clear message instead.
        from bleak import BleakScanner

        ident = str(cam["identifier"])
        device = await BleakScanner.find_device_by_filter(
            lambda d, _: bool(d.name) and d.name.endswith(ident), timeout=10.0
        )
        if device is None:
            raise SystemExit(
                f"Camera '{cam['role']}' (GoPro {ident}) is not advertising over Bluetooth.\n"
                "Wake it (press the mode/power button) and make sure Wireless Connections is on."
            )
    gopro = WirelessGoPro(
        target=str(cam["identifier"]),
        interfaces={interface},
        cohn_db=COHN_DB,
        wifi_adapter=NoHostWifi,
    )
    if cam.get("transport") != "cohn":
        # Cameras before the HERO12 never report a COHN status, and the SDK
        # waits 30 s for one on every open attempt. Skip the wait.
        async def _no_cohn() -> None:
            return None

        gopro.cohn.wait_until_ready = _no_cohn  # type: ignore[method-assign]
    await gopro.open(timeout=10, retries=2)
    try:
        yield gopro
    finally:
        await gopro.close()


def ble_gopro(cam: dict) -> contextlib.AbstractAsyncContextManager[WirelessGoPro]:
    return _gopro(cam, WirelessGoPro.Interface.BLE)


def cohn_gopro(cam: dict) -> contextlib.AbstractAsyncContextManager[WirelessGoPro]:
    return _gopro(cam, WirelessGoPro.Interface.COHN)


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "DESCRIPTOR"):  # protobuf message
        return MessageToDict(value, preserving_proto_field_name=True)
    if hasattr(value, "model_dump"):  # pydantic model
        return _jsonable(value.model_dump())
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


async def find_preset(gopro: WirelessGoPro, name: str) -> tuple[int | None, list[str]]:
    """Return (preset_id, descriptions of all presets) for a preset name.

    Matches the free-text name (HERO12+), or the built-in title for cameras that
    only offer a fixed list of names (HERO11: "Custom", "Standard", ...).
    """
    resp = await gopro.ble_command.get_preset_status()
    if not resp.ok:
        return None, []
    found: int | None = None
    listing: list[str] = []
    # The SDK returns a dict proxy of the proto; fields at default values are omitted.
    for group in resp.data.get("preset_group_array", []):
        for p in group.get("preset_array", []):
            custom = (p.get("custom_name") or "").strip()
            label = custom or str(p.get("title_id", "?"))
            listing.append(f"  id={p.get('id', 0):<10} group={group.get('id', '?')!s:<26} {label}")
            title = str(p.get("title_id", "")).rsplit("PRESET_TITLE_", 1)[-1].replace("_", " ")
            want = name.strip().lower().replace("_", " ") if name else ""
            if want and (custom.lower() == want or (not custom and found is None and title.lower() == want)):
                found = p.get("id", 0)
    return found, listing


async def ensure_pro(gopro: WirelessGoPro) -> bool:
    current = (await gopro.ble_setting.control_mode.get_value()).data
    if current == S.ControlMode.PRO:
        return True
    resp = await gopro.ble_setting.control_mode.set(S.ControlMode.PRO)
    print(f"  Controls: {getattr(current, 'name', current)} -> PRO: {'ok' if resp.ok else resp.status}")
    return resp.ok


async def load_named_preset(gopro: WirelessGoPro, cam: dict) -> bool:
    name = cam.get("preset")
    if not name:
        print("  (no preset named in cameras.yaml — using the current preset)")
        return True
    preset_id, listing = await find_preset(gopro, name)
    if preset_id is None:
        print(f"  ! Custom preset '{name}' not found on camera. Presets available:")
        print("\n".join(listing) or "  (none reported)")
        print("  Create it on the touchscreen (see README.md) and re-run.")
        return False
    resp = await gopro.ble_command.load_preset(preset=preset_id)
    print(f"  Loaded preset '{name}' (id {preset_id}): {'ok' if resp.ok else resp.status}")
    return resp.ok


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

async def cmd_scan(_: argparse.Namespace) -> int:
    from bleak import BleakScanner

    print("Scanning for GoPros over BLE (10 s)... make sure each camera is on and")
    print("in pairing mode (Preferences > Wireless Connections > Connect Device > GoPro Quik).")
    devices = await BleakScanner.discover(timeout=10.0)
    found = [d for d in devices if d.name and d.name.startswith("GoPro ")]
    if not found:
        print("No GoPros found.")
        return 1
    for d in found:
        print(f"  {d.name:<16} identifier: {d.name.split()[-1]}   address: {d.address}")
    return 0


async def cmd_info(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    async with ble_gopro(cam) as gopro:
        hw = (await gopro.ble_command.get_hardware_info()).data
        api = (await gopro.ble_command.get_open_gopro_api_version()).data
        batt = (await gopro.ble_status.internal_battery_percentage.get_value()).data
        sd = (await gopro.ble_status.sd_card_remaining.get_value()).data
        vid = (await gopro.ble_status.remaining_video_time.get_value()).data
        print(f"Camera '{cam['role']}'")
        print(f"  Model:          {hw.model_name} (#{hw.model_number})")
        print(f"  Firmware:       {hw.firmware_version}")
        print(f"  Serial:         {hw.serial_number}")
        print(f"  Open GoPro API: {api}")
        print(f"  Battery:        {batt} %")
        print(f"  SD remaining:   {sd} kB  (~{vid} s of video at current settings)")
        if cam.get("model") and cam["model"].lower() not in hw.model_name.lower():
            print(f"  ! cameras.yaml expects '{cam['model']}' — check the identifier.")
    return 0


async def cmd_configure(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    async with ble_gopro(cam) as gopro:
        print(f"Configuring camera '{cam['role']}' for LED validation capture")

        resp = await gopro.ble_command.set_date_time(date_time=datetime.datetime.now())
        print(f"  Clock set to PC time: {'ok' if resp.ok else resp.status}")

        # Custom presets and Protune only exist in Pro controls mode.
        if not await ensure_pro(gopro):
            return 1
        if not await load_named_preset(gopro, cam):
            return 1

        # Two passes: some settings are only accepted once others are in place.
        pending = list(PROFILE)
        for _ in range(2):
            failed = []
            for attr, value in pending:
                facade = getattr(gopro.ble_setting, attr)
                r = await facade.set(value)
                if not r.ok:
                    failed.append((attr, value))
            pending = failed
            if not pending:
                break

        # Read back and verify everything. Reading straight after a burst of
        # writes returns stale/mismatched values, so let the camera settle.
        await asyncio.sleep(2.0)
        print("\n  Setting                   Wanted              Actual")
        bad_critical = False
        for attr, value in PROFILE:
            facade = getattr(gopro.ble_setting, attr)
            r = await facade.get_value()
            # Unsupported settings come back as the whole settings dict.
            actual = r.data if r.ok and not isinstance(r.data, dict) else "(unsupported)"
            ok = r.ok and actual == value
            mark = "ok" if ok else ("!!" if attr in CRITICAL else "--")
            if not ok and attr in CRITICAL:
                bad_critical = True
            print(f"  {mark} {attr:<23} {getattr(value, 'name', value):<19} "
                  f"{getattr(actual, 'name', actual)}")

        print("\n  '--' = not supported/accepted on this model (usually harmless).")
        print("  Shutter / ISO / white balance / sharpness are NOT settable via the API —")
        print("  confirm them on the camera's Protune screen (README.md step 3).")
        if bad_critical:
            print("\n  !! A calibration-critical setting is wrong. Fix it on the camera before filming.")
            return 1
    return 0


async def cmd_presets(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    async with ble_gopro(cam) as gopro:
        if args.pro and not await ensure_pro(gopro):
            return 1
        mode = (await gopro.ble_setting.control_mode.get_value()).data
        print(f"Controls mode: {getattr(mode, 'name', mode)}")
        preset_id, listing = await find_preset(gopro, cam.get("preset") or "")
        print("\n".join(listing) or "  (none reported)")
        if cam.get("preset"):
            state = f"found (id {preset_id})" if preset_id is not None else "NOT found"
            print(f"Preset '{cam['preset']}': {state}")
    return 0


async def cmd_snapshot(args: argparse.Namespace) -> int:
    """Dump every setting, status and the preset table to JSON for later diffing."""
    cam = load_camera(args.camera)
    out_dir = HERE / "snapshots"
    out_dir.mkdir(exist_ok=True)
    async with ble_gopro(cam) as gopro:
        snap = {
            "role": cam["role"],
            "taken": datetime.datetime.now().isoformat(timespec="seconds"),
            "hardware": _jsonable((await gopro.ble_command.get_hardware_info()).data),
            "settings": _jsonable((await gopro.ble_command.get_camera_settings()).data),
            "statuses": _jsonable((await gopro.ble_command.get_camera_statuses()).data),
            # Preset setting arrays include Protune values (shutter, ISO, WB...)
            # by numeric setting ID — the only way to read them back.
            "presets": _jsonable((await gopro.ble_command.get_preset_status()).data),
        }
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"{cam['role']}_{stamp}.json"
    path.write_text(json.dumps(snap, indent=2))
    print(f"Wrote {path}")
    return 0


async def cmd_record(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    async with ble_gopro(cam) as gopro:
        if not await load_named_preset(gopro, cam):
            return 1
        print(f"Recording {args.seconds:.0f} s...")
        r = await gopro.ble_command.set_shutter(shutter=constants.Toggle.ENABLE)
        if not r.ok:
            print(f"  ! Start failed: {r.status}")
            return 1
        await asyncio.sleep(args.seconds)
        r = await gopro.ble_command.set_shutter(shutter=constants.Toggle.DISABLE)
        print(f"  Stop: {'ok' if r.ok else r.status}")
        # Informational only — the camera may still be finalising the file and
        # not answer this in time.
        try:
            last = await gopro.ble_command.get_last_captured_media()
            if last.ok:
                print(f"  Last media: {last.data.media.folder}/{last.data.media.file}")
        except Exception as exc:  # noqa: BLE001
            print(f"  (last-media query unavailable: {type(exc).__name__})")
    return 0


async def cmd_record_both(args: argparse.Namespace) -> int:
    """Start and stop every camera in cameras.yaml together over Bluetooth."""
    roles = list(yaml.safe_load(CAMERAS_YAML.read_text()).get("cameras", {}))
    cams = [load_camera(r) for r in roles]

    async def shutter(gopro: WirelessGoPro, toggle: constants.Toggle, t0: float) -> tuple[bool, float]:
        r = await gopro.ble_command.set_shutter(shutter=toggle)
        return r.ok, (time.perf_counter() - t0) * 1000.0

    async with contextlib.AsyncExitStack() as stack:
        gopros = []
        for cam in cams:  # one at a time: Windows BLE connects are unreliable in parallel
            gopro = await stack.enter_async_context(ble_gopro(cam))
            if not await load_named_preset(gopro, cam):
                return 1
            gopros.append(gopro)

        print(f"Recording {args.seconds:.0f} s on cameras {', '.join(roles)}...")
        t0 = time.perf_counter()
        started = await asyncio.gather(*(shutter(g, constants.Toggle.ENABLE, t0) for g in gopros))
        for role, (ok, ms) in zip(roles, started):
            print(f"  Start {role}: {'ok' if ok else 'FAILED'}  (acknowledged after {ms:.0f} ms)")
        await asyncio.sleep(args.seconds)
        t0 = time.perf_counter()
        stopped = await asyncio.gather(*(shutter(g, constants.Toggle.DISABLE, t0) for g in gopros))
        for role, (ok, ms) in zip(roles, stopped):
            print(f"  Stop  {role}: {'ok' if ok else 'FAILED'}  (acknowledged after {ms:.0f} ms)")
    ok = all(o for o, _ in started + stopped)
    print("The acknowledgement times bound the start offset only roughly; measure the\n"
          "real offset from the recordings (a flash or clap seen by both cameras).")
    return 0 if ok else 1


async def cmd_cohn_setup(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    password = os.environ.get("CAMRIG_WIFI_PASSWORD")
    if not password:
        raise SystemExit("Set the WiFi password in the CAMRIG_WIFI_PASSWORD environment variable.")
    async with ble_gopro(cam) as gopro:
        if await gopro.cohn.is_configured and not args.force:
            print("COHN already configured (use --force to re-provision).")
        else:
            print(f"Connecting camera to WiFi '{args.ssid}'...")
            res = await gopro.access_point.connect(args.ssid, password)
            if not is_successful(res):
                print(f"  ! WiFi connect failed: {res}")
                return 1
            print("Provisioning COHN (certificate + credentials)...")
            res = await gopro.cohn.configure(force_reprovision=True)
            if not is_successful(res):
                print(f"  ! COHN provisioning failed: {res}")
                return 1
        creds = gopro.cohn.credentials
        print(f"  Camera IP on home network: {creds.ip_address if creds else '?'}")

    print("Verifying HTTPS access over the home network...")
    async with cohn_gopro(cam) as gopro:
        ok = (await gopro.http_command.get_camera_state()).ok
        print(f"  COHN HTTP: {'ok' if ok else 'FAILED'}")
    return 0 if ok else 1


async def cmd_download(args: argparse.Namespace) -> int:
    cam = load_camera(args.camera)
    out_dir = Path(args.out) if args.out else HERE / "downloads" / cam["role"]
    out_dir.mkdir(parents=True, exist_ok=True)
    async with cohn_gopro(cam) as gopro:
        media = (await gopro.http_command.get_media_list()).data
        files = sorted(media.files, key=lambda f: f.filename)
        if args.latest:
            files = files[-args.latest:]
        for f in files:
            target = out_dir / Path(f.filename).name
            if target.exists():
                print(f"  skip {target.name} (exists)")
                continue
            print(f"  downloading {f.filename} -> {target}")
            await gopro.http_command.download_file(camera_file=f.filename, local_file=target)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-v", "--verbose", action="store_true", help="SDK debug logging")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("scan", help="Find GoPros advertising over BLE")
    for name, hlp in [("info", "Model, firmware, battery, SD space"),
                      ("configure", "Load preset and apply + verify the validation profile"),
                      ("snapshot", "Dump all settings/statuses/presets to JSON")]:
        sub.add_parser(name, help=hlp).add_argument("camera")

    p = sub.add_parser("presets", help="List presets and check the configured one exists")
    p.add_argument("camera")
    p.add_argument("--pro", action="store_true", help="Switch to Pro controls first")

    p = sub.add_parser("record", help="Test record start/stop over BLE")
    p.add_argument("camera")
    p.add_argument("--seconds", type=float, default=5.0)

    p = sub.add_parser("record-both", help="Start/stop all cameras together over BLE")
    p.add_argument("--seconds", type=float, default=5.0)

    p = sub.add_parser("cohn-setup", help="Join the camera to home WiFi (HERO12+)")
    p.add_argument("camera")
    p.add_argument("--ssid", required=True)
    p.add_argument("--force", action="store_true", help="Re-provision even if configured")

    p = sub.add_parser("download", help="Download media over COHN")
    p.add_argument("camera")
    p.add_argument("--latest", type=int, default=1, help="Newest N files (0 = all)")
    p.add_argument("--out", help="Output folder (default downloads/<camera>)")

    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)

    handler = {
        "scan": cmd_scan, "info": cmd_info, "configure": cmd_configure,
        "snapshot": cmd_snapshot, "presets": cmd_presets, "record": cmd_record,
        "record-both": cmd_record_both,
        "cohn-setup": cmd_cohn_setup, "download": cmd_download,
    }[args.cmd]
    return asyncio.run(handler(args))


if __name__ == "__main__":
    sys.exit(main())

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
import pandas as pd

if __package__ in (None, ""):
    # Allow running via ``python simulator/app.py`` by adding project root to PATH.
    _repo_root = str(Path(__file__).resolve().parents[1])
    sys.path.append(_repo_root)
    # common/ and tools/ live under locate/
    _locate_dir = str(Path(__file__).resolve().parents[1] / "locate")
    if _locate_dir not in sys.path:
        sys.path.append(_locate_dir)

# PostProcPh4 lives in locate/tools/ — make it importable regardless of how the simulator is launched.
_tools_dir = str(Path(__file__).resolve().parents[1] / "locate" / "tools")
if _tools_dir not in sys.path:
    sys.path.append(_tools_dir)

from common.config_loader import load_config as load_global_config, add_common_arguments  # noqa: E402
from common.video_select import choose_videos  # noqa: E402
from common.camera import CameraPose, load_camera_pose  # noqa: E402
from patterns import AnimationRegistry  # noqa: E402
from simulator.artnet import ArtNetSender  # noqa: E402

# Default parameter values
DEFAULT_RATE_HZ = 1.0
DEFAULT_FALL_SPEED_MM_S = 750.0
DEFAULT_TAIL_LENGTH_MM = 300.0
DEFAULT_RAIN_INTENSITY = 1.0


def parse_args() -> argparse.Namespace:
    config = load_global_config()
    parser = argparse.ArgumentParser(description="LED animation simulator")
    add_common_arguments(parser, config)
    intermediate_default = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir_default = config.get("post_processing.output_subdir", "output")
    output_filename_default = config.get("post_processing.output_filename", "led_positions.csv")
    rate_hz_default = config.get("simulator.rate_hz", 1.0)
    fall_speed_default = config.get("simulator.rain.fall_speed_mm_s", 750.0)
    tail_length_default = config.get("simulator.rain.tail_length_mm", 300.0)
    rain_intensity_default = config.get("simulator.rain.intensity", 1.0)
    default_animation = config.get("simulator.default_animation", "simple_flash")
    fov_default = config.get("post_processing.phase2.fov_deg", 60.0)
    target_height_default = config.get("post_processing.phase2.target_height_mm", 1200.0)
    parser.add_argument(
        "--intermediate-dir",
        type=Path,
        help=f"Directory containing phase 1 CSV files (default: <project>/{intermediate_default})",
    )
    parser.add_argument(
        "--output-file",
        type=Path,
        help=f"Triangulated LED positions file (default: <project>/{output_subdir_default}/{output_filename_default})",
    )
    parser.add_argument(
        "--animation",
        default=default_animation,
        help=f"Animation plugin to use (default: {default_animation})",
    )
    parser.add_argument(
        "--list-animations",
        action="store_true",
        help="List available animations and exit",
    )
    parser.add_argument(
        "--rate-hz",
        type=float,
        default=rate_hz_default,
        help=f"Flash rate for the simple flash animation (Hz, default: {rate_hz_default})",
    )
    parser.add_argument(
        "--fall-speed-mm-s",
        type=float,
        default=fall_speed_default,
        help=f"Rain animation drop speed (mm/s, default: {fall_speed_default})",
    )
    parser.add_argument(
        "--tail-length-mm",
        type=float,
        default=tail_length_default,
        help=f"Rain animation tail length (mm, default: {tail_length_default})",
    )
    parser.add_argument(
        "--rain-intensity",
        type=float,
        default=rain_intensity_default,
        help=f"Rain animation peak brightness (0-1, default: {rain_intensity_default})",
    )
    parser.add_argument(
        "--target-height-mm",
        type=float,
        default=target_height_default,
        help=f"Look-at height used when computing camera pose (default: {target_height_default})",
    )
    parser.add_argument(
        "--fov-deg",
        type=float,
        default=fov_default,
        help=f"Horizontal field of view assumed for the camera (default: {fov_default})",
    )
    parser.add_argument(
        "--display-height",
        type=int,
        default=900,
        help="Height in pixels of the display window (default: 900). "
             "The frame is scaled to this height before rendering UI text, "
             "so text size is independent of the source video resolution.",
    )
    parser.add_argument(
        "--artnet-ip",
        default=None,
        metavar="IP",
        help="IP address of the Art-Net target (Teensy). When set, each animation "
             "frame is also sent as Art-Net DMX packets in addition to being displayed.",
    )
    parser.add_argument(
        "--strip-counts",
        default=None,
        metavar="N,N,N,N",
        help="Comma-separated LED count for each of the 4 strips (e.g. 250,250,250,211). "
             "Required when --artnet-ip is used.",
    )
    return parser.parse_args()


def load_session_config(path: Path) -> list[dict]:
    try:
        with path.open("r", encoding="utf-8") as handle:
            config = json.load(handle)
    except OSError as exc:
        raise SystemExit(f"Failed to read {path}: {exc}")
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid JSON in {path}: {exc}")
    if not isinstance(config, dict) or "videos" not in config:
        raise SystemExit("Configuration must contain a 'videos' key")
    videos = config["videos"]
    if not isinstance(videos, list):
        raise SystemExit("'videos' must be a list")
    if not videos:
        raise SystemExit("Configuration contains no videos")
    return videos


def determine_files(
    project_dir: Path,
    session: dict,
    *,
    intermediate_override: Optional[Path],
    output_override: Optional[Path],
    intermediate_subdir: str = "intermediate",
    output_subdir: str = "output",
    output_filename: str = "led_positions.csv",
) -> tuple[Path, Path]:
    filename = session.get("filename")
    if not isinstance(filename, str):
        raise SystemExit("Session is missing a 'filename' entry")

    if intermediate_override:
        candidate = intermediate_override
        if not candidate.is_absolute():
            candidate = project_dir / candidate
        if candidate.suffix.lower() == ".csv":
            intermediate_csv = candidate
        else:
            intermediate_csv = candidate / (Path(filename).stem + ".csv")
    else:
        intermediate_dir = project_dir / intermediate_subdir
        intermediate_csv = intermediate_dir / (Path(filename).stem + ".csv")

    if output_override:
        candidate = output_override
        if not candidate.is_absolute():
            candidate = project_dir / candidate
        led_output = candidate if candidate.suffix else candidate / output_filename
    else:
        led_output = project_dir / output_subdir / output_filename
    return intermediate_csv, led_output


def find_dark_frame(csv_path: Path) -> int:
    try:
        df = pd.read_csv(csv_path)
    except OSError as exc:
        raise SystemExit(f"Failed to read {csv_path}: {exc}")

    if "frame_index" not in df.columns:
        raise SystemExit(f"CSV {csv_path} is missing required 'frame_index' column")

    # Sequential method format: nonzeros + is_sync
    if "nonzeros" in df.columns and "is_sync" in df.columns:
        mask = (df["nonzeros"] == 0) & (~df["is_sync"].astype(bool))
        row = df.loc[mask].head(1)
        if not row.empty:
            return int(row.iloc[0]["frame_index"])

    # Parallel method format: bright_pixels + step_index
    # Find a frame where LEDs are off: minimum bright_pixels, preferring pre-sync frames
    elif "bright_pixels" in df.columns:
        # Pre-sync frames (cycle_index == -1) are before any pattern starts — low but not zero
        # Look for frames with minimum bright_pixels across the whole recording
        min_bright = df["bright_pixels"].min()
        threshold = max(min_bright * 2, min_bright + 100)
        dark = df[df["bright_pixels"] <= threshold]
        if not dark.empty:
            return int(dark.iloc[0]["frame_index"])

    print("Warning: no LED-off frame found; using first frame from CSV")
    return int(df.iloc[0]["frame_index"])


def extract_frame(video_path: Path, frame_index: int) -> np.ndarray:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise SystemExit(f"Unable to open video: {video_path}")

    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
    ok, frame = cap.read()
    if not ok:
        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
        ok, frame = cap.read()
        if not ok:
            cap.release()
            raise SystemExit("Failed to capture preview frame")
        print("Warning: unable to read requested frame; using frame 0 instead")
    cap.release()
    return frame


def load_led_positions(path: Path) -> np.ndarray:
    """Load 3D LED positions from CSV file.
    
    Returns:
        numpy array of shape (N, 3) where each row is [x_mm, y_mm, z_mm]
        - x_mm: horizontal X coordinate (mm)
        - y_mm: horizontal Y coordinate (mm)
        - z_mm: vertical height (mm, Z-up coordinate system)
    """
    try:
        df = pd.read_csv(path)
    except OSError as exc:
        raise SystemExit(f"Failed to read LED positions from {path}: {exc}")
    required = {"x_mm", "y_mm", "z_mm"}
    if not required.issubset(df.columns):
        missing = ", ".join(sorted(required - set(df.columns)))
        raise SystemExit(f"LED positions file missing columns: {missing}")
    return df[["x_mm", "y_mm", "z_mm"]].to_numpy(dtype=float)


def project_leds(positions: np.ndarray, pose: CameraPose) -> np.ndarray:
    """Project 3D LED positions onto 2D camera image plane.
    
    Args:
        positions: numpy array of shape (N, 3) with [x_mm, y_mm, z_mm] per LED
                   x_mm, y_mm: horizontal coordinates
                   z_mm: vertical height (Z-up)
        pose: Camera pose with position, rotation, and intrinsics
    
    Returns:
        numpy array of shape (N, 2) with [pixel_x, pixel_y] per LED
    """
    projected = np.full((len(positions), 2), np.nan, dtype=float)
    rotation_inv = pose.rotation.T
    
    for idx, world_pos in enumerate(positions):
        # world_pos is [x_mm, y_mm, z_mm] from led_positions.csv
        x_world, y_world, z_world = world_pos
        
        # Transform from world coordinates to camera coordinates
        cam_vec = rotation_inv @ (world_pos - pose.position)
        cam_x, cam_y, cam_z = cam_vec
        
        # Skip LEDs behind the camera
        if cam_z <= 1e-6:
            continue
        
        # Project onto image plane
        u = cam_x / cam_z
        v = cam_y / cam_z
        
        # Convert to pixel coordinates
        pixel_x = pose.fx * u + pose.cx
        pixel_y = pose.cy + pose.fy * v
        
        projected[idx] = (pixel_x, pixel_y)
    
    return projected


def render_leds(
    frame: np.ndarray,
    pixels: np.ndarray,
    intensities: np.ndarray,
    *,
    colors: np.ndarray | None = None,
    color=(0, 255, 255),
    radius: int = 4,
) -> np.ndarray:
    """Render LEDs with colors.
    
    Args:
        frame: Background video frame
        pixels: LED pixel positions (x, y)
        intensities: LED intensities for grayscale OR per-channel intensities if colors provided
        colors: Optional per-LED RGB colors (n_leds, 3) in range [0, 1]
        color: Default color if colors not provided
        radius: LED circle radius
    """
    overlay = frame.copy()
    for i, ((x, y), intensity) in enumerate(zip(pixels, intensities)):
        if not np.isfinite(x) or not np.isfinite(y):
            continue
        if intensity <= 0.0:
            continue
        px = int(round(x))
        py = int(round(y))
        if px < 0 or py < 0 or px >= frame.shape[1] or py >= frame.shape[0]:
            continue
        
        # Get per-LED color if available, otherwise use default
        if colors is not None:
            led_color = colors[i] * 255  # Scale [0,1] to [0,255]
            # Convert RGB to BGR for OpenCV
            led_color = (led_color[2], led_color[1], led_color[0])
        else:
            led_color = color
        
        # Keep full brightness - LEDs should pop!
        value = max(0.0, min(1.0, float(intensity)))
        tint = (
            int(round(led_color[0] * value)),
            int(round(led_color[1] * value)),
            int(round(led_color[2] * value)),
        )

        # Single solid filled circle — no glow/border
        cv2.circle(overlay, (px, py), radius, tint, thickness=-1)
        
    # Maximum LED brightness - nearly no background
    blended = cv2.addWeighted(frame, 0.02, overlay, 0.98, 0)
    return blended


def main() -> int:
    args = parse_args()
    config = load_global_config()

    if args.list_animations:
        print("Available animations:")
        for name in AnimationRegistry.names():
            print(f"  - {name}")
        return 0

    # Load configuration defaults
    intermediate_subdir = config.get("post_processing.intermediate_subdir", "intermediate")
    output_subdir = config.get("post_processing.output_subdir", "output")
    output_filename = config.get("post_processing.output_filename", "led_positions.csv")

    project_dir = args.projects_root / args.project
    config_path = project_dir / "config.json"
    if not config_path.exists():
        print(f"Configuration not found at {config_path}")
        return 1

    sessions = load_session_config(config_path)
    indices = choose_videos(
        sessions,
        args.video,
        allow_multiple=False,
        prompt="Enter session number for simulation: ",
    )
    session_idx = indices[0]
    session = sessions[session_idx]

    try:
        intermediate_csv, led_output_path = determine_files(
            project_dir,
            session,
            intermediate_override=args.intermediate_dir,
            output_override=args.output_file,
            intermediate_subdir=intermediate_subdir,
            output_subdir=output_subdir,
            output_filename=output_filename,
        )
    except SystemExit as exc:
        print(exc)
        return 1

    if not intermediate_csv.exists():
        print(f"Intermediate data not found at {intermediate_csv}")
        return 1

    # Check for led_positions.csv in simulator folder first
    simulator_led_path = Path(__file__).parent / "led_positions.csv"
    if simulator_led_path.exists():
        led_output_path = simulator_led_path
        print(f"Using LED positions from simulator folder: {simulator_led_path}")
    elif not led_output_path.exists():
        print(f"LED position file not found at {led_output_path}")
        print(f"Tip: You can copy led_positions.csv to the simulator folder ({simulator_led_path.parent})")
        return 1

    video_filename = session.get("filename")
    if not isinstance(video_filename, str):
        print("Session missing filename entry")
        return 1

    video_path = project_dir / video_filename
    if not video_path.exists():
        print(f"Video file not found: {video_path}")
        return 1

    frame_index = find_dark_frame(intermediate_csv)
    frame = extract_frame(video_path, frame_index)

    led_positions = load_led_positions(led_output_path)
    if led_positions.size == 0:
        print("LED position file contains no points")
        return 1

    try:
        pose = load_camera_pose(
            session,
            project_dir,
            args.target_height_mm,
            args.fov_deg,
        )
    except ValueError as exc:
        print(f"Failed to load camera pose: {exc}")
        return 1

    pixels = project_leds(led_positions, pose)

    # Compute source→display scale so LED dot size stays consistent at display resolution.
    # Target ~3px radius at display height; scale up the source-frame radius accordingly.
    _frame_h = frame.shape[0]
    _display_scale = args.display_height / _frame_h if _frame_h > 0 else 1.0
    _led_radius = max(2, int(round(3.0 / _display_scale)))

    direction_sign = 1.0
    valid_rows = np.isfinite(pixels[:, 1])
    if np.count_nonzero(valid_rows) >= 2:
        z_sample = led_positions[valid_rows, 2]
        y_sample = pixels[valid_rows, 1]
        if np.std(z_sample) > 1e-6 and np.std(y_sample) > 1e-6:
            corr_matrix = np.corrcoef(z_sample, y_sample)
            corr = corr_matrix[0, 1] if corr_matrix.size >= 4 else 0.0
            if np.isnan(corr):
                corr = 0.0
            direction_sign = 1.0 if corr >= 0 else -1.0
    if direction_sign < 0:
        print("Detected inverted Z orientation; rain animation direction flipped")

    # --- Art-Net setup ---
    artnet: ArtNetSender | None = None
    artnet_strip_counts: list[int] = []
    if args.artnet_ip:
        raw_counts = args.strip_counts
        if raw_counts is None:
            # Try to load strip counts from project directory
            import json as _json
            sc_path = project_dir / "strip_led_counts.json"
            if sc_path.exists():
                try:
                    artnet_strip_counts = _json.loads(sc_path.read_text())
                    print(f"Loaded strip counts from {sc_path}: {artnet_strip_counts}")
                except Exception:
                    pass
            if not artnet_strip_counts:
                n = len(led_positions)
                per = n // 4
                rem = n % 4
                artnet_strip_counts = [per + (1 if i < rem else 0) for i in range(4)]
                print(f"Inferred strip counts from LED count ({n}): {artnet_strip_counts}")
        else:
            try:
                artnet_strip_counts = [int(x.strip()) for x in raw_counts.split(",")]
            except ValueError:
                print(f"Invalid --strip-counts value: {raw_counts!r}")
                return 1
            if len(artnet_strip_counts) != 4:
                print("--strip-counts must have exactly 4 comma-separated values")
                return 1
        artnet = ArtNetSender(args.artnet_ip)
        print(f"Art-Net output enabled → {args.artnet_ip}  strip counts: {artnet_strip_counts}")

    animation_names = list(AnimationRegistry.names())
    if not animation_names:
        print("No animations registered; cannot continue")
        return 1
    if args.animation not in animation_names:
        available = ", ".join(animation_names)
        print(f"Unknown animation '{args.animation}'. Available: {available}")
        return 1

    current_index = animation_names.index(args.animation)

    param_values: dict[str, float] = {
        "rate_hz": args.rate_hz,
        "fall_speed_mm_s": args.fall_speed_mm_s,
        "tail_length_mm": args.tail_length_mm,
        "rain_intensity": args.rain_intensity,
    }
    param_defaults: dict[str, float] = {
        "rate_hz": DEFAULT_RATE_HZ,
        "fall_speed_mm_s": DEFAULT_FALL_SPEED_MM_S,
        "tail_length_mm": DEFAULT_TAIL_LENGTH_MM,
        "rain_intensity": DEFAULT_RAIN_INTENSITY,
    }
    param_flags: dict[str, str] = {
        "rate_hz": "--rate-hz",
        "fall_speed_mm_s": "--fall-speed-mm-s",
        "tail_length_mm": "--tail-length-mm",
        "rain_intensity": "--rain-intensity",
    }
    warned_unused: set[str] = set()

    animation_extras: dict[str, dict[str, float]] = {
        "rain_fall": {"direction_sign": direction_sign},
    }

    def format_param(name: str, value: float) -> str:
        value = float(value)
        if name.endswith("_mm") or name.endswith("_mm_s"):
            return f"{value:.0f}"
        if abs(value) >= 10.0:
            return f"{value:.1f}"
        return f"{value:.2f}"

    def instantiate_animation(name: str, *, warn: bool):
        cls = AnimationRegistry.get(name)
        if cls is None:
            raise ValueError(f"Animation '{name}' is not registered")
        available = cls.metadata.parameters.keys()
        kwargs = {param: param_values[param] for param in available if param in param_values}
        extra_kwargs = animation_extras.get(name)
        if extra_kwargs:
            kwargs.update(extra_kwargs)
        if warn:
            for param, value in param_values.items():
                if param in available:
                    continue
                default = param_defaults.get(param)
                if default is None or abs(value - default) < 1e-9:
                    continue
                if param in warned_unused:
                    continue
                flag = param_flags.get(param, param)
                print(f"Warning: animation '{name}' does not use {flag}; option ignored")
                warned_unused.add(param)
        try:
            return cls(led_positions, **kwargs)
        except Exception as exc:  # pragma: no cover - defensive
            raise RuntimeError(f"Failed to initialize animation '{name}': {exc}") from exc

    try:
        animation = instantiate_animation(animation_names[current_index], warn=True)
    except (ValueError, RuntimeError) as exc:
        print(exc)
        return 1

    window_name = "LED Simulator"
    cv2.namedWindow(window_name, cv2.WINDOW_NORMAL)
    elapsed = 0.0
    last_time = time.perf_counter()

    while True:
        now = time.perf_counter()
        dt = now - last_time
        last_time = now
        elapsed += dt
        output = animation.update(elapsed, dt)
        
        # Check if output is RGB (2D array) or grayscale (1D array)
        if output.ndim == 2 and output.shape[1] == 3:
            # RGB output: extract colors and compute intensity
            colors = output
            intensities = np.max(colors, axis=1)  # Max channel as intensity
            frame_out = render_leds(frame, pixels, intensities, colors=colors, radius=_led_radius)
        else:
            # Grayscale output (backward compatibility)
            intensities = output
            colors = None
            frame_out = render_leds(frame, pixels, intensities, radius=_led_radius)

        # --- Send Art-Net frame ---
        if artnet is not None:
            rgb_out = colors if colors is not None else np.stack([intensities, intensities, intensities], axis=1)
            try:
                artnet.send_frame(artnet_strip_counts, rgb_out)
            except OSError as _artnet_err:
                print(f"Art-Net send error: {_artnet_err}")

        # --- Scale frame to display height so UI text is readable ---
        src_h, src_w = frame_out.shape[:2]
        if src_h != args.display_height:
            scale = args.display_height / src_h
            disp_w = max(1, int(round(src_w * scale)))
            frame_out = cv2.resize(frame_out, (disp_w, args.display_height),
                                   interpolation=cv2.INTER_AREA)

        current_name = animation_names[current_index]
        anim_count = len(animation_names)
        anim_idx_display = f"{current_index + 1}/{anim_count}"

        def put_text_outlined(img, text, pos, scale, fg=(255, 255, 255), thickness=1):
            """Draw text with a dark outline so it's readable on any background."""
            x, y = pos
            cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                        scale, (0, 0, 0), thickness + 2, lineType=cv2.LINE_AA)
            cv2.putText(img, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX,
                        scale, fg, thickness, lineType=cv2.LINE_AA)

        info = f"Session {session_idx + 1}  |  Animation [{anim_idx_display}]: {current_name}"
        put_text_outlined(frame_out, info, (10, 26), 0.65, thickness=1)

        controls = "[/] cycle animation   Space pause/resume   Q quit  (keyboard only)"
        put_text_outlined(frame_out, controls, (10, 50), 0.45, fg=(200, 200, 200))
        param_parts = []
        for param in animation.metadata.parameters.keys():
            value = param_values.get(param)
            if value is None:
                continue
            param_parts.append(f"{param}={format_param(param, value)}")
        if param_parts:
            params_line = "Params: " + ", ".join(param_parts)
            put_text_outlined(frame_out, params_line, (10, 72), 0.5)
        cv2.imshow(window_name, frame_out)
        key = cv2.waitKey(30)
        if key in (ord("q"), ord("Q"), 27):
            break
        if key in (ord(" "),):
            while True:
                key2 = cv2.waitKey(50)
                if key2 < 0:
                    continue
                if key2 in (ord("q"), ord("Q"), 27):
                    cv2.destroyWindow(window_name)
                    return 0
                if key2 in (ord(" "),):
                    last_time = time.perf_counter()
                    break
        elif key == ord("]"):
            new_index = (current_index + 1) % len(animation_names)
            try:
                animation = instantiate_animation(animation_names[new_index], warn=False)
            except (ValueError, RuntimeError) as exc:
                print(exc)
                continue
            current_index = new_index
            elapsed = 0.0
            last_time = time.perf_counter()
            print(f"Switched to animation '{animation_names[current_index]}'")
        elif key == ord("["):
            new_index = (current_index - 1) % len(animation_names)
            try:
                animation = instantiate_animation(animation_names[new_index], warn=False)
            except (ValueError, RuntimeError) as exc:
                print(exc)
                continue
            current_index = new_index
            elapsed = 0.0
            last_time = time.perf_counter()
            print(f"Switched to animation '{animation_names[current_index]}'")

    cv2.destroyWindow(window_name)
    if artnet is not None:
        try:
            artnet.send_all_black(artnet_strip_counts)
        except OSError:
            pass
        artnet.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Utility module for detecting sync frames (all LEDs lit) in videos."""

from pathlib import Path
from typing import Optional

import cv2
import numpy as np

# Minimum pixel area for a connected component to count as an LED
SYNC_COMPONENT_MIN_PIXELS = 10

# Default maximum time to search for sync frame (seconds)
MAX_SEARCH_SECONDS = 20.0


def parse_time_to_seconds(time_str: Optional[str]) -> float:
    """Parse time string in MM:SS format to seconds."""
    if not time_str:
        return 0.0
    parts = time_str.split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format (expected MM:SS): {time_str}")
    minutes, seconds = parts
    return int(minutes) * 60 + float(seconds)


def count_active_components(frame: np.ndarray, threshold: int = 200) -> int:
    """Count the number of bright LED components in a frame.
    
    Args:
        frame: BGR video frame
        threshold: Brightness threshold for detecting LEDs (0-255)
    
    Returns:
        Number of bright components detected
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    _, thresh = cv2.threshold(blurred, threshold, 255, cv2.THRESH_BINARY)
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(thresh)
    if num_labels <= 1:
        return 0
    component_areas = stats[1:, cv2.CC_STAT_AREA]
    return int(np.sum(component_areas >= SYNC_COMPONENT_MIN_PIXELS))


def find_sync_frame(
    video_path: Path,
    video: dict,
    sync_target: int,
    max_search_seconds: float = MAX_SEARCH_SECONDS,
    start_offset_seconds: float = 0.0,
) -> tuple[Optional[np.ndarray], float]:
    """Find a frame with all LEDs lit (sync frame) near the specified time.
    
    Args:
        video_path: Path to video file
        video: video dict containing frame_rate, mask_time/start_time
        sync_target: Minimum number of bright components to consider a sync frame
        max_search_seconds: Maximum time to search for sync frame
        start_offset_seconds: Additional offset from video start time
    
    Returns:
        Tuple of (frame, timestamp_seconds) or (None, 0.0) if not found
    """
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        print(f"Unable to open video: {video_path}")
        return None, 0.0

    frame_rate = float(video.get("frame_rate") or cap.get(cv2.CAP_PROP_FPS) or 30.0)
    if frame_rate <= 0:
        frame_rate = 30.0

    # Determine starting position from video config
    start_seconds = 0.0
    for key in ("mask_time", "start_time"):
        try:
            start_seconds = parse_time_to_seconds(video.get(key))
            if start_seconds:
                break
        except ValueError:
            print(f"Warning: invalid time format for {key}; ignoring")

    start_seconds += start_offset_seconds

    if start_seconds > 0:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(start_seconds * frame_rate))

    best_frame: Optional[np.ndarray] = None
    best_components = -1
    best_frame_index = 0
    frames_examined = 0
    max_frames = int(max_search_seconds * frame_rate)
    start_frame_index = int(start_seconds * frame_rate)

    while frames_examined < max_frames:
        ret, frame = cap.read()
        if not ret:
            break
        
        current_frame_index = start_frame_index + frames_examined
        frames_examined += 1

        components = count_active_components(frame)
        if components > best_components:
            best_components = components
            best_frame = frame.copy()
            best_frame_index = current_frame_index

        # If we found a good sync frame, use it
        if components >= sync_target:
            break

    cap.release()

    if best_frame is None:
        print("Failed to find sync frame")
        return None, 0.0
    
    best_time_seconds = best_frame_index / frame_rate if frame_rate > 0 else 0.0
    print(f"Found sync frame with {max(best_components, 0)} bright components at {best_time_seconds:.2f}s")
    return best_frame, best_time_seconds


def extract_sync_events(
    df,
    frame_rate: float,
    min_pulse_duration: float = 0.15,
    min_gap_duration: float = 0.15,
) -> list:
    """Extract sync events from a dataframe with duration and gap validation.
    
    Args:
        df: DataFrame with columns including is_sync, frame_index, time, nonzeros
        frame_rate: Video frame rate (fps)
        min_pulse_duration: Minimum duration for a valid sync pulse (seconds)
        min_gap_duration: Minimum gap between sync pulses (seconds)
    
    Returns:
        List of dictionaries with sync event information:
        {
            'start_idx': int,
            'end_idx': int, 
            'start_frame': int,
            'end_frame': int,
            'start_time': float,
            'end_time': float,
            'duration': float,
            'peak_nonzeros': float
        }
    """
    if "is_sync" not in df.columns:
        return []

    sync_flags = df["is_sync"].astype(bool).to_numpy()
    if "frame_index" in df.columns:
        frames = df["frame_index"].astype(int).to_numpy()
    else:
        frames = list(range(len(df)))
    
    if "time" in df.columns:
        times = df["time"].to_numpy(dtype=float)
    else:
        times = [i / frame_rate for i in range(len(df))]
    
    nonzeros = df.get("nonzeros", [0.0] * len(df)).to_numpy(dtype=float)

    # Convert durations to frame counts
    min_pulse_frames = int(min_pulse_duration * frame_rate)
    min_gap_frames = int(min_gap_duration * frame_rate)

    events = []
    active = False
    start_idx = 0
    peak_value = 0.0
    
    for idx, is_sync in enumerate(sync_flags):
        if is_sync:
            if not active:
                active = True
                start_idx = idx
                peak_value = float(nonzeros[idx])
            else:
                peak_value = max(peak_value, float(nonzeros[idx]))
        elif active:
            end_idx = idx
            end_frame = frames[idx - 1]
            
            # Validate pulse duration
            pulse_frames = end_frame - frames[start_idx] + 1
            if pulse_frames >= min_pulse_frames:
                events.append({
                    'start_idx': start_idx,
                    'end_idx': end_idx,
                    'start_frame': int(frames[start_idx]),
                    'end_frame': int(end_frame),
                    'start_time': float(times[start_idx]),
                    'end_time': float(times[idx - 1]),
                    'duration': float(times[idx - 1] - times[start_idx]),
                    'peak_nonzeros': float(peak_value),
                })
            
            active = False
    
    # Handle case where CSV ends during a sync
    if active:
        end_idx = len(df)
        end_frame = frames[-1]
        pulse_frames = end_frame - frames[start_idx] + 1
        
        if pulse_frames >= min_pulse_frames:
            events.append({
                'start_idx': start_idx,
                'end_idx': end_idx,
                'start_frame': int(frames[start_idx]),
                'end_frame': int(end_frame),
                'start_time': float(times[start_idx]),
                'end_time': float(times[-1]),
                'duration': float(times[-1] - times[start_idx]),
                'peak_nonzeros': float(peak_value),
            })
    
    # Filter events by gap duration
    if len(events) <= 1:
        return events
    
    filtered_events = [events[0]]
    for i in range(1, len(events)):
        gap_frames = events[i]['start_frame'] - filtered_events[-1]['end_frame']
        if gap_frames >= min_gap_frames:
            filtered_events.append(events[i])
    
    return filtered_events


def find_triple_sync_sequences(
    events: list,
    frame_rate: float,
    max_gap_seconds: float = 0.30,
) -> list:
    """Find triple-sync markers (3 consecutive sync events with small gaps).
    
    Args:
        events: List of sync event dictionaries from extract_sync_events
        frame_rate: Video frame rate (fps)
        max_gap_seconds: Maximum time gap in seconds between consecutive syncs
    
    Returns:
        List of tuples containing indices of the three syncs in each triple
    """
    threshold_frames = int(max_gap_seconds * frame_rate)
    
    if threshold_frames <= 0:
        threshold_frames = 1
    
    triples = []
    
    i = 0
    while i + 2 < len(events):
        # Check gaps between sync events (end of one to start of next)
        gap1 = events[i + 1]['start_frame'] - events[i]['end_frame']
        gap2 = events[i + 2]['start_frame'] - events[i + 1]['end_frame']
        
        if gap1 <= threshold_frames and gap2 <= threshold_frames:
            triples.append((i, i + 1, i + 2))
            i += 3  # Skip past this triple to find next one
        else:
            i += 1
    
    return triples

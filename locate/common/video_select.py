from __future__ import annotations

from typing import Iterable, Optional


def choose_videos(
    videos: list[dict],
    provided: Optional[Iterable[int]] = None,
    *,
    allow_multiple: bool = True,
    prompt: str = "Enter video number(s) (comma separated): ",
) -> list[int]:
    """Return zero-based indices of selected videos.

    If *provided* is supplied it is treated as 1-based indices.  Invalid values
    are ignored.  When no valid indices remain an exception is raised.
    Otherwise the user is prompted to choose from the available videos.
    """

    total = len(videos)
    if total == 0:
        raise SystemExit("Configuration contains no videos")

    if provided:
        indices: list[int] = []
        for value in provided:
            if 1 <= value <= total:
                indices.append(value - 1)
            else:
                print(f"Ignoring invalid video index: {value}")
        if not indices:
            raise SystemExit("No valid video indices specified")
        if not allow_multiple and len(indices) > 1:
            print("Warning: multiple video indices provided; using the first one")
            indices = indices[:1]
        return sorted(set(indices))

    print("Available videos:")
    for idx, video in enumerate(videos, start=1):
        label = video.get("filename", "unknown")
        extras = []
        if "intensity_percent" in video:
            extras.append(f"{video['intensity_percent']}%")
        if "start_time" in video or "end_time" in video:
            s = video.get("start_time", "start")
            e = video.get("end_time", "end")
            extras.append(f"{s}–{e}")
        suffix = f"  ({', '.join(extras)})" if extras else ""
        print(f"  {idx:3d}: {label}{suffix}")

    selection = input(prompt).strip()
    if not selection:
        raise SystemExit("No video selected; exiting")

    indices: list[int] = []
    for part in selection.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            value = int(part)
        except ValueError:
            print(f"Ignoring invalid entry: {part}")
            continue
        if 1 <= value <= total:
            indices.append(value - 1)
        else:
            print(f"Ignoring out-of-range index: {value}")

    if not indices:
        raise SystemExit("No valid video indices selected")

    if not allow_multiple:
        return [indices[0]]
    return sorted(set(indices))

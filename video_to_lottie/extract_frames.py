from __future__ import annotations

import json
from pathlib import Path

import cv2

from .utils import FRAME_INDEX_LOG, ensure_output_layout, log_path, run_command, save_json


def probe_video(input_video: str | Path) -> dict:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(input_video),
    ]
    result = run_command(command)
    return json.loads(result.stdout)


def extract_frames(
    input_video: str | Path,
    output_dir: str | Path,
    fps: float = 10.0,
) -> dict:
    layout = ensure_output_layout(output_dir)
    frame_pattern = layout["frames"] / "frame_%05d.png"

    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(input_video),
        "-vf",
        f"fps={fps}",
        str(frame_pattern),
    ]
    run_command(command)

    frame_paths = sorted(layout["frames"].glob("frame_*.png"))
    records: list[dict] = []

    for frame_idx, frame_path in enumerate(frame_paths, start=1):
        image = cv2.imread(str(frame_path), cv2.IMREAD_COLOR)
        if image is None:
            continue
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        timestamp = round((frame_idx - 1) / fps, 6)
        records.append(
            {
                "frame_index": frame_idx,
                "timestamp": timestamp,
                "filename": frame_path.name,
                "path": str(frame_path),
                "sharpness": sharpness,
                "width": int(image.shape[1]),
                "height": int(image.shape[0]),
            }
        )

    payload = {
        "input_video": str(Path(input_video).resolve()),
        "fps": fps,
        "video_probe": probe_video(input_video),
        "frame_count": len(records),
        "frames": records,
    }
    save_json(log_path(output_dir, FRAME_INDEX_LOG), payload)
    return payload

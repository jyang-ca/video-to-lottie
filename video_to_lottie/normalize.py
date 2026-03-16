from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from .utils import (
    BACKGROUND_LOG,
    NORMALIZATION_LOG,
    artifact_path,
    clamp,
    compute_bbox,
    compute_centroid,
    load_json,
    log_path,
    read_image,
    save_json,
    write_image,
)


def _resize_rgba(image: np.ndarray, scale: float) -> np.ndarray:
    if scale == 1.0:
        return image
    interpolation = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR
    new_width = max(1, int(round(image.shape[1] * scale)))
    new_height = max(1, int(round(image.shape[0] * scale)))
    return cv2.resize(image, (new_width, new_height), interpolation=interpolation)


def normalize_states(
    output_dir: str | Path,
    padding: int = 48,
    target_height: int | None = None,
    min_scale: float = 0.85,
    max_scale: float = 1.15,
) -> dict:
    bg_payload = load_json(log_path(output_dir, BACKGROUND_LOG))
    if not bg_payload["states"]:
        raise ValueError("No cutouts found. Run background removal first.")

    prepared: list[dict] = []
    bbox_heights: list[int] = []
    for entry in bg_payload["states"]:
        rgba = read_image(entry["cutout_path"], cv2.IMREAD_UNCHANGED)
        if rgba.ndim != 3 or rgba.shape[2] != 4:
            raise ValueError(f"Expected RGBA cutout at {entry['cutout_path']}")
        alpha = rgba[..., 3]
        bbox = compute_bbox(alpha)
        center = compute_centroid(alpha)
        bbox_heights.append(max(1, bbox[3]))
        prepared.append(
            {
                "state_id": entry["state_id"],
                "source_cutout_path": entry["cutout_path"],
                "rgba": rgba,
                "bbox": bbox,
                "center": center,
            }
        )

    if target_height is None:
        target_height = int(round(float(np.median(bbox_heights))))

    padding = max(0, int(padding))
    left_extents = []
    right_extents = []
    top_extents = []
    bottom_extents = []

    for item in prepared:
        bbox_height = max(1, item["bbox"][3])
        scale = clamp(target_height / bbox_height, min_scale, max_scale)
        scaled_width = max(1, int(round(item["rgba"].shape[1] * scale)))
        scaled_height = max(1, int(round(item["rgba"].shape[0] * scale)))
        scaled_center = [item["center"][0] * scale, item["center"][1] * scale]
        item["scale"] = scale
        item["scaled_size"] = [scaled_width, scaled_height]
        item["scaled_center"] = scaled_center
        left_extents.append(scaled_center[0])
        right_extents.append(scaled_width - scaled_center[0])
        top_extents.append(scaled_center[1])
        bottom_extents.append(scaled_height - scaled_center[1])

    anchor_x = int(math.ceil(max(left_extents))) + padding
    anchor_y = int(math.ceil(max(top_extents))) + padding
    canvas_width = anchor_x + int(math.ceil(max(right_extents))) + padding
    canvas_height = anchor_y + int(math.ceil(max(bottom_extents))) + padding

    normalized_states: list[dict] = []
    for item in prepared:
        resized = _resize_rgba(item["rgba"], item["scale"])
        top_left_x = int(round(anchor_x - item["scaled_center"][0]))
        top_left_y = int(round(anchor_y - item["scaled_center"][1]))
        canvas = np.zeros((canvas_height, canvas_width, 4), dtype=np.uint8)
        y1 = top_left_y + resized.shape[0]
        x1 = top_left_x + resized.shape[1]
        canvas[top_left_y:y1, top_left_x:x1] = resized
        alpha = canvas[..., 3]
        bbox = compute_bbox(alpha)
        center = compute_centroid(alpha)
        output_path = artifact_path(output_dir, "normalized", f"{item['state_id']}_norm.png")
        write_image(output_path, canvas)
        normalized_states.append(
            {
                "state_id": item["state_id"],
                "normalized_path": str(output_path),
                "bbox": bbox,
                "center": center,
                "scale": float(item["scale"]),
                "canvas_size": [canvas_width, canvas_height],
            }
        )

    payload = {
        "target_height": target_height,
        "padding": padding,
        "anchor": [anchor_x, anchor_y],
        "canvas_size": [canvas_width, canvas_height],
        "states": normalized_states,
    }
    save_json(log_path(output_dir, NORMALIZATION_LOG), payload)
    return payload

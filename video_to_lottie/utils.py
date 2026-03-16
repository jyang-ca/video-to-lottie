from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path
from typing import Any, Iterable, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

ARTIFACT_DIR_NAMES = (
    "frames",
    "selected",
    "contact_sheets",
    "masks",
    "cutouts",
    "normalized",
    "svg",
    "previews",
    "drafts",
    "logs",
)

FRAME_INDEX_LOG = "frame_index.json"
SELECTED_STATES_LOG = "selected_states.json"
BACKGROUND_LOG = "background_removal.json"
NORMALIZATION_LOG = "normalization.json"
VECTORIZATION_LOG = "vectorization.json"
MANIFEST_FILE = "manifest.json"


def ensure_output_layout(output_dir: str | Path) -> dict[str, Path]:
    base = Path(output_dir)
    base.mkdir(parents=True, exist_ok=True)
    layout = {"root": base}
    for name in ARTIFACT_DIR_NAMES:
        path = base / name
        path.mkdir(parents=True, exist_ok=True)
        layout[name] = path
    return layout


def artifact_path(output_dir: str | Path, category: str, filename: str) -> Path:
    layout = ensure_output_layout(output_dir)
    if category not in layout:
        raise KeyError(f"Unknown artifact category: {category}")
    return layout[category] / filename


def log_path(output_dir: str | Path, filename: str) -> Path:
    return artifact_path(output_dir, "logs", filename)


def save_json(path: str | Path, payload: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def load_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def run_command(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        list(command),
        check=True,
        text=True,
        capture_output=True,
    )


def read_image(path: str | Path, flags: int = cv2.IMREAD_UNCHANGED) -> np.ndarray:
    buffer = np.fromfile(str(path), dtype=np.uint8)
    image = cv2.imdecode(buffer, flags)
    if image is None:
        raise FileNotFoundError(f"Could not read image: {path}")
    return image


def write_image(path: str | Path, image: np.ndarray) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    suffix = target.suffix.lower() or ".png"
    ok, encoded = cv2.imencode(suffix, image)
    if not ok:
        raise ValueError(f"Could not encode image for {path}")
    encoded.tofile(str(target))


def compute_bbox(mask: np.ndarray) -> list[int]:
    ys, xs = np.where(mask > 0)
    if len(xs) == 0 or len(ys) == 0:
        return [0, 0, 0, 0]
    x_min = int(xs.min())
    x_max = int(xs.max())
    y_min = int(ys.min())
    y_max = int(ys.max())
    return [x_min, y_min, x_max - x_min + 1, y_max - y_min + 1]


def compute_centroid(mask: np.ndarray) -> list[float]:
    mask = (mask > 0).astype(np.uint8)
    if mask.sum() == 0:
        bbox = compute_bbox(mask)
        return [bbox[0] + bbox[2] / 2.0, bbox[1] + bbox[3] / 2.0]
    moments = cv2.moments(mask)
    if moments["m00"] == 0:
        bbox = compute_bbox(mask)
        return [bbox[0] + bbox[2] / 2.0, bbox[1] + bbox[3] / 2.0]
    return [
        float(moments["m10"] / moments["m00"]),
        float(moments["m01"] / moments["m00"]),
    ]


def relative_to(base_dir: str | Path, path: str | Path) -> str:
    return str(Path(path).resolve().relative_to(Path(base_dir).resolve()))


def clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def checkerboard(height: int, width: int, tile: int = 16) -> np.ndarray:
    y = np.arange(height)[:, None]
    x = np.arange(width)[None, :]
    pattern = ((x // tile) + (y // tile)) % 2
    light = np.full((height, width, 3), 238, dtype=np.uint8)
    dark = np.full((height, width, 3), 214, dtype=np.uint8)
    return np.where(pattern[..., None] == 0, light, dark)


def alpha_composite_on_checker(rgba: np.ndarray) -> np.ndarray:
    if rgba.shape[-1] != 4:
        raise ValueError("Expected RGBA image")
    rgb = cv2.cvtColor(rgba, cv2.COLOR_BGRA2BGR).astype(np.float32)
    alpha = (rgba[..., 3:4].astype(np.float32) / 255.0)
    board = checkerboard(rgba.shape[0], rgba.shape[1]).astype(np.float32)
    composed = rgb * alpha + board * (1.0 - alpha)
    return np.clip(composed, 0, 255).astype(np.uint8)


def create_overlay_preview(original_bgr: np.ndarray, mask: np.ndarray, cutout_rgba: np.ndarray) -> np.ndarray:
    contour_preview = original_bgr.copy()
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(contour_preview, contours, -1, (0, 32, 255), 2)
    cutout_preview = alpha_composite_on_checker(cutout_rgba)
    height = max(contour_preview.shape[0], cutout_preview.shape[0])

    def pad(image: np.ndarray) -> np.ndarray:
        if image.shape[0] == height:
            return image
        pad_rows = height - image.shape[0]
        return cv2.copyMakeBorder(image, 0, pad_rows, 0, 0, cv2.BORDER_CONSTANT, value=(255, 255, 255))

    left = pad(contour_preview)
    right = pad(cutout_preview)
    divider = np.full((height, 8, 3), 255, dtype=np.uint8)
    preview = np.concatenate([left, divider, right], axis=1)
    cv2.putText(preview, "contour", (16, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (30, 30, 30), 2, cv2.LINE_AA)
    cv2.putText(
        preview,
        "cutout",
        (left.shape[1] + divider.shape[1] + 16, 28),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8,
        (30, 30, 30),
        2,
        cv2.LINE_AA,
    )
    return preview


def make_contact_sheet(
    items: Iterable[tuple[str | Path, str]],
    output_path: str | Path,
    thumb_size: tuple[int, int] = (180, 180),
    columns: int = 4,
    padding: int = 16,
    label_height: int = 42,
) -> None:
    entries = list(items)
    if not entries:
        return

    rows = math.ceil(len(entries) / columns)
    cell_width = thumb_size[0] + padding * 2
    cell_height = thumb_size[1] + padding * 2 + label_height
    sheet = Image.new("RGB", (columns * cell_width, rows * cell_height), (248, 248, 248))
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default()

    for idx, (path, label) in enumerate(entries):
        row = idx // columns
        col = idx % columns
        x0 = col * cell_width
        y0 = row * cell_height
        tile = Image.open(path).convert("RGBA")
        tile.thumbnail(thumb_size)
        checker = Image.fromarray(checkerboard(tile.height, tile.width))
        composed = Image.alpha_composite(checker.convert("RGBA"), tile).convert("RGB")
        paste_x = x0 + padding + (thumb_size[0] - composed.width) // 2
        paste_y = y0 + padding + (thumb_size[1] - composed.height) // 2
        sheet.paste(composed, (paste_x, paste_y))
        draw.rectangle(
            [(x0, y0), (x0 + cell_width - 1, y0 + cell_height - 1)],
            outline=(220, 220, 220),
            width=1,
        )
        draw.text((x0 + padding, y0 + thumb_size[1] + padding + 6), label, fill=(45, 45, 45), font=font)

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output_path)


def rgb_to_hex(color: Sequence[int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*[int(channel) for channel in color[:3]])

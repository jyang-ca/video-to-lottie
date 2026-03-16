from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .utils import NORMALIZATION_LOG, VECTORIZATION_LOG, artifact_path, load_json, log_path, read_image, rgb_to_hex, save_json


def _contour_to_path(contour: np.ndarray, epsilon: float) -> str:
    if contour.size == 0:
        return ""
    approx = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
    if len(approx) < 3:
        return ""
    commands = [f"M {approx[0][0]:.1f} {approx[0][1]:.1f}"]
    commands.extend(f"L {point[0]:.1f} {point[1]:.1f}" for point in approx[1:])
    commands.append("Z")
    return " ".join(commands)


def _mask_to_paths(mask: np.ndarray, simplify: float, min_contour_area: float = 24.0) -> list[str]:
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hierarchy is None or not contours:
        return []
    paths: list[str] = []
    hierarchy = hierarchy[0]
    for idx, contour in enumerate(contours):
        if hierarchy[idx][3] != -1:
            continue
        if abs(cv2.contourArea(contour)) < min_contour_area:
            continue
        perimeter = max(cv2.arcLength(contour, True), 1.0)
        epsilon = max(0.8, perimeter * simplify)
        segments = []
        outer = _contour_to_path(contour, epsilon)
        if outer:
            segments.append(outer)
        child = hierarchy[idx][2]
        while child != -1:
            if abs(cv2.contourArea(contours[child])) >= min_contour_area:
                hole = _contour_to_path(contours[child], max(0.8, cv2.arcLength(contours[child], True) * simplify))
                if hole:
                    segments.append(hole)
            child = hierarchy[child][0]
        if segments:
            paths.append(" ".join(segments))
    return paths


def _quantize_colors(rgba: np.ndarray, max_colors: int) -> tuple[np.ndarray, list[list[int]]]:
    rgb = cv2.cvtColor(rgba, cv2.COLOR_BGRA2RGB)
    alpha = rgba[..., 3]
    if np.any(alpha > 0):
        dominant_rgb = np.median(rgb[alpha > 0], axis=0).astype(np.uint8)
    else:
        dominant_rgb = np.array([255, 255, 255], dtype=np.uint8)
    rgb[alpha == 0] = dominant_rgb
    pil = Image.fromarray(rgb, mode="RGB")
    quantized = pil.quantize(colors=max_colors, method=Image.MEDIANCUT)
    indexed = np.array(quantized, dtype=np.uint8)
    raw_palette = quantized.getpalette()[: max_colors * 3]
    palette = [raw_palette[i : i + 3] for i in range(0, len(raw_palette), 3)]
    return indexed, palette


def _clean_region(mask: np.ndarray) -> np.ndarray:
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    cleaned = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)
    return cleaned


def _mean_color(rgb: np.ndarray, mask: np.ndarray) -> list[int]:
    if not np.any(mask):
        return [255, 255, 255]
    color = np.mean(rgb[mask], axis=0)
    return [int(round(channel)) for channel in color.tolist()]


def vectorize_states(
    output_dir: str | Path,
    max_colors: int = 6,
    min_region_area: int = 32,
    simplify: float = 0.006,
) -> dict:
    normalization_payload = load_json(log_path(output_dir, NORMALIZATION_LOG))
    states = normalization_payload["states"]
    if not states:
        raise ValueError("No normalized states found. Run normalization first.")

    results = []
    for state in states:
        rgba = read_image(state["normalized_path"], cv2.IMREAD_UNCHANGED)
        if rgba.ndim != 3 or rgba.shape[2] != 4:
            raise ValueError(f"Expected RGBA image at {state['normalized_path']}")

        alpha_mask = rgba[..., 3] > 32
        opaque_mask = rgba[..., 3] > 128
        indexed, _palette = _quantize_colors(rgba, max_colors)
        rgb = cv2.cvtColor(rgba, cv2.COLOR_BGRA2RGB)
        height, width = rgba.shape[:2]

        unique_indices, counts = np.unique(indexed[opaque_mask], return_counts=True) if np.any(opaque_mask) else (np.array([0]), np.array([1]))
        dominant_index = int(unique_indices[np.argmax(counts)])
        dominant_color = _mean_color(rgb, indexed == dominant_index)

        layers: list[dict] = []
        silhouette_mask = _clean_region(np.where(alpha_mask, 255, 0).astype(np.uint8))
        silhouette_paths = _mask_to_paths(silhouette_mask, simplify)
        if silhouette_paths:
            layers.append(
                {
                    "fill": rgb_to_hex(dominant_color),
                    "paths": silhouette_paths,
                    "label": "silhouette",
                }
            )

        color_entries = []
        for color_index in unique_indices.tolist():
            if color_index == dominant_index:
                continue
            region_mask = np.where((indexed == color_index) & opaque_mask, 255, 0).astype(np.uint8)
            area = int(np.sum(region_mask > 0))
            if area < min_region_area:
                continue
            cleaned = _clean_region(region_mask)
            paths = _mask_to_paths(cleaned, simplify)
            if not paths:
                continue
            color_entries.append(
                {
                    "fill": rgb_to_hex(_mean_color(rgb, cleaned > 0)),
                    "paths": paths,
                    "area": area,
                }
            )

        for entry in sorted(color_entries, key=lambda item: item["area"], reverse=True):
            layers.append({"fill": entry["fill"], "paths": entry["paths"], "label": "color"})

        if not layers:
            fallback_mask = np.where(alpha_mask, 255, 0).astype(np.uint8)
            fallback_paths = _mask_to_paths(fallback_mask, simplify)
            layers.append({"fill": rgb_to_hex(dominant_color), "paths": fallback_paths, "label": "fallback"})

        svg_parts = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        ]
        for layer in layers:
            for path_data in layer["paths"]:
                svg_parts.append(f'<path d="{path_data}" fill="{layer["fill"]}" fill-rule="evenodd"/>')
        svg_parts.append("</svg>")

        svg_path = artifact_path(output_dir, "svg", f"{state['state_id']}.svg")
        Path(svg_path).write_text("\n".join(svg_parts), encoding="utf-8")
        results.append(
            {
                "state_id": state["state_id"],
                "svg_path": str(svg_path),
                "path_count": int(sum(len(layer["paths"]) for layer in layers)),
                "layer_count": len(layers),
                "max_colors": max_colors,
                "simplify": simplify,
            }
        )

    payload = {
        "config": {
            "max_colors": max_colors,
            "min_region_area": min_region_area,
            "simplify": simplify,
        },
        "states": results,
    }
    save_json(log_path(output_dir, VECTORIZATION_LOG), payload)
    return payload

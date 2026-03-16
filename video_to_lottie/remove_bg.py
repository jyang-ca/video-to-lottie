from __future__ import annotations

import importlib
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .utils import (
    BACKGROUND_LOG,
    SELECTED_STATES_LOG,
    artifact_path,
    clamp,
    create_overlay_preview,
    load_json,
    log_path,
    read_image,
    save_json,
    write_image,
)

def _odd_kernel_size(value: int) -> int:
    return value if value % 2 == 1 else value + 1


_REMBG_REMOVE = None
_REMBG_IMPORT_ATTEMPTED = False


def _get_rembg_remove():
    global _REMBG_REMOVE, _REMBG_IMPORT_ATTEMPTED
    if _REMBG_IMPORT_ATTEMPTED:
        return _REMBG_REMOVE
    _REMBG_IMPORT_ATTEMPTED = True
    try:
        module = importlib.import_module("rembg")
        _REMBG_REMOVE = getattr(module, "remove", None)
    except Exception:  # pragma: no cover - optional dependency
        _REMBG_REMOVE = None
    return _REMBG_REMOVE


def _sample_border_pixels(image_bgr: np.ndarray, border_ratio: float) -> np.ndarray:
    height, width = image_bgr.shape[:2]
    border = max(2, int(min(height, width) * border_ratio))
    strips = [
        image_bgr[:border, :, :],
        image_bgr[-border:, :, :],
        image_bgr[:, :border, :],
        image_bgr[:, -border:, :],
    ]
    return np.concatenate([strip.reshape(-1, 3) for strip in strips], axis=0)


def _estimate_background_model(image_paths: list[str], border_ratio: float, threshold_scale: float) -> dict:
    border_samples = []
    for path in image_paths:
        image_bgr = read_image(path, cv2.IMREAD_COLOR)
        border_pixels = _sample_border_pixels(image_bgr, border_ratio)
        border_lab = cv2.cvtColor(border_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2LAB).reshape(-1, 3).astype(np.float32)
        border_samples.append(border_lab)

    all_border = np.concatenate(border_samples, axis=0)
    bg_lab = np.median(all_border, axis=0)
    distances = np.linalg.norm(all_border - bg_lab, axis=1)
    p90 = float(np.percentile(distances, 90))
    p95 = float(np.percentile(distances, 95))
    threshold = max(10.0, p95 * threshold_scale + 2.0)
    confidence = clamp(1.0 - (p90 / 42.0), 0.0, 1.0)
    bg_lab_uint8 = np.clip(bg_lab, 0, 255).astype(np.uint8).reshape(1, 1, 3)
    bg_bgr = cv2.cvtColor(bg_lab_uint8, cv2.COLOR_LAB2BGR).reshape(3)
    return {
        "border_ratio": border_ratio,
        "threshold": float(threshold),
        "confidence": float(confidence),
        "bg_color_bgr": [int(channel) for channel in bg_bgr.tolist()],
        "bg_color_lab": [float(channel) for channel in bg_lab.tolist()],
        "border_distance_p90": p90,
        "border_distance_p95": p95,
    }


def _color_distance_mask(image_bgr: np.ndarray, bg_model: dict) -> np.ndarray:
    image_lab = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    bg_lab = np.array(bg_model["bg_color_lab"], dtype=np.float32).reshape(1, 1, 3)
    distance = np.linalg.norm(image_lab - bg_lab, axis=2)
    return np.where(distance > bg_model["threshold"], 255, 0).astype(np.uint8)


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    if mask.max() == 0:
        return mask
    flood = mask.copy()
    h, w = mask.shape[:2]
    fill_mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
    cv2.floodFill(flood, fill_mask, (0, 0), 255)
    holes = cv2.bitwise_not(flood)
    return cv2.bitwise_or(mask, holes)


def _keep_best_component(mask: np.ndarray) -> np.ndarray:
    num_labels, labels, stats, centroids = cv2.connectedComponentsWithStats((mask > 0).astype(np.uint8), connectivity=8)
    if num_labels <= 1:
        return mask
    h, w = mask.shape[:2]
    center = np.array([w / 2.0, h / 2.0])
    best_label = 0
    best_score = -1.0
    for label in range(1, num_labels):
        area = float(stats[label, cv2.CC_STAT_AREA])
        centroid = centroids[label]
        distance = np.linalg.norm(centroid - center) / max(h, w)
        score = area * (1.1 - distance)
        if score > best_score:
            best_label = label
            best_score = score
    return np.where(labels == best_label, 255, 0).astype(np.uint8)


def _cleanup_mask(mask: np.ndarray) -> np.ndarray:
    height, width = mask.shape[:2]
    kernel_size = _odd_kernel_size(max(3, int(min(height, width) * 0.015)))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (kernel_size, kernel_size))
    cleaned = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_CLOSE, kernel)
    cleaned = _fill_holes(cleaned)
    cleaned = _keep_best_component(cleaned)
    cleaned = cv2.GaussianBlur(cleaned, (_odd_kernel_size(max(3, kernel_size - 2)),) * 2, 0)
    return np.where(cleaned > 127, 255, 0).astype(np.uint8)


def _mask_quality(mask: np.ndarray) -> dict:
    h, w = mask.shape[:2]
    area_ratio = float(np.mean(mask > 0))
    border = max(2, int(min(h, w) * 0.03))
    border_pixels = np.concatenate(
        [
            mask[:border, :].ravel(),
            mask[-border:, :].ravel(),
            mask[:, :border].ravel(),
            mask[:, -border:].ravel(),
        ]
    )
    border_leakage = float(np.mean(border_pixels > 0))
    components = cv2.connectedComponents((mask > 0).astype(np.uint8))[0] - 1
    if 0.02 <= area_ratio <= 0.75:
        area_score = 1.0
    else:
        area_score = clamp(1.0 - abs(area_ratio - 0.25) * 2.5, 0.0, 1.0)
    confidence = clamp(area_score * (1.0 - min(border_leakage * 5.0, 0.8)) - max(components - 1, 0) * 0.08, 0.0, 1.0)
    return {
        "area_ratio": area_ratio,
        "border_leakage": border_leakage,
        "component_count": int(max(components, 0)),
        "confidence": confidence,
    }


def _grabcut_mask(image_bgr: np.ndarray, prior_mask: np.ndarray | None) -> np.ndarray:
    h, w = image_bgr.shape[:2]
    gc_mask = np.full((h, w), cv2.GC_PR_BGD, dtype=np.uint8)
    inset = max(4, int(min(h, w) * 0.04))
    gc_mask[:inset, :] = cv2.GC_BGD
    gc_mask[-inset:, :] = cv2.GC_BGD
    gc_mask[:, :inset] = cv2.GC_BGD
    gc_mask[:, -inset:] = cv2.GC_BGD
    mode = cv2.GC_INIT_WITH_RECT
    rect = (inset, inset, max(1, w - 2 * inset), max(1, h - 2 * inset))

    if prior_mask is not None and np.any(prior_mask > 0):
        mode = cv2.GC_INIT_WITH_MASK
        gc_mask[prior_mask == 0] = cv2.GC_BGD
        probable = cv2.dilate(prior_mask, np.ones((5, 5), np.uint8), iterations=1)
        sure = cv2.erode(prior_mask, np.ones((5, 5), np.uint8), iterations=1)
        gc_mask[probable > 0] = cv2.GC_PR_FGD
        gc_mask[sure > 0] = cv2.GC_FGD

    bgd_model = np.zeros((1, 65), np.float64)
    fgd_model = np.zeros((1, 65), np.float64)
    cv2.grabCut(
        image_bgr,
        gc_mask,
        rect if mode == cv2.GC_INIT_WITH_RECT else (0, 0, max(1, w - 1), max(1, h - 1)),
        bgd_model,
        fgd_model,
        5,
        mode,
    )
    return np.where(
        (gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD),
        255,
        0,
    ).astype(np.uint8)


def _rembg_mask(image_bgr: np.ndarray) -> np.ndarray | None:
    rembg_remove = _get_rembg_remove()
    if rembg_remove is None:
        return None
    pil_image = Image.fromarray(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGBA))
    result = rembg_remove(pil_image)
    if not isinstance(result, Image.Image):
        return None
    rgba = np.array(result.convert("RGBA"))
    return rgba[..., 3].astype(np.uint8)


def _soft_alpha(mask: np.ndarray, blur_radius: int) -> np.ndarray:
    blur_radius = _odd_kernel_size(max(1, blur_radius))
    if blur_radius <= 1:
        return mask.astype(np.uint8)
    alpha = cv2.GaussianBlur(mask, (blur_radius, blur_radius), 0)
    return np.clip(alpha, 0, 255).astype(np.uint8)


def _make_cutout(image_bgr: np.ndarray, alpha: np.ndarray) -> np.ndarray:
    return np.dstack([image_bgr, alpha]).astype(np.uint8)


def remove_background(
    output_dir: str | Path,
    border_ratio: float = 0.08,
    threshold_scale: float = 2.0,
    mask_blur: int = 5,
) -> dict:
    state_payload = load_json(log_path(output_dir, SELECTED_STATES_LOG))
    selected_states = state_payload["selected_states"]
    if not selected_states:
        raise ValueError("No selected states found. Run state selection first.")

    bg_model = _estimate_background_model([state["selected_path"] for state in selected_states], border_ratio, threshold_scale)

    state_results = []
    for state in selected_states:
        image_bgr = read_image(state["selected_path"], cv2.IMREAD_COLOR)
        color_mask = _cleanup_mask(_color_distance_mask(image_bgr, bg_model))
        color_quality = _mask_quality(color_mask)

        final_mask = color_mask
        final_method = "color-distance"
        fallback_reason = None

        if bg_model["confidence"] < 0.62 or color_quality["confidence"] < 0.52:
            fallback_reason = "low color-mask confidence"
            fallback_mask = _grabcut_mask(image_bgr, color_mask if np.any(color_mask) else None)
            fallback_mask = _cleanup_mask(fallback_mask)
            fallback_method = "grabcut"
            rembg_mask = _rembg_mask(image_bgr)
            if rembg_mask is not None and np.any(rembg_mask):
                rembg_mask = _cleanup_mask(rembg_mask)
                rembg_quality = _mask_quality(rembg_mask)
                grabcut_quality = _mask_quality(fallback_mask)
                if rembg_quality["confidence"] > grabcut_quality["confidence"]:
                    fallback_mask = rembg_mask
                    fallback_method = "rembg"
            fallback_quality = _mask_quality(fallback_mask)
            if fallback_quality["confidence"] >= color_quality["confidence"]:
                final_mask = fallback_mask
                final_method = fallback_method

        final_quality = _mask_quality(final_mask)
        alpha = _soft_alpha(final_mask, mask_blur)
        cutout = _make_cutout(image_bgr, alpha)

        mask_path = artifact_path(output_dir, "masks", f"{state['state_id']}_mask.png")
        cutout_path = artifact_path(output_dir, "cutouts", f"{state['state_id']}_rgba.png")
        preview_path = artifact_path(output_dir, "previews", f"{state['state_id']}_overlay.png")

        write_image(mask_path, final_mask)
        write_image(cutout_path, cutout)
        write_image(preview_path, create_overlay_preview(image_bgr, final_mask, cutout))

        state_results.append(
            {
                "state_id": state["state_id"],
                "method": final_method,
                "fallback_reason": fallback_reason,
                "quality": final_quality,
                "mask_path": str(mask_path),
                "cutout_path": str(cutout_path),
                "preview_path": str(preview_path),
            }
        )

    payload = {
        "background_model": bg_model,
        "states": state_results,
    }
    save_json(log_path(output_dir, BACKGROUND_LOG), payload)
    return payload

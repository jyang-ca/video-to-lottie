from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .timeline import build_state_timeline
from .utils import (
    BACKGROUND_LOG,
    FRAME_INDEX_LOG,
    MANIFEST_FILE,
    NORMALIZATION_LOG,
    SELECTED_STATES_LOG,
    VECTORIZATION_LOG,
    artifact_path,
    load_json,
    log_path,
    relative_to,
    save_json,
)


def build_manifest(output_dir: str | Path) -> dict:
    output_dir = Path(output_dir)
    frame_payload = load_json(log_path(output_dir, FRAME_INDEX_LOG))
    selected_payload = load_json(log_path(output_dir, SELECTED_STATES_LOG))
    bg_payload = load_json(log_path(output_dir, BACKGROUND_LOG))
    normalization_payload = load_json(log_path(output_dir, NORMALIZATION_LOG))
    vector_payload = load_json(log_path(output_dir, VECTORIZATION_LOG))
    timeline_payload = build_state_timeline(frame_payload, selected_payload)

    bg_by_state = {entry["state_id"]: entry for entry in bg_payload["states"]}
    norm_by_state = {entry["state_id"]: entry for entry in normalization_payload["states"]}
    vector_by_state = {entry["state_id"]: entry for entry in vector_payload["states"]}

    states = []
    for selected in selected_payload["selected_states"]:
        state_id = selected["state_id"]
        bg = bg_by_state[state_id]
        norm = norm_by_state[state_id]
        vector = vector_by_state[state_id]
        states.append(
            {
                "state_id": state_id,
                "source_timestamp": selected["source_timestamp"],
                "source_frame_index": selected["source_frame_index"],
                "cluster_id": selected["cluster_id"],
                "cluster_size": selected["cluster_size"],
                "selection_rationale": selected["selection_rationale"],
                "similarity_scores": selected["similarity_summary"],
                "bbox": norm["bbox"],
                "center": norm["center"],
                "scale": norm["scale"],
                "files": {
                    "original_frame": relative_to(output_dir, selected["selected_path"]),
                    "mask": relative_to(output_dir, bg["mask_path"]),
                    "cutout_png": relative_to(output_dir, bg["cutout_path"]),
                    "normalized_png": relative_to(output_dir, norm["normalized_path"]),
                    "svg": relative_to(output_dir, vector["svg_path"]),
                    "overlay_preview": relative_to(output_dir, bg["preview_path"]),
                },
                "background_removal": {
                    "method": bg["method"],
                    "fallback_reason": bg["fallback_reason"],
                    "quality": bg["quality"],
                },
                "vectorization": {
                    "path_count": vector["path_count"],
                    "layer_count": vector["layer_count"],
                },
            }
        )

    manifest = {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "input_video": frame_payload["input_video"],
        "fps": frame_payload["fps"],
        "video_probe": frame_payload["video_probe"],
        "summary": {
            "frame_count": frame_payload["frame_count"],
            "selected_state_count": selected_payload["selected_state_count"],
            "temporal_cluster_count": selected_payload["temporal_cluster_count"],
        },
        "background_model": bg_payload["background_model"],
        "normalization": {
            "target_height": normalization_payload["target_height"],
            "padding": normalization_payload["padding"],
            "anchor": normalization_payload["anchor"],
            "canvas_size": normalization_payload["canvas_size"],
        },
        "contact_sheets": {
            key: relative_to(output_dir, value)
            for key, value in selected_payload["contact_sheets"].items()
        },
        "timeline": timeline_payload,
        "states": states,
    }
    manifest_path = artifact_path(output_dir, "root", MANIFEST_FILE)
    save_json(manifest_path, manifest)
    return manifest

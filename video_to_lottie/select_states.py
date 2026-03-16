from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shutil import copy2

import cv2
import imagehash
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity

from .utils import (
    FRAME_INDEX_LOG,
    SELECTED_STATES_LOG,
    artifact_path,
    load_json,
    log_path,
    make_contact_sheet,
    save_json,
)


@dataclass
class PreparedFrame:
    record: dict
    phash: imagehash.ImageHash
    gray_small: np.ndarray
    edges_small: np.ndarray
    hist: np.ndarray


def _prepare_frame(frame_record: dict, thumb_size: int) -> PreparedFrame:
    image = cv2.imread(frame_record["path"], cv2.IMREAD_COLOR)
    if image is None:
        raise FileNotFoundError(f"Could not load frame {frame_record['path']}")

    pil_image = Image.open(frame_record["path"]).convert("RGB")
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    gray_small = cv2.resize(gray, (thumb_size, thumb_size), interpolation=cv2.INTER_AREA)
    edges_small = cv2.Canny(gray_small, 60, 120)
    hsv_small = cv2.cvtColor(
        cv2.resize(image, (thumb_size, thumb_size), interpolation=cv2.INTER_AREA),
        cv2.COLOR_BGR2HSV,
    )
    hist = cv2.calcHist([hsv_small], [0, 1, 2], None, [8, 6, 6], [0, 180, 0, 256, 0, 256])
    hist = cv2.normalize(hist, hist).flatten()
    return PreparedFrame(
        record=frame_record,
        phash=imagehash.phash(pil_image),
        gray_small=gray_small,
        edges_small=edges_small,
        hist=hist,
    )


def _similarity_metrics(a: PreparedFrame, b: PreparedFrame) -> dict:
    phash_distance = int(a.phash - b.phash)
    ssim = float(structural_similarity(a.gray_small, b.gray_small))
    hist_distance = float(cv2.compareHist(a.hist.astype(np.float32), b.hist.astype(np.float32), cv2.HISTCMP_BHATTACHARYYA))
    edge_change = float(np.mean(a.edges_small != b.edges_small))
    return {
        "phash_distance": phash_distance,
        "ssim": ssim,
        "hist_distance": hist_distance,
        "edge_change": edge_change,
    }


def _is_similar(metrics: dict, phash_threshold: int, ssim_threshold: float, hist_threshold: float, edge_threshold: float) -> bool:
    return (
        metrics["phash_distance"] <= phash_threshold
        and metrics["ssim"] >= ssim_threshold
        and metrics["hist_distance"] <= hist_threshold
        and metrics["edge_change"] <= edge_threshold
    )


def _choose_representative(cluster: list[PreparedFrame]) -> PreparedFrame:
    return max(
        cluster,
        key=lambda item: (item.record.get("sharpness", 0.0), -abs(item.record["timestamp"] - np.median([f.record["timestamp"] for f in cluster]))),
    )


def select_states(
    output_dir: str | Path,
    phash_threshold: int = 5,
    ssim_threshold: float = 0.95,
    hist_threshold: float = 0.09,
    edge_threshold: float = 0.045,
    thumb_size: int = 128,
) -> dict:
    frame_payload = load_json(log_path(output_dir, FRAME_INDEX_LOG))
    frames = frame_payload["frames"]
    if not frames:
        raise ValueError("No extracted frames found. Run frame extraction first.")

    prepared = [_prepare_frame(frame, thumb_size) for frame in frames]

    temporal_clusters: list[dict] = []
    current_cluster = [prepared[0]]
    adjacency_metrics: list[dict] = []

    for previous, current in zip(prepared, prepared[1:]):
        metrics = _similarity_metrics(previous, current)
        if _is_similar(metrics, phash_threshold, ssim_threshold, hist_threshold, edge_threshold):
            current_cluster.append(current)
            adjacency_metrics.append(metrics)
            continue

        temporal_clusters.append(
            {
                "cluster_index": len(temporal_clusters),
                "frames": current_cluster,
                "adjacency_metrics": adjacency_metrics,
            }
        )
        current_cluster = [current]
        adjacency_metrics = []

    temporal_clusters.append(
        {
            "cluster_index": len(temporal_clusters),
            "frames": current_cluster,
            "adjacency_metrics": adjacency_metrics,
        }
    )

    merged_clusters: list[dict] = []
    global_ssim = max(ssim_threshold - 0.015, 0.0)
    global_edge = edge_threshold + 0.012

    for cluster in temporal_clusters:
        representative = _choose_representative(cluster["frames"])
        placed = False
        for merged in merged_clusters:
            metrics = _similarity_metrics(representative, merged["representative"])
            if _is_similar(metrics, phash_threshold + 1, global_ssim, hist_threshold, global_edge):
                merged["temporal_clusters"].append(cluster)
                merged["frames"].extend(cluster["frames"])
                merged["merge_metrics"].append(metrics)
                if representative.record["sharpness"] > merged["representative"].record["sharpness"]:
                    merged["representative"] = representative
                placed = True
                break
        if not placed:
            merged_clusters.append(
                {
                    "cluster_id": len(merged_clusters),
                    "representative": representative,
                    "frames": list(cluster["frames"]),
                    "temporal_clusters": [cluster],
                    "merge_metrics": [],
                }
            )

    merged_clusters.sort(key=lambda item: item["representative"].record["timestamp"])

    selected_states: list[dict] = []
    for state_idx, merged in enumerate(merged_clusters, start=1):
        representative = merged["representative"]
        state_id = f"state_{state_idx:02d}"
        selected_path = artifact_path(output_dir, "selected", f"{state_id}_original.png")
        copy2(representative.record["path"], selected_path)
        cluster_frame_indices = [frame.record["frame_index"] for frame in merged["frames"]]
        cluster_timestamps = [frame.record["timestamp"] for frame in merged["frames"]]
        state_record = {
            "state_id": state_id,
            "cluster_id": merged["cluster_id"],
            "cluster_size": len(merged["frames"]),
            "temporal_cluster_ids": [entry["cluster_index"] for entry in merged["temporal_clusters"]],
            "source_frame_index": representative.record["frame_index"],
            "source_timestamp": representative.record["timestamp"],
            "frame_path": representative.record["path"],
            "selected_path": str(selected_path),
            "sharpness": representative.record["sharpness"],
            "frame_indices": cluster_frame_indices,
            "timestamps": cluster_timestamps,
            "selection_rationale": (
                f"Selected the sharpest representative from {len(merged['temporal_clusters'])} temporal cluster(s) "
                f"covering {len(merged['frames'])} frame(s)."
            ),
            "similarity_summary": {
                "avg_ssim_within_temporal_cluster": float(
                    np.mean(
                        [metric["ssim"] for cluster in merged["temporal_clusters"] for metric in cluster["adjacency_metrics"]]
                    )
                )
                if any(cluster["adjacency_metrics"] for cluster in merged["temporal_clusters"])
                else 1.0,
                "avg_phash_within_temporal_cluster": float(
                    np.mean(
                        [
                            metric["phash_distance"]
                            for cluster in merged["temporal_clusters"]
                            for metric in cluster["adjacency_metrics"]
                        ]
                    )
                )
                if any(cluster["adjacency_metrics"] for cluster in merged["temporal_clusters"])
                else 0.0,
                "avg_edge_change_within_temporal_cluster": float(
                    np.mean(
                        [
                            metric["edge_change"]
                            for cluster in merged["temporal_clusters"]
                            for metric in cluster["adjacency_metrics"]
                        ]
                    )
                )
                if any(cluster["adjacency_metrics"] for cluster in merged["temporal_clusters"])
                else 0.0,
            },
        }
        selected_states.append(state_record)

    all_frames_sheet = artifact_path(output_dir, "contact_sheets", "all_frames.jpg")
    selected_sheet = artifact_path(output_dir, "contact_sheets", "selected_states.jpg")
    make_contact_sheet(
        [(frame["path"], f"f{frame['frame_index']:04d}  {frame['timestamp']:.2f}s") for frame in frames],
        all_frames_sheet,
        columns=5,
    )
    make_contact_sheet(
        [(state["selected_path"], f"{state['state_id']}  {state['source_timestamp']:.2f}s") for state in selected_states],
        selected_sheet,
        columns=4,
    )

    payload = {
        "config": {
            "phash_threshold": phash_threshold,
            "ssim_threshold": ssim_threshold,
            "hist_threshold": hist_threshold,
            "edge_threshold": edge_threshold,
            "thumb_size": thumb_size,
        },
        "frame_count": len(frames),
        "temporal_cluster_count": len(temporal_clusters),
        "selected_state_count": len(selected_states),
        "selected_states": selected_states,
        "temporal_clusters": [
            {
                "cluster_index": cluster["cluster_index"],
                "frame_indices": [frame.record["frame_index"] for frame in cluster["frames"]],
                "timestamps": [frame.record["timestamp"] for frame in cluster["frames"]],
                "representative_frame_index": _choose_representative(cluster["frames"]).record["frame_index"],
            }
            for cluster in temporal_clusters
        ],
        "contact_sheets": {
            "all_frames": str(all_frames_sheet),
            "selected_states": str(selected_sheet),
        },
    }
    save_json(log_path(output_dir, SELECTED_STATES_LOG), payload)
    return payload

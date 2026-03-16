from __future__ import annotations

from typing import Any


def _video_duration_seconds(frame_payload: dict[str, Any]) -> float | None:
    probe = frame_payload.get("video_probe", {})
    format_info = probe.get("format", {})
    try:
        duration = float(format_info["duration"])
    except (TypeError, ValueError):
        return None
    return max(duration, 0.0)


def build_state_timeline(frame_payload: dict[str, Any], selected_payload: dict[str, Any]) -> dict[str, Any]:
    fps = float(frame_payload.get("fps", 0.0) or 0.0)
    frame_interval = (1.0 / fps) if fps > 0 else 0.1
    selected_states = selected_payload.get("selected_states", [])
    temporal_clusters = sorted(selected_payload.get("temporal_clusters", []), key=lambda item: item["cluster_index"])

    state_by_temporal_cluster: dict[int, str] = {}
    for state in selected_states:
        for cluster_id in state.get("temporal_cluster_ids", []):
            state_by_temporal_cluster[int(cluster_id)] = state["state_id"]

    if not temporal_clusters:
        return {
            "frame_interval": frame_interval,
            "video_duration": 0.0,
            "raw_event_count": 0,
            "event_count": 0,
            "events": [],
        }

    raw_events: list[dict[str, Any]] = []
    for idx, cluster in enumerate(temporal_clusters):
        cluster_index = int(cluster["cluster_index"])
        if cluster_index not in state_by_temporal_cluster:
            raise ValueError(f"Temporal cluster {cluster_index} is missing a mapped state.")

        timestamps = [float(value) for value in cluster.get("timestamps", [])]
        start_time = timestamps[0] if timestamps else idx * frame_interval
        if idx + 1 < len(temporal_clusters):
            next_timestamps = [float(value) for value in temporal_clusters[idx + 1].get("timestamps", [])]
            end_time = next_timestamps[0] if next_timestamps else start_time + frame_interval
        else:
            end_time = (timestamps[-1] + frame_interval) if timestamps else (start_time + frame_interval)

        end_time = max(end_time, start_time + frame_interval)
        raw_events.append(
            {
                "timeline_index": idx,
                "state_id": state_by_temporal_cluster[cluster_index],
                "temporal_cluster_indices": [cluster_index],
                "start_time": round(start_time, 6),
                "end_time": round(end_time, 6),
                "duration_ms": int(round((end_time - start_time) * 1000)),
                "frame_count": len(cluster.get("frame_indices", [])),
                "representative_frame_indices": [cluster.get("representative_frame_index")],
            }
        )

    fallback_video_duration = float(raw_events[-1]["end_time"])
    probe_video_duration = _video_duration_seconds(frame_payload)
    video_duration = probe_video_duration if probe_video_duration is not None else fallback_video_duration
    raw_events[-1]["end_time"] = round(max(float(raw_events[-1]["start_time"]) + 0.001, video_duration), 6)
    raw_events[-1]["duration_ms"] = int(round((raw_events[-1]["end_time"] - raw_events[-1]["start_time"]) * 1000))

    merged_events: list[dict[str, Any]] = []
    for event in raw_events:
        if merged_events and merged_events[-1]["state_id"] == event["state_id"]:
            merged = merged_events[-1]
            merged["temporal_cluster_indices"].extend(event["temporal_cluster_indices"])
            merged["end_time"] = event["end_time"]
            merged["duration_ms"] = int(round((merged["end_time"] - merged["start_time"]) * 1000))
            merged["frame_count"] += event["frame_count"]
            merged["representative_frame_indices"].extend(event["representative_frame_indices"])
            continue
        merged_events.append(dict(event))

    for timeline_index, event in enumerate(merged_events):
        event["timeline_index"] = timeline_index

    return {
        "frame_interval": frame_interval,
        "video_duration": video_duration,
        "raw_event_count": len(raw_events),
        "event_count": len(merged_events),
        "events": merged_events,
    }

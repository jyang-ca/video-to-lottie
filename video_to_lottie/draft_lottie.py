from __future__ import annotations

import base64
import json
import math
import shutil
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image

from .utils import MANIFEST_FILE, artifact_path, load_json


def _parse_frame_rate(manifest: dict[str, Any]) -> float:
    streams = manifest.get("video_probe", {}).get("streams", [])
    for stream in streams:
        if stream.get("codec_type") != "video":
            continue
        for key in ("avg_frame_rate", "r_frame_rate"):
            value = stream.get(key)
            if not value or value == "0/0":
                continue
            if isinstance(value, (int, float)):
                return float(value)
            if "/" in str(value):
                numerator, denominator = str(value).split("/", 1)
                try:
                    numerator_value = float(numerator)
                    denominator_value = float(denominator)
                except ValueError:
                    continue
                if denominator_value != 0:
                    return numerator_value / denominator_value
            try:
                return float(value)
            except ValueError:
                continue
    return float(manifest.get("fps", 10.0) or 10.0)


def _image_dimensions(path: str | Path) -> tuple[int, int]:
    with Image.open(path) as image:
        return image.size


def _png_data_uri(path: str | Path) -> str:
    payload = Path(path).read_bytes()
    encoded = base64.b64encode(payload).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def _opacity_keyframes(events: list[dict[str, Any]], frame_rate: float, total_frames: int) -> list[dict[str, Any]]:
    frame_values: dict[int, int] = {0: 0, total_frames: 0}
    for event in events:
        start_frame = max(0, int(round(float(event["start_time"]) * frame_rate)))
        end_frame = max(start_frame + 1, int(round(float(event["end_time"]) * frame_rate)))
        frame_values[start_frame] = 100
        frame_values[end_frame] = 0

    sorted_pairs = sorted(frame_values.items())
    compressed: list[tuple[int, int]] = []
    for frame_index, value in sorted_pairs:
        if compressed and compressed[-1][1] == value:
            continue
        compressed.append((frame_index, value))

    keyframes: list[dict[str, Any]] = []
    for idx, (frame_index, value) in enumerate(compressed):
        keyframe = {"t": frame_index, "s": [value]}
        if idx < len(compressed) - 1:
            keyframe["h"] = 1
        keyframes.append(keyframe)
    return keyframes


def _image_layer(
    *,
    layer_index: int,
    name: str,
    ref_id: str,
    width: int,
    height: int,
    total_frames: int,
    opacity_keyframes: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "ddd": 0,
        "ind": layer_index,
        "ty": 2,
        "nm": name,
        "refId": ref_id,
        "sr": 1,
        "ks": {
            "o": {"a": 1, "k": opacity_keyframes, "ix": 11},
            "r": {"a": 0, "k": 0, "ix": 10},
            "p": {"a": 0, "k": [width / 2.0, height / 2.0, 0], "ix": 2},
            "a": {"a": 0, "k": [width / 2.0, height / 2.0, 0], "ix": 1},
            "s": {"a": 0, "k": [100, 100, 100], "ix": 6},
        },
        "ao": 0,
        "ip": 0,
        "op": total_frames,
        "st": 0,
        "bm": 0,
    }


def _build_markers(timeline_events: list[dict[str, Any]], frame_rate: float) -> list[dict[str, Any]]:
    markers = []
    for event in timeline_events:
        start_frame = float(event["start_time"]) * frame_rate
        duration_frames = max(1.0, float(event["duration_ms"]) * frame_rate / 1000.0)
        markers.append(
            {
                "tm": round(start_frame, 3),
                "cm": event["state_id"],
                "dr": round(duration_frames, 3),
            }
        )
    return markers


def _build_animation_dict(
    output_dir: Path,
    manifest: dict[str, Any],
    *,
    embed_images: bool,
    image_path_transform,
) -> tuple[dict[str, Any], list[tuple[str, Path]]]:
    canvas_width, canvas_height = manifest["normalization"]["canvas_size"]
    frame_rate = _parse_frame_rate(manifest)
    duration_seconds = float(manifest.get("timeline", {}).get("video_duration", 0.0) or 0.0)
    total_frames = max(1, int(math.ceil(duration_seconds * frame_rate)))
    timeline_events = manifest.get("timeline", {}).get("events", [])

    assets = []
    layers = []
    packaged_images: list[tuple[str, Path]] = []

    for layer_index, state in enumerate(manifest["states"], start=1):
        state_id = state["state_id"]
        image_path = output_dir / state["files"]["normalized_png"]
        width, height = _image_dimensions(image_path)
        ref_id = f"image_{state_id}"
        if embed_images:
            asset = {
                "id": ref_id,
                "w": width,
                "h": height,
                "u": "",
                "p": _png_data_uri(image_path),
                "e": 1,
            }
        else:
            asset_filename, asset_path = image_path_transform(state_id, image_path)
            packaged_images.append((asset_filename, asset_path))
            asset = {
                "id": ref_id,
                "w": width,
                "h": height,
                "u": "",
                "p": asset_filename,
                "e": 0,
            }
        assets.append(asset)

        state_events = [event for event in timeline_events if event["state_id"] == state_id]
        opacity = _opacity_keyframes(state_events, frame_rate, total_frames)
        layers.append(
            _image_layer(
                layer_index=layer_index,
                name=f"{state_id} image",
                ref_id=ref_id,
                width=canvas_width,
                height=canvas_height,
                total_frames=total_frames,
                opacity_keyframes=opacity,
            )
        )

    animation = {
        "v": "5.12.2",
        "fr": frame_rate,
        "ip": 0,
        "op": total_frames,
        "w": canvas_width,
        "h": canvas_height,
        "nm": "Video to Lottie Draft State Switcher",
        "ddd": 0,
        "assets": assets,
        "layers": list(reversed(layers)),
        "markers": _build_markers(timeline_events, frame_rate),
        "meta": {
            "generator": "video-to-lottie",
            "source_video": manifest["input_video"],
            "selected_state_count": manifest["summary"]["selected_state_count"],
            "timeline_event_count": manifest.get("timeline", {}).get("event_count", 0),
            "render_mode": "state-switcher-image-draft",
        },
    }
    return animation, packaged_images


def _dotlottie_manifest(animation_id: str) -> dict[str, Any]:
    return {
        "version": "1",
        "generator": "video-to-lottie",
        "activeAnimationId": animation_id,
        "animations": [
            {
                "id": animation_id,
                "speed": 1,
                "loop": True,
                "autoplay": True,
                "themeColor": "#ffffff",
            }
        ],
    }


def build_draft_lottie(output_dir: str | Path, animation_name: str = "draft_animation") -> dict[str, Any]:
    output_dir = Path(output_dir)
    manifest = load_json(output_dir / MANIFEST_FILE)
    drafts_dir = output_dir / "drafts"
    drafts_dir.mkdir(parents=True, exist_ok=True)

    embedded_animation, _ = _build_animation_dict(
        output_dir,
        manifest,
        embed_images=True,
        image_path_transform=lambda state_id, image_path: (f"images/{state_id}.png", image_path),
    )
    draft_json_path = artifact_path(output_dir, "drafts", f"{animation_name}.json")
    Path(draft_json_path).write_text(json.dumps(embedded_animation, indent=2, ensure_ascii=False), encoding="utf-8")

    package_images_dir = drafts_dir / "images"
    package_images_dir.mkdir(parents=True, exist_ok=True)

    def image_path_transform(state_id: str, image_path: Path) -> tuple[str, Path]:
        return (f"images/{state_id}.png", image_path)

    packaged_animation, packaged_images = _build_animation_dict(
        output_dir,
        manifest,
        embed_images=False,
        image_path_transform=image_path_transform,
    )

    for relative_name, source_path in packaged_images:
        destination = drafts_dir / relative_name
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.resolve() != Path(source_path).resolve():
            shutil.copy2(source_path, destination)

    package_json_path = drafts_dir / f"{animation_name}.package.json"
    package_json_path.write_text(json.dumps(packaged_animation, indent=2, ensure_ascii=False), encoding="utf-8")

    draft_lottie_path = artifact_path(output_dir, "drafts", f"{animation_name}.lottie")
    with zipfile.ZipFile(draft_lottie_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(_dotlottie_manifest(animation_name), indent=2, ensure_ascii=False))
        archive.writestr(
            f"animations/{animation_name}.json",
            json.dumps(packaged_animation, indent=2, ensure_ascii=False),
        )
        for relative_name, _source_path in packaged_images:
            archive.write(drafts_dir / relative_name, arcname=relative_name)

    return {
        "draft_json_path": str(draft_json_path),
        "draft_lottie_path": str(draft_lottie_path),
        "package_animation_json": str(package_json_path),
        "frame_rate": embedded_animation["fr"],
        "duration_frames": embedded_animation["op"],
        "state_count": manifest["summary"]["selected_state_count"],
        "timeline_event_count": manifest.get("timeline", {}).get("event_count", 0),
    }

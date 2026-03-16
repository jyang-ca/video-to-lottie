from __future__ import annotations

import argparse
import json
from pathlib import Path

from .build_manifest import build_manifest
from .draft_lottie import build_draft_lottie
from .extract_frames import extract_frames
from .normalize import normalize_states
from .preview import build_preview
from .remove_bg import remove_background
from .select_states import select_states
from .vectorize import vectorize_states


def _add_output_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--output", default="output", help="Output directory for all intermediate artifacts.")


def _add_selection_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--phash-threshold", type=int, default=5, help="Maximum phash distance for near-duplicate frames.")
    parser.add_argument("--ssim-threshold", type=float, default=0.95, help="Minimum SSIM for near-duplicate frames.")
    parser.add_argument("--hist-threshold", type=float, default=0.09, help="Maximum histogram distance for near-duplicate frames.")
    parser.add_argument("--edge-threshold", type=float, default=0.045, help="Maximum edge-change ratio for near-duplicate frames.")
    parser.add_argument("--thumb-size", type=int, default=128, help="Thumbnail size for scoring frames.")


def _add_background_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--bg-border-ratio", type=float, default=0.08, help="Fraction of each frame edge used to model the background.")
    parser.add_argument("--bg-threshold-scale", type=float, default=2.0, help="Scale factor applied to border-color distance when masking.")
    parser.add_argument("--mask-blur", type=int, default=5, help="Gaussian blur radius used to soften alpha edges.")


def _add_normalization_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--padding", type=int, default=48, help="Transparent padding added around each normalized state.")
    parser.add_argument("--target-height", type=int, default=None, help="Target content height in pixels. Defaults to median state height.")
    parser.add_argument("--min-scale", type=float, default=0.85, help="Lower bound for automatic scale normalization.")
    parser.add_argument("--max-scale", type=float, default=1.15, help="Upper bound for automatic scale normalization.")


def _add_vectorization_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--max-colors", type=int, default=6, help="Maximum number of quantized colors used during SVG generation.")
    parser.add_argument("--min-region-area", type=int, default=32, help="Minimum pixel area for a color region to become an SVG path.")
    parser.add_argument("--simplify", type=float, default=0.006, help="Path simplification ratio for contour tracing.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="video-to-lottie",
        description="Convert a short cartoon MP4 into Lottie-ready state assets with modular, inspectable stages.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_parser = subparsers.add_parser("run", help="Run the full semi-automatic pipeline.")
    run_parser.add_argument("input_video", help="Path to the input MP4.")
    _add_output_argument(run_parser)
    run_parser.add_argument("--fps", type=float, default=10.0, help="Frame sampling rate for ffmpeg extraction.")
    _add_selection_arguments(run_parser)
    _add_background_arguments(run_parser)
    _add_normalization_arguments(run_parser)
    _add_vectorization_arguments(run_parser)
    run_parser.add_argument("--preview-dwell-ms", type=int, default=650, help="Autoplay dwell time used in preview.html.")
    run_parser.add_argument("--skip-preview", action="store_true", help="Skip generating preview.html.")
    run_parser.add_argument("--skip-draft", action="store_true", help="Skip generating draft_animation.json and draft_animation.lottie.")

    extract_parser = subparsers.add_parser("extract", help="Extract frames from the source video.")
    extract_parser.add_argument("input_video", help="Path to the input MP4.")
    _add_output_argument(extract_parser)
    extract_parser.add_argument("--fps", type=float, default=10.0, help="Frame sampling rate for ffmpeg extraction.")

    select_parser = subparsers.add_parser("select", help="Score frames, cluster duplicates, and keep core states.")
    _add_output_argument(select_parser)
    _add_selection_arguments(select_parser)

    bg_parser = subparsers.add_parser("remove-bg", help="Generate masks and transparent PNG cutouts for each state.")
    _add_output_argument(bg_parser)
    _add_background_arguments(bg_parser)

    normalize_parser = subparsers.add_parser("normalize", help="Align and scale state cutouts onto a shared canvas.")
    _add_output_argument(normalize_parser)
    _add_normalization_arguments(normalize_parser)

    vectorize_parser = subparsers.add_parser("vectorize", help="Trace normalized PNGs into simplified SVGs.")
    _add_output_argument(vectorize_parser)
    _add_vectorization_arguments(vectorize_parser)

    manifest_parser = subparsers.add_parser("manifest", help="Assemble manifest.json from stage outputs.")
    _add_output_argument(manifest_parser)

    preview_parser = subparsers.add_parser("preview", help="Generate a simple browser preview for state transitions.")
    _add_output_argument(preview_parser)
    preview_parser.add_argument("--preview-dwell-ms", type=int, default=650, help="Autoplay dwell time used in preview.html.")

    draft_parser = subparsers.add_parser("draft", help="Generate uploadable draft_animation.json and draft_animation.lottie files.")
    _add_output_argument(draft_parser)
    draft_parser.add_argument("--animation-name", default="draft_animation", help="Base name for the generated draft animation files.")

    return parser


def _print_result(result: dict) -> None:
    print(json.dumps(result, indent=2, ensure_ascii=False))


def run_pipeline(args: argparse.Namespace) -> dict:
    extract_result = extract_frames(args.input_video, args.output, fps=args.fps)
    select_result = select_states(
        args.output,
        phash_threshold=args.phash_threshold,
        ssim_threshold=args.ssim_threshold,
        hist_threshold=args.hist_threshold,
        edge_threshold=args.edge_threshold,
        thumb_size=args.thumb_size,
    )
    bg_result = remove_background(
        args.output,
        border_ratio=args.bg_border_ratio,
        threshold_scale=args.bg_threshold_scale,
        mask_blur=args.mask_blur,
    )
    normalization_result = normalize_states(
        args.output,
        padding=args.padding,
        target_height=args.target_height,
        min_scale=args.min_scale,
        max_scale=args.max_scale,
    )
    vector_result = vectorize_states(
        args.output,
        max_colors=args.max_colors,
        min_region_area=args.min_region_area,
        simplify=args.simplify,
    )
    build_manifest(args.output)
    draft_result = None if args.skip_draft else build_draft_lottie(args.output)
    preview_result = None if args.skip_preview else build_preview(args.output, dwell_ms=args.preview_dwell_ms)
    return {
        "output_dir": str(Path(args.output).resolve()),
        "frames": extract_result["frame_count"],
        "selected_states": select_result["selected_state_count"],
        "background_model_confidence": bg_result["background_model"]["confidence"],
        "normalized_canvas": normalization_result["canvas_size"],
        "svg_count": len(vector_result["states"]),
        "manifest": str((Path(args.output) / "manifest.json").resolve()),
        "preview": str(Path(preview_result["preview_path"]).resolve()) if preview_result else None,
        "draft_json": str(Path(draft_result["draft_json_path"]).resolve()) if draft_result else None,
        "draft_lottie": str(Path(draft_result["draft_lottie_path"]).resolve()) if draft_result else None,
    }


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "run":
        _print_result(run_pipeline(args))
        return

    if args.command == "extract":
        _print_result(extract_frames(args.input_video, args.output, fps=args.fps))
        return

    if args.command == "select":
        _print_result(
            select_states(
                args.output,
                phash_threshold=args.phash_threshold,
                ssim_threshold=args.ssim_threshold,
                hist_threshold=args.hist_threshold,
                edge_threshold=args.edge_threshold,
                thumb_size=args.thumb_size,
            )
        )
        return

    if args.command == "remove-bg":
        _print_result(
            remove_background(
                args.output,
                border_ratio=args.bg_border_ratio,
                threshold_scale=args.bg_threshold_scale,
                mask_blur=args.mask_blur,
            )
        )
        return

    if args.command == "normalize":
        _print_result(
            normalize_states(
                args.output,
                padding=args.padding,
                target_height=args.target_height,
                min_scale=args.min_scale,
                max_scale=args.max_scale,
            )
        )
        return

    if args.command == "vectorize":
        _print_result(
            vectorize_states(
                args.output,
                max_colors=args.max_colors,
                min_region_area=args.min_region_area,
                simplify=args.simplify,
            )
        )
        return

    if args.command == "manifest":
        _print_result(build_manifest(args.output))
        return

    if args.command == "preview":
        _print_result(build_preview(args.output, dwell_ms=args.preview_dwell_ms))
        return

    if args.command == "draft":
        _print_result(build_draft_lottie(args.output, animation_name=args.animation_name))
        return

    parser.error(f"Unknown command: {args.command}")

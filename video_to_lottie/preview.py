from __future__ import annotations

import json
from pathlib import Path

from .timeline import build_state_timeline
from .utils import FRAME_INDEX_LOG, MANIFEST_FILE, SELECTED_STATES_LOG, artifact_path, load_json, log_path


def _preview_asset_path(preview_dir: Path, output_dir: Path, relative_asset_path: str) -> str:
    return str(Path("..") / relative_asset_path).replace("\\", "/")


def _resolve_timeline(output_dir: Path, manifest: dict) -> dict:
    timeline = manifest.get("timeline")
    if timeline and timeline.get("events"):
        return timeline
    frame_payload = load_json(log_path(output_dir, FRAME_INDEX_LOG))
    selected_payload = load_json(log_path(output_dir, SELECTED_STATES_LOG))
    return build_state_timeline(frame_payload, selected_payload)


def build_preview(output_dir: str | Path, dwell_ms: int = 650) -> dict:
    output_dir = Path(output_dir)
    manifest = load_json(output_dir / MANIFEST_FILE)
    timeline_payload = _resolve_timeline(output_dir, manifest)
    preview_dir = output_dir / "previews"
    preview_dir.mkdir(parents=True, exist_ok=True)

    preview_states = []
    for state in manifest["states"]:
        preview_states.append(
            {
                "state_id": state["state_id"],
                "timestamp": state["source_timestamp"],
                "cluster_size": state["cluster_size"],
                "normalized_png": _preview_asset_path(preview_dir, output_dir, state["files"]["normalized_png"]),
                "svg": _preview_asset_path(preview_dir, output_dir, state["files"]["svg"]),
                "overlay_preview": _preview_asset_path(preview_dir, output_dir, state["files"]["overlay_preview"]),
                "method": state["background_removal"]["method"],
            }
        )

    preview_timeline = []
    for event in timeline_payload.get("events", []):
        preview_timeline.append(
            {
                "timeline_index": event["timeline_index"],
                "state_id": event["state_id"],
                "start_time": event["start_time"],
                "end_time": event["end_time"],
                "duration_ms": event["duration_ms"],
                "frame_count": event["frame_count"],
                "temporal_cluster_indices": event["temporal_cluster_indices"],
            }
        )

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Video to Lottie Preview</title>
  <style>
    :root {{
      --bg: #f4efe6;
      --panel: rgba(255, 252, 247, 0.88);
      --ink: #1d1d1d;
      --muted: #6a655d;
      --accent: #d9713c;
      --border: rgba(29, 29, 29, 0.08);
      --shadow: 0 18px 50px rgba(78, 57, 32, 0.12);
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      color: var(--ink);
      font-family: "Avenir Next", "Segoe UI", sans-serif;
      background:
        radial-gradient(circle at top left, rgba(217, 113, 60, 0.16), transparent 28%),
        radial-gradient(circle at 80% 20%, rgba(86, 123, 119, 0.16), transparent 30%),
        linear-gradient(180deg, #faf5ec 0%, var(--bg) 100%);
      min-height: 100vh;
    }}
    .shell {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 28px 18px 40px;
    }}
    .hero {{
      display: grid;
      gap: 18px;
      grid-template-columns: minmax(0, 1.5fr) minmax(280px, 0.9fr);
    }}
    .panel {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 24px;
      box-shadow: var(--shadow);
      backdrop-filter: blur(8px);
    }}
    .stage {{
      padding: 24px;
    }}
    .stage h1 {{
      margin: 0 0 10px;
      font-size: clamp(1.8rem, 3vw, 2.8rem);
      line-height: 1.05;
      letter-spacing: -0.04em;
    }}
    .stage p {{
      margin: 0 0 18px;
      color: var(--muted);
      line-height: 1.5;
    }}
    .viewer {{
      min-height: 420px;
      border-radius: 20px;
      border: 1px dashed rgba(29, 29, 29, 0.16);
      background:
        linear-gradient(45deg, rgba(29, 29, 29, 0.05) 25%, transparent 25%, transparent 75%, rgba(29, 29, 29, 0.05) 75%),
        linear-gradient(45deg, rgba(29, 29, 29, 0.05) 25%, transparent 25%, transparent 75%, rgba(29, 29, 29, 0.05) 75%);
      background-size: 32px 32px;
      background-position: 0 0, 16px 16px;
      display: grid;
      place-items: center;
      overflow: hidden;
    }}
    .viewer img {{
      max-width: min(90%, 560px);
      max-height: 380px;
      image-rendering: auto;
      transition: opacity 180ms ease;
    }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      margin-top: 18px;
      align-items: center;
    }}
    .controls .ghost {{
      margin-left: auto;
      color: var(--muted);
      font-size: 0.92rem;
    }}
    button {{
      border: 0;
      background: var(--accent);
      color: white;
      padding: 10px 16px;
      border-radius: 999px;
      font: inherit;
      cursor: pointer;
    }}
    button.secondary {{
      background: rgba(29, 29, 29, 0.08);
      color: var(--ink);
    }}
    .meta {{
      padding: 24px;
    }}
    .meta h2, .filmstrip h2 {{
      margin: 0 0 10px;
      font-size: 1rem;
      text-transform: uppercase;
      letter-spacing: 0.12em;
    }}
    .fact {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      padding: 10px 0;
      border-bottom: 1px solid rgba(29, 29, 29, 0.07);
      color: var(--muted);
    }}
    .fact strong {{
      color: var(--ink);
      font-weight: 600;
    }}
    .filmstrip {{
      margin-top: 20px;
      padding: 20px;
    }}
    .states {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 14px;
    }}
    .state-card {{
      border-radius: 18px;
      overflow: hidden;
      border: 1px solid rgba(29, 29, 29, 0.08);
      background: rgba(255, 255, 255, 0.82);
      cursor: pointer;
    }}
    .state-card img {{
      width: 100%;
      aspect-ratio: 1 / 1;
      object-fit: contain;
      display: block;
      background:
        linear-gradient(45deg, rgba(29, 29, 29, 0.05) 25%, transparent 25%, transparent 75%, rgba(29, 29, 29, 0.05) 75%),
        linear-gradient(45deg, rgba(29, 29, 29, 0.05) 25%, transparent 25%, transparent 75%, rgba(29, 29, 29, 0.05) 75%);
      background-size: 24px 24px;
      background-position: 0 0, 12px 12px;
    }}
    .state-card div {{
      padding: 10px 12px 12px;
      font-size: 0.92rem;
      color: var(--muted);
    }}
    .state-card strong {{
      color: var(--ink);
      display: block;
      margin-bottom: 4px;
    }}
    @media (max-width: 860px) {{
      .hero {{
        grid-template-columns: 1fr;
      }}
      .viewer {{
        min-height: 320px;
      }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <div class="hero">
      <section class="panel stage">
        <h1>Lottie-ready state preview</h1>
        <p>Play the extracted states either as an even review loop or with source-video timing so you can judge whether the cut states feel stable enough for downstream Lottie authoring.</p>
        <div class="viewer"><img id="stage-image" alt="Current state preview"></div>
        <div class="controls">
          <button id="prev">Previous</button>
          <button id="play">Pause</button>
          <button id="next">Next</button>
          <button class="secondary" id="toggle-mode">Loop Core States</button>
          <button class="secondary" id="toggle-source">Show SVG</button>
          <span class="ghost" id="mode-pill"></span>
        </div>
      </section>
      <aside class="panel meta">
        <h2>Summary</h2>
        <div class="fact"><span>Input video</span><strong>{Path(manifest["input_video"]).name}</strong></div>
        <div class="fact"><span>Frames sampled</span><strong>{manifest["summary"]["frame_count"]}</strong></div>
        <div class="fact"><span>Core states</span><strong>{manifest["summary"]["selected_state_count"]}</strong></div>
        <div class="fact"><span>Timeline events</span><strong>{timeline_payload.get("event_count", 0)}</strong></div>
        <div class="fact"><span>Background model confidence</span><strong>{manifest["background_model"]["confidence"]:.2f}</strong></div>
        <div class="fact"><span>Canvas size</span><strong>{manifest["normalization"]["canvas_size"][0]} x {manifest["normalization"]["canvas_size"][1]}</strong></div>
        <div class="fact"><span>Video duration</span><strong>{timeline_payload.get("video_duration", 0.0):.2f}s</strong></div>
        <div class="fact"><span>Loop dwell</span><strong>{dwell_ms} ms</strong></div>
        <div class="fact"><span>Playback mode</span><strong id="mode-label">Original timing</strong></div>
        <div class="fact"><span>Current timing</span><strong id="timing-label">-</strong></div>
        <div class="fact"><span>Current step</span><strong id="step-label">-</strong></div>
        <div class="fact"><span>Current state</span><strong id="state-label">-</strong></div>
      </aside>
    </div>

    <section class="panel filmstrip">
      <h2>Selected states</h2>
      <div class="states" id="states"></div>
    </section>
  </div>

  <script>
    const states = {json.dumps(preview_states, ensure_ascii=False)};
    const timeline = {json.dumps(preview_timeline, ensure_ascii=False)};
    const stateById = new Map(states.map((state) => [state.state_id, state]));
    const hasTimeline = timeline.length > 0;
    const indices = {{ states: 0, timeline: 0 }};
    let playbackMode = hasTimeline ? "timeline" : "states";
    let playing = true;
    let showSvg = false;
    const dwellMs = {dwell_ms};
    const image = document.getElementById("stage-image");
    const stateLabel = document.getElementById("state-label");
    const timingLabel = document.getElementById("timing-label");
    const stepLabel = document.getElementById("step-label");
    const modeLabel = document.getElementById("mode-label");
    const modePill = document.getElementById("mode-pill");
    const stateGrid = document.getElementById("states");
    const playButton = document.getElementById("play");
    const toggleModeButton = document.getElementById("toggle-mode");
    const toggleButton = document.getElementById("toggle-source");
    let timer = null;

    function sourceFor(state) {{
      return showSvg ? state.svg : state.normalized_png;
    }}

    function activeItems() {{
      return playbackMode === "timeline" ? timeline : states;
    }}

    function activeIndex() {{
      return indices[playbackMode];
    }}

    function currentItem() {{
      const items = activeItems();
      if (!items.length) {{
        return null;
      }}
      return items[activeIndex()];
    }}

    function currentState() {{
      const item = currentItem();
      if (!item) {{
        return null;
      }}
      return playbackMode === "timeline" ? stateById.get(item.state_id) : item;
    }}

    function syncModeControls() {{
      const originalMode = playbackMode === "timeline";
      modeLabel.textContent = originalMode ? "Original timing" : "Loop core states";
      modePill.textContent = originalMode ? "source timing" : "equal dwell";
      toggleModeButton.textContent = originalMode ? "Loop Core States" : "Use Original Timing";
      toggleModeButton.disabled = !hasTimeline;
    }}

    function render() {{
      const item = currentItem();
      const state = currentState();
      if (!item || !state) {{
        return;
      }}
      image.src = sourceFor(state);
      if (playbackMode === "timeline") {{
        stateLabel.textContent = `${{state.state_id}} · ${{item.start_time.toFixed(2)}}-${{item.end_time.toFixed(2)}}s · ${{state.method}}`;
        timingLabel.textContent = `${{item.duration_ms}} ms from source`;
        stepLabel.textContent = `${{activeIndex() + 1}} / ${{timeline.length}}`;
      }} else {{
        stateLabel.textContent = `${{state.state_id}} · ${{state.timestamp.toFixed(2)}}s · ${{state.method}}`;
        timingLabel.textContent = `${{dwellMs}} ms fixed dwell`;
        stepLabel.textContent = `${{activeIndex() + 1}} / ${{states.length}}`;
      }}
      [...stateGrid.children].forEach((node) => {{
        node.style.outline = node.dataset.stateId === state.state_id ? "2px solid var(--accent)" : "none";
      }});
      syncModeControls();
    }}

    function setIndex(nextIndex) {{
      const items = activeItems();
      if (!items.length) {{
        return;
      }}
      indices[playbackMode] = (nextIndex + items.length) % items.length;
      render();
    }}

    function currentDelayMs() {{
      const item = currentItem();
      if (!item) {{
        return dwellMs;
      }}
      return playbackMode === "timeline" ? Math.max(40, item.duration_ms) : dwellMs;
    }}

    function clearTimer() {{
      if (timer) {{
        window.clearTimeout(timer);
        timer = null;
      }}
    }}

    function schedule() {{
      clearTimer();
      if (playing && activeItems().length > 1) {{
        timer = window.setTimeout(() => {{
          setIndex(activeIndex() + 1);
          schedule();
        }}, currentDelayMs());
      }}
      playButton.textContent = playing ? "Pause" : "Play";
    }}

    function setPlaybackMode(nextMode) {{
      if (nextMode === playbackMode) {{
        return;
      }}
      const state = currentState();
      playbackMode = nextMode;
      if (state) {{
        if (playbackMode === "timeline") {{
          const targetIndex = timeline.findIndex((entry) => entry.state_id === state.state_id);
          indices.timeline = targetIndex >= 0 ? targetIndex : 0;
        }} else {{
          const targetIndex = states.findIndex((entry) => entry.state_id === state.state_id);
          indices.states = targetIndex >= 0 ? targetIndex : 0;
        }}
      }}
      render();
      schedule();
    }}

    document.getElementById("prev").addEventListener("click", () => {{
      setIndex(activeIndex() - 1);
      schedule();
    }});
    document.getElementById("next").addEventListener("click", () => {{
      setIndex(activeIndex() + 1);
      schedule();
    }});
    playButton.addEventListener("click", () => {{
      playing = !playing;
      schedule();
    }});
    toggleModeButton.addEventListener("click", () => {{
      setPlaybackMode(playbackMode === "timeline" ? "states" : "timeline");
    }});
    toggleButton.addEventListener("click", () => {{
      showSvg = !showSvg;
      toggleButton.textContent = showSvg ? "Show PNG" : "Show SVG";
      render();
    }});

    states.forEach((state, stateIndex) => {{
      const card = document.createElement("button");
      card.className = "state-card";
      card.dataset.stateId = state.state_id;
      card.innerHTML = `
        <img src="${{state.overlay_preview}}" alt="${{state.state_id}} overlay preview">
        <div>
          <strong>${{state.state_id}}</strong>
          ${{state.timestamp.toFixed(2)}}s · ${{state.cluster_size}} frame(s)
        </div>
      `;
      card.addEventListener("click", () => {{
        if (playbackMode === "timeline" && hasTimeline) {{
          const targetIndex = timeline.findIndex((entry) => entry.state_id === state.state_id);
          indices.timeline = targetIndex >= 0 ? targetIndex : 0;
          render();
        }} else {{
          indices.states = stateIndex;
          render();
        }}
        schedule();
      }});
      stateGrid.appendChild(card);
    }});

    render();
    schedule();
  </script>
</body>
</html>
"""
    preview_path = artifact_path(output_dir, "previews", "preview.html")
    Path(preview_path).write_text(html, encoding="utf-8")
    return {
        "preview_path": str(preview_path),
        "state_count": len(preview_states),
        "timeline_event_count": len(preview_timeline),
        "dwell_ms": dwell_ms,
    }

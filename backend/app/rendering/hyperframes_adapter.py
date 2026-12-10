from __future__ import annotations

import html
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.schemas.editing_plan import EditingPlanDocument, OverlayGraphicSpec


class HyperFramesCompositionAdapter:
    """
    Translates the canonical ClipGemini EditingPlanDocument into a standards-compliant
    HyperFrames 0.10.32 HTML + GSAP composition workspace (Apache-2.0) and runs
    real CLI lint / render passes when ENABLE_HYPERFRAMES_RENDER is enabled.
    """

    def write_project(
        self,
        *,
        plan: EditingPlanDocument,
        asset_paths: dict[str, Path],
        output_dir: Path,
    ) -> Path:
        output_dir.mkdir(parents=True, exist_ok=True)
        assets_dir = output_dir / "assets"
        comps_dir = output_dir / "compositions"
        assets_dir.mkdir(parents=True, exist_ok=True)
        comps_dir.mkdir(parents=True, exist_ok=True)

        # Stage referenced source files locally under assets/ per HyperFrames contract
        staged_rel: dict[str, str] = {}
        for aid, src_path in asset_paths.items():
            if not src_path.is_file():
                continue
            ext = src_path.suffix.lower() or ".mp4"
            dest_name = f"{aid}{ext}"
            dest_path = assets_dir / dest_name
            if not dest_path.exists():
                try:
                    os.symlink(src_path.resolve(), dest_path)
                except OSError:
                    shutil.copy2(src_path, dest_path)
            staged_rel[aid] = f"assets/{dest_name}"

        total_dur = max(
            1.0,
            round(
                plan.estimated_duration_seconds
                or sum(c.clip_duration_seconds for c in plan.clips if c.enabled)
                or 5.0,
                3,
            ),
        )
        width = plan.width or 1080
        height = plan.height or 1920
        fps = plan.target_fps or 30

        body_elements: list[str] = []
        subcomp_hosts: list[str] = []
        gsap_lines: list[str] = []

        # 1. Timed main video & image clips (lane 1 & 2)
        ordered_clips = sorted([c for c in plan.clips if c.enabled], key=lambda c: c.sequence_index)
        for idx, clip in enumerate(ordered_clips):
            rel_src = staged_rel.get(clip.asset_id)
            if not rel_src:
                continue
            cid = f"clip_{idx}"
            t_start = max(0.0, clip.timeline_start_sec)
            c_dur = max(0.2, clip.clip_duration_seconds)
            fit = "contain" if (clip.is_screenshot or clip.fit_mode == "contain") else "cover"

            if clip.item_type == "image":
                body_elements.append(
                    f'    <img id="{cid}" class="clip media-layer" src="{html.escape(rel_src)}" '
                    f'data-start="{t_start:.3f}" data-duration="{c_dur:.3f}" data-track-index="1" '
                    f'style="object-fit: {fit};" />'
                )
            else:
                has_audio = not clip.muted and clip.volume > 0.01
                audio_attr = 'data-has-audio="true"' if has_audio else 'muted="muted"'
                body_elements.append(
                    f'    <video id="{cid}" class="clip media-layer" src="{html.escape(rel_src)}" '
                    f'data-start="{t_start:.3f}" data-duration="{c_dur:.3f}" '
                    f'data-media-start="{clip.source_start_sec:.3f}" '
                    f'data-playback-rate="{clip.playback_speed:.3f}" '
                    f'data-volume="{clip.volume:.3f}" {audio_attr} data-track-index="1" '
                    f'style="object-fit: {fit};"></video>'
                )

            # Motion treatment via GSAP seekable fromTo
            eff = clip.motion.effect
            inten = max(0.05, min(1.0, clip.motion.intensity))
            if eff in ("zoom_in", "push_in", "zoom_punch", "screenshot_feature_zoom"):
                end_scale = 1.0 + 0.16 * inten
                gsap_lines.append(
                    f'tl.fromTo("#{cid}", {{ scale: 1.0 }}, {{ scale: {end_scale:.3f}, duration: {c_dur:.3f}, ease: "power1.inOut" }}, {t_start:.3f});'
                )
            elif eff in ("zoom_out", "pull_back"):
                start_scale = 1.0 + 0.16 * inten
                gsap_lines.append(
                    f'tl.fromTo("#{cid}", {{ scale: {start_scale:.3f} }}, {{ scale: 1.0, duration: {c_dur:.3f}, ease: "power2.out" }}, {t_start:.3f});'
                )

        # 2. Motion graphics overlay sub-compositions (avoids nested_structure_needs_subcomposition warnings)
        for g_idx, og in enumerate(plan.overlay_graphics):
            if not og.enabled or og.end_time <= og.start_time:
                continue
            comp_id = f"gfx_{g_idx}"
            comp_rel = f"compositions/{comp_id}.html"
            self._write_graphic_subcomposition(
                out_path=output_dir / comp_rel,
                comp_id=comp_id,
                og=og,
                width=width,
                height=height,
            )
            subcomp_hosts.append(
                f'    <div id="{comp_id}" data-composition-id="{comp_id}" '
                f'data-composition-src="{comp_rel}" data-start="{og.start_time:.3f}" '
                f'data-duration="{max(0.2, og.end_time - og.start_time):.3f}" '
                f'data-track-index="2" data-track-kind="graphics" '
                f'data-width="{width}" data-height="{height}"></div>'
            )

        # 3. Real captions sub-composition (lane 3, 80% safe band)
        active_caps = [c for c in plan.captions if c.enabled and c.text.strip()]
        if active_caps:
            cap_comp_rel = "compositions/captions.html"
            self._write_captions_subcomposition(
                out_path=output_dir / cap_comp_rel,
                captions=active_caps,
                width=width,
                height=height,
            )
            subcomp_hosts.append(
                f'    <div id="captions_layer" data-composition-id="captions_layer" '
                f'data-composition-src="{cap_comp_rel}" data-start="0" '
                f'data-duration="{total_dur:.3f}" data-track-index="3" '
                f'data-track-kind="captions" data-width="{width}" data-height="{height}"></div>'
            )

        # 4. Separate Audio Tracks (music & voiceover)
        if plan.background_music and plan.background_music.asset_id:
            bg_src = staged_rel.get(plan.background_music.asset_id)
            if bg_src:
                bm = plan.background_music
                body_elements.append(
                    f'    <audio id="bgm_main" class="clip" src="{html.escape(bg_src)}" '
                    f'data-start="0" data-duration="{total_dur:.3f}" '
                    f'data-media-start="{bm.start_offset_seconds:.3f}" '
                    f'data-volume="{bm.volume:.3f}" data-fade-in="{bm.fade_in_seconds:.2f}" '
                    f'data-fade-out="{bm.fade_out_seconds:.2f}" data-track-index="4"></audio>'
                )

        if plan.voiceover and plan.voiceover.asset_id:
            vo_src = staged_rel.get(plan.voiceover.asset_id)
            if vo_src:
                vo = plan.voiceover
                body_elements.append(
                    f'    <audio id="voiceover_main" class="clip" src="{html.escape(vo_src)}" '
                    f'data-start="0" data-duration="{total_dur:.3f}" '
                    f'data-media-start="{vo.start_offset_seconds:.3f}" '
                    f'data-volume="{vo.volume:.3f}" data-track-index="5"></audio>'
                )

        index_html = f"""<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{ width: 100%; height: 100%; background: #09090b; overflow: hidden; font-family: Inter, sans-serif; }}
    #root {{ position: relative; width: 100%; height: 100%; background: #09090b; overflow: hidden; }}
    .media-layer {{ position: absolute; inset: 0; width: 100%; height: 100%; }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{total_dur:.3f}" data-width="{width}" data-height="{height}" data-fps="{fps}">
{chr(10).join(body_elements)}
{chr(10).join(subcomp_hosts)}
  </div>
  <script src="https://cdn.jsdelivr.net/npm/gsap@3.12.7/dist/gsap.min.js"></script>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join('    ' + ln for ln in gsap_lines) if gsap_lines else '// Timeline driven by HyperFrames runtime'}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
"""
        (output_dir / "index.html").write_text(index_html, encoding="utf-8")
        return output_dir

    def _write_graphic_subcomposition(
        self,
        *,
        out_path: Path,
        comp_id: str,
        og: OverlayGraphicSpec,
        width: int,
        height: int,
    ) -> None:
        dur = max(0.2, og.end_time - og.start_time)
        top_pct = 12 if og.position == "top" else (42 if og.position == "center" else 68)
        badge_html = (
            f'<div class="metric">{html.escape(og.metric_value)}</div>'
            if og.metric_value.strip()
            else ""
        )
        sub_html = (
            f'<p class="sub">{html.escape(og.subtitle)}</p>'
            if og.subtitle.strip()
            else ""
        )
        content = f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; font-family: Inter, sans-serif; pointer-events: none; }}
    .{comp_id}-card {{
      position: absolute; left: 10%; right: 10%; top: {top_pct}%;
      padding: 28px 34px; border-radius: 22px;
      background: rgba(10, 14, 24, 0.88);
      border: 2px solid {html.escape(og.accent_color)};
      color: #f8fafc;
    }}
    .{comp_id}-card .tag {{ font-size: 20px; font-weight: 700; color: {html.escape(og.accent_color)}; text-transform: uppercase; letter-spacing: 0.08em; margin-bottom: 8px; }}
    .{comp_id}-card .metric {{ font-size: 56px; font-weight: 900; color: #ffffff; margin-bottom: 6px; }}
    .{comp_id}-card .title {{ font-size: 38px; font-weight: 800; line-height: 1.15; }}
    .{comp_id}-card .sub {{ font-size: 24px; color: #cbd5e1; margin-top: 8px; }}
  </style>
  <div id="root" data-composition-id="{comp_id}" data-width="{width}" data-height="{height}">
    <div id="{comp_id}_box" class="clip {comp_id}-card" data-start="0" data-duration="{dur:.3f}">
      <div class="tag">{html.escape(og.recipe_id.replace("_", " "))}</div>
      {badge_html}
      <div class="title">{html.escape(og.title)}</div>
      {sub_html}
    </div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#{comp_id}_box", {{ y: 24, opacity: 0 }}, {{ y: 0, opacity: 1, duration: 0.25, ease: "power3.out" }}, 0);
    window.__timelines = window.__timelines || {{}};
    window.__timelines["{comp_id}"] = tl;
  </script>
</template>
"""
        out_path.write_text(content, encoding="utf-8")

    def _write_captions_subcomposition(
        self,
        *,
        out_path: Path,
        captions: list[Any],
        width: int,
        height: int,
    ) -> None:
        lines: list[str] = []
        tweens: list[str] = []
        for idx, cap in enumerate(sorted(captions, key=lambda c: c.start_time)):
            cid = f"cap_{idx}"
            dur = max(0.15, round(cap.end_time - cap.start_time, 3))
            top_css = (
                "12%" if cap.position == "top" else ("46%" if cap.position == "center" else "78%")
            )
            fs = max(24, min(88, int(cap.font_size)))
            lines.append(
                f'    <div id="{cid}" class="clip cap-pill" data-start="{cap.start_time:.3f}" '
                f'data-duration="{dur:.3f}" style="top: {top_css}; font-size: {fs}px; color: {html.escape(cap.text_color)};">'
                f"{html.escape(cap.text)}</div>"
            )
            if cap.entry_animation in ("pop", "fade", "slide_up"):
                tweens.append(
                    f'tl.fromTo("#{cid}", {{ scale: 0.9, opacity: 0 }}, {{ scale: 1.0, opacity: 1, duration: 0.14, ease: "power2.out" }}, {cap.start_time:.3f});'
                )
        content = f"""<template>
  <style>
    #root {{ position: absolute; inset: 0; font-family: Inter, sans-serif; }}
    .cap-pill {{
      position: absolute; left: 10%; right: 10%; text-align: center;
      font-weight: 800; line-height: 1.2; text-shadow: 0 3px 10px rgba(0,0,0,0.9);
      padding: 8px 16px; border-radius: 12px; background: rgba(0, 0, 0, 0.55);
    }}
  </style>
  <div id="root" data-composition-id="captions_layer" data-width="{width}" data-height="{height}">
{chr(10).join(lines)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join('    ' + tw for tw in tweens)}
    window.__timelines = window.__timelines || {{}};
    window.__timelines["captions_layer"] = tl;
  </script>
</template>
"""
        out_path.write_text(content, encoding="utf-8")

    def run_lint(self, project_dir: Path) -> dict[str, Any]:
        settings = get_settings()
        pkg = f"hyperframes@{settings.HYPERFRAMES_CLI_VERSION}"
        proc = subprocess.run(
            ["npx", "--yes", pkg, "lint", str(project_dir), "--json"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        raw = (proc.stdout or "").strip()
        if not raw:
            raise AppException(
                f"HyperFrames lint produced no JSON output: {proc.stderr[-300:]}",
                status_code=500,
                error_code="hyperframes_lint_failed",
            )
        return json.loads(raw)

    def render_mp4(
        self,
        *,
        project_dir: Path,
        output_mp4: Path,
        fps: int = 30,
        quality: str = "draft",
        timeout_seconds: int = 300,
    ) -> Path:
        settings = get_settings()
        pkg = f"hyperframes@{settings.HYPERFRAMES_CLI_VERSION}"
        env = os.environ.copy()
        if settings.HYPERFRAMES_BROWSER_PATH and Path(settings.HYPERFRAMES_BROWSER_PATH).is_file():
            env["CHROME_EXECUTABLE_PATH"] = settings.HYPERFRAMES_BROWSER_PATH
            env["PUPPETEER_EXECUTABLE_PATH"] = settings.HYPERFRAMES_BROWSER_PATH

        cmd = [
            "npx",
            "--yes",
            pkg,
            "render",
            str(project_dir),
            "--output",
            str(output_mp4),
            "--quality",
            quality,
            "--fps",
            str(fps),
            "--quiet",
        ]
        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
        if proc.returncode != 0 or not output_mp4.is_file() or output_mp4.stat().st_size == 0:
            raise AppException(
                f"HyperFrames render failed (code {proc.returncode}): {(proc.stderr or proc.stdout)[-400:]}",
                status_code=500,
                error_code="hyperframes_render_failed",
            )
        return output_mp4

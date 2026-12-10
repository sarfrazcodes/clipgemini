from dataclasses import dataclass
from typing import Literal
from pydantic import BaseModel, Field

from app.schemas.editing_plan import (
    CaptionItemSpec,
    CaptionPresetId,
    EditingPlanDocument,
    OverlayGraphicSpec,
    TimelineClipSpec,
)
from app.schemas.transcription import TranscriptWord


class SubtitleStyleConfig(BaseModel):
    preset: CaptionPresetId | Literal["modern"] = "classic"
    font_size: int = Field(default=48, ge=18, le=120)
    position: Literal["bottom", "center", "top"] = "bottom"
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FACC15"
    outline_color: str = "#000000"
    background_color: str = "#000000"
    background_opacity: float = Field(default=0.65, ge=0.0, le=1.0)
    include_speaker_labels: bool = False
    caption_script: Literal["auto", "original", "roman"] = "auto"


@dataclass(frozen=True)
class MappedWord:
    text: str
    start: float
    end: float
    speaker_id: str | None = None


@dataclass(frozen=True)
class SubtitleCue:
    index: int
    start: float
    end: float
    text: str


def _hex_to_ass_bgr(hex_color: str, alpha_hex: str = "00") -> str:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        return f"&H{alpha_hex}FFFFFF"
    r, g, b = cleaned[0:2], cleaned[2:4], cleaned[4:6]
    return f"&H{alpha_hex}{b.upper()}{g.upper()}{r.upper()}"


def _format_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours = ms_total // 3_600_000
    rem = ms_total % 3_600_000
    mins = rem // 60_000
    rem %= 60_000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hours:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _format_ass_ts(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hours = cs_total // 360_000
    rem = cs_total % 360_000
    mins = rem // 6_000
    rem %= 6_000
    secs = rem // 100
    cs = rem % 100
    return f"{hours:d}:{mins:02d}:{secs:02d}.{cs:02d}"


def escape_ffmpeg_filter_path(path_str: str) -> str:
    """Escape a file path safely for FFmpeg's libass filter on Linux and Windows."""
    normalized = path_str.replace("\\", "/")
    normalized = normalized.replace(":", "\\:")
    normalized = normalized.replace("'", "\\'")
    return normalized


class SubtitleSyncService:
    """Maps source word-level transcripts to edited clip/timeline intervals and formats SRT/ASS."""

    def map_words_for_clip(
        self,
        *,
        words: list[TranscriptWord],
        clip: TimelineClipSpec,
        clip_local: bool = True,
    ) -> list[MappedWord]:
        mapped: list[MappedWord] = []
        base_offset = 0.0 if clip_local else clip.timeline_start_sec
        max_dur = (
            clip.clip_duration_seconds
            if clip_local
            else clip.timeline_start_sec + clip.clip_duration_seconds
        )

        for w in words:
            if w.type != "word":
                continue
            token_text = w.text.strip()
            if not token_text or w.start is None or w.end is None:
                continue

            # Intersect word [w.start, w.end] with clip [source_start_sec, source_end_sec]
            eff_start = max(w.start, clip.source_start_sec)
            eff_end = min(w.end, clip.source_end_sec)
            if eff_end <= eff_start:
                continue

            out_start = base_offset + (eff_start - clip.source_start_sec) / clip.playback_speed
            out_end = base_offset + (eff_end - clip.source_start_sec) / clip.playback_speed

            out_start = round(max(base_offset, min(out_start, max_dur)), 3)
            out_end = round(max(out_start, min(out_end, max_dur)), 3)
            if out_end <= out_start:
                continue

            mapped.append(
                MappedWord(
                    text=token_text,
                    start=out_start,
                    end=out_end,
                    speaker_id=w.speaker_id,
                )
            )
        return mapped

    def map_words_to_timeline(
        self,
        *,
        transcripts_by_asset_id: dict[str, list[TranscriptWord]],
        plan: EditingPlanDocument,
    ) -> list[MappedWord]:
        all_words: list[MappedWord] = []
        ordered_clips = sorted(plan.clips, key=lambda c: c.sequence_index)
        for clip in ordered_clips:
            source_words = transcripts_by_asset_id.get(clip.asset_id, [])
            if not source_words:
                continue
            all_words.extend(
                self.map_words_for_clip(words=source_words, clip=clip, clip_local=False)
            )
        return all_words

    def group_words_into_cues(
        self,
        words: list[MappedWord],
        *,
        max_chars_per_line: int = 36,
        max_lines: int = 2,
        max_cue_duration: float = 3.8,
        max_gap_seconds: float = 0.65,
        include_speaker_labels: bool = False,
        max_end_time: float | None = None,
    ) -> list[SubtitleCue]:
        if not words:
            return []

        max_total_chars = max_chars_per_line * max_lines
        cues: list[SubtitleCue] = []
        bucket: list[MappedWord] = []

        def _flush() -> None:
            if not bucket:
                return
            start_t = bucket[0].start
            end_t = bucket[-1].end
            if max_end_time is not None:
                end_t = min(end_t, max_end_time)
            if cues and start_t < cues[-1].end:
                start_t = cues[-1].end
            if end_t <= start_t:
                bucket.clear()
                return

            raw_phrase = " ".join(w.text for w in bucket)
            if include_speaker_labels and bucket[0].speaker_id:
                raw_phrase = f"[{bucket[0].speaker_id}] {raw_phrase}"

            wrapped = self._wrap_lines(raw_phrase, max_chars_per_line, max_lines)
            cues.append(
                SubtitleCue(
                    index=len(cues) + 1,
                    start=round(start_t, 3),
                    end=round(end_t, 3),
                    text=wrapped,
                )
            )
            bucket.clear()

        for word in words:
            if not bucket:
                bucket.append(word)
                continue

            prev = bucket[-1]
            candidate_text = " ".join([*(w.text for w in bucket), word.text])
            gap = word.start - prev.end
            span = word.end - bucket[0].start
            speaker_changed = (
                include_speaker_labels
                and word.speaker_id != bucket[0].speaker_id
            )

            if (
                len(candidate_text) > max_total_chars
                or gap > max_gap_seconds
                or span > max_cue_duration
                or speaker_changed
            ):
                _flush()

            bucket.append(word)

        _flush()
        return cues

    @staticmethod
    def _wrap_lines(text: str, max_chars_per_line: int, max_lines: int) -> str:
        tokens = text.split()
        lines: list[str] = []
        current = ""
        for idx, tok in enumerate(tokens):
            if not current:
                current = tok
            elif len(current) + 1 + len(tok) <= max_chars_per_line:
                current = f"{current} {tok}"
            else:
                lines.append(current)
                current = tok
                if len(lines) >= max_lines - 1:
                    current = " ".join(tokens[idx:])
                    break
        if current:
            lines.append(current)
        return "\n".join(lines[:max_lines])

    def render_srt(self, cues: list[SubtitleCue]) -> str:
        blocks: list[str] = []
        for cue in cues:
            blocks.append(
                f"{cue.index}\n"
                f"{_format_srt_ts(cue.start)} --> {_format_srt_ts(cue.end)}\n"
                f"{cue.text}"
            )
        return "\n\n".join(blocks) + ("\n" if blocks else "")

    def render_ass(
        self,
        cues: list[SubtitleCue],
        *,
        style: SubtitleStyleConfig,
        play_res_x: int,
        play_res_y: int,
    ) -> str:
        alignment = {"bottom": 2, "center": 5, "top": 8}[style.position]
        margin_v = int(play_res_y * 0.08) if style.position != "center" else 20

        primary = _hex_to_ass_bgr(style.primary_color, "00")
        secondary = _hex_to_ass_bgr(style.highlight_color, "00")
        outline_col = _hex_to_ass_bgr(style.outline_color, "00")
        alpha_val = max(0, min(255, int(round((1.0 - style.background_opacity) * 255))))
        back_col = _hex_to_ass_bgr(style.background_color, f"{alpha_val:02X}")

        if style.preset in ("bold", "modern"):
            bold = -1
            border_style = 3
            outline_w = 6
            shadow_w = 0
        elif style.preset == "pop":
            bold = -1
            border_style = 1
            outline_w = 4
            shadow_w = 2
            primary = _hex_to_ass_bgr("#FACC15", "00")
        elif style.preset == "karaoke":
            bold = -1
            border_style = 1
            outline_w = 3
            shadow_w = 1
        elif style.preset == "minimal":
            bold = 0
            border_style = 1
            outline_w = 1
            shadow_w = 1
        else:  # classic
            bold = -1
            border_style = 1
            outline_w = 3
            shadow_w = 1

        header = (
            "[Script Info]\n"
            "ScriptType: v4.00+\n"
            f"PlayResX: {play_res_x}\n"
            f"PlayResY: {play_res_y}\n"
            "WrapStyle: 0\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Default,Arial,{style.font_size},{primary},{secondary},{outline_col},"
            f"{back_col},{bold},0,0,0,100,100,0,0,{border_style},{outline_w},{shadow_w},"
            f"{alignment},40,40,{margin_v},1\n\n"
            "[Events]\n"
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )

        lines: list[str] = []
        for cue in cues:
            ass_text = cue.text.replace("\n", "\\N")
            lines.append(
                f"Dialogue: 0,{_format_ass_ts(cue.start)},{_format_ass_ts(cue.end)},"
                f"Default,,0,0,0,,{ass_text}"
            )
        return header + "\n".join(lines) + "\n"

    def render_caption_items_ass(
        self,
        captions: list[CaptionItemSpec],
        *,
        play_res_x: int,
        play_res_y: int,
        max_duration_sec: float | None = None,
        overlay_graphics: list[OverlayGraphicSpec] | None = None,
    ) -> str:
        """Render editable CaptionItemSpec and OverlayGraphicSpec timeline entries into ASS."""
        active = [c for c in captions if c.enabled and c.text.strip()]
        active_gfx = [
            g for g in (overlay_graphics or []) if g.enabled and g.title.strip() and g.end_time > g.start_time
        ]
        if not active and not active_gfx:
            return ""

        first = active[0] if active else None
        base_style = SubtitleStyleConfig(
            preset=first.style_id if first else "bold",
            font_size=first.font_size if first else 42,
            position=first.position if first else "bottom",
            primary_color=first.text_color if first else "#FFFFFF",
            highlight_color=first.highlight_color if first else "#FACC15",
            background_opacity=first.background_opacity if first else 0.75,
        )
        # Build header using base_style, then emit per-item overrides where needed
        header_only = self.render_ass(
            [],
            style=base_style,
            play_res_x=play_res_x,
            play_res_y=play_res_y,
        )

        align_map = {
            ("bottom", "left"): 1, ("bottom", "center"): 2, ("bottom", "right"): 3,
            ("center", "left"): 4, ("center", "center"): 5, ("center", "right"): 6,
            ("top", "left"): 7, ("top", "center"): 8, ("top", "right"): 9,
        }

        events: list[str] = []
        for cap in sorted(active, key=lambda c: c.start_time):
            start_t = max(0.0, cap.start_time)
            end_t = cap.end_time
            if max_duration_sec is not None:
                end_t = min(end_t, max_duration_sec)
            if end_t <= start_t:
                continue

            safe_y_default = {"top": 12.0, "center": 50.0, "bottom": 86.0}[cap.position]
            an = align_map.get((cap.position, cap.alignment), 2)
            pos_tag = ""
            if cap.position_x is not None or cap.position_y is not None:
                px_pct = max(8.0, min(92.0, cap.position_x if cap.position_x is not None else 50.0))
                py_pct = max(8.0, min(92.0, cap.position_y if cap.position_y is not None else safe_y_default))
                px = int(round((px_pct / 100.0) * play_res_x))
                py = int(round((py_pct / 100.0) * play_res_y))
                an = 5
                pos_tag = f"\\pos({px},{py})"

            font_tag = f"\\fn{cap.font_family}" if cap.font_family else ""
            bold_tag = "\\b1" if cap.font_weight in ("bold", "extrabold") else "\\b0"
            anim_ms = max(60, int(round(cap.animation_duration_sec * 1000)))
            anim_tag = ""
            if cap.entry_animation == "fade" or cap.exit_animation == "fade":
                anim_tag += f"\\fad({anim_ms if cap.entry_animation == 'fade' else 0},{anim_ms if cap.exit_animation == 'fade' else 0})"
            if cap.entry_animation == "pop":
                anim_tag += f"\\fscx85\\fscy85\\t(0,{anim_ms},\\fscx100\\fscy100)"
            elif cap.entry_animation == "slide_up":
                anim_tag += f"\\fad({anim_ms},0)\\fscx95\\fscy95\\t(0,{anim_ms},\\fscx100\\fscy100)"

            color_tag = f"\\c{_hex_to_ass_bgr(cap.text_color, '00')}&"
            if cap.style_id == "pop" and cap.text_role == "caption":
                color_tag = f"\\c{_hex_to_ass_bgr('#FACC15', '00')}&"
            size_tag = f"\\fs{cap.font_size}"

            if cap.style_id == "karaoke" and cap.words:
                k_parts: list[str] = []
                for w in cap.words:
                    dur_cs = max(5, int(round((w.end - w.start) * 100)))
                    k_parts.append(f"{{\\kf{dur_cs}}}{w.text}")
                body = " ".join(k_parts)
                override = (
                    f"{{\\an{an}{pos_tag}{font_tag}{bold_tag}{size_tag}{anim_tag}"
                    f"\\1c{_hex_to_ass_bgr(cap.highlight_color, '00')}&"
                    f"\\2c{_hex_to_ass_bgr(cap.text_color, '00')}&}}"
                )
            else:
                body = cap.text.replace("\n", "\\N")
                override = f"{{\\an{an}{pos_tag}{font_tag}{bold_tag}{size_tag}{color_tag}{anim_tag}}}"

            events.append(
                f"Dialogue: 0,{_format_ass_ts(start_t)},{_format_ass_ts(end_t)},"
                f"Default,,0,0,0,,{override}{body}"
            )

        # Render vector-drawn floating motion-graphic cards in ASS for native FFmpeg reliability
        for g in active_gfx:
            g_start = max(0.0, g.start_time)
            g_end = min(g.end_time, max_duration_sec) if max_duration_sec is not None else g.end_time
            if g_end <= g_start:
                continue
            card_w = int(round(play_res_x * 0.78))
            card_h = int(round(play_res_y * 0.10)) if play_res_y > play_res_x else int(round(play_res_y * 0.18))
            left_x = int(round((play_res_x - card_w) / 2))
            top_y = (
                int(round(play_res_y * 0.12))
                if g.position == "top"
                else (
                    int(round(play_res_y * 0.42))
                    if g.position == "center"
                    else int(round(play_res_y * 0.68))
                )
            )
            accent = _hex_to_ass_bgr(g.accent_color, "00")
            card_bg = _hex_to_ass_bgr("#0F172A", "20")
            box_draw = f"m 0 0 l {card_w} 0 l {card_w} {card_h} l 0 {card_h}"
            events.append(
                f"Dialogue: 1,{_format_ass_ts(g_start)},{_format_ass_ts(g_end)},"
                f"Default,,0,0,0,,{{\\an7\\pos({left_x},{top_y})\\bord3\\shad0"
                f"\\1c{card_bg}&\\3c{accent}&\\fad(150,150)\\p1}}{box_draw}{{\\p0}}"
            )
            tag_label = g.recipe_id.replace("_", " ").upper()
            metric = f"{g.metric_value.strip()}  " if g.metric_value.strip() else ""
            card_title = f"{metric}{g.title.strip()}"
            sub_line = f"\\N{{\\fs26\\b0\\c&HDBEAFE&}}{g.subtitle.strip()}" if g.subtitle.strip() else ""
            events.append(
                f"Dialogue: 2,{_format_ass_ts(g_start)},{_format_ass_ts(g_end)},"
                f"Default,,0,0,0,,{{\\an7\\pos({left_x + 28},{top_y + 22})\\bord0\\shad0"
                f"\\fs20\\b1\\c{accent}&\\fad(150,150)}}{tag_label}\\N"
                f"{{\\fs36\\b1\\c&HFFFFFF&}}{card_title}{sub_line}"
            )

        return header_only + "\n".join(events) + "\n"

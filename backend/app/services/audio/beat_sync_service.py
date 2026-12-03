from dataclasses import dataclass
from typing import Literal

from app.models.music_analysis import MusicAnalysis
from app.schemas.editing_plan import (
    ALLOWED_TRANSITION_TYPES,
    BeatSyncSettings,
    ClipTransitionSpec,
    TimelineClipSpec,
)

_STRENGTH_TOLERANCE: dict[str, float] = {
    "loose": 0.85,
    "balanced": 0.55,
    "strict": 0.35,
}


@dataclass
class BeatSyncResult:
    clips: list[TimelineClipSpec]
    estimated_duration_seconds: float
    beat_sync: BeatSyncSettings
    synced_cut_count: int


class BeatSynchronizationService:
    """
    Deterministic beat synchronization & transition timing calculator.
    Never invents beats or trusts external models for final cumulative timestamps.
    """

    def synchronize(
        self,
        *,
        clips: list[TimelineClipSpec],
        asset_durations: dict[str, float],
        music_analysis: MusicAnalysis | None,
        target_duration_seconds: float,
        enabled: bool = True,
        strength: Literal["loose", "balanced", "strict"] = "balanced",
        editing_style: str = "balanced",
        transition_intensity: Literal["minimal", "balanced", "dynamic"] = "balanced",
    ) -> BeatSyncResult:
        if not clips:
            return BeatSyncResult(
                clips=[],
                estimated_duration_seconds=0.0,
                beat_sync=BeatSyncSettings(enabled=False, strength=strength),
                synced_cut_count=0,
            )

        style_lower = editing_style.lower()
        min_clip_dur = (
            1.4
            if any(k in style_lower for k in ("cinematic", "documentary", "story"))
            else 0.85
        )
        tolerance = _STRENGTH_TOLERANCE.get(strength, 0.55)

        can_sync = bool(
            enabled
            and music_analysis is not None
            and music_analysis.is_reliable
            and len(music_analysis.beat_timestamps) >= 2
        )
        beats = list(music_analysis.beat_timestamps) if can_sync and music_analysis else []
        strengths = list(music_analysis.beat_strengths) if can_sync and music_analysis else []
        downbeats = set(music_analysis.downbeat_candidates) if can_sync and music_analysis else set()

        synced_cuts: list[float] = []
        cursor = 0.0
        updated_clips: list[TimelineClipSpec] = []

        for idx, clip in enumerate(clips):
            max_asset_dur = asset_durations.get(clip.asset_id, clip.source_end_sec)
            speed = max(0.5, min(2.0, clip.playback_speed))
            raw_dur = (clip.source_end_sec - clip.source_start_sec) / speed
            max_possible_dur = max(
                0.5, (max_asset_dur - clip.source_start_sec) / speed
            )
            desired_dur = max(0.5, min(raw_dur, max_possible_dur))

            remaining_budget = target_duration_seconds - cursor
            if remaining_budget <= 0.4:
                break

            is_last = idx == len(clips) - 1
            if is_last and remaining_budget < desired_dur:
                desired_dur = max(0.5, remaining_budget)
            elif desired_dur > remaining_budget:
                desired_dur = max(0.5, remaining_budget)

            chosen_dur = desired_dur
            if can_sync and not is_last:
                target_cut = cursor + desired_dur
                best_beat: float | None = None
                best_score = -1e9

                for b_idx, b_time in enumerate(beats):
                    if b_time <= cursor + min_clip_dur:
                        continue
                    cand_dur = b_time - cursor
                    if cand_dur > max_possible_dur or cand_dur > remaining_budget:
                        continue
                    dist = abs(b_time - target_cut)
                    if dist > tolerance:
                        continue
                    b_str = strengths[b_idx] if b_idx < len(strengths) else 0.5
                    downbeat_bonus = 0.25 if b_time in downbeats else 0.0
                    score = b_str + downbeat_bonus - (dist / max(0.1, tolerance)) * 0.6
                    if score > best_score:
                        best_score = score
                        best_beat = b_time

                if best_beat is not None:
                    chosen_dur = round(best_beat - cursor, 3)
                    synced_cuts.append(round(best_beat, 3))

            new_source_end = min(
                max_asset_dur,
                round(clip.source_start_sec + chosen_dur * speed, 3),
            )
            actual_dur = round((new_source_end - clip.source_start_sec) / speed, 3)
            if actual_dur < 0.2:
                continue

            # Validate transition against allowlist
            trans = clip.transition.model_copy()
            if trans.type not in ALLOWED_TRANSITION_TYPES:
                trans.type = "cut"
                trans.duration_seconds = 0.0

            if trans.type == "cut" or not trans.enabled or trans.duration_seconds <= 0:
                trans.type = "cut"
                trans.duration_seconds = 0.0
            else:
                if transition_intensity == "minimal":
                    trans.duration_seconds = min(trans.duration_seconds, 0.35)
                elif transition_intensity == "dynamic":
                    trans.duration_seconds = min(max(0.25, trans.duration_seconds), 0.9)
                else:
                    trans.duration_seconds = min(trans.duration_seconds, 0.65)

            updated = clip.model_copy(
                update={
                    "sequence_index": len(updated_clips),
                    "source_end_sec": new_source_end,
                    "clip_duration_seconds": actual_dur,
                    "timeline_start_sec": round(cursor, 3),
                    "transition": trans,
                }
            )
            updated_clips.append(updated)
            cursor += actual_dur

        # Second pass: clamp transition durations against adjacent clip durations & compute net offsets
        net_cursor = 0.0
        final_clips: list[TimelineClipSpec] = []
        for idx, clip in enumerate(updated_clips):
            trans = clip.transition.model_copy()
            if idx == len(updated_clips) - 1 or trans.type == "cut" or not trans.enabled:
                trans.type = "cut"
                trans.duration_seconds = 0.0
            else:
                next_clip = updated_clips[idx + 1]
                max_safe_trans = min(
                    clip.clip_duration_seconds * 0.4,
                    next_clip.clip_duration_seconds * 0.4,
                    1.5,
                )
                if max_safe_trans < 0.15:
                    trans.type = "cut"
                    trans.duration_seconds = 0.0
                else:
                    trans.duration_seconds = round(
                        min(max(0.15, trans.duration_seconds), max_safe_trans), 3
                    )

            final_clips.append(
                clip.model_copy(
                    update={
                        "timeline_start_sec": round(net_cursor, 3),
                        "transition": trans,
                    }
                )
            )
            net_cursor += clip.clip_duration_seconds - trans.duration_seconds

        total_dur = round(max(0.0, net_cursor), 3)
        beat_settings = BeatSyncSettings(
            enabled=can_sync,
            strength=strength,
            bpm=music_analysis.estimated_bpm if music_analysis else None,
            beat_timestamps=beats,
            synced_cut_timestamps=synced_cuts,
            confidence=music_analysis.confidence if music_analysis else 0.0,
            is_reliable=music_analysis.is_reliable if music_analysis else False,
        )
        return BeatSyncResult(
            clips=final_clips,
            estimated_duration_seconds=total_dur,
            beat_sync=beat_settings,
            synced_cut_count=len(synced_cuts),
        )

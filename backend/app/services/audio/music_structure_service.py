from pydantic import BaseModel, Field

from app.models.music_analysis import MusicAnalysis


class DropCandidate(BaseModel):
    timestamp: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    energy_jump_ratio: float = Field(ge=1.0)
    buildup_start: float = Field(ge=0.0)


class MusicStructureSummary(BaseModel):
    asset_id: str
    duration: float
    intro_end: float = 0.0
    buildup_start: float | None = None
    best_drop_sec: float | None = None
    drop_confidence: float = 0.0
    drop_candidates: list[DropCandidate] = Field(default_factory=list)
    outro_start: float = 0.0
    high_energy_sections: list[dict] = Field(default_factory=list)
    quiet_sections: list[dict] = Field(default_factory=list)


class MusicStructureService:
    """
    Deterministic build-up, beat-drop, intro, and outro detector built on MusicAnalysis
    energy curves, beat strengths, and onset density (never inferred from BPM alone).
    """

    def analyze_structure(self, ma: MusicAnalysis) -> MusicStructureSummary:
        dur = float(ma.duration or 0.0)
        curve = ma.energy_curve or []
        beats = list(ma.beat_timestamps or [])
        strengths = list(ma.beat_strengths or [])
        sections = list(ma.musical_sections or [])

        quiet = [s for s in sections if s.get("label") == "quiet"]
        high_e = [s for s in sections if s.get("label") == "high_energy"]
        intro_end = quiet[0]["end"] if quiet and quiet[0].get("start", 1.0) <= 0.5 else round(min(dur * 0.2, 4.0), 2)
        outro_start = round(max(0.0, dur * 0.82), 2)

        drop_candidates: list[DropCandidate] = []
        if len(curve) >= 8:
            times = [float(p["t"]) for p in curve]
            energies = [float(p["energy"]) for p in curve]

            for idx in range(4, len(curve) - 2):
                t_cur = times[idx]
                if t_cur < 0.8 or t_cur > dur - 0.5:
                    continue
                prev_win = energies[max(0, idx - 6) : idx]
                next_win = energies[idx : min(len(energies), idx + 6)]
                prev_avg = sum(prev_win) / max(1, len(prev_win))
                next_avg = sum(next_win) / max(1, len(next_win))
                ratio = next_avg / max(0.04, prev_avg)

                if ratio >= 1.35 and next_avg >= 0.35:
                    # Snap to nearest strong beat within 0.35s if available
                    snapped_t = t_cur
                    beat_bonus = 0.0
                    if beats:
                        nearest_i = min(range(len(beats)), key=lambda bi: abs(beats[bi] - t_cur))
                        if abs(beats[nearest_i] - t_cur) <= 0.35:
                            snapped_t = beats[nearest_i]
                            b_str = strengths[nearest_i] if nearest_i < len(strengths) else 0.5
                            beat_bonus = 0.25 * b_str

                    conf = min(1.0, max(0.2, (ratio - 1.2) * 0.45 + beat_bonus))
                    if not drop_candidates or abs(snapped_t - drop_candidates[-1].timestamp) >= 1.5:
                        drop_candidates.append(
                            DropCandidate(
                                timestamp=round(snapped_t, 3),
                                confidence=round(conf, 3),
                                energy_jump_ratio=round(ratio, 2),
                                buildup_start=round(max(0.0, snapped_t - 2.0), 3),
                            )
                        )

        drop_candidates.sort(key=lambda d: d.confidence, reverse=True)
        best = drop_candidates[0] if drop_candidates else None

        return MusicStructureSummary(
            asset_id=ma.asset_id,
            duration=dur,
            intro_end=intro_end,
            buildup_start=best.buildup_start if best else None,
            best_drop_sec=best.timestamp if best else None,
            drop_confidence=best.confidence if best else 0.0,
            drop_candidates=drop_candidates[:5],
            outro_start=outro_start,
            high_energy_sections=high_e,
            quiet_sections=quiet,
        )

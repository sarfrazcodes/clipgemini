from array import array
import hashlib
import math
from pathlib import Path
import shutil
import statistics
import subprocess
from typing import Any
import wave

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.music_analysis import MusicAnalysis
from app.services.storage.base import StorageProvider

logger = get_logger(__name__)

_ANALYSIS_VERSION = "1.0.0"
_SAMPLE_RATE = 11025
_HOP_SAMPLES = 220  # ~19.95 ms per frame (~50.11 fps)
_MIN_BPM = 60.0
_MAX_BPM = 180.0
_RELIABLE_CONFIDENCE_THRESHOLD = 0.42


def compute_file_fingerprint(file_path: Path) -> str:
    """Stream-compute SHA-256 fingerprint without loading whole media files into RAM."""
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


class MusicAnalysisService:
    """
    Local CPU-only DSP music beat, BPM, onset, energy, and section analyzer.
    Uses FFmpeg mono PCM decoding + pure-Python signal processing (zero GPU/external DSP deps).
    """

    def analyze_asset(
        self,
        db: Session,
        asset: MediaAsset,
        storage: StorageProvider,
        *,
        force: bool = False,
    ) -> MusicAnalysis:
        """Analyze an audio or video soundtrack asset with fingerprint-based caching."""
        if not asset.content_type.startswith(("audio/", "video/")):
            raise ValidationError(
                f"Asset '{asset.original_filename}' ({asset.content_type}) is not an audio or video soundtrack."
            )

        src_path = storage.get_file_path(asset.storage_key)
        if not src_path.is_file():
            raise NotFoundError("Soundtrack file is missing from storage.")

        fingerprint = compute_file_fingerprint(src_path)
        if not force:
            cached = db.scalar(
                select(MusicAnalysis)
                .where(
                    MusicAnalysis.asset_id == asset.id,
                    MusicAnalysis.audio_fingerprint == fingerprint,
                    MusicAnalysis.analysis_version == _ANALYSIS_VERSION,
                )
                .order_by(MusicAnalysis.created_at.desc())
                .limit(1)
            )
            if cached is not None:
                return cached

        temp_wav = storage.allocate_temp_path(f"music_analysis/{asset.id}_{fingerprint[:12]}.wav")
        temp_wav.parent.mkdir(parents=True, exist_ok=True)
        try:
            self._decode_to_mono_wav(src_path, temp_wav)
            metrics = self._analyze_mono_wav(temp_wav)
        finally:
            shutil.rmtree(temp_wav.parent, ignore_errors=True)

        record = MusicAnalysis(
            asset_id=asset.id,
            project_id=asset.project_id,
            audio_fingerprint=fingerprint,
            duration=metrics["duration"],
            estimated_bpm=metrics["estimated_bpm"],
            confidence=metrics["confidence"],
            is_reliable=metrics["is_reliable"],
            beat_timestamps=metrics["beat_timestamps"],
            beat_strengths=metrics["beat_strengths"],
            downbeat_candidates=metrics["downbeat_candidates"],
            onset_timestamps=metrics["onset_timestamps"],
            energy_curve=metrics["energy_curve"],
            waveform_peaks=metrics["waveform_peaks"],
            musical_sections=metrics["musical_sections"],
            analysis_version=_ANALYSIS_VERSION,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record

    def get_latest_analysis(self, db: Session, asset_id: str) -> MusicAnalysis | None:
        return db.scalar(
            select(MusicAnalysis)
            .where(MusicAnalysis.asset_id == asset_id)
            .order_by(MusicAnalysis.created_at.desc())
            .limit(1)
        )

    def _decode_to_mono_wav(self, src_path: Path, wav_path: Path) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(_SAMPLE_RATE),
            "-c:a",
            "pcm_s16le",
            "-f",
            "wav",
            str(wav_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=90,
            )
        except FileNotFoundError as exc:
            raise ValidationError("FFmpeg is required for local music analysis.") from exc
        except subprocess.TimeoutExpired as exc:
            raise ValidationError("Soundtrack decoding timed out.") from exc

        if proc.returncode != 0 or not wav_path.is_file() or wav_path.stat().st_size <= 44:
            tail = (proc.stderr or "").strip()[-240:]
            raise ValidationError(
                f"Unsupported or corrupted audio file: {tail or 'no audio stream found.'}"
            )

    def _analyze_mono_wav(self, wav_path: Path) -> dict[str, Any]:
        with wave.open(str(wav_path), "rb") as wf:
            sample_rate = wf.getframerate()
            n_frames = wf.getnframes()
            n_channels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            if sample_rate <= 0 or n_frames <= 0 or n_channels != 1 or sampwidth != 2:
                raise ValidationError("Decoded soundtrack WAV format is invalid.")

            duration = round(n_frames / float(sample_rate), 3)
            if duration < 0.2:
                raise ValidationError("Soundtrack is too short for music analysis (< 0.2s).")

            fps = sample_rate / float(_HOP_SAMPLES)
            rms_frames: list[float] = []
            low_energies: list[float] = []
            high_energies: list[float] = []

            # 1-pole low-pass (~180 Hz at 11025 Hz) to separate kick/bass from snare/hi-hat
            lp_alpha = 0.097
            lp_prev = 0.0

            while True:
                raw = wf.readframes(_HOP_SAMPLES)
                if not raw:
                    break
                samples = array("h")
                samples.frombytes(raw)
                n = len(samples)
                if n == 0:
                    break

                sum_sq = 0.0
                low_sq = 0.0
                high_sq = 0.0
                for s in samples:
                    x = s / 32768.0
                    sum_sq += x * x
                    lp_prev = lp_prev + lp_alpha * (x - lp_prev)
                    hi = x - lp_prev
                    low_sq += lp_prev * lp_prev
                    high_sq += hi * hi

                rms_frames.append(math.sqrt(sum_sq / n))
                low_energies.append(math.sqrt(low_sq / n))
                high_energies.append(math.sqrt(high_sq / n))

        num_frames = len(rms_frames)
        if num_frames < 4:
            return self._empty_metrics(duration)

        max_rms = max(rms_frames)
        if max_rms <= 1e-4:
            return self._empty_metrics(duration)

        waveform_peaks = self._downsample_peaks(rms_frames, max_rms, target_bins=120)
        energy_curve = self._build_energy_curve(rms_frames, max_rms, fps)
        musical_sections = self._detect_musical_sections(rms_frames, max_rms, fps, duration)

        onset_env = self._compute_onset_envelope(low_energies, high_energies, fps)
        onset_timestamps = self._detect_onset_peaks(onset_env, fps, duration)

        estimated_bpm, confidence = self._estimate_bpm_and_confidence(
            onset_env=onset_env,
            fps=fps,
            onset_count=len(onset_timestamps),
        )
        is_reliable = bool(
            estimated_bpm is not None and confidence >= _RELIABLE_CONFIDENCE_THRESHOLD
        )

        beat_timestamps: list[float] = []
        beat_strengths: list[float] = []
        downbeat_candidates: list[float] = []

        if estimated_bpm is not None and duration >= 1.0 and len(onset_timestamps) >= 2:
            beat_timestamps, beat_strengths = self._track_beats_dp(
                onset_env=onset_env,
                bpm=estimated_bpm,
                fps=fps,
                duration=duration,
            )
            downbeat_candidates = self._pick_downbeats(
                beat_timestamps=beat_timestamps,
                beat_strengths=beat_strengths,
                rms_frames=rms_frames,
                fps=fps,
            )

        if len(beat_timestamps) < 2:
            is_reliable = False

        return {
            "duration": duration,
            "estimated_bpm": estimated_bpm,
            "confidence": round(confidence, 3),
            "is_reliable": is_reliable,
            "beat_timestamps": beat_timestamps,
            "beat_strengths": beat_strengths,
            "downbeat_candidates": downbeat_candidates,
            "onset_timestamps": onset_timestamps,
            "energy_curve": energy_curve,
            "waveform_peaks": waveform_peaks,
            "musical_sections": musical_sections,
        }

    def _empty_metrics(self, duration: float) -> dict[str, Any]:
        return {
            "duration": duration,
            "estimated_bpm": None,
            "confidence": 0.0,
            "is_reliable": False,
            "beat_timestamps": [],
            "beat_strengths": [],
            "downbeat_candidates": [],
            "onset_timestamps": [],
            "energy_curve": [{"t": 0.0, "energy": 0.0}, {"t": duration, "energy": 0.0}],
            "waveform_peaks": [0.0] * 40,
            "musical_sections": [
                {"start": 0.0, "end": duration, "label": "quiet", "avg_energy": 0.0}
            ],
        }

    def _downsample_peaks(
        self, rms_frames: list[float], max_rms: float, target_bins: int = 120
    ) -> list[float]:
        n = len(rms_frames)
        bins = min(target_bins, n)
        peaks: list[float] = []
        for i in range(bins):
            s = int(i * n / bins)
            e = max(s + 1, int((i + 1) * n / bins))
            peaks.append(round(min(1.0, max(rms_frames[s:e]) / max_rms), 3))
        return peaks

    def _build_energy_curve(
        self, rms_frames: list[float], max_rms: float, fps: float
    ) -> list[dict[str, float]]:
        step = max(1, int(round(fps * 0.25)))  # ~4 points per second
        curve: list[dict[str, float]] = []
        for idx in range(0, len(rms_frames), step):
            chunk = rms_frames[idx : idx + step]
            avg = sum(chunk) / len(chunk)
            curve.append(
                {
                    "t": round(idx / fps, 2),
                    "energy": round(min(1.0, avg / max_rms), 4),
                }
            )
        return curve

    def _detect_musical_sections(
        self,
        rms_frames: list[float],
        max_rms: float,
        fps: float,
        duration: float,
    ) -> list[dict[str, Any]]:
        win = max(1, int(round(fps * 1.0)))  # 1-second windows
        norm_windows: list[tuple[float, float, float]] = []
        for idx in range(0, len(rms_frames), win):
            chunk = rms_frames[idx : idx + win]
            avg = (sum(chunk) / len(chunk)) / max_rms
            s_t = round(idx / fps, 2)
            e_t = round(min(duration, (idx + len(chunk)) / fps), 2)
            norm_windows.append((s_t, e_t, avg))

        if not norm_windows:
            return []

        mean_e = sum(w[2] for w in norm_windows) / len(norm_windows)
        sections: list[dict[str, Any]] = []
        for s_t, e_t, avg in norm_windows:
            if avg < max(0.12, mean_e * 0.45):
                label = "quiet"
            elif avg > max(0.45, mean_e * 1.25):
                label = "high_energy"
            else:
                label = "moderate"

            if sections and sections[-1]["label"] == label:
                prev = sections[-1]
                prev_dur = max(0.01, prev["end"] - prev["start"])
                cur_dur = max(0.01, e_t - s_t)
                prev["avg_energy"] = round(
                    (prev["avg_energy"] * prev_dur + avg * cur_dur) / (prev_dur + cur_dur),
                    3,
                )
                prev["end"] = e_t
            else:
                sections.append(
                    {
                        "start": s_t,
                        "end": e_t,
                        "label": label,
                        "avg_energy": round(avg, 3),
                    }
                )
        return sections

    def _compute_onset_envelope(
        self, low_e: list[float], high_e: list[float], fps: float
    ) -> list[float]:
        n = len(low_e)
        raw_flux = [0.0] * n
        for i in range(1, n):
            dl = max(0.0, low_e[i] - low_e[i - 1])
            dh = max(0.0, high_e[i] - high_e[i - 1])
            raw_flux[i] = 0.65 * dl + 0.35 * dh

        half_win = max(2, int(round(fps * 0.14)))
        env = [0.0] * n
        for i in range(n):
            lo = max(0, i - half_win)
            hi = min(n, i + half_win + 1)
            local_mean = sum(raw_flux[lo:hi]) / (hi - lo)
            env[i] = max(0.0, raw_flux[i] - local_mean * 0.9)

        peak = max(env) if env else 0.0
        if peak < 0.015:
            return [0.0] * n
        env = [v / peak for v in env]
        return env

    def _detect_onset_peaks(
        self, onset_env: list[float], fps: float, duration: float
    ) -> list[float]:
        if len(onset_env) < 3:
            return []
        non_zero = [v for v in onset_env if v > 0.0]
        if not non_zero:
            return []

        mean_v = sum(onset_env) / len(onset_env)
        var_v = sum((v - mean_v) ** 2 for v in onset_env) / len(onset_env)
        thresh = max(0.15, mean_v + 1.1 * math.sqrt(var_v))
        min_gap = max(2, int(round(fps * 0.12)))

        peaks: list[float] = []
        last_idx = -min_gap
        for i in range(1, len(onset_env) - 1):
            if (
                i - last_idx >= min_gap
                and onset_env[i] >= thresh
                and onset_env[i] >= onset_env[i - 1]
                and onset_env[i] >= onset_env[i + 1]
            ):
                t = round(min(duration, i / fps), 3)
                peaks.append(t)
                last_idx = i
        return peaks

    def _estimate_bpm_and_confidence(
        self,
        *,
        onset_env: list[float],
        fps: float,
        onset_count: int,
    ) -> tuple[float | None, float]:
        n = len(onset_env)
        if n < int(fps * 1.5) or onset_count < 3:
            return None, 0.0

        min_lag = max(4, int(round(60.0 * fps / _MAX_BPM)))
        max_lag = min(n - 2, int(round(60.0 * fps / _MIN_BPM)))
        if max_lag <= min_lag:
            return None, 0.0

        energy_sum = sum(v * v for v in onset_env)
        if energy_sum <= 1e-9:
            return None, 0.0

        raw_ac: dict[int, float] = {}
        weighted_ac: dict[int, float] = {}
        for lag in range(min_lag, max_lag + 1):
            dot = 0.0
            for t in range(lag, n):
                dot += onset_env[t] * onset_env[t - lag]
            norm_val = dot / energy_sum
            bpm = 60.0 * fps / lag
            # Mild log-normal tempo prior centered around 116 BPM to reduce 2x/0.5x ambiguity
            prior = math.exp(-0.5 * ((math.log2(bpm / 116.0)) / 0.65) ** 2)
            raw_ac[lag] = norm_val
            weighted_ac[lag] = norm_val * prior

        best_lag = max(weighted_ac, key=lambda k: weighted_ac[k])
        best_bpm = round(60.0 * fps / best_lag, 1)
        best_raw = raw_ac[best_lag]

        vals = sorted(raw_ac.values())
        med = statistics.median(vals) if vals else 0.0
        peak_ratio = best_raw / max(med, 0.02)

        # Combine autocorrelation strength + peak-to-median contrast into [0, 1]
        strength_score = min(1.0, best_raw / 0.35)
        contrast_score = min(1.0, max(0.0, (peak_ratio - 1.3) / 2.2))
        confidence = max(0.0, min(1.0, 0.5 * strength_score + 0.5 * contrast_score))
        return best_bpm, confidence

    def _track_beats_dp(
        self,
        *,
        onset_env: list[float],
        bpm: float,
        fps: float,
        duration: float,
    ) -> tuple[list[float], list[float]]:
        n = len(onset_env)
        period = max(4.0, (60.0 / bpm) * fps)
        d_min = max(2, int(round(period * 0.85)))
        d_max = max(d_min + 1, int(round(period * 1.15)))
        tightness = 1.2

        dp = list(onset_env)
        back = [-1] * n
        for t in range(d_min, n):
            best_score = onset_env[t]
            best_prev = -1
            lo = max(0, t - d_max)
            hi = max(0, t - d_min)
            for p in range(lo, hi + 1):
                dt = t - p
                penalty = tightness * (math.log(dt / period) ** 2)
                cand = dp[p] - penalty + onset_env[t]
                if cand > best_score:
                    best_score = cand
                    best_prev = p
            dp[t] = best_score
            back[t] = best_prev

        tail_start = max(0, n - int(round(period * 1.5)))
        cur = max(range(tail_start, n), key=lambda i: dp[i])

        frames: list[int] = []
        while cur >= 0:
            frames.append(cur)
            cur = back[cur]
        frames.reverse()

        beat_timestamps: list[float] = []
        beat_strengths: list[float] = []
        for f in frames:
            t = round(f / fps, 3)
            if 0.0 <= t <= duration:
                if not beat_timestamps or t > beat_timestamps[-1]:
                    beat_timestamps.append(t)
                    beat_strengths.append(round(min(1.0, max(0.0, onset_env[f])), 3))

        return beat_timestamps, beat_strengths

    def _pick_downbeats(
        self,
        *,
        beat_timestamps: list[float],
        beat_strengths: list[float],
        rms_frames: list[float],
        fps: float,
    ) -> list[float]:
        if len(beat_timestamps) < 4:
            return beat_timestamps[:1]

        best_phase = 0
        best_score = -1.0
        for phase in range(4):
            idxs = range(phase, len(beat_timestamps), 4)
            score = 0.0
            count = 0
            for idx in idxs:
                f_idx = min(len(rms_frames) - 1, int(round(beat_timestamps[idx] * fps)))
                score += beat_strengths[idx] + rms_frames[f_idx]
                count += 1
            avg_s = score / max(1, count)
            if avg_s > best_score:
                best_score = avg_s
                best_phase = phase

        return [beat_timestamps[i] for i in range(best_phase, len(beat_timestamps), 4)]

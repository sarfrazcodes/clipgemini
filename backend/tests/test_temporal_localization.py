from pathlib import Path

import pytest

from app.schemas.video_analysis import InterestingMoment
from app.services.ai.gemini_vision import (
    GeminiVisionAnalyzer,
    _GeminiInterestingMoment,
    _GeminiRawAnalysis,
    _GeminiSceneDescription,
)
from app.services.video.frame_extractor import ExtractedFrame, FrameExtractionService
from app.services.video.scene_detector import DetectedScene


def _build_frames(duration: float, count: int) -> list[ExtractedFrame]:
    step = duration / count
    return [
        ExtractedFrame(
            frame_index=i,
            scene_index=0,
            timestamp_sec=round((i + 0.5) * step, 3),
            file_path=Path(f"frame_{i:02d}.jpg"),
        )
        for i in range(count)
    ]


def test_chronological_frame_sampling_for_continuous_scene() -> None:
    extractor = FrameExtractionService()
    duration = 16.7
    single_scene = [
        DetectedScene(
            scene_index=0,
            start_time=0.0,
            end_time=duration,
            representative_frame_timestamp=round(duration / 2.0, 3),
        )
    ]
    samples = extractor.select_timestamps(duration, single_scene, max_frames=12)
    assert len(samples) == 12
    timestamps = [ts for _, ts in samples]
    assert timestamps == sorted(timestamps)
    assert all(0.0 <= ts < duration for ts in timestamps)
    assert len(set(timestamps)) == len(timestamps)


def test_multiple_moments_within_one_continuous_scene_have_distinct_intervals() -> None:
    duration = 16.7
    single_scene = [
        DetectedScene(
            scene_index=0,
            start_time=0.0,
            end_time=duration,
            representative_frame_timestamp=8.35,
        )
    ]
    frames = _build_frames(duration, 12)

    raw = _GeminiRawAnalysis(
        summary="Horses approaching and entering water in a continuous shot.",
        environment="riverbank",
        visual_style="natural",
        activities=["approaching water", "splashing"],
        objects=["horses", "water"],
        people_present=True,
        camera_observations="panning",
        mood="energetic",
        scene_descriptions=[
            _GeminiSceneDescription(
                scene_index=0,
                description="Continuous riverbank shot",
                visible_elements=["horses", "river"],
                activities=["walking", "splashing"],
                shot_type="wide",
            )
        ],
        interesting_moments=[
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=1,
                end_frame_index=3,
                representative_frame_index=2,
                description="Horses approaching the water",
                visual_importance_score=0.65,
                reason="Builds anticipation",
            ),
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=7,
                end_frame_index=10,
                representative_frame_index=8,
                description="Water splashing as herd enters",
                visual_importance_score=0.92,
                reason="Peak dynamic action",
            ),
        ],
    )

    doc = GeminiVisionAnalyzer._merge_with_deterministic_scenes(
        raw, single_scene, frames, duration
    )
    assert len(doc.interesting_moments) == 2

    # Ranked by visual_importance_score descending
    m1, m2 = doc.interesting_moments
    assert m1.visual_importance_score == 0.92
    assert m2.visual_importance_score == 0.65

    # Distinct sub-scene intervals within [0, 16.7] (not 0.0 - 16.7 for both)
    assert (m1.start_time, m1.end_time) != (m2.start_time, m2.end_time)
    assert m1.end_time - m1.start_time < duration
    assert m2.end_time - m2.start_time < duration
    assert 0.0 <= m1.start_time < m1.end_time <= duration
    assert 0.0 <= m2.start_time < m2.end_time <= duration
    assert m1.representative_timestamp is not None
    assert m1.start_time <= m1.representative_timestamp <= m1.end_time
    assert m2.representative_timestamp is not None
    assert m2.start_time <= m2.representative_timestamp <= m2.end_time


def test_duplicate_and_overlapping_moments_are_filtered() -> None:
    duration = 12.0
    single_scene = [
        DetectedScene(
            scene_index=0,
            start_time=0.0,
            end_time=duration,
            representative_frame_timestamp=6.0,
        )
    ]
    frames = _build_frames(duration, 12)

    raw = _GeminiRawAnalysis(
        summary="Test clip",
        interesting_moments=[
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=2,
                end_frame_index=5,
                representative_frame_index=3,
                description="Main action peak",
                visual_importance_score=0.9,
                reason="High motion",
            ),
            # Exact duplicate interval & description
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=2,
                end_frame_index=5,
                representative_frame_index=3,
                description="Main action peak",
                visual_importance_score=0.8,
                reason="Duplicate",
            ),
            # Heavy >60% overlap with lower score -> should be dropped
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=2,
                end_frame_index=4,
                representative_frame_index=3,
                description="Overlapping sub-moment",
                visual_importance_score=0.5,
                reason="Redundant overlap",
            ),
            # Distinct non-overlapping moment -> should be kept
            _GeminiInterestingMoment(
                scene_index=0,
                start_frame_index=8,
                end_frame_index=10,
                representative_frame_index=9,
                description="Closing reaction",
                visual_importance_score=0.7,
                reason="Distinct ending",
            ),
        ],
    )

    doc = GeminiVisionAnalyzer._merge_with_deterministic_scenes(
        raw, single_scene, frames, duration
    )
    assert len(doc.interesting_moments) == 2
    assert [m.description for m in doc.interesting_moments] == [
        "Main action peak",
        "Closing reaction",
    ]


def test_interesting_moment_representative_timestamp_validation() -> None:
    with pytest.raises(ValueError):
        InterestingMoment(
            start_time=2.0,
            end_time=5.0,
            representative_timestamp=6.0,
            description="Out of bounds representative timestamp",
            visual_importance_score=0.7,
            reason="Invalid",
        )

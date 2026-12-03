from pathlib import Path
import subprocess

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.api.routes.transcriptions import get_romanization_service
from app.core.exceptions import AppException, ValidationError
from app.database.session import Base, get_db
from app.main import create_app
import app.models  # noqa: F401
from app.models.editing_plan import EditingPlan, PlanGenerationStage, PlanGenerationStatus
from app.models.render_job import RenderJob
from app.models.transcription import Transcription, TranscriptionStage, TranscriptionStatus
from app.schemas.editing_plan import OUTPUT_PROFILES, EditingPlanDocument, TimelineClipSpec
from app.schemas.transcription import TranscriptWord
from app.services.ai.romanization_service import (
    RomanizationService,
    _RomanizedTokenItem,
    needs_hindi_romanization,
)
from app.services.storage.factory import get_storage_provider
from app.services.storage.local import LocalStorageProvider
from app.services.transcription.elevenlabs_scribe import ElevenLabsScribeProvider
from app.services.transcription.subtitle_service import SubtitleStyleConfig, SubtitleSyncService
from app.workers.render_worker import process_next_render_job
from app.workers.transcription_worker import process_next_transcription_job


def _make_clip(target: Path, duration: float = 3.0) -> Path:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c=black:size=320x240:rate=24:duration={duration}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:sample_rate=44100:duration={duration}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(target),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    assert res.returncode == 0
    return target


class _MockRomanizer(RomanizationService):
    def __init__(self, mapping: dict[str, str] | None = None, fail: bool = False) -> None:
        self.mapping = mapping or {}
        self.fail = fail
        self.calls = 0

    def romanize_transcript(self, *, full_text, words, detected_language):
        self.calls += 1
        if self.fail:
            raise AppException("Gemini unavailable", status_code=502, error_code="romanization_api_error")

        word_tokens = [w for w in words if w.type == "word" and w.text.strip()]
        returned = [
            _RomanizedTokenItem(
                token_id=idx,
                romanized_text=self.mapping.get(w.text, w.text),
            )
            for idx, w in enumerate(word_tokens)
        ]
        aligned, sentence = self.validate_and_align(
            original_words=word_tokens,
            returned_tokens=returned,
        )
        return {
            "romanized_text": sentence,
            "romanized_words": aligned,
            "model_used": "gemini-2.5-flash",
        }


class _MockHindiScribe(ElevenLabsScribeProvider):
    def __init__(self, payload: dict) -> None:
        self.payload = payload

    def transcribe_audio(self, **kwargs):
        return self._parse_scribe_payload(
            payload=self.payload,
            model_id="scribe_v3",
            asset_duration_sec=kwargs.get("asset_duration_sec"),
        )


@pytest.fixture()
def rom_env(tmp_path: Path):
    db_file = tmp_path / "rom_test.db"
    storage_dir = tmp_path / "storage"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    storage = LocalStorageProvider(root_dir=storage_dir)

    def build_client(romanizer: RomanizationService | None = None) -> TestClient:
        app = create_app()

        def override_get_db():
            db: Session = TestingSessionLocal()
            try:
                yield db
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_get_db
        app.dependency_overrides[get_storage_provider] = lambda: storage
        if romanizer is not None:
            app.dependency_overrides[get_romanization_service] = lambda: romanizer
        return TestClient(app)

    yield build_client, TestingSessionLocal, storage
    engine.dispose()


def test_alignment_validation_rejects_bad_tokens_and_preserves_timestamps() -> None:
    orig = [
        TranscriptWord(text="मेरा", type="word", start=0.1, end=0.5, speaker_id="sp0"),
        TranscriptWord(text="सनम", type="word", start=0.6, end=1.1, speaker_id="sp0"),
    ]

    # Valid alignment preserves exact timestamps & speaker_id
    aligned, sentence = RomanizationService.validate_and_align(
        original_words=orig,
        returned_tokens=[
            _RomanizedTokenItem(token_id=0, romanized_text="mera"),
            _RomanizedTokenItem(token_id=1, romanized_text="sanam"),
        ],
    )
    assert sentence == "mera sanam"
    assert aligned[0].start == 0.1 and aligned[0].end == 0.5 and aligned[0].speaker_id == "sp0"
    assert aligned[1].start == 0.6 and aligned[1].end == 1.1

    # Mismatched count rejected
    with pytest.raises(ValidationError):
        RomanizationService.validate_and_align(
            original_words=orig,
            returned_tokens=[_RomanizedTokenItem(token_id=0, romanized_text="mera")],
        )

    # Duplicate/wrong token_id rejected
    with pytest.raises(ValidationError):
        RomanizationService.validate_and_align(
            original_words=orig,
            returned_tokens=[
                _RomanizedTokenItem(token_id=0, romanized_text="mera"),
                _RomanizedTokenItem(token_id=0, romanized_text="sanam"),
            ],
        )

    # Remaining Devanagari rejected
    with pytest.raises(ValidationError):
        RomanizationService.validate_and_align(
            original_words=orig,
            returned_tokens=[
                _RomanizedTokenItem(token_id=0, romanized_text="mera"),
                _RomanizedTokenItem(token_id=1, romanized_text="सनम"),
            ],
        )


def test_hindi_mixed_english_caching_failure_and_ffmpeg_subtitle_renders(
    rom_env, tmp_path: Path
) -> None:
    build_client, SessionLocal, storage = rom_env
    clip_path = _make_clip(tmp_path / "hindi.mp4", duration=3.0)

    # 1. English-only speech does not require romanization
    eng_words = [TranscriptWord(text="Hello", type="word", start=0.1, end=0.5)]
    assert needs_hindi_romanization("eng", "Hello", eng_words) is False

    # 2. Mixed Hindi-English speech requires romanization & preserves English words
    mixed_payload = {
        "language_code": "hin",
        "language_probability": 0.96,
        "text": "मेरा travel बहुत अच्छा है",
        "words": [
            {"text": "मेरा", "type": "word", "start": 0.1, "end": 0.5},
            {"text": "travel", "type": "word", "start": 0.55, "end": 1.0},
            {"text": "बहुत", "type": "word", "start": 1.05, "end": 1.4},
            {"text": "अच्छा", "type": "word", "start": 1.45, "end": 1.9},
            {"text": "है", "type": "word", "start": 1.95, "end": 2.3},
        ],
    }
    mock_rom = _MockRomanizer(
        mapping={
            "मेरा": "mera",
            "travel": "travel",
            "बहुत": "bahut",
            "अच्छा": "achha",
            "है": "hai",
        }
    )

    with build_client(mock_rom) as client:
        proj_id = client.post("/api/v1/projects", json={"name": "Hindi Subtitles"}).json()["id"]
        with clip_path.open("rb") as f:
            asset_id = client.post(
                f"/api/v1/projects/{proj_id}/assets",
                files={"file": ("hindi.mp4", f, "video/mp4")},
            ).json()["id"]

        # Seed pending transcription & run worker
        with SessionLocal() as db:
            tr = Transcription(
                asset_id=asset_id,
                status=TranscriptionStatus.PENDING.value,
                stage=TranscriptionStage.QUEUED.value,
                progress_percent=0,
            )
            db.add(tr)
            db.commit()

        process_next_transcription_job(
            SessionLocal,
            storage,
            provider=_MockHindiScribe(mixed_payload),
            romanizer=mock_rom,
        )
        assert mock_rom.calls == 1

        got = client.get(f"/api/v1/assets/{asset_id}/transcript").json()
        assert got["status"] == "completed"
        assert got["full_text"] == "मेरा travel बहुत अच्छा है"
        assert got["romanized_text"] == "mera travel bahut achha hai"
        assert got["romanization_status"] == "completed"
        assert got["default_caption_script"] == "roman"
        assert got["words"][0]["start"] == got["romanized_words"][0]["start"] == 0.1

        # Caching: calling romanize endpoint again reuses cached result (calls stays 1)
        cached = client.post(f"/api/v1/assets/{asset_id}/transcript/romanize").json()
        assert cached["romanized_text"] == "mera travel bahut achha hai"
        assert mock_rom.calls == 1

        # Render BOTH Roman Hindi and Original Hindi script MP4s via genuine FFmpeg
        w, h = OUTPUT_PROFILES["9:16"]
        with SessionLocal() as db:
            doc = EditingPlanDocument(
                project_id=proj_id,
                aspect_ratio="9:16",
                width=w,
                height=h,
                target_fps=30,
                target_duration_seconds=2.5,
                estimated_duration_seconds=2.5,
                clips=[
                    TimelineClipSpec(
                        sequence_index=0,
                        candidate_id="c0",
                        asset_id=asset_id,
                        original_filename="hindi.mp4",
                        source_start_sec=0.0,
                        source_end_sec=2.5,
                        clip_duration_seconds=2.5,
                        timeline_start_sec=0.0,
                    )
                ],
            )
            plan = EditingPlan(
                project_id=proj_id,
                version=1,
                prompt="Hindi reel",
                status=PlanGenerationStatus.COMPLETED.value,
                stage=PlanGenerationStage.COMPLETED.value,
                progress_percent=100,
                plan_json=doc.model_dump(),
                is_active=True,
            )
            db.add(plan)
            db.commit()
            db.refresh(plan)
            plan_id = plan.id

        for script_mode in ("roman", "original"):
            rj = client.post(
                f"/api/v1/editing-plans/{plan_id}/render",
                json={
                    "captions_enabled": True,
                    "subtitle_style": {
                        "preset": "classic",
                        "font_size": 48,
                        "position": "bottom",
                        "caption_script": script_mode,
                    },
                },
            ).json()
            assert process_next_render_job(SessionLocal, storage) == rj["id"]
            done_rj = client.get(f"/api/v1/render-jobs/{rj['id']}").json()
            assert done_rj["status"] == "completed"
            assert done_rj["output_file_size"] > 0

    # 3. Gemini failure preserves original transcript
    fail_rom = _MockRomanizer(fail=True)
    with build_client(fail_rom) as fail_client:
        failed_res = fail_client.post(
            f"/api/v1/assets/{asset_id}/transcript/romanize?force=true"
        ).json()
        assert failed_res["status"] == "completed"
        assert failed_res["full_text"] == "मेरा travel बहुत अच्छा है"
        assert failed_res["romanization_status"] == "failed"
        assert "unavailable" in failed_res["romanization_error"].lower()

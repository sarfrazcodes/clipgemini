from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.transcription import (
    Transcription,
    TranscriptionStage,
    TranscriptionStatus,
)
from app.schemas.transcription import TranscriptWord
from app.services.ai.romanization_service import (
    RomanizationService,
    needs_hindi_romanization,
)
from app.services.storage.base import StorageProvider
from app.services.transcription.elevenlabs_scribe import ElevenLabsScribeProvider
from app.services.video.audio_extractor import AudioExtractionService

logger = get_logger(__name__)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def recover_stale_transcriptions(db: Session) -> int:
    """Mark interrupted processing transcriptions as failed on worker startup."""
    stale = list(
        db.scalars(
            select(Transcription).where(
                Transcription.status == TranscriptionStatus.PROCESSING.value
            )
        ).all()
    )
    for rec in stale:
        rec.status = TranscriptionStatus.FAILED.value
        rec.stage = TranscriptionStage.FAILED.value
        rec.error_message = "Transcription interrupted before completion; please retry."
        rec.updated_at = _utc_now()
    if stale:
        db.commit()
    return len(stale)


def claim_next_pending_transcription(db: Session) -> Transcription | None:
    candidate = db.scalar(
        select(Transcription)
        .where(Transcription.status == TranscriptionStatus.PENDING.value)
        .order_by(Transcription.created_at.asc())
        .limit(1)
    )
    if candidate is None:
        return None

    now = _utc_now()
    res = db.execute(
        update(Transcription)
        .where(
            Transcription.id == candidate.id,
            Transcription.status == TranscriptionStatus.PENDING.value,
        )
        .values(
            status=TranscriptionStatus.PROCESSING.value,
            stage=TranscriptionStage.EXTRACTING_AUDIO.value,
            progress_percent=20,
            updated_at=now,
        )
    )
    db.commit()
    if res.rowcount != 1:
        return None

    db.expire_all()
    return db.get(Transcription, candidate.id)


def process_next_transcription_job(
    session_factory: Callable[[], Session],
    storage: StorageProvider,
    extractor: AudioExtractionService | None = None,
    provider: ElevenLabsScribeProvider | None = None,
    romanizer: RomanizationService | None = None,
) -> str | None:
    """Claim and execute a single pending transcription job."""
    extractor = extractor or AudioExtractionService()
    provider = provider or ElevenLabsScribeProvider()
    romanizer = romanizer or RomanizationService()

    db = session_factory()
    job_id: str | None = None
    wav_path: Path | None = None
    try:
        job = claim_next_pending_transcription(db)
        if job is None:
            return None
        job_id = job.id

        asset = db.get(MediaAsset, job.asset_id)
        if asset is None:
            raise AppException("Associated media asset no longer exists.", status_code=404)

        if not asset.audio_codec:
            db.execute(
                update(Transcription)
                .where(Transcription.id == job_id)
                .values(
                    status=TranscriptionStatus.NO_AUDIO.value,
                    stage=TranscriptionStage.NO_AUDIO.value,
                    progress_percent=100,
                    full_text="",
                    speakers_json=[],
                    updated_at=_utc_now(),
                )
            )
            db.commit()
            return job_id

        video_path = storage.get_file_path(asset.storage_key)
        wav_path = extractor.extract_wav(
            video_path=video_path,
            project_id=asset.project_id,
            asset_id=asset.id,
            storage=storage,
        )

        db.execute(
            update(Transcription)
            .where(Transcription.id == job_id)
            .values(
                stage=TranscriptionStage.SUBMITTING_TRANSCRIPTION.value,
                progress_percent=45,
                updated_at=_utc_now(),
            )
        )
        db.commit()

        secondary_langs = [str(x) for x in (job.speakers_json or [])]
        result = provider.transcribe_audio(
            audio_path=wav_path,
            asset_duration_sec=asset.duration_seconds,
            language_code=job.requested_language_code,
            secondary_language_codes=secondary_langs,
            diarize=job.diarize,
            tag_audio_events=job.tag_audio_events,
        )

        db.execute(
            update(Transcription)
            .where(Transcription.id == job_id)
            .values(
                stage=TranscriptionStage.RECEIVING_TRANSCRIPT.value,
                progress_percent=75,
                updated_at=_utc_now(),
            )
        )
        db.commit()

        db.execute(
            update(Transcription)
            .where(Transcription.id == job_id)
            .values(
                stage=TranscriptionStage.VALIDATING_TRANSCRIPT.value,
                progress_percent=85,
                updated_at=_utc_now(),
            )
        )
        db.commit()

        full_text = result["full_text"]
        raw_word_models: list[TranscriptWord] = list(result["words"])
        words = [w.model_dump() for w in raw_word_models]
        events = [e.model_dump() for e in result["audio_events"]]
        speakers = result["speakers"]

        romanized_text: str | None = None
        romanized_words: list[dict] = []
        romanization_status = "not_required"
        romanization_model: str | None = None
        romanization_error: str | None = None

        if (full_text or words) and needs_hindi_romanization(
            result["detected_language"], full_text, raw_word_models
        ):
            try:
                rom = romanizer.romanize_transcript(
                    full_text=full_text,
                    words=raw_word_models,
                    detected_language=result["detected_language"],
                )
                romanized_text = rom["romanized_text"]
                romanized_words = [w.model_dump() for w in rom["romanized_words"]]
                romanization_status = "completed"
                romanization_model = rom["model_used"]
            except AppException as exc:
                logger.warning("Hindi romanization failed for job %s: %s", job_id, exc.message)
                romanization_status = "failed"
                romanization_error = exc.message
            except Exception as exc:
                logger.warning("Unexpected romanization error for job %s: %s", job_id, exc)
                romanization_status = "failed"
                romanization_error = f"Romanization failed: {exc}"

        db.execute(
            update(Transcription)
            .where(Transcription.id == job_id)
            .values(
                stage=TranscriptionStage.SAVING_RESULTS.value,
                progress_percent=95,
                updated_at=_utc_now(),
            )
        )
        db.commit()

        is_empty = not full_text and len(words) == 0
        final_status = (
            TranscriptionStatus.NO_SPEECH_DETECTED.value
            if is_empty
            else TranscriptionStatus.COMPLETED.value
        )
        final_stage = (
            TranscriptionStage.NO_SPEECH_DETECTED.value
            if is_empty
            else TranscriptionStage.COMPLETED.value
        )

        db.execute(
            update(Transcription)
            .where(Transcription.id == job_id)
            .values(
                status=final_status,
                stage=final_stage,
                progress_percent=100,
                full_text=full_text,
                detected_language=result["detected_language"],
                language_probability=result["language_probability"],
                words_json=words,
                speakers_json=speakers,
                audio_events_json=events,
                model_id=result["model_id"],
                romanized_text=romanized_text,
                romanized_words_json=romanized_words,
                romanization_status=romanization_status,
                romanization_model=romanization_model,
                romanization_error=romanization_error,
                error_message=None,
                updated_at=_utc_now(),
            )
        )
        db.commit()
        return job_id
    except AppException as exc:
        db.rollback()
        if job_id:
            db.execute(
                update(Transcription)
                .where(Transcription.id == job_id)
                .values(
                    status=TranscriptionStatus.FAILED.value,
                    stage=TranscriptionStage.FAILED.value,
                    error_message=exc.message,
                    updated_at=_utc_now(),
                )
            )
            db.commit()
        return job_id
    except Exception as exc:
        db.rollback()
        logger.exception("Unhandled transcription worker error for job %s", job_id)
        if job_id:
            db.execute(
                update(Transcription)
                .where(Transcription.id == job_id)
                .values(
                    status=TranscriptionStatus.FAILED.value,
                    stage=TranscriptionStage.FAILED.value,
                    error_message=f"Transcription failed: {exc}",
                    updated_at=_utc_now(),
                )
            )
            db.commit()
        return job_id
    finally:
        extractor.cleanup_audio(wav_path)
        db.close()

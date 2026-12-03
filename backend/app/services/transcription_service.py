import hashlib
from typing import Any

from fastapi import Body
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppException, NotFoundError
from app.core.logging import get_logger
from app.models.media_asset import MediaAsset
from app.models.transcription import (
    Transcription,
    TranscriptionStage,
    TranscriptionStatus,
)
from app.schemas.transcription import (
    ProjectTranscriptionsResponse,
    TranscriptionRead,
    TranscriptionRequest,
    TranscriptionStatusRead,
    TranscriptWord,
)
from app.services.ai.romanization_service import (
    RomanizationService,
    needs_hindi_romanization,
)
from app.services.asset_service import get_asset_or_404
from app.services.project_service import get_project_or_404

logger = get_logger(__name__)


def compute_transcription_fingerprint(
    asset: MediaAsset,
    req: TranscriptionRequest,
) -> str:
    settings = get_settings()
    sec_langs = ",".join(sorted(c.strip() for c in req.secondary_language_codes if c.strip()))
    raw = (
        f"{asset.storage_key}|{asset.file_size_bytes}|{asset.duration_seconds}|"
        f"{req.language_code or ''}|{sec_langs}|{req.diarize}|{req.tag_audio_events}|"
        f"{settings.elevenlabs_stt_model}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_latest_transcription(db: Session, asset_id: str) -> Transcription | None:
    stmt = (
        select(Transcription)
        .where(Transcription.asset_id == asset_id)
        .order_by(Transcription.created_at.desc())
        .limit(1)
    )
    return db.scalar(stmt)


def to_transcription_read(record: Transcription) -> TranscriptionRead:
    rom_status = record.romanization_status or "not_required"
    default_script = "roman" if rom_status == "completed" and record.romanized_words_json else "original"
    return TranscriptionRead(
        id=record.id,
        asset_id=record.asset_id,
        status=record.status,
        stage=record.stage,
        progress_percent=record.progress_percent,
        full_text=record.full_text,
        detected_language=record.detected_language,
        language_probability=record.language_probability,
        diarize=record.diarize,
        tag_audio_events=record.tag_audio_events,
        words=[TranscriptWord.model_validate(w) for w in (record.words_json or [])],
        speakers=[str(s) for s in (record.speakers_json or [])],
        audio_events=[TranscriptWord.model_validate(e) for e in (record.audio_events_json or [])],
        model_id=record.model_id,
        romanized_text=record.romanized_text,
        romanized_words=[
            TranscriptWord.model_validate(w) for w in (record.romanized_words_json or [])
        ],
        romanization_status=rom_status,
        romanization_model=record.romanization_model,
        romanization_error=record.romanization_error,
        default_caption_script=default_script,  # type: ignore[arg-type]
        error_message=record.error_message,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def enqueue_asset_transcription(
    db: Session,
    asset_id: str,
    payload: TranscriptionRequest | None = None,
    *,
    force_refresh: bool = False,
) -> tuple[Transcription, bool]:
    """Queue a persistent transcription job or return cached/no_audio result."""
    settings = get_settings()
    req = payload or TranscriptionRequest(
        diarize=settings.TRANSCRIPTION_DIARIZE_DEFAULT,
        tag_audio_events=settings.TRANSCRIPTION_TAG_AUDIO_EVENTS_DEFAULT,
    )

    asset = get_asset_or_404(db, asset_id)
    fingerprint = compute_transcription_fingerprint(asset, req)
    latest = get_latest_transcription(db, asset_id)

    if latest is not None and latest.status in (
        TranscriptionStatus.PENDING.value,
        TranscriptionStatus.PROCESSING.value,
    ):
        raise AppException(
            "Transcription is already in progress for this asset.",
            status_code=409,
            error_code="transcription_in_progress",
        )

    if (
        not force_refresh
        and latest is not None
        and latest.status in (
            TranscriptionStatus.COMPLETED.value,
            TranscriptionStatus.NO_AUDIO.value,
            TranscriptionStatus.NO_SPEECH_DETECTED.value,
        )
        and latest.content_fingerprint == fingerprint
    ):
        return latest, True

    # If FFprobe recorded no audio stream, do not call ElevenLabs
    if not asset.audio_codec:
        record = Transcription(
            asset_id=asset.id,
            status=TranscriptionStatus.NO_AUDIO.value,
            stage=TranscriptionStage.NO_AUDIO.value,
            progress_percent=100,
            full_text="",
            requested_language_code=req.language_code,
            diarize=req.diarize,
            tag_audio_events=req.tag_audio_events,
            content_fingerprint=fingerprint,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record, False

    if not settings.ELEVENLABS_API_KEY.strip():
        raise AppException(
            "ELEVENLABS_API_KEY is not configured. Add it to backend/.env to transcribe audio.",
            status_code=400,
            error_code="missing_elevenlabs_credentials",
        )

    record = Transcription(
        asset_id=asset.id,
        status=TranscriptionStatus.PENDING.value,
        stage=TranscriptionStage.QUEUED.value,
        progress_percent=0,
        requested_language_code=req.language_code,
        diarize=req.diarize,
        tag_audio_events=req.tag_audio_events,
        words_json=[],
        speakers_json=list(req.secondary_language_codes),  # temp store until processed
        audio_events_json=[],
        content_fingerprint=fingerprint,
    )
    try:
        db.add(record)
        db.commit()
        db.refresh(record)
        return record, False
    except SQLAlchemyError as exc:
        db.rollback()
        raise AppException(
            "Failed to enqueue transcription job.",
            status_code=500,
            error_code="database_error",
        ) from exc


def get_asset_transcript_or_404(db: Session, asset_id: str) -> Transcription:
    get_asset_or_404(db, asset_id)
    latest = get_latest_transcription(db, asset_id)
    if latest is None:
        raise NotFoundError(f"No transcript found for asset '{asset_id}'.")
    return latest


def get_asset_transcription_status(db: Session, asset_id: str) -> TranscriptionStatusRead:
    record = get_asset_transcript_or_404(db, asset_id)
    return TranscriptionStatusRead(
        id=record.id,
        asset_id=record.asset_id,
        status=record.status,
        stage=record.stage,
        progress_percent=record.progress_percent,
        error_message=record.error_message,
        updated_at=record.updated_at,
    )


def transcribe_project_assets(
    db: Session,
    project_id: str,
    payload: TranscriptionRequest | None = None,
) -> ProjectTranscriptionsResponse:
    get_project_or_404(db, project_id)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.desc())
        ).all()
    )
    results: list[TranscriptionRead] = []
    for asset in assets:
        latest = get_latest_transcription(db, asset.id)
        if latest is not None and latest.status in (
            TranscriptionStatus.PENDING.value,
            TranscriptionStatus.PROCESSING.value,
        ):
            results.append(to_transcription_read(latest))
            continue

        record, _ = enqueue_asset_transcription(
            db=db,
            asset_id=asset.id,
            payload=payload,
            force_refresh=False,
        )
        results.append(to_transcription_read(record))

    return ProjectTranscriptionsResponse(
        project_id=project_id,
        total_assets=len(assets),
        transcriptions=results,
    )


def romanize_existing_transcript(
    db: Session,
    asset_id: str,
    romanizer: RomanizationService | None = None,
    *,
    force: bool = False,
) -> Transcription:
    """Romanize an existing completed Hindi transcript without re-calling ElevenLabs."""
    record = get_asset_transcript_or_404(db, asset_id)
    if record.status != TranscriptionStatus.COMPLETED.value:
        raise AppException(
            "Only completed transcripts can be romanized.",
            status_code=400,
            error_code="transcript_not_completed",
        )

    if (
        not force
        and record.romanization_status == "completed"
        and record.romanized_words_json
    ):
        return record

    words = [TranscriptWord.model_validate(w) for w in (record.words_json or [])]
    if not needs_hindi_romanization(record.detected_language, record.full_text, words):
        record.romanization_status = "not_required"
        record.romanization_error = None
        db.commit()
        db.refresh(record)
        return record

    service = romanizer or RomanizationService()
    try:
        res = service.romanize_transcript(
            full_text=record.full_text or "",
            words=words,
            detected_language=record.detected_language,
        )
        record.romanized_text = res["romanized_text"]
        record.romanized_words_json = [w.model_dump() for w in res["romanized_words"]]
        record.romanization_status = "completed"
        record.romanization_model = res["model_used"]
        record.romanization_error = None
    except AppException as exc:
        record.romanization_status = "failed"
        record.romanization_error = exc.message
    except Exception as exc:
        record.romanization_status = "failed"
        record.romanization_error = f"Romanization failed: {exc}"

    db.commit()
    db.refresh(record)
    return record


def get_project_transcriptions(
    db: Session, project_id: str
) -> ProjectTranscriptionsResponse:
    get_project_or_404(db, project_id)
    assets = list(
        db.scalars(
            select(MediaAsset)
            .where(MediaAsset.project_id == project_id)
            .order_by(MediaAsset.created_at.desc())
        ).all()
    )
    results: list[TranscriptionRead] = []
    for asset in assets:
        latest = get_latest_transcription(db, asset.id)
        if latest is not None:
            results.append(to_transcription_read(latest))

    return ProjectTranscriptionsResponse(
        project_id=project_id,
        total_assets=len(assets),
        transcriptions=results,
    )


def romanize_existing_transcript(
    db: Session,
    asset_id: str,
    romanizer: RomanizationService | None = None,
    *,
    force: bool = False,
) -> Transcription:
    """Romanize an existing completed Hindi transcript without re-calling ElevenLabs."""
    record = get_asset_transcript_or_404(db, asset_id)
    if record.status != TranscriptionStatus.COMPLETED.value:
        raise AppException(
            "Only completed transcripts can be romanized.",
            status_code=400,
            error_code="transcript_not_completed",
        )

    if (
        not force
        and record.romanization_status == "completed"
        and record.romanized_words_json
    ):
        return record

    words = [TranscriptWord.model_validate(w) for w in (record.words_json or [])]
    if not needs_hindi_romanization(record.detected_language, record.full_text, words):
        record.romanization_status = "not_required"
        record.romanization_error = None
        db.commit()
        db.refresh(record)
        return record

    service = romanizer or RomanizationService()
    try:
        res = service.romanize_transcript(
            full_text=record.full_text or "",
            words=words,
            detected_language=record.detected_language,
        )
        record.romanized_text = res["romanized_text"]
        record.romanized_words_json = [w.model_dump() for w in res["romanized_words"]]
        record.romanization_status = "completed"
        record.romanization_model = res["model_used"]
        record.romanization_error = None
    except AppException as exc:
        record.romanization_status = "failed"
        record.romanization_error = exc.message
    except Exception as exc:
        record.romanization_status = "failed"
        record.romanization_error = f"Romanization failed: {exc}"

    db.commit()
    db.refresh(record)
    return record

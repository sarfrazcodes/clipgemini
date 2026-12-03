from fastapi import APIRouter, Body, Depends, Response, status
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.schemas.transcription import (
    ProjectTranscriptionsResponse,
    TranscriptionRead,
    TranscriptionRequest,
    TranscriptionStatusRead,
)
from app.services import transcription_service
from app.services.ai.romanization_service import RomanizationService

router = APIRouter(tags=["transcriptions"])


def get_romanization_service() -> RomanizationService:
    return RomanizationService()


@router.post(
    "/assets/{asset_id}/transcribe",
    response_model=TranscriptionRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def transcribe_asset(
    asset_id: str,
    response: Response,
    payload: TranscriptionRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> TranscriptionRead:
    record, was_cached = transcription_service.enqueue_asset_transcription(
        db=db,
        asset_id=asset_id,
        payload=payload,
        force_refresh=False,
    )
    if was_cached or record.status == "no_audio":
        response.status_code = status.HTTP_200_OK
    return transcription_service.to_transcription_read(record)


@router.post(
    "/assets/{asset_id}/transcribe/refresh",
    response_model=TranscriptionRead,
    status_code=status.HTTP_202_ACCEPTED,
)
def refresh_asset_transcription(
    asset_id: str,
    response: Response,
    payload: TranscriptionRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> TranscriptionRead:
    record, _ = transcription_service.enqueue_asset_transcription(
        db=db,
        asset_id=asset_id,
        payload=payload,
        force_refresh=True,
    )
    if record.status == "no_audio":
        response.status_code = status.HTTP_200_OK
    return transcription_service.to_transcription_read(record)


@router.get("/assets/{asset_id}/transcript", response_model=TranscriptionRead)
def get_asset_transcript(
    asset_id: str,
    db: Session = Depends(get_db),
) -> TranscriptionRead:
    record = transcription_service.get_asset_transcript_or_404(db, asset_id)
    return transcription_service.to_transcription_read(record)


@router.get(
    "/assets/{asset_id}/transcription/status",
    response_model=TranscriptionStatusRead,
)
def get_asset_transcription_status(
    asset_id: str,
    db: Session = Depends(get_db),
) -> TranscriptionStatusRead:
    return transcription_service.get_asset_transcription_status(db, asset_id)


@router.post(
    "/projects/{project_id}/transcribe",
    response_model=ProjectTranscriptionsResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def transcribe_project(
    project_id: str,
    payload: TranscriptionRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> ProjectTranscriptionsResponse:
    return transcription_service.transcribe_project_assets(
        db=db,
        project_id=project_id,
        payload=payload,
    )


@router.get(
    "/projects/{project_id}/transcripts",
    response_model=ProjectTranscriptionsResponse,
)
def get_project_transcripts(
    project_id: str,
    db: Session = Depends(get_db),
) -> ProjectTranscriptionsResponse:
    return transcription_service.get_project_transcriptions(db, project_id)


@router.post(
    "/assets/{asset_id}/transcript/romanize",
    response_model=TranscriptionRead,
)
def romanize_asset_transcript(
    asset_id: str,
    force: bool = False,
    db: Session = Depends(get_db),
    romanizer: RomanizationService = Depends(get_romanization_service),
) -> TranscriptionRead:
    record = transcription_service.romanize_existing_transcript(
        db=db,
        asset_id=asset_id,
        romanizer=romanizer,
        force=force,
    )
    return transcription_service.to_transcription_read(record)

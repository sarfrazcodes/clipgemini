from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.models.media_asset import MediaAsset
from app.models.transcription import TranscriptionStatus
from app.schemas.transcription import TranscriptWord
from app.services.transcription_service import get_latest_transcription


class DialoguePhrase(BaseModel):
    text: str
    romanized_text: str | None = None
    start: float = Field(ge=0.0)
    end: float = Field(ge=0.0)
    speaker_id: str | None = None


class DialogueAnalysisResult(BaseModel):
    asset_id: str
    filename: str
    asset_role: str
    has_dialogue: bool = False
    language_code: str | None = None
    full_text: str = ""
    romanized_text: str | None = None
    dialogue_start_sec: float = 0.0
    dialogue_end_sec: float = 0.0
    words: list[TranscriptWord] = Field(default_factory=list)
    romanized_words: list[TranscriptWord] = Field(default_factory=list)
    phrases: list[DialoguePhrase] = Field(default_factory=list)


class DialogueAnalysisService:
    """
    Reuses cached ElevenLabs Scribe v3 transcripts (and Hindi Romanization)
    to extract exact dialogue boundaries and phrase timings without re-transcribing.
    """

    def analyze_asset_dialogue(
        self,
        db: Session,
        asset: MediaAsset,
    ) -> DialogueAnalysisResult:
        tr = get_latest_transcription(db, asset.id)
        if tr is None or tr.status != TranscriptionStatus.COMPLETED.value:
            return DialogueAnalysisResult(
                asset_id=asset.id,
                filename=asset.original_filename,
                asset_role=asset.asset_role or "other",
                has_dialogue=False,
            )

        words = [
            TranscriptWord.model_validate(w)
            for w in (tr.words_json or [])
        ]
        words = [w for w in words if w.text.strip()]
        rom_words = [
            TranscriptWord.model_validate(w)
            for w in (tr.romanized_words_json or [])
        ]
        rom_words = [w for w in rom_words if w.text.strip()]

        if not words and not (tr.full_text or "").strip():
            return DialogueAnalysisResult(
                asset_id=asset.id,
                filename=asset.original_filename,
                asset_role=asset.asset_role or "other",
                has_dialogue=False,
            )

        d_start = words[0].start if words else 0.0
        d_end = words[-1].end if words else float(asset.duration_seconds or 0.0)
        phrases = self._group_phrases(words, rom_words)

        return DialogueAnalysisResult(
            asset_id=asset.id,
            filename=asset.original_filename,
            asset_role=asset.asset_role or "other",
            has_dialogue=True,
            language_code=tr.detected_language,
            full_text=tr.full_text or "",
            romanized_text=tr.romanized_text,
            dialogue_start_sec=round(d_start, 3),
            dialogue_end_sec=round(d_end, 3),
            words=words,
            romanized_words=rom_words,
            phrases=phrases,
        )

    def _group_phrases(
        self,
        words: list[TranscriptWord],
        rom_words: list[TranscriptWord] | None = None,
    ) -> list[DialoguePhrase]:
        if not words:
            return []
        phrases: list[DialoguePhrase] = []
        bucket: list[tuple[int, TranscriptWord]] = []
        rom_list = rom_words or []

        def flush() -> None:
            if not bucket:
                return
            orig = " ".join(w.text for _i, w in bucket).strip()
            if rom_list:
                rom = " ".join(
                    rom_list[i].text if i < len(rom_list) else w.text
                    for i, w in bucket
                ).strip()
            else:
                rom = None
            phrases.append(
                DialoguePhrase(
                    text=orig,
                    romanized_text=rom,
                    start=round(bucket[0][1].start, 3),
                    end=round(bucket[-1][1].end, 3),
                    speaker_id=bucket[0][1].speaker_id,
                )
            )
            bucket.clear()

        for idx, w in enumerate(words):
            if bucket and (w.start - bucket[-1][1].end >= 0.45 or len(bucket) >= 10):
                flush()
            bucket.append((idx, w))
            if w.text.endswith((".", "!", "?", "।")):
                flush()
        flush()
        return phrases

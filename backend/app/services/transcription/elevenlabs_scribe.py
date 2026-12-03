from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.schemas.transcription import TranscriptWord
from app.services.transcription.base import TranscriptionProvider

logger = get_logger(__name__)

ELEVENLABS_STT_URL = "https://api.elevenlabs.io/v1/speech-to-text"


class ElevenLabsScribeProvider(TranscriptionProvider):
    """Official ElevenLabs Scribe v3 Speech-to-Text client."""

    async def transcribe(self, audio_path: Path) -> list[dict[str, Any]]:
        result = self.transcribe_audio(audio_path=audio_path)
        return [w.model_dump() for w in result["words"]]

    def transcribe_audio(
        self,
        *,
        audio_path: Path,
        asset_duration_sec: float | None = None,
        language_code: str | None = None,
        secondary_language_codes: list[str] | None = None,
        diarize: bool = False,
        tag_audio_events: bool = True,
    ) -> dict[str, Any]:
        settings = get_settings()
        if not settings.ELEVENLABS_API_KEY.strip():
            raise AppException(
                "ELEVENLABS_API_KEY is not configured. Add it to backend/.env to transcribe audio.",
                status_code=400,
                error_code="missing_elevenlabs_credentials",
            )

        model_id = settings.elevenlabs_stt_model
        form_data: dict[str, str] = {
            "model_id": model_id,
            "timestamps_granularity": "word",
            "diarize": "true" if diarize else "false",
            "tag_audio_events": "true" if tag_audio_events else "false",
        }
        if language_code:
            form_data["language_code"] = language_code.strip()
        if secondary_language_codes:
            form_data["secondary_language_codes"] = ",".join(
                c.strip() for c in secondary_language_codes if c.strip()
            )

        headers = {"xi-api-key": settings.ELEVENLABS_API_KEY}

        last_exc: Exception | None = None
        response: httpx.Response | None = None

        for attempt in range(2):
            try:
                with audio_path.open("rb") as audio_file:
                    files = {"file": (audio_path.name, audio_file, "audio/wav")}
                    with httpx.Client(timeout=settings.ELEVENLABS_TIMEOUT_SECONDS) as client:
                        response = client.post(
                            ELEVENLABS_STT_URL,
                            headers=headers,
                            data=form_data,
                            files=files,
                        )

                if response.status_code == 200:
                    break
                if response.status_code in (401, 403):
                    raise AppException(
                        "ElevenLabs API authentication failed. Check ELEVENLABS_API_KEY.",
                        status_code=502,
                        error_code="elevenlabs_auth_error",
                    )
                if response.status_code == 402:
                    raise AppException(
                        "ElevenLabs API quota or credits exhausted.",
                        status_code=502,
                        error_code="elevenlabs_quota_exceeded",
                    )
                if response.status_code == 422:
                    raise AppException(
                        f"ElevenLabs rejected the audio or parameters (422): {response.text[:300]}",
                        status_code=422,
                        error_code="elevenlabs_validation_error",
                    )
                if response.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                    last_exc = AppException(
                        f"ElevenLabs transient error ({response.status_code}).",
                        status_code=502,
                        error_code="elevenlabs_api_error",
                    )
                    continue

                raise AppException(
                    f"ElevenLabs API error ({response.status_code}): {response.text[:300]}",
                    status_code=502,
                    error_code="elevenlabs_api_error",
                )
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt == 0:
                    continue
                raise AppException(
                    "ElevenLabs transcription request timed out.",
                    status_code=504,
                    error_code="elevenlabs_timeout",
                ) from exc
            except AppException:
                raise
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt == 0:
                    continue
                raise AppException(
                    f"ElevenLabs network error: {exc}",
                    status_code=502,
                    error_code="elevenlabs_network_error",
                ) from exc

        if response is None or response.status_code != 200:
            raise AppException(
                f"ElevenLabs transcription failed: {last_exc}",
                status_code=502,
                error_code="elevenlabs_api_error",
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise AppException(
                "ElevenLabs returned a malformed JSON response.",
                status_code=502,
                error_code="invalid_elevenlabs_response",
            ) from exc

        if not isinstance(payload, dict):
            raise AppException(
                "ElevenLabs returned an unexpected response structure.",
                status_code=502,
                error_code="invalid_elevenlabs_response",
            )

        return self._parse_scribe_payload(
            payload=payload,
            model_id=model_id,
            asset_duration_sec=asset_duration_sec,
        )

    @staticmethod
    def _parse_scribe_payload(
        *,
        payload: dict[str, Any],
        model_id: str,
        asset_duration_sec: float | None,
    ) -> dict[str, Any]:
        raw_words = payload.get("words") or []
        if not isinstance(raw_words, list):
            raise AppException(
                "Malformed ElevenLabs words array.",
                status_code=502,
                error_code="invalid_elevenlabs_response",
            )

        validated_words: list[TranscriptWord] = []
        audio_events: list[TranscriptWord] = []
        speakers: set[str] = set()

        for item in raw_words:
            if not isinstance(item, dict):
                continue
            word_type = str(item.get("type") or "word")
            if word_type not in ("word", "spacing", "audio_event"):
                word_type = "word"

            start = item.get("start")
            end = item.get("end")
            if start is not None and end is not None:
                start_f = float(start)
                end_f = float(end)
                if start_f < 0 or end_f < start_f:
                    continue
                if asset_duration_sec is not None and start_f > asset_duration_sec + 0.1:
                    continue
                if asset_duration_sec is not None and end_f > asset_duration_sec + 0.1:
                    end_f = round(asset_duration_sec, 3)
            else:
                start_f = None
                end_f = None

            speaker_id = item.get("speaker_id")
            if speaker_id:
                speakers.add(str(speaker_id))

            tw = TranscriptWord(
                text=str(item.get("text") or ""),
                type=word_type,  # type: ignore[arg-type]
                start=start_f,
                end=end_f,
                speaker_id=str(speaker_id) if speaker_id else None,
                channel_index=item.get("channel_index"),
                logprob=item.get("logprob"),
            )
            if word_type == "audio_event":
                audio_events.append(tw)
            elif word_type == "word":
                validated_words.append(tw)

        full_text = str(payload.get("text") or "").strip()
        detected_language = payload.get("language_code")
        language_prob = payload.get("language_probability")

        logger.info(
            "ElevenLabs Scribe usage | model=%s | lang=%s | words=%d | events=%d",
            model_id,
            detected_language,
            len(validated_words),
            len(audio_events),
        )

        return {
            "full_text": full_text,
            "detected_language": str(detected_language) if detected_language else None,
            "language_probability": float(language_prob) if language_prob is not None else None,
            "words": validated_words,
            "audio_events": audio_events,
            "speakers": sorted(speakers),
            "model_id": model_id,
        }

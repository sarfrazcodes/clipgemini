import json
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.exceptions import AppException, ValidationError
from app.core.logging import get_logger
from app.schemas.transcription import TranscriptWord

logger = get_logger(__name__)


def contains_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def needs_hindi_romanization(
    detected_language: str | None,
    full_text: str | None,
    words: list[TranscriptWord],
) -> bool:
    lang = (detected_language or "").strip().lower()
    if lang in {"hi", "hin", "hindi"}:
        return True
    if full_text and contains_devanagari(full_text):
        return True
    return any(contains_devanagari(w.text) for w in words)


class _RomanizedTokenItem(BaseModel):
    token_id: int = Field(ge=0)
    romanized_text: str = Field(min_length=1)


class _GeminiRomanizedOutput(BaseModel):
    tokens: list[_RomanizedTokenItem]


class RomanizationService:
    """Contextual Hindi-to-Roman-Hindi (Hinglish) transliterator using Gemini."""

    def romanize_transcript(
        self,
        *,
        full_text: str,
        words: list[TranscriptWord],
        detected_language: str | None,
    ) -> dict[str, Any]:
        settings = get_settings()
        if not settings.GEMINI_API_KEY.strip():
            raise AppException(
                "GEMINI_API_KEY is not configured for Hindi Romanization.",
                status_code=400,
                error_code="missing_gemini_credentials",
            )

        word_tokens = [w for w in words if w.type == "word" and w.text.strip()]
        if not word_tokens:
            return {
                "romanized_text": full_text,
                "romanized_words": [],
                "model_used": settings.GEMINI_MODEL,
            }

        model_name = settings.GEMINI_MODEL
        client = genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=settings.GEMINI_REQUEST_TIMEOUT_SECONDS * 1000
            ),
        )

        token_manifest = [
            {"token_id": idx, "text": w.text}
            for idx, w in enumerate(word_tokens)
        ]

        prompt_text = (
            "You are a Hindi-to-Roman-Hindi (Hinglish) transliterator.\n"
            f"Detected language: {detected_language or 'hi'}\n"
            f"Full sentence context: {full_text}\n"
            f"Tokens: {json.dumps(token_manifest, ensure_ascii=False)}\n\n"
            "Strict Rules:\n"
            "1. Transliterate Hindi/Devanagari words into natural everyday Hinglish Latin spelling "
            "(e.g. 'मेरा सनम' -> 'mera', 'sanam'; 'आ रहा है' -> 'aa', 'raha', 'hai'; 'बहुत अच्छा' -> 'bahut', 'achha').\n"
            "2. NEVER translate Hindi into English.\n"
            "3. Do NOT paraphrase, summarize, rewrite grammar, or add/remove words.\n"
            "4. Keep English words unchanged in English.\n"
            "5. Do NOT use academic diacritics (never use ā, ī, ū, ṛ, etc.).\n"
            "6. Return one entry for EVERY token_id in exact ascending order (0 to N-1), preserving punctuation."
        )

        last_error: Exception | None = None
        response = None
        for attempt in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[prompt_text],
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=_GeminiRomanizedOutput,
                        temperature=0.1,
                    ),
                )
                break
            except genai_errors.APIError as exc:
                last_error = exc
                logger.warning(
                    "Gemini romanization error on attempt %d: %s", attempt + 1, exc
                )
                if getattr(exc, "code", 500) in (400, 401, 403, 404):
                    break
            except Exception as exc:
                last_error = exc
                logger.warning("Unexpected romanization error on attempt %d: %s", attempt + 1, exc)

        if response is None:
            raise AppException(
                f"Hindi Romanization failed: {last_error}",
                status_code=502,
                error_code="romanization_api_error",
            )

        raw_text = getattr(response, "text", None) or ""
        try:
            parsed = _GeminiRomanizedOutput.model_validate_json(raw_text)
        except Exception as exc:
            raise AppException(
                "Gemini returned a malformed Romanization payload.",
                status_code=502,
                error_code="invalid_romanization_response",
            ) from exc

        romanized_words, romanized_sentence = self.validate_and_align(
            original_words=word_tokens,
            returned_tokens=parsed.tokens,
        )
        return {
            "romanized_text": romanized_sentence,
            "romanized_words": romanized_words,
            "model_used": model_name,
        }

    @staticmethod
    def validate_and_align(
        *,
        original_words: list[TranscriptWord],
        returned_tokens: list[_RomanizedTokenItem],
    ) -> tuple[list[TranscriptWord], str]:
        """Strictly verify 1:1 token alignment and preserve exact original timestamps."""
        if len(returned_tokens) != len(original_words):
            raise ValidationError(
                f"Romanization token count mismatch: expected {len(original_words)}, got {len(returned_tokens)}."
            )

        seen_ids: set[int] = set()
        aligned: list[TranscriptWord] = []

        for expected_idx, (orig, ret) in enumerate(zip(original_words, returned_tokens)):
            if ret.token_id != expected_idx or ret.token_id in seen_ids:
                raise ValidationError(
                    f"Romanization token alignment failed at index {expected_idx} (got token_id={ret.token_id})."
                )
            seen_ids.add(ret.token_id)

            cleaned_text = ret.romanized_text.strip()
            if not cleaned_text:
                raise ValidationError(f"Empty romanized text at token_id={expected_idx}.")
            if contains_devanagari(cleaned_text):
                raise ValidationError(
                    f"Romanized output still contains Devanagari at token_id={expected_idx}."
                )

            aligned.append(
                TranscriptWord(
                    text=cleaned_text,
                    type=orig.type,
                    start=orig.start,
                    end=orig.end,
                    speaker_id=orig.speaker_id,
                    channel_index=orig.channel_index,
                    logprob=orig.logprob,
                )
            )

        romanized_sentence = " ".join(w.text for w in aligned)
        return aligned, romanized_sentence

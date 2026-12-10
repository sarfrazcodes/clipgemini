from __future__ import annotations

import json
import re
from typing import Any, Callable, TypeVar
import uuid

from google import genai
from google.genai import _transformers as genai_transformers
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ValidationError as PydanticValidationError

from app.core.exceptions import AppException, ValidationError as AppValidationError
from app.core.logging import get_logger

logger = get_logger(__name__)

CANONICAL_AI_SCHEMA_VERSION = "2.0"
_SENSITIVE_FIELD_HINTS = ("key", "token", "secret", "password", "auth", "credential")
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*([\s\S]*?)\s*```\s*$", re.IGNORECASE)

TModel = TypeVar("TModel", bound=BaseModel)


class StructuredValidationErrorDetail(BaseModel):
    field_location: str
    expected_type: str
    actual_value_type: str
    message: str
    model_name: str
    schema_version: str = CANONICAL_AI_SCHEMA_VERSION
    correlation_id: str


def _safe_actual_type(val: Any, loc: str) -> str:
    lower_loc = loc.lower()
    if any(k in lower_loc for k in _SENSITIVE_FIELD_HINTS):
        return f"{type(val).__name__}(redacted)"
    if isinstance(val, str):
        return f"str(len={len(val)})"
    return type(val).__name__


def extract_json_payload(raw_text: str | None) -> str:
    """
    Deterministically extract JSON text without mutating missing fields or guessing values.
    Handles optional Markdown code fences and rejects empty or truncated responses.
    """
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty structured response received from Gemini.")
    m = _FENCE_RE.match(text)
    if m:
        text = m.group(1).strip()
    if not text:
        raise ValueError("Empty JSON body inside markdown code block.")
    try:
        json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed or truncated JSON at pos {exc.pos}: {exc.msg}") from exc
    return text


def format_validation_errors(
    *,
    exc: Exception,
    model_name: str,
    schema_version: str,
    correlation_id: str,
    target_schema: type[BaseModel],
) -> list[StructuredValidationErrorDetail]:
    details: list[StructuredValidationErrorDetail] = []
    if isinstance(exc, PydanticValidationError):
        for err in exc.errors():
            loc_parts = [str(p) for p in err.get("loc", ())]
            loc = ".".join(loc_parts) or "__root__"
            inp = err.get("input")
            expected = err.get("type", target_schema.__name__)
            details.append(
                StructuredValidationErrorDetail(
                    field_location=loc,
                    expected_type=str(expected),
                    actual_value_type=_safe_actual_type(inp, loc),
                    message=str(err.get("msg", "Validation error")),
                    model_name=model_name,
                    schema_version=schema_version,
                    correlation_id=correlation_id,
                )
            )
    else:
        details.append(
            StructuredValidationErrorDetail(
                field_location="__response__",
                expected_type=target_schema.__name__,
                actual_value_type=type(exc).__name__,
                message=str(exc),
                model_name=model_name,
                schema_version=schema_version,
                correlation_id=correlation_id,
            )
        )
    return details


def verify_genai_schema_compatibility(
    client: genai.Client, schema_cls: type[BaseModel]
) -> dict[str, Any]:
    """
    Verify at preflight that the Pydantic model compiles cleanly to JSON Schema
    for Gemini's `response_json_schema` structured-output mode.
    """
    schema_dict = schema_cls.model_json_schema()
    if not isinstance(schema_dict, dict) or not schema_dict.get("properties"):
        raise ValueError(f"Schema '{schema_cls.__name__}' produced an empty JSON schema.")
    # Ensure SDK accepts response_json_schema inside GenerateContentConfig
    types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema=schema_dict,
    )
    return schema_dict


def build_failure_details(
    *,
    correlation_id: str,
    model_name: str,
    schema_version: str,
    attempts: int,
    errors: list[StructuredValidationErrorDetail],
) -> dict[str, Any]:
    return {
        "correlation_id": correlation_id,
        "schema_version": schema_version,
        "model_name": model_name,
        "attempts": attempts,
        "lifecycle_status": "failed",
        "recovery_exhausted": attempts >= 2,
        "validation_errors": [e.model_dump(mode="json") for e in errors],
    }


def run_gemini_structured_with_recovery(
    *,
    client: genai.Client,
    model_name: str,
    contents: list[Any],
    response_model: type[TModel],
    temperature: float = 0.25,
    error_code: str = "invalid_director_output",
    error_prefix: str = "AI Creative Director returned invalid structured output",
    correlation_id: str | None = None,
    schema_version: str = CANONICAL_AI_SCHEMA_VERSION,
    semantic_validator: Callable[[TModel], None] | None = None,
    max_attempts: int = 2,
) -> tuple[TModel, str]:
    """
    Execute structured Gemini generation with deterministic JSON extraction,
    strict Pydantic validation, optional semantic validation, and bounded recovery retry.
    Returns (validated_model, correlation_id).
    """
    corr_id = correlation_id or str(uuid.uuid4())

    try:
        json_schema = verify_genai_schema_compatibility(client, response_model)
    except Exception as exc:
        errs = format_validation_errors(
            exc=exc,
            model_name=model_name,
            schema_version=schema_version,
            correlation_id=corr_id,
            target_schema=response_model,
        )
        logger.error(
            "Schema preflight failure | corr=%s | model=%s | schema=%s | errors=%s",
            corr_id,
            model_name,
            response_model.__name__,
            [e.model_dump() for e in errs],
        )
        raise AppException(
            f"{error_prefix}: {len(errs)} validation error(s) in schema '{response_model.__name__}' "
            f"({errs[0].field_location}: {errs[0].message}) [corr={corr_id}]",
            status_code=422,
            error_code=error_code,
            details=build_failure_details(
                correlation_id=corr_id,
                model_name=model_name,
                schema_version=schema_version,
                attempts=0,
                errors=errs,
            ),
        ) from exc

    active_contents = list(contents)
    last_errors: list[StructuredValidationErrorDetail] = []

    for attempt in range(1, max(1, max_attempts) + 1):
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=active_contents,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=json_schema,
                    temperature=temperature,
                ),
            )
            raw_json = extract_json_payload(getattr(response, "text", None))
            parsed = response_model.model_validate_json(raw_json)
            if semantic_validator is not None:
                semantic_validator(parsed)
            return parsed, corr_id
        except genai_errors.APIError as exc:
            raise AppException(
                f"Gemini API error ({model_name}): {exc}",
                status_code=502,
                error_code="gemini_api_error",
                details={
                    "correlation_id": corr_id,
                    "model_name": model_name,
                    "schema_version": schema_version,
                    "attempts": attempt,
                    "lifecycle_status": "failed",
                },
            ) from exc
        except (PydanticValidationError, AppValidationError, ValueError, json.JSONDecodeError) as exc:
            last_errors = format_validation_errors(
                exc=exc,
                model_name=model_name,
                schema_version=schema_version,
                correlation_id=corr_id,
                target_schema=response_model,
            )
            logger.warning(
                "Structured output validation failed | attempt=%d/%d | corr=%s | model=%s | errors=%s",
                attempt,
                max_attempts,
                corr_id,
                model_name,
                [e.model_dump() for e in last_errors],
            )
            if attempt >= max_attempts:
                break
            feedback = "\n".join(
                f"- {e.field_location} (expected {e.expected_type}, got {e.actual_value_type}): {e.message}"
                for e in last_errors[:10]
            )
            active_contents = [
                *contents,
                (
                    f"[VALIDATION RECOVERY corr={corr_id}]\n"
                    "Your previous JSON response failed strict schema validation:\n"
                    f"{feedback}\n\n"
                    "Return ONE complete, corrected JSON object matching the exact schema. "
                    "Do NOT include markdown fences or invented IDs."
                ),
            ]
        except Exception as exc:
            last_errors = format_validation_errors(
                exc=exc,
                model_name=model_name,
                schema_version=schema_version,
                correlation_id=corr_id,
                target_schema=response_model,
            )
            logger.exception(
                "Unexpected structured output failure | attempt=%d | corr=%s",
                attempt,
                corr_id,
            )
            break

    summary = "; ".join(f"{e.field_location}: {e.message}" for e in last_errors[:3])
    raise AppException(
        f"{error_prefix}: {len(last_errors)} validation error(s) ({summary}) [corr={corr_id}]",
        status_code=422,
        error_code=error_code,
        details=build_failure_details(
            correlation_id=corr_id,
            model_name=model_name,
            schema_version=schema_version,
            attempts=max_attempts,
            errors=last_errors,
        ),
    )

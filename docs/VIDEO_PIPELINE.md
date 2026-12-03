# Video Processing Pipeline

1. **Upload**: Raw media is validated (`validate_media_extension`, `sanitize_filename`) and saved under `storage/uploads/`.
2. **Analysis**: `VideoAnalyzer` (FFprobe / OpenCV) extracts duration, dimensions, fps, and generates thumbnails under `storage/thumbnails/`.
3. **Transcription**: `TranscriptionProvider` (ElevenLabs Scribe) generates timestamped speech segments.
4. **AI Planning**: `AIIntelligenceProvider` (Gemini) produces a structured `EditingPlanDocument` JSON validated by Pydantic. Gemini never executes shell commands.
5. **Rendering**: `VideoRenderer` (FFmpeg) executes deterministic, allowlisted filter/concat operations on validated clip timestamps and writes final outputs to `storage/exports/`. Temporary artifacts in `storage/temporary/` are cleaned up via `StorageProvider.cleanup_temporary()`.

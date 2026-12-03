import signal
import time

from app.core.logging import get_logger, setup_logging
from app.database.session import SessionLocal
import app.models  # noqa: F401
from app.services.storage.factory import get_storage_provider
from app.workers.render_worker import process_next_render_job, recover_stale_jobs
from app.workers.transcription_worker import (
    process_next_transcription_job,
    recover_stale_transcriptions,
)

setup_logging("INFO")
logger = get_logger(__name__)

_running = True


def _handle_signal(_signum, _frame) -> None:
    global _running
    logger.info("Worker received shutdown signal; exiting after current step.")
    _running = False


def main() -> None:
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    storage = get_storage_provider()
    with SessionLocal() as db:
        rec_renders = recover_stale_jobs(db, storage, force_all_processing=True)
        rec_trans = recover_stale_transcriptions(db)
        if rec_renders or rec_trans:
            logger.warning(
                "Recovered %d render job(s) and %d transcription job(s) on startup.",
                rec_renders,
                rec_trans,
            )

    logger.info("ClipGemini background worker started (renders + transcriptions)...")
    while _running:
        trans_id = process_next_transcription_job(SessionLocal, storage)
        render_id = process_next_render_job(SessionLocal, storage)
        if trans_id is None and render_id is None:
            time.sleep(1.5)


if __name__ == "__main__":
    main()

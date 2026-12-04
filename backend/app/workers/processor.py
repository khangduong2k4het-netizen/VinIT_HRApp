"""CV processing worker (entry point). The code lives in ``app.workers.processing``; this module keeps the
old import path for ``main.py``, scripts and tests."""

from app.services.ai.llm_client import llm_client  # noqa: F401 - tests patch it through this module
from app.workers.processing.common import apply_extracted_identity  # noqa: F401
from app.workers.processing.loop import ProcessingWorker, worker  # noqa: F401

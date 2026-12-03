"""CV processing worker, split by stage:

- ``loop.py``: polling, advisory lock and heartbeat, dispatch (``ProcessingWorker``, ``worker``)
- ``extraction.py``: read files, extract and store text
- ``semantic.py``: semantic fallback chunks, LTR model loading
- ``assessment.py``: assess CVs against approved criteria
- ``ranking.py``: rank assessed applications
- ``common.py``: shared helpers and ``FencedSession``
"""

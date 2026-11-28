"""In-process operational counters for the System Administrator dashboard.

Only error *classes* and counts are kept: no paths, payloads, identities or messages.
"""
import threading
from collections import Counter
from datetime import datetime

_LOCK = threading.Lock()
ERRORS = Counter()
STARTED = datetime.now().isoformat(timespec='seconds')
LAST_ERROR = {'at': None, 'type': None}


def record_error(kind):
    with _LOCK:
        ERRORS[str(kind)[:60]] += 1
        LAST_ERROR.update(at=datetime.now().isoformat(timespec='seconds'), type=str(kind)[:60])


def snapshot():
    with _LOCK:
        return {'started': STARTED, 'errors': dict(ERRORS), 'last_error': dict(LAST_ERROR)}

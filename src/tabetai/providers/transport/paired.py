"""Overlap one independent review page with a detail read, within a fixed budget."""
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore

# Recommendation reads already run concurrently. Saturation falls back to serial.
_slots = BoundedSemaphore(3)


def detail_and_reviews(detail, reviews):
    if not _slots.acquire(blocking=False):
        return detail(), reviews()
    try:
        with ThreadPoolExecutor(max_workers=1) as worker:
            first = worker.submit(reviews)
            return detail(), first.result()
    finally:
        _slots.release()

"""Deterministic site-based routing across multiprocessing workers."""

import zlib


def route_site_to_worker(site_id: str, num_workers: int) -> int:
    """Map a site_id deterministically to a worker index in [0, num_workers).

    Uses CRC32 instead of Python's built-in hash() so routing stays identical
    across processes and Python runs regardless of PYTHONHASHSEED.
    """
    if num_workers < 1:
        raise ValueError(f"num_workers must be >= 1, got {num_workers}")
    if num_workers == 1:
        return 0
    return zlib.crc32(site_id.encode("utf-8")) % num_workers

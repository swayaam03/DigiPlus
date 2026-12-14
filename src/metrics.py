"""Pure business-rule functions for Stage 2: traffic calculation (R3) and PRB normalization (R7)."""

import math

BYTES_PER_GB = 1_000_000_000
VALID_VENDORS = frozenset({"ALPHA", "BRAVO", "CHARLIE"})


def calculate_traffic_delta(
    current_counter: int,
    previous_counter: int | None,
) -> int:
    """R3: Calculate download traffic bytes from a running counter.

    Cases:
    - First reading (previous_counter is None): 0 bytes.
    - Normal increment (current_counter >= previous_counter): current - previous.
    - Counter restart (current_counter < previous_counter): current_counter.
    """
    if current_counter < 0:
        raise ValueError(f"current_counter must be non-negative, got {current_counter}")
    if previous_counter is None:
        return 0
    if previous_counter < 0:
        raise ValueError(f"previous_counter must be non-negative, got {previous_counter}")

    if current_counter >= previous_counter:
        return current_counter - previous_counter
    return current_counter


def normalize_prb(prb_util: float | None, vendor: str) -> float | None:
    """R7: Normalize PRB utilization to a 0-100 percentage using vendor rules.

    - ALPHA / BRAVO: already 0-100, returned unchanged.
    - CHARLIE: stored as 0-1 ratio, multiplied by 100.
    - None (empty): preserved as None and excluded from mean PRB.
    """
    if prb_util is None:
        return None

    if not math.isfinite(prb_util):
        raise ValueError(f"prb_util must be finite, got {prb_util!r}")

    if vendor not in VALID_VENDORS:
        raise ValueError(f"Unsupported vendor: {vendor!r}")

    if vendor == "CHARLIE":
        if not (0.0 <= prb_util <= 1.0):
            raise ValueError(
                f"CHARLIE prb_util must be in [0.0, 1.0], got {prb_util}"
            )
        return prb_util * 100.0

    if not (0.0 <= prb_util <= 100.0):
        raise ValueError(
            f"{vendor} prb_util must be in [0.0, 100.0], got {prb_util}"
        )
    return float(prb_util)


def bytes_to_gb(total_bytes: int, precision: int = 2) -> float:
    """Convert total bytes to GB (1 GB = 1,000,000,000 bytes) rounded at aggregation."""
    return round(total_bytes / BYTES_PER_GB, precision)


def compute_mean_prb(prb_sum: float, prb_count: int, precision: int = 2) -> float:
    """Compute arithmetic mean of non-empty normalized PRB values."""
    if prb_count == 0:
        return 0.0
    return round(prb_sum / prb_count, precision)

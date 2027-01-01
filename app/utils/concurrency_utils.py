"""Utilities for concurrent execution (e.g. ProcessPoolExecutor)."""

from typing import Optional


# Default cap for max_workers (applied on all platforms).
DEFAULT_MAX_WORKERS_CAP = 60
# Default cores to reserve for OS/UI when computing worker count.
DEFAULT_RESERVED_CORES = 2
# Parse this many PGN games or fewer on the current process (avoids pool startup).
DEFAULT_PGN_PARSE_SEQUENTIAL_MAX_GAMES = 24
# Number of PGN games submitted together in one process-pool task.
DEFAULT_PGN_PARSE_BATCH_SIZE = 32


def get_process_pool_max_workers(cpu_count: Optional[int], config: Optional[dict] = None) -> int:
    """Return effective max_workers for ProcessPoolExecutor from cpu count and config.

    Computes desired workers as max(1, cpu_count - reserved_cores), then applies
    the configurable cap (parallel_processing.process_pool.max_workers_cap).
    Both reserved_cores and max_workers_cap are read from config.

    Args:
        cpu_count: Number of CPUs (e.g. from os.cpu_count()). If None, 4 is used.
        config: Application config dict. If None or keys missing, defaults are used.

    Returns:
        Effective max_workers: min(desired, cap), at least 1.
    """
    pool_config = (config or {}).get('parallel_processing', {}).get('process_pool', {})
    cores = cpu_count if cpu_count is not None else 4
    reserved = pool_config.get('reserved_cores')
    if reserved is None:
        reserved = DEFAULT_RESERVED_CORES
    desired = max(1, cores - reserved)
    cap = pool_config.get('max_workers_cap')
    if cap is None:
        cap = DEFAULT_MAX_WORKERS_CAP
    effective = min(desired, cap)
    return max(1, effective)


def _pgn_parse_config(config: Optional[dict] = None) -> dict:
    return (config or {}).get('parallel_processing', {}).get('pgn_parse', {}) or {}


def get_pgn_parse_sequential_max_games(config: Optional[dict] = None) -> int:
    """Return the game-count threshold for sequential PGN parsing.

    Files with at most this many games are parsed on the current process.
    """
    value = _pgn_parse_config(config).get('sequential_max_games')
    if value is None:
        return DEFAULT_PGN_PARSE_SEQUENTIAL_MAX_GAMES
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_PGN_PARSE_SEQUENTIAL_MAX_GAMES


def get_pgn_parse_batch_size(config: Optional[dict] = None) -> int:
    """Return how many PGN games to submit in one process-pool task."""
    value = _pgn_parse_config(config).get('batch_size')
    if value is None:
        return DEFAULT_PGN_PARSE_BATCH_SIZE
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return DEFAULT_PGN_PARSE_BATCH_SIZE

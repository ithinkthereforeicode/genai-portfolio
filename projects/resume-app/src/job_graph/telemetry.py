# src/job_graph/telemetry.py
"""
Timing telemetry for graph nodes.

@traced(name) wraps any async node function:
  - records wall-clock elapsed time
  - injects a telemetry entry into the returned dict
  - LangGraph merges telemetry entries via the operator.add reducer

Usage:
    @traced("scrape_company")
    async def scrape_company(state: CompanyScrapeInput) -> dict:
        ...
        return {"raw_jobs": jobs, "_trace_detail": f"{company}={len(jobs)} jobs"}

The _trace_detail key is consumed here and stripped before the dict is returned
to LangGraph — it never lands in the state.
"""

import functools
import time
from typing import Callable

from src.logger import logger

_TRACE_DETAIL_KEY = "_trace_detail"


def traced(node_name: str):
    """
    Async node decorator that records timing and appends a telemetry entry.

    The node's returned dict may include a '_trace_detail' key for a short
    human-readable summary (e.g. "Okta=12 jobs").  It is stripped here and
    embedded in the telemetry record instead.
    """
    def decorator(fn: Callable) -> Callable:
        @functools.wraps(fn)
        async def wrapper(*args, **kwargs) -> dict:
            t0 = time.perf_counter()
            try:
                result: dict = await fn(*args, **kwargs)
            except Exception as exc:
                elapsed = round(time.perf_counter() - t0, 3)
                logger.log_event(
                    f"[graph] {node_name} FAILED ({elapsed}s): "
                    f"{type(exc).__name__}: {exc}"
                )
                raise

            elapsed = round(time.perf_counter() - t0, 3)
            detail = result.pop(_TRACE_DETAIL_KEY, "")

            entry = {
                "node":      node_name,
                "status":    "ok",
                "elapsed_s": elapsed,
                "detail":    detail,
            }
            # Merge with any telemetry the node itself emitted (unlikely but safe)
            result.setdefault("telemetry", [])
            result["telemetry"].append(entry)

            logger.log_event(
                f"[graph] {node_name} OK  {elapsed}s"
                + (f"  ({detail})" if detail else "")
            )
            return result

        return wrapper
    return decorator

"""GET /v1/benchmark (blueprint 7): the committed benchmark results, as bench/analyze.py wrote them.

The API is deployed from backend/ alone, so analyze.py writes a byte-identical copy of
bench/results/results.json to backend/data/results.json for it. Nothing here computes or edits a
number: the Benchmark page and the demo check read exactly what the analysis wrote.
"""

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from app.settings import BACKEND_DIR

RESULTS_PATH = BACKEND_DIR / "data" / "results.json"

router = APIRouter(tags=["benchmark"])


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


@router.get("/v1/benchmark")
async def benchmark() -> dict[str, Any]:
    """The benchmark results: every number with its label (measured, estimated or projected)."""
    if not RESULTS_PATH.exists():
        raise HTTPException(
            status_code=404, detail="No benchmark results yet: run `python bench/analyze.py`."
        )
    return await asyncio.to_thread(_read, RESULTS_PATH)


BREAK_IT_PATH = BACKEND_DIR / "data" / "break_it.json"


@router.get("/v1/break_it")
async def break_it() -> dict[str, Any]:
    """The break-it benchmark (blueprint 18, U1): how often a corrupted small-model answer was
    caught, as bench/break_it.py measured it (copied from bench/results/break_it.json)."""
    if not BREAK_IT_PATH.exists():
        raise HTTPException(
            status_code=404, detail="No break-it results yet: run `python bench/break_it.py run`."
        )
    return await asyncio.to_thread(_read, BREAK_IT_PATH)


NUMBER_CHECK_PATH = BACKEND_DIR / "data" / "number_check.json"


@router.get("/v1/number_check")
async def number_check() -> dict[str, Any]:
    """The number check's measurements (added 7 Dec): false alarms on the calibration split, and,
    once run, break-it and the balanced test run with the check on, as bench/number_check.py
    measured them (copied from bench/results/number_check.json)."""
    if not NUMBER_CHECK_PATH.exists():
        raise HTTPException(
            status_code=404,
            detail="No number-check results yet: run `python bench/number_check.py summary`.",
        )
    return await asyncio.to_thread(_read, NUMBER_CHECK_PATH)


PROOF_PATH = BACKEND_DIR / "data" / "proof.json"


@router.get("/v1/proof")
async def proof() -> dict[str, Any]:
    """The proof panel (blueprint 18, U3): every wrong test answer and each claim with its test,
    as bench/proof.py wrote them (copied from bench/results/proof.json)."""
    if not PROOF_PATH.exists():
        raise HTTPException(
            status_code=404, detail="No proof file yet: run `python bench/proof.py`."
        )
    return await asyncio.to_thread(_read, PROOF_PATH)

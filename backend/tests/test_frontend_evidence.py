"""The UI builds the frozen evidence into its pages (frontend/src/data/), so the first screen shows
it while the free API server wakes up. Those copies must be the files the API serves."""

import pytest

from app.settings import BACKEND_DIR

UI_DATA = BACKEND_DIR.parent / "frontend" / "src" / "data"


@pytest.mark.parametrize(
    "name", ["results.json", "break_it.json", "proof.json", "number_check.json"]
)
def test_ui_copy_is_byte_identical(name: str) -> None:
    assert (UI_DATA / name).read_bytes() == (BACKEND_DIR / "data" / name).read_bytes()

"""U5: only eligible held-out prompts are public, and graders keep gold data server-side."""

import json
import secrets

import pytest

from app.evaluation import EvaluationItems


def write_items(path, rows):
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8")


def item(item_id, question, split="test"):
    return {
        "id": item_id,
        "split": split,
        "query": question,
        "grader": "exact_norm",
        "gold": "answer",
    }


def test_random_question_excludes_configured_examples_and_hides_gold(tmp_path, monkeypatch):
    path = tmp_path / "items.jsonl"
    write_items(
        path,
        [item("same-id", "First"), item("same-query", "Demo text"), item("kept", "New text")],
    )
    items = EvaluationItems.load(
        path, example_ids={"same-id"}, example_questions={"Demo text"}
    )
    monkeypatch.setattr(secrets, "choice", lambda values: values[0])

    question = items.random()

    assert question.model_dump() == {"id": "kept", "question": "New text"}
    assert "gold" not in question.model_dump()
    assert items.get("same-id") is None


def test_loader_rejects_non_test_items_and_duplicate_ids(tmp_path):
    path = tmp_path / "items.jsonl"
    write_items(path, [item("calibration", "Not eligible", split="calibration")])
    with pytest.raises(ValueError, match="test-split items only"):
        EvaluationItems.load(path)

    write_items(path, [item("repeat", "One"), item("repeat", "Two")])
    with pytest.raises(ValueError, match="ids must be unique"):
        EvaluationItems.load(path)

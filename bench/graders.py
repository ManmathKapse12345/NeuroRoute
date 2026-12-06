"""Compatibility exports for the benchmark's shared backend grader."""

from app.grading import TOLERANCE, Grade, grade, normalise, parse_number

__all__ = ["Grade", "TOLERANCE", "grade", "normalise", "parse_number"]

from pathlib import Path

from sandbox.libraries import AVAILABLE_LIBRARIES, available_libraries_prompt, find_missing_imports


def test_stdlib_ignored():
    assert find_missing_imports("import os, json\nfrom collections import Counter") == []


def test_sklearn_accepted():
    assert find_missing_imports("from sklearn.linear_model import LinearRegression\nimport PIL") == []


def test_tensorflow_flagged():
    assert find_missing_imports("import tensorflow as tf\nimport pandas") == ["tensorflow"]


def test_syntax_error_returns_empty():
    assert find_missing_imports("def (:") == []


def test_prompt_mentions_libs():
    assert "pandas" in available_libraries_prompt()


def test_requirements_match():
    path = Path(__file__).resolve().parent.parent / "sandbox" / "requirements-sandbox.txt"
    lignes = {l.strip() for l in path.read_text().splitlines() if l.strip()}
    assert lignes == set(AVAILABLE_LIBRARIES.values())

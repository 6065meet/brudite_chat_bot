from src.services.llm import extract_json


def test_extract_json_clean():
    assert extract_json('{"kind": "habit"}') == {"kind": "habit"}


def test_extract_json_with_prose_around_it():
    text = 'Sure! Here is the result:\n{"kind": "reading", "is_vague": false}\nHope that helps.'
    assert extract_json(text) == {"kind": "reading", "is_vague": False}


def test_extract_json_returns_none_on_garbage():
    assert extract_json("no json here") is None
    assert extract_json("") is None
    assert extract_json(None) is None


def test_extract_json_truncated_object_returns_none():
    assert extract_json('{"kind": "habit", "note":') is None

import json

from storage import load_json_dict, save_json_dict


def test_load_missing_returns_empty(tmp_path):
    assert load_json_dict(tmp_path / "missing.json") == {}


def test_load_empty_or_corrupted_returns_empty(tmp_path):
    empty_file = tmp_path / "empty.json"
    empty_file.write_text("   \n", encoding="utf-8")
    assert load_json_dict(empty_file) == {}

    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("{not valid json", encoding="utf-8")
    assert load_json_dict(corrupt_file) == {}


def test_load_non_dict_json_returns_empty(tmp_path):
    list_file = tmp_path / "list.json"
    list_file.write_text("[1, 2, 3]", encoding="utf-8")
    assert load_json_dict(list_file) == {}


def test_save_and_load_roundtrip_utf8(tmp_path):
    target = tmp_path / "nested" / "state.json"
    payload = {"123": {"emoji": "🔵", "name": "São Paulo Round"}}
    save_json_dict(target, payload)

    assert load_json_dict(target) == payload
    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw == payload
    # Ensure no temporary files are left behind in the target directory.
    assert [p.name for p in target.parent.iterdir()] == ["state.json"]

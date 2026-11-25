import json

import pytest

from storage import StateFileError, load_json_dict, save_json_dict


def test_load_missing_returns_empty(tmp_path):
    assert load_json_dict(tmp_path / "missing.json") == {}


@pytest.mark.parametrize("contents", [b" \n", b"{not valid json", b"[1, 2, 3]", b"\xff"])
def test_existing_invalid_state_is_preserved_and_reported(tmp_path, contents):
    path = tmp_path / "history.json"
    path.write_bytes(contents)
    with pytest.raises(StateFileError, match="history.json"):
        load_json_dict(path)
    assert path.read_bytes() == contents


def test_save_and_load_roundtrip_utf8(tmp_path):
    target = tmp_path / "nested" / "state.json"
    payload = {"123": {"emoji": "🔵", "name": "São Paulo Round"}}
    save_json_dict(target, payload)

    assert load_json_dict(target) == payload
    raw = json.loads(target.read_text(encoding="utf-8"))
    assert raw == payload
    # Ensure no temporary files are left behind in the target directory.
    assert [p.name for p in target.parent.iterdir()] == ["state.json"]

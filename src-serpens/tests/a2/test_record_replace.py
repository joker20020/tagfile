from pathlib import Path

import pytest

from tagfile.workspace import records


@pytest.mark.parametrize("blocked", [False, True])
def test_json_replace_retries_windows_file_sharing_without_losing_records(tmp_path, monkeypatch, blocked):
    path = tmp_path / "journal.json"
    records.write_json(path, {"version": 1})
    replace = Path.replace
    attempts = []

    def occasionally_locked(staged, destination):
        attempts.append(destination)
        if blocked or len(attempts) == 1:
            error = PermissionError("target opened without delete sharing")
            error.winerror = 5
            raise error
        return replace(staged, destination)

    monkeypatch.setattr(Path, "replace", occasionally_locked)
    if blocked:
        with pytest.raises(PermissionError):
            records.write_json(path, {"version": 2})
        assert records.read_json(path) == {"version": 1}
    else:
        records.write_json(path, {"version": 2})
        assert records.read_json(path) == {"version": 2}
    assert 2 <= len(attempts) <= 7
    assert sorted(item.name for item in tmp_path.iterdir()) == ["journal.json"]

import sqlite3
import pytest
from workspace_recovery import transfer

def workspace(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "media").mkdir()
    (root / "media" / "take.mp4").write_bytes(b"original media")
    with sqlite3.connect(root / "studio.db") as c:
        c.executescript("CREATE TABLE projects(id TEXT PRIMARY KEY, data TEXT); CREATE TABLE jobs(id TEXT PRIMARY KEY, data TEXT); INSERT INTO projects VALUES ('p','project'); INSERT INTO jobs VALUES ('j','job');")
    return root

def test_full_round_trip(tmp_path):
    root = workspace(tmp_path)
    snapshot = transfer(root, tmp_path / "backup")
    restored = transfer(snapshot, tmp_path / "restored", restore=True)
    assert (restored / "media" / "take.mp4").read_bytes() == b"original media"
    with sqlite3.connect(restored / "studio.db") as c:
        assert c.execute("SELECT * FROM projects").fetchall() == [("p", "project")]
        assert c.execute("SELECT * FROM jobs").fetchall() == [("j", "job")]

def test_corruption_and_existing_destination(tmp_path):
    root = workspace(tmp_path)
    snapshot = transfer(root, tmp_path / "backup")
    with pytest.raises(ValueError):
        transfer(snapshot, root, restore=True)
    (snapshot / "data" / "media" / "take.mp4").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        transfer(snapshot, tmp_path / "restored", restore=True)
    assert not (tmp_path / "restored").exists()
    assert (root / "media" / "take.mp4").read_bytes() == b"original media"

def test_nested_and_sidecar_rejected(tmp_path):
    root = workspace(tmp_path)
    with pytest.raises(ValueError):
        transfer(root, root / "backup")
    (root / "studio.db-wal").touch()
    with pytest.raises(ValueError, match="sidecars"):
        transfer(root, tmp_path / "backup")

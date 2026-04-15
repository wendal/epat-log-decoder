"""Tests for the HTTP API server and task manager."""

import io
import zipfile

import pytest

from epat_decoder.task_manager import TaskManager, TaskStatus, VALID_OUTPUTS


def _make_zip(files: dict[str, bytes]) -> bytes:
    """Create an in-memory zip with the given filename→content mapping."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


# ── TaskManager unit tests (no EPAT needed) ──


class TestTaskManagerValidation:
    """Test task submission validation (no worker thread)."""

    @pytest.fixture
    def tm(self, tmp_path):
        """TaskManager with a fake epat dir (worker NOT started)."""
        epat_dir = tmp_path / "Bin"
        epat_dir.mkdir()
        (epat_dir / "EPAT.exe").write_text("fake")
        mgr = TaskManager(str(epat_dir))
        yield mgr

    def test_submit_valid_zip(self, tm):
        data = _make_zip({"rawlog.bin": b"\x00" * 10, "comdb.txt": b"# comdb"})
        task = tm.submit_task(data, ["csv"])
        assert task.status == TaskStatus.PENDING
        assert task.outputs == ["csv"]
        assert task.task_id
        assert tm.queue_size == 1

    def test_submit_missing_bin(self, tm):
        data = _make_zip({"comdb.txt": b"# comdb"})
        with pytest.raises(ValueError, match="bin"):
            tm.submit_task(data, ["csv"])

    def test_submit_missing_comdb(self, tm):
        data = _make_zip({"rawlog.bin": b"\x00"})
        with pytest.raises(ValueError, match="comdb"):
            tm.submit_task(data, ["csv"])

    def test_submit_invalid_output(self, tm):
        data = _make_zip({"rawlog.bin": b"\x00", "comdb.txt": b"x"})
        with pytest.raises(ValueError, match="Invalid"):
            tm.submit_task(data, ["mp3"])

    def test_submit_bad_zip(self, tm):
        with pytest.raises(ValueError, match="valid zip"):
            tm.submit_task(b"not a zip", ["csv"])

    def test_get_task(self, tm):
        data = _make_zip({"rawlog.bin": b"\x00", "comdb.txt": b"x"})
        task = tm.submit_task(data, ["csv", "siglog"])
        found = tm.get_task(task.task_id)
        assert found is not None
        assert found.task_id == task.task_id

    def test_get_task_not_found(self, tm):
        assert tm.get_task("nonexistent") is None

    def test_delete_task(self, tm):
        data = _make_zip({"rawlog.bin": b"\x00", "comdb.txt": b"x"})
        task = tm.submit_task(data, ["csv"])
        assert tm.delete_task(task.task_id) is True
        assert tm.get_task(task.task_id) is None

    def test_delete_nonexistent(self, tm):
        assert tm.delete_task("nope") is False

    def test_nested_zip_structure(self, tm):
        """Bin and comdb can be in subdirectories."""
        data = _make_zip({
            "logs/rawlog.bin": b"\x00" * 10,
            "db/comdb.txt": b"# comdb",
        })
        task = tm.submit_task(data, ["pcap"])
        assert task.status == TaskStatus.PENDING


# ── FastAPI endpoint tests ──


class TestServerEndpoints:
    """Test HTTP endpoints using FastAPI test client."""

    @pytest.fixture
    def client(self, tmp_path):
        from fastapi.testclient import TestClient
        from epat_decoder.server import create_app

        epat_dir = tmp_path / "Bin"
        epat_dir.mkdir()
        (epat_dir / "EPAT.exe").write_text("fake")

        app = create_app(str(epat_dir), cleanup_hours=1.0)
        with TestClient(app) as c:
            yield c

    def test_health(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert "queue_size" in data

    def test_create_task(self, client):
        zip_data = _make_zip({"test.bin": b"\x00", "comdb.txt": b"x"})
        r = client.post(
            "/tasks?outputs=csv",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        assert r.status_code == 202
        data = r.json()
        assert data["status"] == "pending"
        assert data["outputs"] == ["csv"]
        assert "task_id" in data

    def test_create_task_invalid_zip(self, client):
        r = client.post(
            "/tasks",
            files={"file": ("bad.zip", b"not-a-zip", "application/zip")},
        )
        assert r.status_code == 400

    def test_create_task_missing_comdb(self, client):
        zip_data = _make_zip({"test.bin": b"\x00"})
        r = client.post(
            "/tasks",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        assert r.status_code == 400
        assert "comdb" in r.json()["detail"].lower()

    def test_create_task_invalid_output(self, client):
        zip_data = _make_zip({"test.bin": b"\x00", "comdb.txt": b"x"})
        r = client.post(
            "/tasks?outputs=mp3",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        assert r.status_code == 400

    def test_get_task(self, client):
        zip_data = _make_zip({"test.bin": b"\x00", "comdb.txt": b"x"})
        r1 = client.post(
            "/tasks?outputs=csv",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        task_id = r1.json()["task_id"]
        r2 = client.get(f"/tasks/{task_id}")
        assert r2.status_code == 200
        assert r2.json()["task_id"] == task_id

    def test_get_task_not_found(self, client):
        r = client.get("/tasks/nonexistent")
        assert r.status_code == 404

    def test_get_result_not_ready(self, client):
        zip_data = _make_zip({"test.bin": b"\x00", "comdb.txt": b"x"})
        r1 = client.post(
            "/tasks?outputs=csv",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        task_id = r1.json()["task_id"]
        r2 = client.get(f"/tasks/{task_id}/result")
        assert r2.status_code == 409

    def test_delete_task(self, client):
        zip_data = _make_zip({"test.bin": b"\x00", "comdb.txt": b"x"})
        r1 = client.post(
            "/tasks?outputs=csv",
            files={"file": ("upload.zip", zip_data, "application/zip")},
        )
        task_id = r1.json()["task_id"]
        r2 = client.delete(f"/tasks/{task_id}")
        assert r2.status_code == 204
        r3 = client.get(f"/tasks/{task_id}")
        assert r3.status_code == 404

    def test_delete_not_found(self, client):
        r = client.delete("/tasks/nonexistent")
        assert r.status_code == 404

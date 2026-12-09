import json
import pathlib
import socket
import subprocess
import sys
import time

import pytest
import requests

from app import config

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Every test gets its own empty database file."""
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def start_feed(tmp_path):
    """Start the real feed/server.py (unedited) on a free port, optionally with other data."""
    procs = []

    def _start(data: dict = None) -> str:
        port = _free_port()
        cmd = [sys.executable, "-X", "utf8", str(ROOT / "feed" / "server.py"), "--port", str(port)]
        if data is not None:
            data_file = tmp_path / ("data_%d.json" % port)
            data_file.write_text(json.dumps(data))
            cmd += ["--data", str(data_file)]
        procs.append(subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        url = "http://127.0.0.1:%d" % port
        for _ in range(50):
            try:
                requests.get(url + "/v1/companies", headers={"X-Api-Key": "demo-key"}, timeout=1)
                return url
            except requests.RequestException:
                time.sleep(0.1)
        raise RuntimeError("feed did not start")

    yield _start
    for p in procs:
        p.terminate()


@pytest.fixture(scope="session")
def sample_snapshot(tmp_path_factory):
    """Ingest the sample feed ONCE per test session (the feed is slow on purpose) into a snapshot database."""
    from app import db
    from app.ingest import run_ingest

    snapshot = str(tmp_path_factory.mktemp("snap") / "snapshot.db")
    old = config.DB_PATH
    config.DB_PATH = snapshot
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "feed" / "server.py"), "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        url = "http://127.0.0.1:%d" % port
        for _ in range(50):
            try:
                requests.get(url + "/v1/companies", headers={"X-Api-Key": "demo-key"}, timeout=1)
                break
            except requests.RequestException:
                time.sleep(0.1)
        result = run_ingest(url)
    finally:
        proc.terminate()
        config.DB_PATH = old
    return snapshot, result


@pytest.fixture
def snapshot_db(sample_snapshot):
    """Give the current test its own copy of the ingested sample database."""
    import sqlite3
    path, result = sample_snapshot
    src = sqlite3.connect(path)
    dst = sqlite3.connect(config.DB_PATH)
    src.backup(dst)
    src.close()
    dst.close()
    return result

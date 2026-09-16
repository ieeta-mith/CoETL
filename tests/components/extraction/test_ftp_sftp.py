"""Behavioural tests for the FTP/SFTP extraction component, against fake clients."""

from __future__ import annotations

import stat

import paramiko
import pytest

from conftest import call_component

pytest.importorskip("airflow.sdk", reason="Airflow is not installed in this environment")

from components.extraction import ftp_sftp as ftp_sftp_component  # noqa: E402


class FakeSFTPAttr:
    def __init__(self, is_dir: bool):
        self.st_mode = stat.S_IFDIR if is_dir else stat.S_IFREG


class FakeSFTPClient:
    """Stands in for ``paramiko.SFTPClient`` over a single remote file."""

    def __init__(self, remote_path: str, content: bytes):
        self.remote_path = remote_path
        self.content = content
        self.closed = False

    def stat(self, path):
        return FakeSFTPAttr(is_dir=False)

    def get(self, remote, local):
        assert remote == self.remote_path
        with open(local, "wb") as handle:
            handle.write(self.content)

    def listdir(self, path):
        return []

    def close(self):
        self.closed = True


class FakeSSHClient:
    def __init__(self, remote_path: str, content: bytes):
        self._sftp = FakeSFTPClient(remote_path, content)
        self.connected_with = None
        self.closed = False

    def set_missing_host_key_policy(self, policy):
        pass

    def connect(self, hostname, username, password, port, timeout):
        self.connected_with = {"hostname": hostname, "username": username, "port": port}

    def open_sftp(self):
        return self._sftp

    def close(self):
        self.closed = True


def test_downloads_and_parses_a_single_csv_over_sftp(monkeypatch, tmp_path):
    monkeypatch.setattr(ftp_sftp_component, "DOWNLOAD_DIR", str(tmp_path))
    fake_client = FakeSSHClient("/remote/data.csv", b"id,name\n1,alice\n2,bob\n")
    monkeypatch.setattr(paramiko, "SSHClient", lambda: fake_client)

    result = call_component(
        ftp_sftp_component.ftp_sftp,
        host="sftp.example.com",
        username="user",
        password="pass",
        remote_path="/remote/data.csv",
        protocol="SFTP",
    )

    assert result["protocol"] == "SFTP"
    assert result["files_downloaded"] == 1
    assert result["data"] == [
        {"id": "1", "name": "alice", "source_file": "data.csv"},
        {"id": "2", "name": "bob", "source_file": "data.csv"},
    ]
    assert fake_client.connected_with == {"hostname": "sftp.example.com", "username": "user", "port": 22}


def test_unsupported_protocol_raises(tmp_path):
    with pytest.raises(ValueError, match="Unsupported protocol"):
        call_component(
            ftp_sftp_component.ftp_sftp,
            host="h",
            username="u",
            password="p",
            remote_path="/x",
            protocol="TFTP",
        )

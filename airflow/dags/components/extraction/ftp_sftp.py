"""Download files from an FTP or SFTP server."""

from __future__ import annotations

import ftplib
import os
import stat
from typing import Dict, List, Tuple

import pandas as pd
import paramiko
from airflow.sdk import task

from components.utils.pandas_io import to_records

DOWNLOAD_DIR = "/shared_data/"


@task
def ftp_sftp(
    host: str, username: str, password: str, remote_path: str, protocol: str = "SFTP", port: int = 22
) -> Dict[str, object]:
    """Download one or more files from an FTP/SFTP server and load what can be parsed.

    Args:
        host: FTP/SFTP server host.
        username: Username for authentication.
        password: Password for authentication.
        remote_path: Remote file or directory path.
        protocol: Transfer protocol, ``SFTP`` or ``FTP``.
        port: Server port.

    Returns:
        Dictionary containing downloaded file data and metadata.
    """
    if protocol.upper() == "SFTP":
        downloaded = _download_sftp(host, username, password, remote_path, port)
    elif protocol.upper() == "FTP":
        downloaded = _download_ftp(host, username, password, remote_path, port)
    else:
        raise ValueError(f"Unsupported protocol: {protocol}")

    return _load_downloaded_files(downloaded, protocol.upper(), host, remote_path)


def _download_sftp(
    host: str, username: str, password: str, remote_path: str, port: int
) -> List[Tuple[str, str]]:
    """Download a file, or every file in a directory, over SFTP."""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

    try:
        client.connect(hostname=host, username=username, password=password, port=port, timeout=30)
        sftp = client.open_sftp()
        try:
            is_file = not stat.S_ISDIR(sftp.stat(remote_path).st_mode)
        except OSError:
            is_file = True

        downloaded = []
        if is_file:
            filename = os.path.basename(remote_path)
            local_path = os.path.join(DOWNLOAD_DIR, filename)
            sftp.get(remote_path, local_path)
            downloaded.append((filename, local_path))
        else:
            for filename in sftp.listdir(remote_path):
                remote_file = f"{remote_path.rstrip('/')}/{filename}"
                local_path = os.path.join(DOWNLOAD_DIR, filename)
                sftp.get(remote_file, local_path)
                downloaded.append((filename, local_path))

        sftp.close()
        return downloaded
    finally:
        client.close()


def _download_ftp(
    host: str, username: str, password: str, remote_path: str, port: int
) -> List[Tuple[str, str]]:
    """Download a file, or every file in a directory, over plain FTP."""
    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    ftp = ftplib.FTP()
    try:
        ftp.connect(host, port, timeout=30)
        ftp.login(username, password)

        try:
            current_dir = ftp.pwd()
            ftp.cwd(remote_path)
            ftp.cwd(current_dir)
            is_directory = True
        except ftplib.error_perm:
            is_directory = False

        downloaded = []
        if not is_directory:
            filename = os.path.basename(remote_path)
            local_path = os.path.join(DOWNLOAD_DIR, filename)
            with open(local_path, "wb") as handle:
                ftp.retrbinary(f"RETR {remote_path}", handle.write)
            downloaded.append((filename, local_path))
        else:
            ftp.cwd(remote_path)
            for filename in ftp.nlst():
                local_path = os.path.join(DOWNLOAD_DIR, filename)
                with open(local_path, "wb") as handle:
                    ftp.retrbinary(f"RETR {filename}", handle.write)
                downloaded.append((filename, local_path))

        return downloaded
    finally:
        ftp.quit()


def _load_downloaded_files(
    downloaded: List[Tuple[str, str]], protocol: str, host: str, remote_path: str
) -> Dict[str, object]:
    """Read downloaded CSV/JSON files into records; record metadata for everything else."""
    if not downloaded:
        raise ValueError("No files were downloaded")

    all_data = []
    file_info = []

    for filename, local_path in downloaded:
        file_info.append({"filename": filename, "size": os.path.getsize(local_path), "path": local_path})

        extension = os.path.splitext(filename)[1].lower()
        try:
            if extension in (".csv", ".txt"):
                frame = pd.read_csv(local_path, dtype=str)
            elif extension == ".json":
                frame = pd.read_json(local_path)
            else:
                all_data.append(
                    {
                        "filename": filename,
                        "file_type": extension,
                        "size": os.path.getsize(local_path),
                        "message": "File downloaded but not parsed",
                    }
                )
                continue
            frame["source_file"] = filename
            all_data.extend(to_records(frame))
        except (pd.errors.ParserError, ValueError) as exc:
            all_data.append({"filename": filename, "error": str(exc), "message": "File downloaded but parsing failed"})

    frame = pd.DataFrame(all_data) if all_data else pd.DataFrame([{"message": "Files downloaded but no data extracted"}])

    return {
        "data": to_records(frame),
        "filename": f"{protocol.lower()}_{host}_{len(downloaded)}_files.csv",
        "protocol": protocol,
        "host": host,
        "remote_path": remote_path,
        "files_downloaded": len(downloaded),
        "file_info": file_info,
    }

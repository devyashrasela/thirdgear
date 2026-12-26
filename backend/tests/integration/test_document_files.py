"""Uploaded ID, address proof and photo files."""

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.core.errors import AppError
from app.models import Entry
from app.routers import files


def upload(content: bytes, content_type: str = "application/pdf") -> files.Upload:
    return files.Upload(content_type=content_type, data_base64=base64.b64encode(content).decode())


@pytest.mark.parametrize(
    ("content", "code"),
    [(b"<html>", "INVALID_FILE"), (b"%PDF-" + b"0" * files.MAX_BYTES, "FILE_TOO_LARGE")],
)
def test_wrong_or_oversized_files_are_refused(monkeypatch, content, code):
    monkeypatch.setattr(files, "get", lambda *args: None)
    body = SimpleNamespace(
        content_type="application/pdf", data_base64=base64.b64encode(content).decode()
    )
    with pytest.raises(AppError) as error:
        files.store(MagicMock(), SimpleNamespace(id="u"), "l", "identity", body)
    assert error.value.code == code


def test_a_file_cannot_be_read_through_another_learner(monkeypatch):
    row = Entry(kind=files.KIND, learner_id="owner-of-file", data={})
    monkeypatch.setattr(files, "get", lambda *args: row)
    with pytest.raises(AppError) as error:
        files.download(MagicMock(), "someone-else", "file")
    assert error.value.status_code == 404

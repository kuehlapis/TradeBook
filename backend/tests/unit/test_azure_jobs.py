import io
from typing import Any
from urllib.request import Request

import pytest

from portfolio_tracker import azure_jobs


def test_calls_the_function_with_its_key(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[Any, ...]] = []

    def urlopen(request: Request, timeout: float) -> io.BytesIO:
        sent.append((request.get_method(), request.full_url, request.get_header("X-functions-key"), timeout))
        return io.BytesIO(b'{"status": "pending"}')

    monkeypatch.setattr(azure_jobs, "urlopen", urlopen)
    monkeypatch.setenv("PT_AZURE_FUNCTION_URL", "https://fn.test/api")
    monkeypatch.setenv("PT_AZURE_FUNCTION_KEY", "fn-key")
    assert azure_jobs.upload_link(7) == azure_jobs.result(7, "ab") == {"status": "pending"}
    assert sent == [
        ("POST", "https://fn.test/api/uploads/7", "fn-key", 10),
        ("GET", "https://fn.test/api/screenshots/7/ab", "fn-key", 10),
    ]


def test_enabled_needs_both_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PT_AZURE_FUNCTION_URL", "https://fn.test/api")
    monkeypatch.setenv("PT_AZURE_FUNCTION_KEY", "fn-key")
    assert azure_jobs.enabled()
    monkeypatch.setenv("PT_AZURE_FUNCTION_KEY", "")
    assert not azure_jobs.enabled()

"""Screenshot reads in the background, by an Azure Function that runs screenshots.py. Azure trusts the user id sent here."""

import json
import os
from typing import Any
from urllib.request import Request, urlopen


def enabled() -> bool:
    return bool(os.environ.get("PT_AZURE_FUNCTION_URL") and os.environ.get("PT_AZURE_FUNCTION_KEY"))


def _call(method: str, path: str) -> Any:
    headers = {"x-functions-key": os.environ["PT_AZURE_FUNCTION_KEY"]}
    data = b"" if method == "POST" else None  # so that an empty POST still says its length
    with urlopen(Request(f"{os.environ['PT_AZURE_FUNCTION_URL']}/{path}", data, headers, method=method), timeout=10) as answer:
        return json.load(answer)


def upload_link(user_id: int) -> Any:
    """The new read's id, and a link the browser can upload one picture to for 10 minutes."""
    return _call("POST", f"uploads/{user_id}")


def upload(url: str, data: bytes) -> None:
    """Sends a file to an upload link, as the browser does."""
    headers = {"x-ms-blob-type": "BlockBlob", "Content-Type": "application/octet-stream"}
    with urlopen(Request(url, data, headers, method="PUT"), timeout=20):
        pass


def result(user_id: int, read_id: str) -> Any:
    return _call("GET", f"screenshots/{user_id}/{read_id}")

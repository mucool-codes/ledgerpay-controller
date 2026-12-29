"""A small Gemini client that keeps to a request rate and records every answer.

A recorded answer is used again for the same request, so an interrupted run picks up where it
stopped and anyone can replay a finished run without a key.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import threading
import time
from pathlib import Path
from typing import Any

import httpx

URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_ON = {429, 500, 502, 503, 504}


class ModelUnavailable(Exception):
    """No usable answer from the model. The case goes to a person."""


class Gemini:
    def __init__(
        self,
        model: str,
        *,
        recording: Path | None = None,
        replay: bool = False,
        attempts: int = 5,
        per_minute: int = 14,  # the free tier allows 15
        timeout: float = 60,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model, self.recording, self.replay, self.attempts = model, recording, replay, attempts
        self.calls = self.input_tokens = self.output_tokens = 0
        self._lock = threading.Lock()
        self._gap, self._next_slot = 60 / per_minute, 0.0
        self._saved: dict[str, Any] = {}
        if recording and recording.exists():
            for line in recording.read_text().splitlines():
                item = json.loads(line)
                self._saved[item["key"]] = item["response"]
        key = os.environ.get("GEMINI_API_KEY", "")
        self._http = httpx.Client(timeout=timeout, headers={"x-goog-api-key": key}, transport=transport)

    def generate(self, payload: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps([self.model, payload], sort_keys=True)
        key = hashlib.sha256(raw.encode()).hexdigest()[:24]
        if key in self._saved:
            response = self._saved[key]
        elif self.replay:
            raise ModelUnavailable("no recorded answer for this request")
        else:
            response = self._send(payload)
            if self.recording:
                with self._lock, self.recording.open("a") as f:
                    f.write(json.dumps({"key": key, "response": response}) + "\n")
        usage = response.get("usageMetadata", {})
        with self._lock:
            self.calls += 1
            self.input_tokens += usage.get("promptTokenCount", 0)
            self.output_tokens += usage.get("candidatesTokenCount", 0)
            self.output_tokens += usage.get("thoughtsTokenCount", 0)
        try:
            content = response["candidates"][0]["content"]
            content["parts"][0]
        except (KeyError, IndexError):
            raise ModelUnavailable("the model returned an empty answer") from None
        return content

    def _wait_for_slot(self) -> None:
        with self._lock:
            at = max(time.monotonic(), self._next_slot)
            self._next_slot = at + self._gap
        time.sleep(max(0.0, at - time.monotonic()))

    def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        problem = ""
        for attempt in range(self.attempts):
            if attempt:
                time.sleep(min(30, 3 * 2**attempt) * random.uniform(0.7, 1.3))  # noqa: S311
            self._wait_for_slot()
            try:
                r = self._http.post(URL.format(model=self.model), json=payload)
            except httpx.HTTPError as exc:
                problem = type(exc).__name__
                continue
            if r.status_code == 200:
                body = r.json()
                return {k: body[k] for k in ("candidates", "usageMetadata") if k in body}
            problem = f"HTTP {r.status_code}"
            if r.status_code not in RETRY_ON:
                break
        raise ModelUnavailable(problem)

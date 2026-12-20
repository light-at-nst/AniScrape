from __future__ import annotations

import json
import re
import socket
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class Megacloud:
    """Minimal Megacloud resolver for HiAnime embed links."""

    _ID_PATTERN = re.compile(r"/embed-2/v3/e-1/([A-Za-z0-9]+)\?")
    _KEY_PATTERNS = (
        re.compile(r'window\._xy_ws\s*=\s*"([A-Za-z0-9_\-]+)"'),
        re.compile(r"_is_th:([A-Za-z0-9_\-]+)"),
        re.compile(r'([a-zA-Z0-9]{48})'),
        re.compile(r'x:\s*"([a-zA-Z0-9]{16})",\s*y:\s*"([a-zA-Z0-9]{16})",\s*z:\s*"([a-zA-Z0-9]{16})"'),
    )

    def __init__(self, embed_url: str) -> None:
        self.embed_url = embed_url
        self.base_url = "https://megacloud.blog"
        self.headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            "Origin": self.base_url,
            "Referer": f"{self.base_url}/",
        }

    @staticmethod
    def _is_transient_http(code: int) -> bool:
        return code in {403, 429, 500, 502, 503, 504}

    @staticmethod
    def _print_retry_status(message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    def _wait_with_updates(self, seconds: float, *, elapsed: float, budget: float) -> None:
        whole_seconds = max(1, int(seconds))
        for remaining in range(whole_seconds, 0, -1):
            self._print_retry_status(
                f"[retry] Megacloud request retry in {remaining}s "
                f"(elapsed {int(elapsed)}s/{int(budget)}s)"
            )
            time.sleep(1)

    def _get_embed_id(self) -> str:
        match = self._ID_PATTERN.search(self.embed_url)
        if not match:
            raise RuntimeError("Could not parse Megacloud embed id.")
        return match.group(1)

    def _fetch_text(self, url: str) -> str:
        retry_budget_seconds = 60.0
        start = time.monotonic()
        attempt = 0
        last_error: Exception | None = None
        while True:
            attempt += 1
            req = Request(url, headers=self.headers)
            try:
                with urlopen(req, timeout=20) as response:
                    return response.read().decode("utf-8", errors="ignore")
            except HTTPError as exc:
                last_error = exc
                if not self._is_transient_http(exc.code):
                    break
            except (URLError, TimeoutError, socket.timeout) as exc:
                last_error = exc

            elapsed = time.monotonic() - start
            if elapsed >= retry_budget_seconds:
                break
            sleep_for = min(5.0, 1.0 + attempt)
            remaining_budget = retry_budget_seconds - elapsed
            sleep_for = min(sleep_for, remaining_budget)
            if sleep_for <= 0:
                break
            self._print_retry_status(
                f"[retry] Megacloud request failed on attempt {attempt}: {last_error}"
            )
            self._wait_with_updates(
                sleep_for,
                elapsed=elapsed,
                budget=retry_budget_seconds,
            )

        raise RuntimeError(f"Megacloud request failed for {url}: {last_error}")

    def _extract_client_key(self, html: str) -> str:
        for pattern in self._KEY_PATTERNS:
            match = pattern.search(html)
            if not match:
                continue
            if len(match.groups()) == 3:
                return "".join(match.groups())
            return match.group(1)
        raise RuntimeError("Could not extract Megacloud client key.")

    def extract(self) -> dict:
        embed_html = self._fetch_text(self.embed_url)
        client_key = self._extract_client_key(embed_html)
        embed_id = self._get_embed_id()

        sources_url = (
            f"{self.base_url}/embed-2/v3/e-1/getSources?"
            f"{urlencode({'id': embed_id, '_k': client_key})}"
        )
        raw = self._fetch_text(sources_url)
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise RuntimeError("Invalid Megacloud getSources response.")

        # This lightweight resolver only supports non-encrypted payloads.
        if data.get("encrypted") is True:
            raise RuntimeError("Megacloud returned encrypted sources; resolver update required.")
        return data

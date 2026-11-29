"""Shared HTTP helpers, config and errors for the social publisher."""
from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass

import requests

log = logging.getLogger("publisher")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class PublishError(Exception):
    """A platform rejected the post or never finished processing it."""


@dataclass
class Config:
    graph_version: str
    meta_token: str | None
    fb_page_id: str | None
    ig_user_id: str | None
    threads_token: str | None
    threads_user_id: str | None
    media_base_url: str
    timezone: str

    @classmethod
    def from_env(cls) -> "Config":
        repo = os.environ.get("GITHUB_REPOSITORY", "Devops-communityy/ai_communityyy-reels")
        sha = os.environ.get("GITHUB_SHA", "main")
        default_base = f"https://raw.githubusercontent.com/{repo}/{sha}/"
        base = os.environ.get("MEDIA_BASE_URL") or default_base
        if not base.endswith("/"):
            base += "/"
        return cls(
            graph_version=os.environ.get("GRAPH_API_VERSION") or "v26.0",
            meta_token=os.environ.get("META_ACCESS_TOKEN") or None,
            fb_page_id=os.environ.get("FB_PAGE_ID") or None,
            ig_user_id=os.environ.get("IG_USER_ID") or None,
            threads_token=os.environ.get("THREADS_ACCESS_TOKEN") or None,
            threads_user_id=os.environ.get("THREADS_USER_ID") or None,
            media_base_url=base,
            timezone=os.environ.get("POST_TIMEZONE") or "Asia/Kolkata",
        )

    def missing_for(self, platform: str) -> list[str]:
        need = {
            "instagram": {"META_ACCESS_TOKEN": self.meta_token, "IG_USER_ID": self.ig_user_id},
            "facebook": {"META_ACCESS_TOKEN": self.meta_token, "FB_PAGE_ID": self.fb_page_id},
            "threads": {"THREADS_ACCESS_TOKEN": self.threads_token, "THREADS_USER_ID": self.threads_user_id},
        }[platform]
        return [k for k, v in need.items() if not v]


def _redact(text: str, secrets: list[str | None]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def api(method: str, url: str, *, token: str | None = None, auth_header: bool = False,
        retries: int = 4, timeout: int = 300, **kwargs) -> dict:
    """Call a Meta/Threads endpoint and return JSON, retrying transient failures.

    Retries only on network errors, 429 and 5xx. Repeating a publish call with
    the same creation/video id is rejected by Meta rather than double-posting.
    """
    if token:
        if auth_header:
            kwargs.setdefault("headers", {})["Authorization"] = f"OAuth {token}"
        else:
            params = dict(kwargs.pop("params", None) or {})
            params["access_token"] = token
            kwargs["params"] = params

    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            r = requests.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as e:
            last_err = _redact(f"{type(e).__name__}: {e}", [token])
        else:
            try:
                body = r.json()
            except ValueError:
                body = {"raw": r.text[:500]}
            if r.ok and not (isinstance(body, dict) and "error" in body):
                return body
            err = body.get("error", body) if isinstance(body, dict) else body
            last_err = _redact(f"HTTP {r.status_code}: {err}", [token])
            transient = r.status_code in RETRYABLE_STATUS or (
                isinstance(err, dict) and (err.get("is_transient") or err.get("code") in (1, 2, 4, 17, 341))
            )
            if not transient:
                raise PublishError(last_err)
        if attempt < retries:
            wait = min(60, 5 * 2 ** (attempt - 1))
            log.warning("  transient error (attempt %d/%d), retrying in %ds: %s", attempt, retries, wait, last_err)
            time.sleep(wait)
    raise PublishError(f"gave up after {retries} attempts: {last_err}")


def poll(fetch, *, done, failed, interval: int = 15, timeout: int = 600, what: str = "processing"):
    """Call fetch() until done(result) is true; raise if failed(result) returns a message."""
    deadline = time.monotonic() + timeout
    while True:
        res = fetch()
        if done(res):
            return res
        msg = failed(res)
        if msg:
            raise PublishError(f"{what} failed: {msg}")
        if time.monotonic() > deadline:
            raise PublishError(f"{what} did not finish within {timeout}s (last: {res})")
        time.sleep(interval)

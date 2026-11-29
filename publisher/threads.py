"""Threads API publishing. Threads fetches media itself, so it needs public URLs."""
from __future__ import annotations

from .common import Config, PublishError, api, log, poll
from .post import Post

TH = "https://graph.threads.net/v1.0"


def _wait(cfg: Config, cid: str) -> None:
    poll(
        lambda: api("GET", f"{TH}/{cid}", token=cfg.threads_token, params={"fields": "status,error_message"}),
        done=lambda r: r.get("status") == "FINISHED",
        failed=lambda r: r.get("error_message") or r.get("status") if r.get("status") in ("ERROR", "EXPIRED") else None,
        interval=15, timeout=600, what="threads media processing",
    )


def _container(cfg: Config, post: Post, path, *, text: str | None, carousel_item: bool) -> str:
    params = {}
    if post.is_video(path):
        params.update(media_type="VIDEO", video_url=post.url(path, cfg.media_base_url))
    else:
        params.update(media_type="IMAGE", image_url=post.url(path, cfg.media_base_url))
    if carousel_item:
        params["is_carousel_item"] = "true"
    elif text:
        params["text"] = text
    return api("POST", f"{TH}/{cfg.threads_user_id}/threads", token=cfg.threads_token, data=params)["id"]


def publish(cfg: Config, post: Post) -> dict:
    text = post.text_for("threads")
    if "threads" not in post.overrides and len(post.caption.strip()) > len(text):
        log.warning("  threads: caption truncated to 500 chars (add a `threads: {text: ...}` override)")

    if post.kind == "carousel":
        children = [_container(cfg, post, m, text=None, carousel_item=True) for m in post.media]
        for c in children:
            _wait(cfg, c)
        cid = api("POST", f"{TH}/{cfg.threads_user_id}/threads", token=cfg.threads_token,
                  data={"media_type": "CAROUSEL", "children": ",".join(children), "text": text})["id"]
    else:
        cid = _container(cfg, post, post.media[0], text=text, carousel_item=False)

    _wait(cfg, cid)
    media_id = api("POST", f"{TH}/{cfg.threads_user_id}/threads_publish", token=cfg.threads_token,
                   data={"creation_id": cid})["id"]
    try:
        link = api("GET", f"{TH}/{media_id}", token=cfg.threads_token,
                   params={"fields": "permalink"}).get("permalink")
    except PublishError:
        link = None
    return {"id": media_id, "url": link}

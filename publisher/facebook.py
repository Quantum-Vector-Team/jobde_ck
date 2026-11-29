"""Facebook Page publishing: Reels API for video, Photos/Feed for images."""
from __future__ import annotations

import json

from .common import Config, PublishError, api, log, poll
from .post import Post


def _graph(cfg: Config) -> str:
    return f"https://graph.facebook.com/{cfg.graph_version}"


_page_token: str | None = None


def page_token(cfg: Config) -> str:
    """Posting as the Page needs a Page token; derive it from the System User token.

    A Page token derived from a non-expiring System User token also never expires.
    If META_ACCESS_TOKEN is already a Page token, the lookup fails and we use it as is.
    """
    global _page_token
    if _page_token is None:
        try:
            res = api("GET", f"{_graph(cfg)}/{cfg.fb_page_id}", token=cfg.meta_token,
                      params={"fields": "access_token"}, retries=2)
            _page_token = res.get("access_token") or cfg.meta_token
        except PublishError:
            _page_token = cfg.meta_token
    return _page_token


def _reel(cfg: Config, post: Post, text: str) -> dict:
    g, page, tok = _graph(cfg), cfg.fb_page_id, page_token(cfg)
    start = api("POST", f"{g}/{page}/video_reels", token=tok, data={"upload_phase": "start"})
    video_id, upload_url = start["video_id"], start["upload_url"]

    data = post.media[0].read_bytes()
    api("POST", upload_url, token=tok, auth_header=True,
        headers={"offset": "0", "file_size": str(len(data))}, data=data, timeout=900)

    api("POST", f"{g}/{page}/video_reels", token=tok,
        params={"upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED", "description": text})

    def status():
        return api("GET", f"{g}/{video_id}", token=tok, params={"fields": "status"}).get("status", {})

    poll(
        status,
        done=lambda s: s.get("video_status") == "ready"
        or (s.get("publishing_phase") or {}).get("status") == "complete",
        failed=lambda s: json.dumps(s) if s.get("video_status") == "error" else None,
        interval=15, timeout=900, what="facebook reel processing",
    )
    return {"id": video_id, "url": f"https://www.facebook.com/reel/{video_id}"}


def _photo_upload(cfg: Config, path, *, published: bool, text: str | None = None) -> dict:
    data = {"published": "true" if published else "false"}
    if text:
        data["message"] = text
    with open(path, "rb") as fh:
        return api("POST", f"{_graph(cfg)}/{cfg.fb_page_id}/photos", token=page_token(cfg),
                   data=data, files={"source": (path.name, fh)})


def publish(cfg: Config, post: Post) -> dict:
    text = post.text_for("facebook")
    if post.kind == "reel":
        return _reel(cfg, post, text)
    if post.kind == "image":
        res = _photo_upload(cfg, post.media[0], published=True, text=text)
        pid = res.get("post_id") or res["id"]
        return {"id": pid, "url": f"https://www.facebook.com/{pid}"}

    # Carousel -> multi-photo feed post (videos in a FB multi-photo post aren't supported)
    ids = []
    for m in post.media:
        if post.is_video(m):
            log.warning("  facebook: skipping video %s in multi-photo post", m)
            continue
        ids.append(_photo_upload(cfg, m, published=False)["id"])
    data = {"message": text}
    for i, fbid in enumerate(ids):
        data[f"attached_media[{i}]"] = json.dumps({"media_fbid": fbid})
    pid = api("POST", f"{_graph(cfg)}/{cfg.fb_page_id}/feed", token=page_token(cfg), data=data)["id"]
    return {"id": pid, "url": f"https://www.facebook.com/{pid}"}


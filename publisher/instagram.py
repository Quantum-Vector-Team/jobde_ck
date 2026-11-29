"""Instagram Graph API content publishing (Business/Creator account linked to a FB Page)."""
from __future__ import annotations

import json
from pathlib import Path

from .common import Config, PublishError, api, log, poll
from .post import Post


def _graph(cfg: Config) -> str:
    return f"https://graph.facebook.com/{cfg.graph_version}"


def _upload_video(cfg: Config, container_id: str, path: Path) -> None:
    """Resumable upload: send the file bytes from the runner (no public URL needed)."""
    data = path.read_bytes()
    api("POST", f"https://rupload.facebook.com/ig-api-upload/{cfg.graph_version}/{container_id}",
        token=cfg.meta_token, auth_header=True,
        headers={"offset": "0", "file_size": str(len(data))}, data=data, timeout=900)


def _wait(cfg: Config, container_id: str) -> None:
    poll(
        lambda: api("GET", f"{_graph(cfg)}/{container_id}", token=cfg.meta_token,
                    params={"fields": "status_code,status"}),
        done=lambda r: r.get("status_code") == "FINISHED",
        failed=lambda r: r.get("status") if r.get("status_code") in ("ERROR", "EXPIRED") else None,
        interval=10, timeout=900, what="instagram media processing",
    )


def _video_container(cfg: Config, post: Post, path: Path, *, caption: str | None, carousel_item: bool) -> str:
    params = {"media_type": "VIDEO" if carousel_item else "REELS", "upload_type": "resumable"}
    if carousel_item:
        params["is_carousel_item"] = "true"
    else:
        params["caption"] = caption or ""
        params["share_to_feed"] = "true" if post.opt("instagram", "share_to_feed", True) else "false"
        if post.cover:
            params["cover_url"] = post.url(post.cover, cfg.media_base_url)
        elif post.opt("instagram", "thumb_offset_ms") is not None:
            params["thumb_offset"] = str(post.opt("instagram", "thumb_offset_ms"))
    if carousel_item:
        cid = api("POST", f"{_graph(cfg)}/{cfg.ig_user_id}/media", token=cfg.meta_token, data=params)["id"]
    else:
        cid = _create(cfg, post, params)
    _upload_video(cfg, cid, path)
    return cid


def _image_container(cfg: Config, post: Post, path: Path, *, caption: str | None, carousel_item: bool) -> str:
    params = {"image_url": post.url(path, cfg.media_base_url)}
    if carousel_item:
        params["is_carousel_item"] = "true"
    else:
        params["caption"] = caption or ""
        return _create(cfg, post, params)
    return api("POST", f"{_graph(cfg)}/{cfg.ig_user_id}/media", token=cfg.meta_token, data=params)["id"]


def _create(cfg: Config, post: Post, params: dict) -> str:
    """Create a top-level container, inviting collaborators if set.

    If Instagram rejects the collaborator invite (e.g. the account doesn't
    allow invites), retry once without it so the post still goes out.
    """
    collab = post.opt("instagram", "collaborators") or []
    url = f"{_graph(cfg)}/{cfg.ig_user_id}/media"
    if collab:
        try:
            return api("POST", url, token=cfg.meta_token, data={**params, "collaborators": json.dumps(collab)})["id"]
        except PublishError as e:
            log.warning("  instagram: collaborator invite rejected (%s); posting without it", e)
    return api("POST", url, token=cfg.meta_token, data=params)["id"]


def publish(cfg: Config, post: Post) -> dict:
    caption = post.text_for("instagram")
    if post.kind == "carousel":
        children = []
        for m in post.media:
            make = _video_container if post.is_video(m) else _image_container
            children.append(make(cfg, post, m, caption=None, carousel_item=True))
        for c in children:
            _wait(cfg, c)
        log.info("  instagram: %d carousel items ready", len(children))
        cid = _create(cfg, post, {"media_type": "CAROUSEL", "children": ",".join(children), "caption": caption})
    elif post.kind == "reel":
        cid = _video_container(cfg, post, post.media[0], caption=caption, carousel_item=False)
    else:
        cid = _image_container(cfg, post, post.media[0], caption=caption, carousel_item=False)

    _wait(cfg, cid)
    media_id = api("POST", f"{_graph(cfg)}/{cfg.ig_user_id}/media_publish", token=cfg.meta_token,
                   data={"creation_id": cid})["id"]
    try:
        link = api("GET", f"{_graph(cfg)}/{media_id}", token=cfg.meta_token,
                   params={"fields": "permalink"}).get("permalink")
    except PublishError:
        link = None
    return {"id": media_id, "url": link}

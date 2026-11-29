"""Post spec: loading, validation and per-platform captions."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import yaml

PLATFORMS = ("instagram", "facebook", "threads")
VIDEO_EXT = {".mp4", ".mov"}
IMAGE_EXT = {".jpg", ".jpeg", ".png"}

IG_CAPTION_MAX = 2200
IG_HASHTAG_MAX = 30
THREADS_TEXT_MAX = 500
CAROUSEL_MAX = 10  # Instagram API limit; Threads allows 20


@dataclass
class Post:
    id: str                    # e.g. "reels/2026-12-01_k8s_tip"
    spec_path: Path
    caption: str
    platforms: list[str]
    media: list[Path]          # repo-relative paths
    cover: Path | None
    publish_at: datetime | None
    draft: bool
    overrides: dict = field(default_factory=dict)   # {"threads": {"text": ...}, ...}
    options: dict = field(default_factory=dict)     # {"instagram": {"share_to_feed": True}}
    log: dict | None = None                         # {"file": "posted-jobs.md", "line": "... {instagram_id} ..."}

    @property
    def kind(self) -> str:
        if len(self.media) > 1:
            return "carousel"
        return "reel" if self.media[0].suffix.lower() in VIDEO_EXT else "image"

    @staticmethod
    def is_video(p: Path) -> bool:
        return p.suffix.lower() in VIDEO_EXT

    def text_for(self, platform: str) -> str:
        ov = self.overrides.get(platform, {})
        text = (ov.get("text") or ov.get("caption") or self.caption).strip()
        if platform == "threads" and len(text) > THREADS_TEXT_MAX:
            cut = text[: THREADS_TEXT_MAX - 1].rsplit(" ", 1)[0]
            text = cut.rstrip() + "…"
        return text

    def opt(self, platform: str, key: str, default=None):
        return self.options.get(platform, {}).get(key, default)

    def url(self, p: Path, base: str) -> str:
        return base + quote(p.as_posix())

    def due(self, now: datetime) -> bool:
        return not self.draft and (self.publish_at is None or self.publish_at <= now)


def load_post(spec_path: Path, repo_root: Path, tz: str) -> Post:
    data = yaml.safe_load(spec_path.read_text(encoding="utf-8")) or {}
    rel = spec_path.relative_to(repo_root)
    post_id = rel.with_suffix("").as_posix()
    if post_id.endswith("/post"):
        post_id = post_id[: -len("/post")]

    def resolve(name: str) -> Path:
        p = (spec_path.parent / name).resolve()
        return p.relative_to(repo_root.resolve())

    media_raw = data.get("media")
    if media_raw is None:
        # Sidecar convention: reels/<stem>.yaml next to reels/<stem>.mp4
        found = [spec_path.with_suffix(ext) for ext in (".mp4", ".mov") if spec_path.with_suffix(ext).exists()]
        media_raw = [found[0].name] if found else []
    elif isinstance(media_raw, str):
        media_raw = [media_raw]

    cover_raw = data.get("cover")
    if cover_raw is None and media_raw and Path(media_raw[0]).suffix.lower() in VIDEO_EXT:
        guess = spec_path.parent / (Path(media_raw[0]).stem + ".jpg")
        cover_raw = guess.name if guess.exists() else None

    publish_at = data.get("publish_at")
    if publish_at is not None:
        if not isinstance(publish_at, datetime):
            publish_at = datetime.fromisoformat(str(publish_at))
        if publish_at.tzinfo is None:
            publish_at = publish_at.replace(tzinfo=ZoneInfo(tz))

    overrides = {p: data[p] for p in PLATFORMS if isinstance(data.get(p), dict)}
    return Post(
        id=post_id,
        spec_path=rel,
        caption=str(data.get("caption") or ""),
        platforms=[str(p).lower() for p in (data.get("platforms") or PLATFORMS)],
        media=[resolve(m) for m in media_raw],
        cover=resolve(cover_raw) if cover_raw else None,
        publish_at=publish_at,
        draft=bool(data.get("draft", False)),
        overrides=overrides,
        options=overrides,
        log=data.get("log") if isinstance(data.get("log"), dict) else None,
    )


def validate(post: Post, repo_root: Path) -> list[str]:
    errs: list[str] = []
    unknown = set(post.platforms) - set(PLATFORMS)
    if unknown:
        errs.append(f"unknown platforms {sorted(unknown)} (supported: {', '.join(PLATFORMS)})")
    if not post.media:
        errs.append("no media: set `media:` or put a same-named .mp4 next to the yaml")
    for m in post.media + ([post.cover] if post.cover else []):
        if not (repo_root / m).is_file():
            errs.append(f"file not found: {m}")
        elif m.suffix.lower() not in VIDEO_EXT | IMAGE_EXT:
            errs.append(f"unsupported file type: {m}")
    if len(post.media) > CAROUSEL_MAX:
        errs.append(f"carousel has {len(post.media)} items; max is {CAROUSEL_MAX}")
    if not post.caption.strip():
        errs.append("caption is empty")
    if post.log and not (post.log.get("file") and post.log.get("line")):
        errs.append("log needs both `file` and `line`")
    collab = post.opt("instagram", "collaborators") or []
    if not isinstance(collab, list) or len(collab) > 3:
        errs.append("instagram.collaborators must be a list of up to 3 usernames")
    if "instagram" in post.platforms:
        cap = post.text_for("instagram")
        if len(cap) > IG_CAPTION_MAX:
            errs.append(f"instagram caption is {len(cap)} chars; max {IG_CAPTION_MAX}")
        tags = sum(1 for w in cap.split() if w.startswith("#"))
        if tags > IG_HASHTAG_MAX:
            errs.append(f"instagram caption has {tags} hashtags; max {IG_HASHTAG_MAX}")
        for m in post.media:
            if m.suffix.lower() == ".png":
                errs.append(f"instagram only accepts JPEG images: {m}")
    return errs

"""Publish due posts from this repo to Instagram, Facebook and Threads.

    python -m publisher                 # publish everything that is due
    python -m publisher --dry-run       # validate + show the plan, no API calls
    python -m publisher --only reels/2026-12-01_k8s_tip --platforms threads
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import facebook, instagram, threads
from .common import Config, PublishError, log
from .post import PLATFORMS, Post, load_post, validate

PUBLISHERS = {"instagram": instagram.publish, "facebook": facebook.publish, "threads": threads.publish}
SPEC_DIRS = tuple(d.strip() for d in os.environ.get("SPEC_DIRS", "reels,posts").split(",") if d.strip())
STATE_FILE = Path("state/published.json")
MAX_ATTEMPTS = 3


def discover(root: Path) -> list[Path]:
    specs = []
    for d in SPEC_DIRS:
        base = root / d
        if base.is_dir():
            specs += sorted(p for p in base.rglob("*") if p.suffix in (".yaml", ".yml"))
    return specs


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def write_log(post: Post, pstate: dict, tz: str) -> None:
    """Append the post's log line once, after its first run with at least one success."""
    if not post.log or pstate.get("_logged"):
        return
    done = {p: pstate.get(p, {}).get("id") for p in PLATFORMS}
    if not any(done.values()):
        return
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo(tz))
    line = post.log["line"].replace("{time_ist}", now.strftime("%Y-%m-%d %H:%M IST"))
    for p, mid in done.items():
        line = line.replace("{" + p + "_id}", mid or "failed")
    path = Path(post.log["file"])
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    path.write_text(text + line.rstrip() + "\n", encoding="utf-8")
    pstate["_logged"] = now.isoformat(timespec="seconds")
    log.info("  logged to %s", path)


def summary(lines: list[str]) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a") as fh:
            fh.write("\n".join(lines) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(prog="publisher")
    ap.add_argument("--dry-run", action="store_true", help="validate and print the plan only")
    ap.add_argument("--only", help="post id to publish (e.g. reels/2026-12-01_k8s_tip); ignores publish_at")
    ap.add_argument("--platforms", help="comma-separated subset of platforms")
    ap.add_argument("--validate-all", action="store_true", help="validate every spec, even published/drafts")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    root = Path.cwd()
    cfg = Config.from_env()
    now = datetime.now(timezone.utc)
    only_platforms = set(args.platforms.split(",")) if args.platforms else set(PLATFORMS)
    state = load_state()

    posts: list[Post] = []
    invalid = 0
    for spec in discover(root):
        try:
            post = load_post(spec, root, cfg.timezone)
        except Exception as e:  # bad YAML, bad date, etc.
            log.error("✗ %s: cannot parse: %s", spec, e)
            invalid += 1
            continue
        errs = validate(post, root)
        if errs:
            log.error("✗ %s:\n    - %s", post.id, "\n    - ".join(errs))
            invalid += 1
            continue
        posts.append(post)

    if args.validate_all or (args.dry_run and not args.only):
        log.info("validated %d spec(s), %d invalid", len(posts) + invalid, invalid)

    report = ["## Social publish run", "", "| Post | Platform | Result |", "|---|---|---|"]
    failures = 0
    for post in posts:
        if args.only and post.id != args.only:
            continue
        if not args.only and not post.due(now):
            when = "draft" if post.draft else f"scheduled {post.publish_at.isoformat()}"
            log.info("· %s — %s", post.id, when)
            continue

        pstate = state.setdefault(post.id, {})
        targets = [p for p in post.platforms if p in only_platforms and "id" not in pstate.get(p, {})]
        if not targets:
            continue
        log.info("▶ %s (%s, %d file(s)) → %s", post.id, post.kind, len(post.media), ", ".join(targets))

        for platform in targets:
            ps = pstate.setdefault(platform, {})
            if ps.get("attempts", 0) >= MAX_ATTEMPTS and not args.only:
                log.warning("  %s: skipped after %d failed attempts (run with --only to retry)", platform, ps["attempts"])
                report.append(f"| {post.id} | {platform} | ⏸ gave up: {ps.get('last_error', '')[:120]} |")
                continue
            missing = cfg.missing_for(platform)
            if args.dry_run:
                note = f" (missing secrets: {', '.join(missing)})" if missing else ""
                log.info("  [dry-run] would publish to %s%s", platform, note)
                report.append(f"| {post.id} | {platform} | dry-run{note} |")
                continue
            if missing:
                log.error("  %s: missing secrets %s — skipped", platform, missing)
                report.append(f"| {post.id} | {platform} | ⚠ missing {', '.join(missing)} |")
                failures += 1
                continue
            try:
                res = PUBLISHERS[platform](cfg, post)
            except (PublishError, OSError, KeyError) as e:
                failures += 1
                ps["attempts"] = ps.get("attempts", 0) + 1
                ps["last_error"] = str(e)[:500]
                log.error("  ✗ %s: %s", platform, e)
                report.append(f"| {post.id} | {platform} | ✗ {str(e)[:120]} |")
            else:
                pstate[platform] = {"id": res["id"], "url": res.get("url"),
                                    "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
                log.info("  ✓ %s: %s", platform, res.get("url") or res["id"])
                report.append(f"| {post.id} | {platform} | ✓ {res.get('url') or res['id']} |")
            save_state(state)  # save after every platform so a crash never causes a repost

        if not args.dry_run:
            write_log(post, pstate, cfg.timezone)
        if not pstate:
            state.pop(post.id, None)

    if len(report) > 4:
        summary(report)
    if not args.dry_run:
        save_state({k: v for k, v in state.items() if v})
    return 1 if (failures or invalid) else 0


if __name__ == "__main__":
    sys.exit(main())

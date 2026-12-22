#!/usr/bin/env python3
"""Capture live source-page screenshots for every catalog entry.

Resumes from existing JPEGs and the progress log. Never invents images.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data" / "catalog.json"
SHOT_DIR = ROOT / "media" / "screenshots"
PROGRESS = ROOT / "data" / "screenshot-progress.json"
LOG = ROOT / "data" / "screenshot-progress.log"
MANIFEST = ROOT / "data" / "screenshot-manifest.json"

VIEW_W, VIEW_H = 1440, 900
JPEG_QUALITY = 78
WORKERS = 3

HUB_URLS = {
    "https://anthropic.com/claude-fable-and-mythos-5-2",
    "https://www.anthropic.com/claude-fable-and-mythos-5-2",
    "https://anthropic.com/claude/fable",
    "https://www.anthropic.com/claude/fable",
    "https://claude.dev/blog/which-claude-model-should-you-build-with",
    "https://claude.dev/blog/which-claude-model-should-you-build-with/",
}

SOCIAL_HOSTS = {"x.com", "twitter.com", "mobile.twitter.com", "t.co"}
BLOCK_PHRASES = (
    "you've been blocked by network security",
    "your request has been blocked due to a network policy",
    "whoa there, pardner",
    "enable javascript and cookies to continue",
    "attention required",
    "access denied",
    "sorry, you have been blocked",
    "verify you are human",
    "checking your browser before accessing",
    "unusual traffic from your computer network",
    "this page isn't available",
    "404 not found",
    "video unavailable",
    "this video is unavailable",
    "this video isn't available",
    "internet archive: temporarily offline",
    "请进行安全验证",
    "security verification",
    "登录后查看",
    "请登录后",
)

COOKIE_SELECTORS = [
    "#onetrust-accept-btn-handler",
    "#accept-recommended-btn-handler",
    "button#L2AGLb",
    "button[aria-label='Accept all']",
    "button[aria-label='Accept the use of cookies and other data for the purposes described']",
    "button:has-text('Accept all')",
    "button:has-text('Accept All')",
    "button:has-text('I agree')",
    "button:has-text('Agree')",
    "button:has-text('Got it')",
    "button:has-text('Allow all')",
    "button:has-text('同意')",
    "button:has-text('接受')",
    "button:has-text('我知道了')",
    "button:has-text('全部接受')",
    ".bili-mini-close-icon",
    ".login-panel-popover .close-btn",
    ".bili-mini-mask .close",
    "div.login-scan-box .close",
    "[class*='login'] [class*='close']",
    "[data-testid='xMigrationBottomBar']",
    "button:has-text('Remind Me')",
    ".modal-close",
    "#wm-ipp-close",
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    line = f"{now_iso()} {msg}"
    print(line, flush=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def host_of(url: str) -> str:
    return (urlparse(url).netloc or "").lower().removeprefix("www.")


def is_direct_media(url: str) -> bool:
    path = (urlparse(url).path or "").lower()
    return path.endswith((".mp4", ".webm", ".mov", ".m3u8"))


def is_social(url: str) -> bool:
    return host_of(url) in SOCIAL_HOSTS or host_of(url).endswith(".x.com")


def is_hub(url: str) -> bool:
    raw = (url or "").strip().rstrip("/")
    return raw in {u.rstrip("/") for u in HUB_URLS} or raw.replace("https://www.", "https://") in {
        u.replace("https://www.", "https://").rstrip("/") for u in HUB_URLS
    }


def is_watch_or_demo(url: str) -> bool:
    host = host_of(url)
    path = (urlparse(url).path or "").lower()
    if any(h in host for h in ("youtube.com", "youtu.be", "bilibili.com", "vimeo.com")):
        return True
    if host.endswith((".github.io", ".vercel.app", ".pages.dev", ".itch.io", ".netlify.app")):
        return True
    if any(x in host for x in ("itch.io", "github.com")):
        return True
    if path.endswith((".html", "/")) or path.count("/") >= 1:
        return True
    return False


def candidate_urls(entry: dict) -> list[str]:
    sources = [u.strip() for u in (entry.get("source_urls") or []) if u and u.strip()]
    video = (entry.get("video_url") or "").strip()
    ordered: list[str] = []

    def add(url: str) -> None:
        if url and url not in ordered:
            ordered.append(url)

    first = sources[0] if sources else ""
    # Primary public source first, unless it is only a raw media file.
    if first and not is_direct_media(first):
        add(first)
    # Playable demo / watch page if that is the more concrete source.
    if video and not is_direct_media(video):
        add(video)
    for url in sources[1:]:
        if not is_direct_media(url):
            add(url)
    if first:
        add(first)
    if video:
        add(video)
    # Always try the cited primary page first, then playable demos / other sources.
    ranked: list[str] = []
    if first:
        ranked.append(first)
    for url in ordered:
        if url not in ranked:
            ranked.append(url)
    return ranked


def image_stats(path: Path) -> dict:
    im = Image.open(path).convert("RGB")
    small = im.resize((80, 50))
    px = list(small.getdata())
    n = len(px)
    avg = tuple(sum(c[i] for c in px) / n for i in range(3))
    var = sum((c[0] - avg[0]) ** 2 + (c[1] - avg[1]) ** 2 + (c[2] - avg[2]) ** 2 for c in px) / n
    return {
        "width": im.size[0],
        "height": im.size[1],
        "bytes": path.stat().st_size,
        "avg": [round(x, 1) for x in avg],
        "var": round(var, 1),
    }


def looks_blank(stats: dict) -> bool:
    avg = stats["avg"]
    near_white = all(v > 248 for v in avg)
    near_black = all(v < 12 for v in avg)
    return stats["bytes"] < 12000 or stats["var"] < 90 or ((near_white or near_black) and stats["var"] < 250)


def page_blocked(title: str, text: str, status: int | None) -> str | None:
    blob = f"{title}\n{text}".lower()
    title_l = (title or "").lower()
    # Hard error pages. A 4xx/5xx with a fully rendered source document is kept.
    if status and status >= 400:
        errorish = any(
            mark in title_l or mark in blob[:500]
            for mark in (
                "blocked",
                "security verification",
                "请进行安全验证",
                "temporarily offline",
                "access denied",
                "attention required",
                "not found",
            )
        )
        if errorish or len((text or "").strip()) < 280:
            return f"http-{status}"
    for phrase in BLOCK_PHRASES:
        if phrase in blob:
            return phrase
    if "video unavailable" in title_l or "this video isn't available" in blob:
        return "video-unavailable"
    return None


def dismiss_overlays(page) -> None:
    for sel in COOKIE_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible(timeout=400):
                loc.click(timeout=800)
                page.wait_for_timeout(250)
        except Exception:
            continue
    try:
        page.keyboard.press("Escape")
    except Exception:
        pass


def wait_for_source(page, url: str) -> None:
    host = host_of(url)
    try:
        if "youtube.com" in host or host == "youtu.be":
            page.wait_for_selector("h1, #movie_player, ytd-watch-metadata", timeout=18000)
            page.wait_for_timeout(1800)
        elif "bilibili.com" in host:
            page.wait_for_selector("h1, .video-title, .bpx-player-video-wrap", timeout=18000)
            page.wait_for_timeout(2200)
        elif host in SOCIAL_HOSTS:
            page.wait_for_selector("article, [data-testid='tweet'], [data-testid='primaryColumn']", timeout=20000)
            page.wait_for_timeout(2200)
        elif "github.com" in host:
            page.wait_for_selector("main, #repository-container-header, article", timeout=15000)
            page.wait_for_timeout(800)
        else:
            page.wait_for_timeout(1600)
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
    except Exception:
        page.wait_for_timeout(2000)


def crop_hero(src: Path, dest: Path) -> None:
    im = Image.open(src).convert("RGB")
    w, h = im.size
    target_ratio = 16 / 10
    if w / h > target_ratio:
        new_w = int(h * target_ratio)
        left = max(0, (w - new_w) // 2)
        im = im.crop((left, 0, left + new_w, h))
    elif w / h < target_ratio:
        new_h = int(w / target_ratio)
        im = im.crop((0, 0, w, min(h, new_h)))
    im = im.resize((1280, 800), Image.Resampling.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "JPEG", quality=JPEG_QUALITY, optimize=True)


def capture_one(page, url: str, dest: Path) -> dict:
    started = time.time()
    resp = None
    last_nav_error = None
    for wait_until in ("domcontentloaded", "commit", "load"):
        try:
            resp = page.goto(url, wait_until=wait_until, timeout=35000)
            last_nav_error = None
            break
        except Exception as exc:
            last_nav_error = exc
            msg = str(exc)
            if "ERR_ABORTED" not in msg and "Timeout" not in type(exc).__name__ and "Timeout" not in msg:
                raise
            try:
                page.wait_for_timeout(800)
            except Exception:
                pass
    if last_nav_error and resp is None:
        # A late navigation can still leave a usable document.
        try:
            page.wait_for_load_state("domcontentloaded", timeout=8000)
        except Exception:
            raise last_nav_error
    status = resp.status if resp else None
    dismiss_overlays(page)
    wait_for_source(page, url)
    dismiss_overlays(page)
    title = ""
    text = ""
    try:
        title = page.title() or ""
    except Exception:
        pass
    try:
        text = page.inner_text("body") or ""
    except Exception:
        text = ""
    blocked = page_blocked(title, text[:4000], status)
    tmp = dest.with_suffix(".raw.jpg")
    page.screenshot(path=str(tmp), type="jpeg", quality=82, full_page=False)
    crop_hero(tmp, dest)
    tmp.unlink(missing_ok=True)
    stats = image_stats(dest)
    reason = None
    if blocked:
        reason = f"blocked:{blocked}"
    elif looks_blank(stats):
        reason = "blank-or-unrendered"
    elif host_of(url) in SOCIAL_HOSTS and len(text.strip()) < 80:
        reason = "social-page-unrendered"
    ok = reason is None
    if not ok and dest.exists():
        dest.unlink()
    return {
        "ok": ok,
        "url": url,
        "final_url": page.url,
        "status": status,
        "title": title[:180],
        "reason": reason,
        "stats": stats,
        "elapsed_ms": int((time.time() - started) * 1000),
        "text_len": len(text),
    }


def load_progress() -> dict:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text(encoding="utf-8"))
    return {"started_at": now_iso(), "entries": {}}


def save_progress(progress: dict) -> None:
    progress["updated_at"] = now_iso()
    tmp = PROGRESS.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(PROGRESS)


def write_manifest(progress: dict, catalog: dict) -> dict:
    entries = []
    ok = fail = 0
    by_slug = progress.get("entries") or {}
    for item in catalog["entries"]:
        rec = by_slug.get(item["slug"]) or {
            "slug": item["slug"],
            "status": "pending",
            "screenshot": None,
            "capture_url": None,
            "reason": "not-attempted",
        }
        if rec.get("status") == "ok":
            ok += 1
        elif rec.get("status") == "failed":
            fail += 1
        entries.append(rec)
    manifest = {
        "updated_at": now_iso(),
        "count": len(catalog["entries"]),
        "ok": ok,
        "failed": fail,
        "pending": len(catalog["entries"]) - ok - fail,
        "entries": entries,
    }
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def worker_run(jobs: list[dict]) -> list[dict]:
    from playwright.sync_api import sync_playwright

    results = []
    url_cache: dict[str, dict] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chrome")
        context = browser.new_context(
            viewport={"width": VIEW_W, "height": VIEW_H},
            locale="zh-CN",
            color_scheme="light",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.set_default_timeout(20000)
        for job in jobs:
            slug = job["slug"]
            dest = SHOT_DIR / f"{slug}.jpg"
            rec = {
                "slug": slug,
                "title": job["title"],
                "status": "failed",
                "screenshot": None,
                "capture_url": None,
                "attempts": [],
                "reason": "no-url",
                "captured_at": now_iso(),
            }
            last_error = None
            for url in job["urls"]:
                cached = url_cache.get(url)
                if cached and cached.get("ok") and Path(cached["path"]).exists():
                    dest.write_bytes(Path(cached["path"]).read_bytes())
                    rec.update(
                        {
                            "status": "ok",
                            "screenshot": f"media/screenshots/{slug}.jpg",
                            "capture_url": url,
                            "final_url": cached.get("final_url"),
                            "reason": None,
                            "shared_from_url_cache": True,
                            "stats": cached.get("stats"),
                        }
                    )
                    rec["attempts"].append({"url": url, "ok": True, "cached": True})
                    last_error = None
                    break
                try:
                    result = capture_one(page, url, dest)
                    rec["attempts"].append(
                        {
                            "url": url,
                            "ok": result["ok"],
                            "reason": result.get("reason"),
                            "status": result.get("status"),
                            "title": result.get("title"),
                        }
                    )
                    if result["ok"]:
                        rec.update(
                            {
                                "status": "ok",
                                "screenshot": f"media/screenshots/{slug}.jpg",
                                "capture_url": url,
                                "final_url": result.get("final_url"),
                                "reason": None,
                                "stats": result.get("stats"),
                                "page_title": result.get("title"),
                            }
                        )
                        url_cache[url] = {
                            "ok": True,
                            "path": str(dest),
                            "final_url": result.get("final_url"),
                            "stats": result.get("stats"),
                        }
                        last_error = None
                        break
                    last_error = result.get("reason") or "capture-rejected"
                except Exception as exc:
                    last_error = f"{type(exc).__name__}: {exc}"[:240]
                    rec["attempts"].append({"url": url, "ok": False, "reason": last_error})
                    try:
                        page.close()
                    except Exception:
                        pass
                    page = context.new_page()
                    page.set_default_timeout(20000)
            if rec["status"] != "ok":
                rec["reason"] = last_error or rec["reason"]
                rec["status"] = "failed"
            results.append(rec)
        browser.close()
    return results


def chunk_jobs(jobs: list[dict], n: int) -> list[list[dict]]:
    buckets = [[] for _ in range(n)]
    for i, job in enumerate(jobs):
        buckets[i % n].append(job)
    return [b for b in buckets if b]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--workers", type=int, default=WORKERS)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--only-slug", default="")
    args = parser.parse_args()

    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    progress = load_progress()
    progress.setdefault("entries", {})

    jobs = []
    for entry in catalog["entries"]:
        slug = entry["slug"]
        if args.only_slug and slug != args.only_slug:
            continue
        dest = SHOT_DIR / f"{slug}.jpg"
        prev = progress["entries"].get(slug) or {}
        if dest.exists() and dest.stat().st_size > 12000 and prev.get("status") == "ok":
            continue
        if dest.exists() and dest.stat().st_size > 12000 and not prev:
            stats = image_stats(dest)
            if not looks_blank(stats):
                progress["entries"][slug] = {
                    "slug": slug,
                    "title": entry["title"],
                    "status": "ok",
                    "screenshot": f"media/screenshots/{slug}.jpg",
                    "capture_url": (entry.get("source_urls") or [None])[0],
                    "reason": None,
                    "resumed_from_file": True,
                    "stats": stats,
                }
                continue
        if prev.get("status") == "failed" and not args.retry_failed:
            continue
        jobs.append(
            {
                "slug": slug,
                "title": entry["title"],
                "urls": candidate_urls(entry),
            }
        )
    if args.limit:
        jobs = jobs[: args.limit]

    log(f"queue {len(jobs)} jobs, workers={args.workers}, existing_ok={sum(1 for v in progress['entries'].values() if v.get('status')=='ok')}")
    save_progress(progress)
    write_manifest(progress, catalog)

    if not jobs:
        manifest = write_manifest(progress, catalog)
        log(f"nothing to do ok={manifest['ok']} failed={manifest['failed']} pending={manifest['pending']}")
        return 0

    workers = max(1, min(args.workers, len(jobs)))
    done = 0
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(worker_run, chunk) for chunk in chunk_jobs(jobs, workers)]
        for fut in as_completed(futures):
            try:
                batch = fut.result()
            except Exception:
                log("worker crashed:\n" + traceback.format_exc())
                continue
            for rec in batch:
                progress["entries"][rec["slug"]] = rec
                done += 1
                status = rec["status"]
                log(f"[{done}/{len(jobs)}] {status} {rec['slug'][:70]} {rec.get('capture_url') or rec.get('reason')}")
            save_progress(progress)
            write_manifest(progress, catalog)

    # Mark remaining catalog entries that were never queued.
    for entry in catalog["entries"]:
        slug = entry["slug"]
        if slug not in progress["entries"]:
            dest = SHOT_DIR / f"{slug}.jpg"
            if dest.exists() and dest.stat().st_size > 12000:
                progress["entries"][slug] = {
                    "slug": slug,
                    "title": entry["title"],
                    "status": "ok",
                    "screenshot": f"media/screenshots/{slug}.jpg",
                    "reason": None,
                    "resumed_from_file": True,
                }
            else:
                progress["entries"][slug] = {
                    "slug": slug,
                    "title": entry["title"],
                    "status": "pending",
                    "reason": "not-attempted",
                }
    save_progress(progress)
    manifest = write_manifest(progress, catalog)
    log(f"done ok={manifest['ok']} failed={manifest['failed']} pending={manifest['pending']}")
    return 0 if manifest["pending"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

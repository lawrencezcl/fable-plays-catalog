#!/usr/bin/env python3
"""Recapture a small set of weak source screenshots. Never invents images."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
HD = ROOT / "media" / "hd"
SHOTS = ROOT / "media" / "screenshots"
LOG = ROOT / "data" / "screenshot-progress.log"
OUT = ROOT / "data" / "quality-recapture.json"

JOBS = [
    {
        "slug": "the-ninth-wave-bce3e106",
        "url": "https://untoggle.itch.io/the-ninth-wave",
        "wait": "text=BEGIN THE NIGHT",
        "extra_ms": 2500,
    },
    {
        "slug": "i-asked-fable-5-2-to-mash-up-balatro-and-diablo-ii-things-got-out-of-hand-aad88015",
        "url": "https://darkpattern.diamonddoge.org/",
        "wait": "canvas, body",
        "extra_ms": 6000,
    },
    {
        "slug": "claude-fable-5-2-解决黑洞物理中的两个开放问题-48ee3a52",
        "url": "https://www.anthropic.com/research/claude-black-hole-physics",
        "wait": "h1",
        "extra_ms": 1500,
        "scroll_top": True,
    },
    {
        "slug": "show-hn-fable-5-2-made-a-fun-claude-castaway-clone-1460e3ee",
        "url": "https://news.ycombinator.com/item?id=50432836",
        "wait": ".titleline, .athing",
        "extra_ms": 1200,
    },
    {
        "slug": "fable-5-2-beat-every-other-model-in-a-cs-1-6-bot-tournament-argon-s-2nd-76f40bf1",
        "url": "https://news.ycombinator.com/item?id=50588236",
        "wait": ".titleline, .athing",
        "extra_ms": 1200,
    },
    {
        "slug": "pixel-metroidvania-using-fable-5-2-and-fal-mcp-in-a-day-ed19436e",
        "url": "https://news.ycombinator.com/item?id=50866598",
        "wait": ".titleline, .athing",
        "extra_ms": 1200,
    },
    {
        "slug": "来玩啊-fable-5-2-手搓的绝地求生已上传-c3fce258",
        "url": "https://www.bilibili.com/video/BV17BWB6NEzG",
        "wait": "h1, .video-title",
        "extra_ms": 2500,
        "bili": True,
    },
    {
        "slug": "千万别急着用-fable-5-2-做动画-79b1899b",
        "url": "https://www.bilibili.com/video/BV1VoW96TE25",
        "wait": "h1, .video-title",
        "extra_ms": 2500,
        "bili": True,
    },
    {
        "slug": "让-fable-5-2-做命运石之门-aa54e12e",
        "url": "https://www.bilibili.com/video/BV1dYW16DEyd",
        "wait": "h1, .video-title",
        "extra_ms": 2500,
        "bili": True,
    },
    {
        "slug": "fable-5-2-测评报告-究竟有多能打-88605fcd",
        "url": "https://www.bilibili.com/video/BV1Q5WM6MEtD",
        "wait": "h1, .video-title",
        "extra_ms": 2500,
        "bili": True,
    },
    {
        "slug": "fable-5-2-人类画了六千多年鹈鹕-fa693a80",
        "url": "https://www.bilibili.com/video/BV1GBs46bEiy",
        "wait": "h1, .video-title",
        "extra_ms": 2500,
        "bili": True,
    },
    {
        "slug": "花了-1-千多-横测完世界-3-大顶级模型-41235a91",
        "url": "https://blog.csdn.net/m0_55861832/article/details/171217474",
        "wait": "h1, article, .blog-content-box",
        "extra_ms": 2000,
        "csdn": True,
    },
]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str) -> None:
    line = f"{now_iso()} {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def dismiss(page, bili: bool = False) -> None:
    selectors = [
        "#onetrust-accept-btn-handler",
        "button:has-text('Accept all')",
        "button:has-text('Accept All')",
        "button:has-text('Got it')",
        ".bili-mini-close-icon",
        ".login-panel-popover .close-btn",
        "[class*='login'] [class*='close']",
        "button:has-text('Remind Me')",
        "#wm-ipp-close",
    ]
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible(timeout=300):
                loc.click(timeout=700)
                page.wait_for_timeout(200)
        except Exception:
            continue
    if bili:
        for sel in (
            ".bili-mini-close-icon",
            ".login-panel-popover .close-btn",
            "div.bili-mini-mask",
        ):
            try:
                page.locator(sel).first.click(timeout=600)
            except Exception:
                pass
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass
        page.wait_for_timeout(400)


def looks_blocked(title: str, text: str) -> str | None:
    blob = f"{title}\n{text}".lower()
    for phrase in (
        "请进行安全验证",
        "security verification",
        "has not archived that url",
        "wayback machine has not archived",
    ):
        if phrase in blob:
            return phrase
    return None


def save_jpeg(page, dest: Path, size: tuple[int, int] | None = None) -> None:
    tmp = dest.with_suffix(".raw.jpg")
    page.screenshot(path=str(tmp), type="jpeg", quality=84, full_page=False)
    im = Image.open(tmp).convert("RGB")
    if size:
        im = im.resize(size, Image.Resampling.LANCZOS)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "JPEG", quality=82, optimize=True)
    tmp.unlink(missing_ok=True)


def capture(page, job: dict) -> dict:
    url = job["url"]
    page.goto(url, wait_until="domcontentloaded", timeout=40000)
    dismiss(page, bili=bool(job.get("bili")))
    try:
        page.wait_for_selector(job["wait"], timeout=16000)
    except Exception:
        pass
    page.wait_for_timeout(int(job.get("extra_ms") or 1500))
    dismiss(page, bili=bool(job.get("bili")))
    if job.get("scroll_top"):
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(400)
    title = page.title() or ""
    try:
        text = page.inner_text("body") or ""
    except Exception:
        text = ""
    blocked = looks_blocked(title, text[:5000])
    if blocked:
        return {"ok": False, "reason": f"blocked:{blocked}", "title": title, "url": page.url}
    hd_path = HD / f"{job['slug']}.jpg"
    shot_path = SHOTS / f"{job['slug']}.jpg"
    save_jpeg(page, hd_path)
    # Keep the standard viewport fallback in sync when the new capture is usable.
    save_jpeg(page, shot_path, (1280, 800))
    return {
        "ok": True,
        "title": title[:180],
        "url": page.url,
        "hd_bytes": hd_path.stat().st_size,
        "shot_bytes": shot_path.stat().st_size,
        "text_len": len(text),
    }


def main() -> None:
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, channel="chrome")
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN",
            color_scheme="light",
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
        )
        page = context.new_page()
        page.set_default_timeout(20000)
        for job in JOBS:
            started = time.time()
            try:
                rec = capture(page, job)
            except Exception as exc:
                rec = {"ok": False, "reason": f"{type(exc).__name__}: {exc}", "url": job["url"]}
            rec.update({"slug": job["slug"], "elapsed_ms": int((time.time() - started) * 1000)})
            results.append(rec)
            status = "ok" if rec.get("ok") else "failed"
            log(f"quality-recapture {status} {job['slug']} {rec.get('url') or job['url']} {rec.get('reason') or rec.get('title')}")
        browser.close()
    OUT.write_text(json.dumps({"updated_at": now_iso(), "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
    ok = sum(1 for item in results if item.get("ok"))
    log(f"quality-recapture done ok={ok} failed={len(results) - ok}")


if __name__ == "__main__":
    main()

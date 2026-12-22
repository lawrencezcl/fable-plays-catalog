#!/usr/bin/env python3
"""Build the Fable 玩法录 knowledge site from catalog.json, details, and media."""

from __future__ import annotations

import html
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DIST = ROOT / "dist"
WEB = ROOT / "web"
CATALOG = DATA / "catalog.json"
DETAILS = DATA / "details"
HD = ROOT / "media" / "hd"
SHOTS = ROOT / "media" / "screenshots"
MANIFEST = DATA / "screenshot-manifest.json"

CATEGORIES = [
    ("game", "游戏"),
    ("mini-game", "小游戏"),
    ("video", "视频"),
    ("app", "应用"),
    ("coding", "编程"),
    ("research", "研究"),
    ("workflow", "工作流"),
    ("other", "其他"),
]
CAT_LABEL = dict(CATEGORIES)

SECTIONS = [
    ("overview", "概述"),
    ("background", "背景"),
    ("what_was_built", "做了什么"),
    ("tools_and_models", "工具与模型"),
    ("process_steps", "过程拆解"),
    ("prompt_or_method_notes", "方法说明"),
    ("result", "结果"),
    ("limitations", "限制"),
    ("how_to_try", "如何试用"),
    ("who_its_for", "适合谁"),
    ("sources", "来源"),
]


def e(text) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def article_href(slug: str) -> str:
    return f"/e/{quote(slug)}.html"


def media_href(kind: str, slug: str, ext: str) -> str:
    return f"/{kind}/{quote(slug)}{ext}"


def youtube_id(url: str | None) -> str | None:
    if not url:
        return None
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def load_catalog() -> list[dict]:
    data = load_json(CATALOG)
    entries = data.get("entries") or []
    if len(entries) != data.get("count", len(entries)):
        raise SystemExit("catalog.json count does not match entries")
    return entries


def load_manifest() -> dict[str, dict]:
    if not MANIFEST.exists():
        return {}
    data = load_json(MANIFEST)
    return {item["slug"]: item for item in data.get("entries") or [] if item.get("slug")}


def load_detail(slug: str) -> dict | None:
    path = DETAILS / f"{slug}.json"
    if not path.exists():
        return None
    try:
        data = load_json(path)
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def find_image(folder: Path, slug: str) -> Path | None:
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        path = folder / f"{slug}{ext}"
        if path.exists() and path.stat().st_size > 8000:
            return path
    return None


def image_size(path: Path) -> tuple[int, int] | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
            height = int.from_bytes(data[i + 5 : i + 7], "big")
            width = int.from_bytes(data[i + 7 : i + 9], "big")
            return width, height
        if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        if i + 4 > len(data):
            break
        seglen = int.from_bytes(data[i + 2 : i + 4], "big")
        if seglen < 2:
            break
        i += 2 + seglen
    return None


def is_hero_capture(path: Path) -> bool:
    size = image_size(path)
    if not size:
        return True
    width, height = size
    return width > 0 and height <= width * 1.35


def image_variance(path: Path) -> float:
    try:
        from PIL import Image, ImageStat

        with Image.open(path) as im:
            gray = im.convert("L").resize((96, 60))
            return float(ImageStat.Stat(gray).var[0])
    except Exception:
        return 0.0


def white_ratio(path: Path) -> float:
    try:
        from PIL import Image

        with Image.open(path) as im:
            small = im.convert("RGB").resize((80, 50))
            pixels = list(small.getdata())
            white = sum(1 for pixel in pixels if pixel[0] > 245 and pixel[1] > 245 and pixel[2] > 245)
            return white / max(len(pixels), 1)
    except Exception:
        return 0.0


def center_white_ratio(path: Path) -> float:
    try:
        from PIL import Image

        with Image.open(path) as im:
            rgb = im.convert("RGB")
            width, height = rgb.size
            box = rgb.crop((int(width * 0.30), int(height * 0.25), int(width * 0.70), int(height * 0.75)))
            small = box.resize((50, 36))
            pixels = list(small.getdata())
            white = sum(1 for pixel in pixels if pixel[0] > 235 and pixel[1] > 235 and pixel[2] > 235)
            return white / max(len(pixels), 1)
    except Exception:
        return 0.0


def hd_is_weaker_than_shot(hd: Path, shot: Path | None) -> bool:
    if not shot:
        return False
    hd_var = image_variance(hd)
    shot_var = image_variance(shot)
    if hd_var < 20 and shot_var > 200:
        return True
    if hd.stat().st_size < 25000 and shot.stat().st_size > 60000:
        return True
    if white_ratio(hd) > 0.8 and shot.stat().st_size > hd.stat().st_size * 1.4:
        return True
    if white_ratio(hd) > 0.82 and white_ratio(shot) + 0.08 < white_ratio(hd) and shot_var >= hd_var:
        return True
    if center_white_ratio(hd) > 0.52 and center_white_ratio(shot) < 0.28:
        return True
    size = image_size(hd)
    if size and size[1] > size[0] and shot_var > hd_var * 1.15:
        return True
    return False


def image_info(entry: dict, manifest: dict[str, dict]) -> dict:
    slug = entry["slug"]
    rec = manifest.get(slug) or {}
    source = (entry.get("source_urls") or [""])[0]
    hd = find_image(HD, slug)
    shot = find_image(SHOTS, slug)
    if hd and is_hero_capture(hd) and not hd_is_weaker_than_shot(hd, shot):
        return {
            "kind": "hd",
            "path": hd,
            "src": media_href("hd", slug, hd.suffix.lower()),
            "alt": f"{entry['title']} 的高清来源页截图",
            "caption": f"高清来源页截图：{rec.get('capture_url') or source}",
            "note": "",
        }
    if shot:
        return {
            "kind": "screenshot",
            "path": shot,
            "src": media_href("screenshots", slug, shot.suffix.lower()),
            "alt": f"{entry['title']} 的来源页截图",
            "caption": f"来源页截图：{rec.get('capture_url') or source}",
            "note": "",
        }
    if hd:
        return {
            "kind": "hd",
            "path": hd,
            "src": media_href("hd", slug, hd.suffix.lower()),
            "alt": f"{entry['title']} 的高清来源页截图",
            "caption": f"高清来源页截图：{rec.get('capture_url') or source}",
            "note": "",
        }
    reason = rec.get("reason") or "尚未取得来源页截图"
    return {
        "kind": "missing",
        "path": None,
        "src": "",
        "alt": f"{entry['title']} 的来源截图缺失说明",
        "caption": f"来源页截图缺失：{reason}。请打开来源链接核对原页。",
        "note": reason,
        "reason": reason,
    }


def first_text(*values) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list) and value:
            bits = []
            for item in value:
                if isinstance(item, str) and item.strip():
                    bits.append(item.strip())
                elif isinstance(item, dict):
                    bits.append(
                        str(
                            item.get("text")
                            or item.get("detail")
                            or item.get("title")
                            or item.get("step")
                            or ""
                        ).strip()
                    )
            joined = " ".join(bit for bit in bits if bit)
            if joined:
                return joined
    return ""


def as_paragraphs(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        return parts or [text]
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                title = first_text(item.get("title"), item.get("step"), item.get("name"))
                body = first_text(item.get("detail"), item.get("text"), item.get("note"), item.get("body"))
                if title and body:
                    out.append(f"{title}：{body}")
                elif title or body:
                    out.append(title or body)
        return out
    return [str(value)]


def render_rich(value, ordered: bool = False) -> str:
    if value is None or value == "" or value == []:
        return ""
    if isinstance(value, list):
        items = as_paragraphs(value)
        if not items:
            return ""
        tag = "ol" if ordered or len(items) > 1 else "ul"
        cls = "steps" if ordered else "plain-list"
        body = "".join(f"<li>{e(item)}</li>" for item in items)
        return f'<{tag} class="{cls}">{body}</{tag}>'
    paras = as_paragraphs(value)
    return "".join(f"<p>{e(p).replace(chr(10), '<br>')}</p>" for p in paras)


def source_url(item) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(item.get("url") or item.get("href") or "").strip()
    return ""


def normalize_sources(entry: dict, detail: dict | None = None) -> list[str]:
    urls: list[str] = []
    raw = list(entry.get("source_urls") or [])
    if detail:
        extra = detail.get("sources") or []
        if isinstance(extra, str):
            extra = [extra]
        raw.extend(extra)
    for item in raw:
        url = source_url(item)
        if url and url not in urls:
            urls.append(url)
    return urls


def pending_sections(entry: dict) -> dict:
    basis = {
        "source": "本条评价依据公开来源文字，不是本站上手实测。",
        "writeup": "本条评价依据公开来源文字，不是本站上手实测。",
        "opened-demo": "本条评价依据已打开的公开演示页，不是本站上手实测。",
    }.get(entry.get("evaluation_basis") or "", "本条评价依据公开来源文字，不是本站上手实测。")
    sources = normalize_sources(entry)
    return {
        "dek": entry.get("summary") or "",
        "overview": entry.get("summary") or "",
        "background": entry.get("why") or "",
        "what_was_built": entry.get("how") or entry.get("summary") or "",
        "tools_and_models": "",
        "process_steps": entry.get("how") or "",
        "prompt_or_method_notes": entry.get("how") or "",
        "result": entry.get("evaluation") or "",
        "limitations": "\n\n".join(x for x in [entry.get("evaluation") or "", basis] if x),
        "how_to_try": "请打开下方来源链接，按原页说明核对或试用。目录条目目前没有单独整理试用步骤。",
        "who_its_for": "",
        "sources": sources,
        "source_notes": "",
        "unknowns": [],
        "detail_level": "",
        "pending": True,
    }


def detail_sections(entry: dict, detail: dict) -> dict:
    sources = normalize_sources(entry, detail)
    return {
        "dek": first_text(detail.get("dek"), entry.get("summary")),
        "overview": detail.get("overview") or "",
        "background": detail.get("background") or "",
        "what_was_built": detail.get("what_was_built") or "",
        "tools_and_models": detail.get("tools_and_models") or "",
        "process_steps": detail.get("process_steps") or "",
        "prompt_or_method_notes": detail.get("prompt_or_method_notes") or "",
        "result": detail.get("result") or "",
        "limitations": detail.get("limitations") or "",
        "how_to_try": detail.get("how_to_try") or "",
        "who_its_for": detail.get("who_its_for") or "",
        "sources": sources,
        "source_notes": detail.get("source_notes") or "",
        "unknowns": detail.get("unknowns") or [],
        "detail_level": detail.get("detail_level") or "",
        "pending": False,
        "title": first_text(detail.get("title"), entry.get("title")),
    }


def youtube_embed(url: str | None) -> str:
    vid = youtube_id(url)
    if not vid:
        return ""
    return (
        '<div class="video-frame">'
        f'<iframe src="https://www.youtube.com/embed/{vid}" title="来源视频" '
        'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture" '
        'allowfullscreen loading="lazy"></iframe></div>'
    )


def media_block(entry: dict) -> str:
    url = entry.get("video_url")
    if not url:
        return ""
    yt = youtube_embed(url)
    if yt:
        return yt
    if str(url).endswith((".mp4", ".webm")):
        kind = "video/webm" if str(url).endswith(".webm") else "video/mp4"
        return (
            '<div class="video-frame">'
            f'<video controls preload="metadata"><source src="{e(url)}" type="{kind}">'
            "当前浏览器无法播放该公开视频，请打开来源页查看。</video></div>"
        )
    return f'<p><a href="{e(url)}" rel="noopener noreferrer">打开来源视频</a></p>'


def missing_block(info: dict) -> str:
    reason = e(info.get("reason") or info.get("note") or "尚未取得来源页截图")
    return (
        '<div class="missing-shot">'
        "<strong>来源页截图缺失</strong>"
        f"<span>{reason}。未使用生成图冒充原页。</span>"
        "</div>"
    )


def save_button(slug: str) -> str:
    return (
        f'<button type="button" class="save-btn" data-save="{e(slug)}" '
        'aria-pressed="false">收藏</button>'
    )


def story_row(entry: dict, info: dict, detail_ready: bool) -> str:
    media = (
        f'<a class="story-media" href="{article_href(entry["slug"])}">'
        f'<img src="{e(info["src"])}" alt="{e(info["alt"])}" loading="lazy"></a>'
        if info["kind"] != "missing"
        else f'<div class="story-media">{missing_block(info)}</div>'
    )
    status = "详稿" if detail_ready else "详稿整理中"
    dek = entry.get("_dek") or entry.get("summary") or ""
    return f"""<article class="story" data-browse-item data-search="{e(entry.get('search') or '')}" data-category="{e(entry['category'])}">
  {media}
  <div class="story-body">
    <div class="meta"><span class="kicker">{e(entry['category_label'])}</span><span>{e(entry.get('date') or '日期未注明')}</span><span>{e(entry.get('author') or '')}</span><span>{status}</span></div>
    <h2><a href="{article_href(entry['slug'])}">{e(entry.get('_title') or entry['title'])}</a></h2>
    <p>{e(dek)}</p>
    <div class="story-actions">
      <a class="text-link" href="{article_href(entry['slug'])}">阅读全文</a>
      {save_button(entry['slug'])}
    </div>
  </div>
</article>"""


def rail_card(entry: dict, info: dict) -> str:
    media = (
        f'<a class="rail-media" href="{article_href(entry["slug"])}">'
        f'<img src="{e(info["src"])}" alt="{e(info["alt"])}" loading="lazy"></a>'
        if info["kind"] != "missing"
        else missing_block(info)
    )
    return f"""<article class="rail-card">
  {media}
  <div class="rail-body">
    <div class="meta"><span class="kicker">{e(entry['category_label'])}</span><span>{e(entry.get('date') or '日期未注明')}</span></div>
    <h3><a href="{article_href(entry['slug'])}">{e(entry.get('_title') or entry['title'])}</a></h3>
    <p>{e(entry.get('_dek') or entry.get('summary') or '')}</p>
    <div class="story-actions">{save_button(entry['slug'])}</div>
  </div>
</article>"""


def page_shell(title: str, description: str, body: str, current: str = "", page: str = "") -> str:
    def nav(href: str, label: str, key: str) -> str:
        cur = ' aria-current="page"' if current == key else ""
        return f'<a href="{href}"{cur}>{label}</a>'

    cats = "".join(nav(f"/c/{key}.html", label, key) for key, label in CATEGORIES)
    page_attr = f' data-page="{e(page)}"' if page else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#12100e">
  <title>{e(title)}</title>
  <meta name="description" content="{e(description)}">
  <link rel="stylesheet" href="/css/style.css">
</head>
<body{page_attr}>
  <a class="skip" href="#main">跳到正文</a>
  <header class="site-header">
    <div class="wrap masthead">
      <a class="brand" href="/">
        <div class="kicker">Knowledge publication · 2026</div>
        <strong>Fable 玩法录</strong>
        <span>公开可核验的 Claude Fable 5.2 用例知识库</span>
      </a>
      <form class="header-search" action="/search.html" method="get" role="search">
        <label for="header-q">检索知识库</label>
        <input id="header-q" name="q" type="search" placeholder="搜索标题、作者、摘要或来源" autocomplete="off">
      </form>
    </div>
    <div class="site-nav">
      <div class="wrap nav-links" id="site-nav-links">
        {nav("/", "首页", "home")}
        {cats}
        {nav("/search.html", "检索", "search")}
        {nav("/saved.html", "收藏", "saved")}
        {nav("/about.html", "方法说明", "about")}
      </div>
      <div class="wrap">
        <button class="nav-toggle" type="button" data-nav-toggle aria-expanded="false" aria-controls="site-nav-links">分类与栏目</button>
      </div>
    </div>
  </header>
  <main id="main">
    {body}
  </main>
  <footer class="site-footer">
    <div class="wrap">
      <p>条目来自公开发布页、文档、博客、仓库与视频。摘要和详稿是中文原创转述，每条都链回来源。页面展示来源页截图，便于核对原文，不转载正文。</p>
      <p>详稿与高清截图会陆续补入。缺失截图会明确标注，不用生成图冒充原页。收藏只保存在你这台设备的浏览器里。</p>
    </div>
  </footer>
  <script src="/js/app.js"></script>
</body>
</html>
"""


def copy_media(entries: list[dict], images: dict[str, dict]) -> None:
    (DIST / "hd").mkdir(parents=True, exist_ok=True)
    (DIST / "screenshots").mkdir(parents=True, exist_ok=True)
    for entry in entries:
        info = images[entry["slug"]]
        path = info.get("path")
        if path:
            dest_dir = DIST / ("hd" if info["kind"] == "hd" else "screenshots")
            shutil.copy2(path, dest_dir / path.name)
        if info["kind"] == "hd":
            shot = find_image(SHOTS, entry["slug"])
            if shot:
                shutil.copy2(shot, DIST / "screenshots" / shot.name)


def pick_featured(entries: list[dict], images: dict[str, dict]) -> dict:
    ranked = []
    for entry in entries:
        info = images[entry["slug"]]
        if info["kind"] == "missing":
            continue
        score = 0
        if info["kind"] == "hd":
            score += 40
        if entry.get("_detail"):
            score += 30
        if entry["category"] in {"game", "video", "app", "mini-game"}:
            score += 8
        ranked.append((score, entry.get("date") or "", entry))
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return ranked[0][2] if ranked else entries[0]


def section_html(key: str, title: str, payload: dict, pending: bool) -> str:
    if key == "sources":
        notes = render_rich(payload.get("source_notes"))
        urls = [source_url(item) for item in (payload.get("sources") or [])]
        items = "".join(
            f'<li><a href="{e(url)}" rel="noopener noreferrer">{e(url)}</a></li>'
            for url in urls
            if url
        )
        body = notes + (f'<ul class="sources">{items}</ul>' if items else "")
        if not body:
            body = '<p class="pending-copy">目前没有可列出的来源链接。</p>'
        unknowns = payload.get("unknowns") or []
        if unknowns:
            body += "<h3>尚未确认</h3>" + render_rich(unknowns)
        return f'<section id="{key}"><h2>{title}</h2>{body}</section>'

    value = payload.get(key)
    rendered = render_rich(value, ordered=(key == "process_steps"))
    if rendered:
        extra = ""
        if pending and key in {"overview", "background", "what_was_built", "process_steps", "result"}:
            extra = '<p class="note">以上来自已核验目录字段，详稿整理完成后会替换为更完整的拆解。</p>'
        return f'<section id="{key}"><h2>{title}</h2>{rendered}{extra}</section>'
    note = (
        "详稿整理中。目录条目目前没有单独写出这一节，这里不补写来源未给出的内容。"
        if pending
        else "详稿没有写出这一节。公开来源目前不足以支持单独展开。"
    )
    return f'<section id="{key}"><h2>{title}</h2><p class="pending-copy">{note}</p></section>'


def related_html(entry: dict, pool: list[dict], images: dict[str, dict]) -> str:
    related = [item for item in pool if item["slug"] != entry["slug"] and item["category"] == entry["category"]][:4]
    if not related:
        return ""
    cards = "".join(rail_card(item, images[item["slug"]]) for item in related)
    return f"""<section class="related wrap">
  <div class="section-head"><h2>同类条目</h2></div>
  <div class="rail-grid">{cards}</div>
</section>"""


def build() -> dict:
    entries = load_catalog()
    entries = sorted(entries, key=lambda item: (item.get("date") or "0000", item.get("title") or ""), reverse=True)
    manifest = load_manifest()
    images = {}
    detail_count = 0
    hd_count = 0
    shot_count = 0
    missing_count = 0

    for entry in entries:
        detail = load_detail(entry["slug"])
        payload = detail_sections(entry, detail) if detail else pending_sections(entry)
        entry["_detail"] = detail
        entry["_payload"] = payload
        entry["_title"] = payload.get("title") or entry["title"]
        entry["_dek"] = payload.get("dek") or entry.get("summary") or ""
        if detail:
            detail_count += 1
        info = image_info(entry, manifest)
        images[entry["slug"]] = info
        if info["kind"] == "hd":
            hd_count += 1
        elif info["kind"] == "screenshot":
            shot_count += 1
        else:
            missing_count += 1

    if DIST.exists():
        shutil.rmtree(DIST)
    (DIST / "css").mkdir(parents=True)
    (DIST / "js").mkdir(parents=True)
    (DIST / "e").mkdir(parents=True)
    (DIST / "c").mkdir(parents=True)
    (DIST / "data").mkdir(parents=True)
    shutil.copy2(WEB / "css" / "style.css", DIST / "css" / "style.css")
    shutil.copy2(WEB / "js" / "app.js", DIST / "js" / "app.js")
    copy_media(entries, images)

    counts = Counter(entry["category"] for entry in entries)
    by_cat = defaultdict(list)
    for entry in entries:
        by_cat[entry["category"]].append(entry)

    index = []
    for entry in entries:
        info = images[entry["slug"]]
        search = " ".join(
            [
                entry.get("search") or "",
                entry.get("_title") or "",
                entry.get("_dek") or "",
                first_text(entry["_payload"].get("overview")),
                first_text(entry["_payload"].get("what_was_built")),
                first_text(entry["_payload"].get("tools_and_models")),
            ]
        )
        index.append(
            {
                "slug": entry["slug"],
                "href": article_href(entry["slug"]),
                "title": entry["_title"],
                "dek": entry["_dek"],
                "category": entry["category"],
                "category_label": entry["category_label"],
                "date": entry.get("date") or "",
                "author": entry.get("author") or "",
                "image": info["src"],
                "image_kind": info["kind"],
                "detail": bool(entry["_detail"]),
                "search": search,
            }
        )
    (DIST / "data" / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")

    featured = pick_featured(entries, images)
    featured_info = images[featured["slug"]]
    side = [
        entry
        for entry in entries
        if entry["slug"] != featured["slug"] and images[entry["slug"]]["kind"] != "missing"
    ][:4]
    latest = entries[:6]
    updated = [entry for entry in entries if entry["_detail"]]
    if not updated:
        updated_note = '<p class="note">详稿文件还在陆续写入。现在先按目录日期列出最近条目；详稿到达后，重建站点会把这一栏换成已完成详稿。</p>'
        updated_cards = latest
    else:
        updated.sort(key=lambda item: (DETAILS / f"{item['slug']}.json").stat().st_mtime, reverse=True)
        updated_note = '<p class="note">按详稿文件最近写入时间排列。</p>'
        updated_cards = updated[:6]

    featured_media = (
        f'<a class="feature-media" href="{article_href(featured["slug"])}"><img src="{e(featured_info["src"])}" alt="{e(featured_info["alt"])}"></a>'
        if featured_info["kind"] != "missing"
        else missing_block(featured_info)
    )
    side_html = "".join(
        f"""<a class="mini-feature" href="{article_href(entry['slug'])}">
          {'<img src="'+e(images[entry['slug']]['src'])+'" alt="'+e(images[entry['slug']]['alt'])+'">' if images[entry['slug']]['kind'] != 'missing' else missing_block(images[entry['slug']])}
          <div>
            <div class="kicker">{e(entry['category_label'])}</div>
            <h2>{e(entry['_title'])}</h2>
          </div>
        </a>"""
        for entry in side
    )
    cat_html = "".join(
        f'<a class="cat-card" href="/c/{key}.html"><span>栏目</span><strong>{label}</strong><span>{counts.get(key, 0)} 条已核验用例</span></a>'
        for key, label in CATEGORIES
    )

    home = f"""
<section class="wrap home-intro">
  <div class="kicker">Since 2026-11-09</div>
  <h1>用例知识库</h1>
  <p>只收录公开发表、并且点名 Claude Fable 5.2 或 Claude Code 使用 Fable 5.2 的用例。每条都可按来源核对。详稿会陆续补入，未完成的条目先展示目录字段，并标明「详稿整理中」。</p>
</section>
<section class="wrap home-lead">
  <div class="lead-grid">
    <article class="feature">
      {featured_media}
      <div class="feature-body">
        <div class="meta"><span class="kicker">{e(featured['category_label'])}</span><span>{e(featured.get('date') or '日期未注明')}</span><span>{e(featured.get('author') or '')}</span></div>
        <h1><a href="{article_href(featured['slug'])}">{e(featured['_title'])}</a></h1>
        <p class="dek">{e(featured['_dek'])}</p>
        <p class="note">{e(featured_info['caption'])}</p>
        <div class="story-actions">
          <a class="text-link" href="{article_href(featured['slug'])}">阅读全文</a>
          {save_button(featured['slug'])}
        </div>
      </div>
    </article>
    <div class="side-stack">{side_html}</div>
  </div>
</section>
<section class="wrap cat-nav">
  <h2>按栏目浏览</h2>
  <div class="cat-grid">{cat_html}</div>
</section>
<section class="wrap rail">
  <div class="section-head"><h2>最新收录</h2></div>
  <div class="rail-grid">{''.join(rail_card(entry, images[entry['slug']]) for entry in latest)}</div>
</section>
<section class="wrap rail">
  <div class="section-head"><h2>详稿更新</h2></div>
  {updated_note}
  <div class="rail-grid">{''.join(rail_card(entry, images[entry['slug']]) for entry in updated_cards)}</div>
</section>
"""
    (DIST / "index.html").write_text(
        page_shell(
            "Fable 玩法录 · 公开 Claude Fable 5.2 用例知识库",
            "收录可公开核验的 Claude Fable 5.2 游戏、视频、应用与工作流用例，附来源截图与逐步补入的详稿。",
            home,
            "home",
            "home",
        ),
        encoding="utf-8",
    )

    for key, label in CATEGORIES:
        items = by_cat.get(key) or []
        lead = items[0] if items else None
        lead_html = ""
        if lead:
            info = images[lead["slug"]]
            media = (
                f'<a class="feature-media" href="{article_href(lead["slug"])}"><img src="{e(info["src"])}" alt="{e(info["alt"])}"></a>'
                if info["kind"] != "missing"
                else missing_block(info)
            )
            lead_html = f"""<article class="feature">
  {media}
  <div class="feature-body">
    <div class="meta"><span class="kicker">{e(label)}</span><span>{e(lead.get('date') or '日期未注明')}</span></div>
    <h2><a href="{article_href(lead['slug'])}">{e(lead['_title'])}</a></h2>
    <p class="dek">{e(lead['_dek'])}</p>
    <div class="story-actions">
      <a class="text-link" href="{article_href(lead['slug'])}">阅读全文</a>
      {save_button(lead['slug'])}
    </div>
  </div>
</article>"""
        rows = "".join(story_row(entry, images[entry["slug"]], bool(entry["_detail"])) for entry in items)
        body = f"""
<section class="wrap page-hero">
  <div class="kicker">栏目</div>
  <h1>{e(label)}</h1>
  <p class="dek">本栏共 {len(items)} 条已核验用例。大图来自来源页截图，用来核对该条引用的公开页面。</p>
</section>
<section class="wrap">{lead_html}</section>
<section class="wrap browse-toolbar">
  <label>
    <span>在本栏中筛选</span>
    <input class="search" id="browse-q" type="search" placeholder="筛选本栏标题、作者或摘要" autocomplete="off">
  </label>
  <p class="note" id="browse-status">当前显示 {len(items)} 条</p>
</section>
<section class="wrap browse-list">
  <div class="story-list">{rows or '<div class="empty"><strong>本栏暂无条目</strong></div>'}</div>
</section>
"""
        (DIST / "c" / f"{key}.html").write_text(
            page_shell(f"{label} · Fable 玩法录", f"{label}栏目中的 Claude Fable 5.2 公开用例。", body, key, "category"),
            encoding="utf-8",
        )

    cat_options = ['<option value="all">全部栏目</option>'] + [
        f'<option value="{key}">{label}</option>' for key, label in CATEGORIES
    ]
    search_page = f"""
<section class="search-page">
  <div class="kicker">检索</div>
  <h1>搜索知识库</h1>
  <p>按标题、作者、摘要、详稿或来源检索。结果只来自已核验目录，不会补写新条目。</p>
  <form class="page-search browse-toolbar" id="search-form" action="/search.html" method="get">
    <label>
      <span>关键词</span>
      <input class="search" id="q" name="q" type="search" placeholder="例如 Saltline、fast mode、工作流" autocomplete="off">
    </label>
    <label>
      <span>栏目</span>
      <select class="search" id="search-category" name="category">{''.join(cat_options)}</select>
    </label>
    <button class="save-btn" type="submit">检索</button>
  </form>
  <p class="note" id="search-status">正在载入索引…</p>
  <div class="story-list" id="search-results"></div>
</section>
"""
    (DIST / "search.html").write_text(
        page_shell("检索 · Fable 玩法录", "检索 Fable 玩法录中的已核验用例。", search_page, "search", "search"),
        encoding="utf-8",
    )

    saved_page = """
<section class="saved-page">
  <div class="kicker">收藏</div>
  <h1>我的收藏</h1>
  <p>收藏保存在这台设备的浏览器 localStorage 中，不会上传。当前共 <strong id="saved-count">0</strong> 条。</p>
  <div class="story-list" id="saved-list"></div>
</section>
"""
    (DIST / "saved.html").write_text(
        page_shell("收藏 · Fable 玩法录", "查看保存在本机浏览器中的 Fable 玩法录收藏。", saved_page, "saved", "saved"),
        encoding="utf-8",
    )

    for entry in entries:
        payload = entry["_payload"]
        info = images[entry["slug"]]
        pending = payload.get("pending", True)
        if info["kind"] == "missing":
            hero = f'<figure class="hero-shot">{missing_block(info)}<figcaption>{e(info["caption"])}</figcaption></figure>'
        else:
            hero = f"""<figure class="hero-shot">
    <img src="{e(info['src'])}" alt="{e(info['alt'])}">
    <figcaption>{e(info['caption'])}{('。' + e(info['note'])) if info.get('note') else ''}</figcaption>
  </figure>"""
        toc = "".join(f'<li><a href="#{key}">{title}</a></li>' for key, title in SECTIONS)
        sections = "".join(section_html(key, title, payload, pending) for key, title in SECTIONS)
        banner = ""
        if pending:
            banner = '<div class="draft-banner"><strong>详稿整理中</strong> 本页先按已核验目录字段排出同一套文章结构，不扩写成来源没有支持的长文。</div>'
        elif payload.get("detail_level") == "thin-source":
            banner = '<div class="thin-banner"><strong>来源较薄</strong> 详稿只写公开材料实际支持的内容，未确认处列在文末。</div>'
        rec = manifest.get(entry["slug"]) or {}
        source_status = ""
        if rec.get("capture_url"):
            source_status = f'<p class="note">截取页面：<a href="{e(rec["capture_url"])}" rel="noopener noreferrer">{e(rec["capture_url"])}</a></p>'
        article = f"""
<div class="article-hero">{hero}</div>
<article class="article-shell">
  <div class="article-main">
    <div class="kicker">{e(entry['category_label'])}</div>
    <h1>{e(entry['_title'])}</h1>
    <p class="dek lead-dek">{e(entry['_dek'])}</p>
    <div class="byline">
      <span>{e(entry.get('date') or '日期未注明')}</span>
      <span>{e(entry.get('author') or '')}</span>
      <span>{e(entry['category_label'])}</span>
      <span>{'详稿' if not pending else '详稿整理中'}</span>
    </div>
    <div class="article-actions">{save_button(entry['slug'])}<a class="text-link" href="/c/{e(entry['category'])}.html">回到{e(entry['category_label'])}栏目</a></div>
    {banner}
    {source_status}
    {media_block(entry)}
    <div class="prose">{sections}</div>
  </div>
  <aside class="toc" aria-label="目录">
    <h2>目录</h2>
    <ol>{toc}</ol>
  </aside>
</article>
{related_html(entry, by_cat[entry['category']], images)}
"""
        (DIST / "e" / f"{entry['slug']}.html").write_text(
            page_shell(f"{entry['_title']} · Fable 玩法录", (entry["_dek"] or entry["title"])[:140], article, entry["category"], "article"),
            encoding="utf-8",
        )

    about = f"""
<section class="about-page">
  <div class="kicker">Methods</div>
  <h1>方法说明</h1>
  <p>Fable 玩法录收集公开发表的 Claude Fable 5.2 / Claude Code Fable 5.2 用例。详稿、摘要和评价都依据公开来源转述，不是本站上手实测，除非条目另有说明。</p>
  <section>
    <h2>收录规则</h2>
    <p>来源必须明确写出 Fable 5.2，或明确是 Claude Code 在该版本上的用法。</p>
    <p>不编造条目、步骤、评价、截图或指标。目录目前共 <strong>{len(entries)}</strong> 条已核验记录，构建脚本只读取 <code>data/catalog.json</code>，不新增条目。</p>
    <p>每条尽量保存来源页截图。优先使用接近视口的高清来源页截图；如果高清图是过长的整页截图，则改用来源页视口截图；两者都没有时，页面标明「来源页截图缺失」，并保留来源链接。</p>
  </section>
  <section>
    <h2>详稿怎么来</h2>
    <p>完整拆解写在 <code>data/details/{{slug}}.json</code>。详稿到达后，重新运行构建即可出现在文章页。尚未到达的条目使用同一套文章结构，展示目录里已有的摘要、做法、看点和评价，并标明「详稿整理中」。</p>
    <p>当前已有详稿 <strong>{detail_count}</strong> 篇；高清截图 <strong>{hd_count}</strong> 张；回退截图 <strong>{shot_count}</strong> 张；截图缺失 <strong>{missing_count}</strong> 张。</p>
  </section>
  <section>
    <h2>当前数量</h2>
    {''.join(f'<p>{label}：{counts.get(key, 0)}</p>' for key, label in CATEGORIES)}
  </section>
  <section>
    <h2>收藏</h2>
    <p>收藏按钮把条目标记保存在浏览器 localStorage。本站不设账号，也不把收藏发到服务器。</p>
  </section>
  <section>
    <h2>版权与托管</h2>
    <p>第三方文章、字幕和页面画面仍归原作者。本站提供转述、来源链接和来源页预览截图。构建过程不写入任何密钥，本次也不发布。</p>
  </section>
</section>
"""
    (DIST / "about.html").write_text(
        page_shell("方法说明 · Fable 玩法录", "说明条目如何核验、详稿如何补入，以及截图缺失时如何标注。", about, "about", "about"),
        encoding="utf-8",
    )

    not_found = """
<section class="about-page">
  <h1>页面不存在</h1>
  <p>这个地址没有对应条目。<a href="/">返回首页</a></p>
</section>
"""
    (DIST / "404.html").write_text(
        page_shell("页面不存在 · Fable 玩法录", "没有找到对应页面。", not_found, "", "missing"),
        encoding="utf-8",
    )
    (ROOT / "404.html").write_text(
        page_shell("页面不存在 · Fable 玩法录", "没有找到对应页面。", not_found, "", "missing"),
        encoding="utf-8",
    )

    sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    locs = ["/", "/about.html", "/search.html", "/saved.html"] + [f"/c/{key}.html" for key, _ in CATEGORIES]
    locs += [article_href(entry["slug"]) for entry in entries]
    for loc in locs:
        sitemap.append(f"  <url><loc>{loc}</loc></url>")
    sitemap.append("</urlset>")
    (DIST / "sitemap.xml").write_text("\n".join(sitemap) + "\n", encoding="utf-8")
    (DIST / "robots.txt").write_text("User-agent: *\nAllow: /\nSitemap: /sitemap.xml\n", encoding="utf-8")

    report = {
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(entries),
        "by_category": dict(counts),
        "details": detail_count,
        "hd_images": hd_count,
        "fallback_screenshots": shot_count,
        "missing_images": missing_count,
        "source": "data/catalog.json",
        "catalog_rewritten": False,
    }
    (DATA / "build-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    print(json.dumps(build(), ensure_ascii=False, indent=2))

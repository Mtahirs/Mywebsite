#!/usr/bin/env python3
"""Publish an article on iamuhammadtahir.com from a markdown file.

Usage:  python3 tools/publish.py posts/<slug>.md

The markdown file starts with a short header, then the article:

    ---
    title: Thinking about money
    date: 2026-12-29
    tags: Personal finance
    subtitle: (optional, shown in italics under the title)
    description: (optional, the one-line summary for Google and link previews;
                  if left out, the first paragraph is used)
    ---

    Article text in markdown. Use ## for a section heading and ### for a
    smaller one. **bold**, *italic*, [link text](https://...), > quote,
    - lists, 1. lists, --- for a divider, ![caption](image-url).

Tags must be from: Investing, Personal finance, Islamic finance, Personal
(separate several with commas). The file name is the page address:
posts/thinking-about-money.md -> /writing/thinking-about-money/

What it does:
  - writes writing/<slug>/index.html, using the same design as every other
    article, with a canonical tag naming this page as the original
  - makes the link-preview image og/<slug>.png
  - adds the article to the top of /writing/ and links it from the previous
    newest article ("Next →")
  - adds it to sitemap.xml
  - prints the "Originally published" line for the Substack copy

Running it again on the same file updates the article in place.
Needs Python 3 and Pillow (only for the preview image).
"""
import datetime as dt
import html
import json
import math
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://iamuhammadtahir.com"
TOOLS = os.path.join(ROOT, "tools")
CATS = ["Investing", "Personal finance", "Islamic finance", "Personal"]


def esc(s):
    return html.escape(s, quote=True)


# ---------- markdown (the small subset articles need) ----------

def inline(s):
    s = esc(s).replace("&#x27;", "'")
    s = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", lambda m: f'<img src="{m.group(2)}" alt="{m.group(1)}" />', s)

    def link(m):
        url = m.group(2)
        ext = url.startswith("http") and not url.startswith(SITE)
        extra = ' target="_blank" rel="noopener"' if ext else ""
        return f'<a href="{url}"{extra}>{m.group(1)}</a>'

    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", s)
    s = re.sub(r"(?<![\w_])_(?!\s)(.+?)(?<!\s)_(?![\w_])", r"<em>\1</em>", s)
    return s


def markdown(text):
    out, para, lst, quote = [], [], None, []

    def flush():
        nonlocal para, lst, quote
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para = []
        if lst:
            tag, items = lst
            out.append(f"<{tag}>" + "".join(f"<li>{inline(i)}</li>" for i in items) + f"</{tag}>")
            lst = None
        if quote:
            out.append("<blockquote><p>" + inline(" ".join(quote)) + "</p></blockquote>")
            quote = []

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            flush()
            continue
        m = re.match(r"^(#{2,4})\s+(.*)$", line)
        if m:
            flush()
            tag = {2: "h3", 3: "h4", 4: "h4"}[len(m.group(1))]
            out.append(f"<{tag}>{inline(m.group(2))}</{tag}>")
            continue
        if re.match(r"^(-{3,}|\*{3,})$", line):
            flush()
            out.append("<hr />")
            continue
        m = re.match(r"^!\[([^\]]*)\]\(([^)\s]+)\)$", line)
        if m:
            flush()
            cap = f"<figcaption>{inline(m.group(1))}</figcaption>" if m.group(1) else ""
            out.append(f'<figure><img src="{m.group(2)}" alt="{esc(m.group(1))}" />{cap}</figure>')
            continue
        if line.startswith(">"):
            if para or lst:
                flush()
            quote.append(line.lstrip("> ").strip())
            continue
        m = re.match(r"^([-*]|\d+[.)])\s+(.*)$", line)
        if m:
            tag = "ol" if m.group(1)[0].isdigit() else "ul"
            if para or quote or (lst and lst[0] != tag):
                flush()
            if not lst:
                lst = (tag, [])
            lst[1].append(m.group(2))
            continue
        if lst:
            lst[1][-1] += " " + line
            continue
        if quote:
            flush()
        para.append(line)
    flush()
    return "\n".join(out)


def text_of(h):
    return html.unescape(re.sub(r"<[^>]+>", "", h)).strip()


def slugify(s):
    s = re.sub(r"[^\w\s-]", "", s.lower())
    return re.sub(r"[\s_-]+", "-", s).strip("-")


def add_toc(body, words):
    """Same rule as the other articles: 3+ headings, or 2+ in a long piece."""
    heads = re.findall(r"<(h3|h4)>(.*?)</\1>", body)
    if not (len(heads) >= 3 or (len(heads) >= 2 and words >= 900)):
        return body, ""
    seen, items = set(), []

    def repl(m):
        base = slugify(text_of(m.group(2)))[:50] or "section"
        hid, n = base, 2
        while hid in seen:
            hid, n = f"{base}-{n}", n + 1
        seen.add(hid)
        cls = "sub" if m.group(1) == "h4" else ""
        items.append(f'<li class="{cls}"><a href="#{hid}">{esc(text_of(m.group(2)))}</a></li>')
        return f'<{m.group(1)} id="{hid}">{m.group(2)}</{m.group(1)}>'

    body = re.sub(r"<(h3|h4)>(.*?)</\1>", repl, body)
    lis = "".join(items)
    toc = (f'<aside class="toc-side" aria-label="Contents"><p class="toc-label">Contents</p><ol>{lis}</ol></aside>'
           f'<details class="toc-inline"><summary>Contents</summary><ol>{lis}</ol></details>')
    return body, toc


def first_para(body, limit=160):
    m = re.search(r"<p>(.*?)</p>", body, re.S)
    t = text_of(m.group(1)) if m else ""
    if len(t) <= limit:
        return t
    return t[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


# ---------- preview image ----------

def make_og(title, year, out):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("Pillow is not installed, so the link preview uses the site's default image.")
        return False
    FR = os.path.join(TOOLS, "fonts", "Fraunces.ttf")
    MO = os.path.join(TOOLS, "fonts", "DMMono-Regular.ttf")
    BG, CREAM, MUTED, ACC = (44, 54, 18), (244, 240, 228), (184, 184, 165), (217, 119, 74)

    def fr(size):
        f = ImageFont.truetype(FR, size)
        try:
            vals = []
            for a in f.get_variation_axes():
                n = a.get("name", b"")
                n = n.decode() if isinstance(n, bytes) else n
                vals.append({"Weight": 700, "Optical size": 144, "Optical Size": 144,
                             "Softness": 0, "Wonky": 0}.get(n, a["default"]))
            f.set_variation_by_axes(vals)
        except Exception:
            pass
        return f

    def spaced(d, xy, text, font, fill, track, dot=None):
        x, y = xy
        for ch in text:
            d.text((x, y), ch, font=font, fill=dot if (ch == "·" and dot) else fill)
            x += d.textlength(ch, font=font) + track

    im = Image.new("RGB", (1200, 630), BG)
    d = ImageDraw.Draw(im)
    mono = ImageFont.truetype(MO, 22)
    spaced(d, (80, 66), f"MUHAMMAD TAHIR · WRITING · {year}", mono, MUTED, 4.0, ACC)
    spaced(d, (80, 530), "iamuhammadtahir.com", mono, MUTED, 2.6)
    size = 64
    while True:
        f = fr(size)
        lines, cur = [], ""
        for w in title.split():
            t = (cur + " " + w).strip()
            if d.textlength(t, font=f) <= 880 or not cur:
                cur = t
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
        if len(lines) <= 4 or size <= 44:
            break
        size -= 6
    lh = round(size * 0.95)
    top_off = f.getbbox("H")[1]
    cap = f.getbbox("H")[3] - top_off
    top = 308 - (lh * (len(lines) - 1) + cap) / 2
    for i, l in enumerate(lines):
        d.text((80, top + i * lh - top_off), l, font=f, fill=CREAM)
    m = fr(34)
    wmt, wd = d.textlength("MT", font=m), d.textlength(".", font=m)
    x = 1120 - wmt - wd
    d.text((x, 529), "MT", font=m, fill=CREAM)
    d.text((x + wmt, 529), ".", font=m, fill=ACC)
    d.rectangle([0, 616, 1200, 630], fill=ACC)
    im.save(out, optimize=True)
    return True


# ---------- site files ----------

def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8") as f:
        return f.read()


def write(p, s):
    full = os.path.join(ROOT, p)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(s)


def parse(path):
    raw = open(path, encoding="utf-8").read().replace("\r\n", "\n")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", raw, re.S)
    if not m:
        sys.exit("The file needs a header between two --- lines (title, date, tags).")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip()
    for k in ("title", "date", "tags"):
        if not meta.get(k):
            sys.exit(f"The header is missing '{k}'.")
    tags = [t.strip() for t in meta["tags"].split(",") if t.strip()]
    bad = [t for t in tags if t not in CATS]
    if bad:
        sys.exit(f"Unknown tag {bad}. Use: {', '.join(CATS)}")
    meta["tags"] = tags
    meta["date"] = dt.date.fromisoformat(meta["date"])
    return meta, m.group(2)


def index_items():
    """(slug, title) of every article on /writing/, newest first."""
    ix = read("writing/index.html")
    return re.findall(r'<a class="ix-item" href="/writing/([^/]+)/"[^>]*>\s*<span class="ix-date">[^<]*</span>\s*<div><h2>(.*?)</h2>', ix)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    path = sys.argv[1]
    slug = os.path.splitext(os.path.basename(path))[0]
    if slug != slugify(slug):
        sys.exit(f"Name the file with lowercase words and dashes, e.g. posts/{slugify(slug)}.md")
    meta, text = parse(path)
    title, date, tags = meta["title"], meta["date"], meta["tags"]
    sub = meta.get("subtitle", "")
    body = markdown(text)
    words = len(text_of(body).split())
    mins = max(1, math.ceil(words / 230))
    body, toc = add_toc(body, words)
    desc = meta.get("description") or first_para(body)
    url = f"{SITE}/writing/{slug}/"

    og_rel = f"og/{slug}.png"
    og = f"{SITE}/{og_rel}" if make_og(title, date.year, os.path.join(ROOT, og_rel)) else f"{SITE}/og-image.png"

    items = [s for s in index_items() if s[0] != slug]
    older = items[0] if items else None

    nav = f'<a href="/writing/{older[0]}/">← {older[1]}</a><span></span>' if older else "<span></span><span></span>"
    ld = {"@context": "https://schema.org", "@type": "BlogPosting", "headline": title, "description": desc,
          "datePublished": date.isoformat(),
          "author": {"@type": "Person", "name": "Muhammad Tahir", "url": SITE + "/"},
          "mainEntityOfPage": url, "keywords": ", ".join(tags), "image": og}
    page = read("tools/article_template.html")
    rep = {
        "{{TITLE_ESC}}": esc(title), "{{DESC_ESC}}": esc(desc), "{{URL}}": url, "{{OG}}": og,
        "{{DATE_ISO}}": date.isoformat(), "{{DATE_HUMAN}}": date.strftime("%d %b %Y"), "{{MINS}}": str(mins),
        "{{SUB}}": f'\n  <p class="art-sub">{esc(sub)}</p>' if sub else "",
        "{{TOC}}": toc, "{{BODY}}": body, "{{TAGS}}": "".join(f"<span>{esc(t)}</span>" for t in tags),
        "{{NAV}}": nav, "{{TOC_JS}}": read("tools/toc.js.html") if toc else "",
        "{{LD_JSON}}": json.dumps(ld).replace("</", "<\\/"),
    }
    for k, v in rep.items():
        page = page.replace(k, v)
    write(f"writing/{slug}/index.html", page)

    # link the previous newest article forward to this one
    if older:
        op = read(f"writing/{older[0]}/index.html")
        new_nav = f'<a href="/writing/{slug}/" style="text-align:right">{esc(title)} →</a>'
        op2 = re.sub(r'(<div class="art-nav">.*?)(<span></span>|<a href="/writing/[^"]*" style="text-align:right">.*?</a>)(</div>)',
                     lambda m: m.group(1) + new_nav + m.group(3), op, count=1, flags=re.S)
        if op2 != op:
            write(f"writing/{older[0]}/index.html", op2)

    # /writing/ list
    ix = read("writing/index.html")
    ix = re.sub(r'<a class="ix-item" href="/writing/' + re.escape(slug) + r'/".*?</a>', "", ix, flags=re.S)
    q = " ".join([title, desc, sub]).lower()
    item = (f'<a class="ix-item" href="/writing/{slug}/" data-tags="{esc("|".join(tags))}" data-q="{esc(q)}">\n'
            f'  <span class="ix-date">{date.strftime("%d %b")}</span>\n'
            f'  <div><h2>{esc(title)}</h2><p>{esc(desc)}</p><p class="meta">{mins} min read · {esc(", ".join(tags))}</p></div>\n'
            f'</a>')
    year_h = f'<h2 class="ix-year" data-year>{date.year}</h2>'
    if year_h in ix:
        ix = ix.replace(year_h, year_h + item, 1)
    else:
        ix = ix.replace('<h2 class="ix-year" data-year>', year_h + item + '<h2 class="ix-year" data-year>', 1)
    write("writing/index.html", ix)

    # sitemap
    sm = read("sitemap.xml")
    sm = re.sub(r"\s*<url><loc>" + re.escape(url) + r"</loc>.*?</url>", "", sm)
    today = dt.date.today().isoformat()
    sm = re.sub(rf"(<loc>{re.escape(SITE)}/</loc><lastmod>)[^<]*", rf"\g<1>{today}", sm)
    sm = re.sub(rf"(<loc>{re.escape(SITE)}/writing/</loc><lastmod>)[^<]*(</lastmod></url>)",
                rf"\g<1>{today}\g<2>\n  <url><loc>{url}</loc><lastmod>{date.isoformat()}</lastmod></url>", sm)
    write("sitemap.xml", sm)

    print(f"Built {url}  ({words} words, {mins} min read{', with contents list' if toc else ''})")
    print("\nFor the Substack copy, put this line at the top:")
    print(f"  Originally published on iamuhammadtahir.com: {url}")


if __name__ == "__main__":
    main()

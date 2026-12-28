#!/usr/bin/env python3
"""Build the True EDC static site into docs/ (served by GitHub Pages).

Inputs:  site.json, data/products.json, data/guides.json, data/posts.json, data/gear_pages.json (notes, FAQs and per-card lines on gear pages)
Outputs: docs/ (HTML pages, feed.xml for Pinterest auto-publish, sitemap, pins/*.png)

Run:  python3 tools/build.py
Rules baked in:
  - No exact Amazon prices on the page (Amazon only allows prices from its API, refreshed daily).
    Prices in products.json only place items in budget tiers.
  - Every page carries the FTC disclosure and Amazon's required statement; every Amazon button
    is labeled as a paid link and carries rel="sponsored nofollow noopener".
  - Product photos only from a source that allows them: Amazon's API, a brand's approved affiliate feed,
    or an openly licensed photo of the exact model (CC0, public domain, CC BY, CC BY-SA, Unsplash) with credit.
    Never copied from Amazon or retailer listings.
    (set "image" and "image_source" on the product). Until then cards use drawn category icons.
  - Scene photos (data/photos.json) are free Unsplash photos with no brand showing. They sit behind
    headers as mood, never as a product, and the footer says so.
  - Internal links are relative, so the same build works on trueedc.com and in a preview.
"""
import json, re, urllib.parse, html, datetime, shutil, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs"
PREVIEW = "--preview" in sys.argv  # python3 tools/build.py --preview DIR : links end in index.html, no pins/feed
if PREVIEW:
    OUT = Path(sys.argv[sys.argv.index("--preview") + 1]).resolve()
ASSET_BASE = sys.argv[sys.argv.index("--asset-base") + 1].rstrip("/") if "--asset-base" in sys.argv else ""

def asset(u):
    """Site file such as /pimg/x.jpg; in a preview served from a sub folder it needs the preview's base."""
    return ASSET_BASE + u if u.startswith("/") else u

FREE_LICENSES = {"brand photo", "CC0", "Public domain", "Unsplash License"}
def free_photo(p):
    """Product photo that may be shown without a credit line next to it (brand, CC0, public domain, Unsplash).
    CC BY and CC BY-SA photos only appear on product cards, where their credit sits under the photo."""
    return bool(p and p.get("image")) and (p.get("image_license") in FREE_LICENSES or (not p.get("image_license") and p.get("image_source")))

site = json.loads((ROOT / "site.json").read_text())
products = {p["id"]: p for p in json.loads((ROOT / "data/products.json").read_text())}
guides = json.loads((ROOT / "data/guides.json").read_text())
posts_path = ROOT / "data/posts.json"
posts = json.loads(posts_path.read_text()) if posts_path.exists() else []
gear_path = ROOT / "data/gear_pages.json"
GEAR_EXTRA = json.loads(gear_path.read_text()) if gear_path.exists() else {}
photos_path = ROOT / "data/photos.json"
PHOTOS = json.loads(photos_path.read_text()) if photos_path.exists() else {}

def photo_url(ph, w=1600):
    return f"https://images.unsplash.com/photo-{ph['id']}?auto=format&fit=crop&w={w}&q=70"

def photo_bg(ph, strength="side"):
    if not ph: return ""
    grad = ("linear-gradient(90deg,rgba(14,14,13,.96) 0%,rgba(14,14,13,.82) 42%,rgba(14,14,13,.35) 100%)" if strength == "side"
            else "linear-gradient(180deg,rgba(14,14,13,.05) 0%,rgba(14,14,13,.35) 40%,rgba(14,14,13,.94) 100%)")
    return f' style="background:{grad},url({esc(photo_url(ph))}) {ph.get("pos", "50% 50%")}/cover no-repeat,var(--bg)"'
BUILD_DATE = max([p["checked"] for p in products.values()] + [p["date"] for p in posts]
                 + [x["updated"] for x in posts + guides if x.get("updated")])

AMAZON_LINE = "As an Amazon Associate, True EDC earns from qualifying purchases."
FTC_LINE = ("Some links on this page are affiliate links. If you buy through them, True EDC may earn a commission "
            "at no extra cost to you. It never changes what we pick.")

TIERS = [("under-25", "Under $25", "Stocking stuffers and keychain upgrades."),
         ("under-50", "Under $50", "The sweet spot: real tools, real brands."),
         ("splurge", "Worth the splurge", "Buy once, carry for a decade.")]

CATS = [  # slug, label, product categories, blurb
    ("knives", "Knives", ["Knife"], "Folders that open clean and carry light."),
    ("flashlights", "Flashlights", ["Flashlight"], "Keychain lights that beat a phone torch."),
    ("multitools", "Multitools", ["Multitool"], "Pliers, drivers and blades in one."),
    ("pens-notebooks", "Pens & notebooks", ["Pen", "Notebook"], "Write it down. Anywhere, any weather."),
    ("watches", "Watches", ["Watch"], "Tough, simple, always on the wrist."),
    ("keychain", "Keychain gear", ["Keychain"], "Clips and carabiners that sort your keys."),
]
CAT_ICON = {"Knife": "knife", "Flashlight": "light", "Multitool": "tool", "Pen": "pen", "Notebook": "notebook",
            "Watch": "watch", "Keychain": "clip"}

def esc(s): return html.escape(str(s), quote=True)

LINK_RE = re.compile(r"\[([^\]]+)\]\((/[^)\s]*)\)")
def plain(s):
    """Text with [words](/internal/path/) markup reduced to the words (for JSON-LD and llms.txt)."""
    return LINK_RE.sub(lambda m: m.group(1), str(s)).replace("**", "")
BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
def rich(s, path):
    """Escaped text where [words](/internal/path/) becomes an internal link (only site-relative paths) and **words** bold."""
    return BOLD_RE.sub(r"<b>\1</b>", _rich(s, path))
def _rich(s, path):
    out, last = [], 0
    for m in LINK_RE.finditer(str(s)):
        out.append(esc(s[last:m.start()]))
        out.append(f'<a href="{esc(rel(path, m.group(2)))}">{esc(m.group(1))}</a>')
        last = m.end()
    out.append(esc(s[last:]))
    return "".join(out)

def nice_date(iso):
    return datetime.date.fromisoformat(iso).strftime("%b %-d, %Y")

def amazon_url(asin):
    url = f"https://www.amazon.com/dp/{asin}"
    if site.get("amazon_tag"):
        url += f"?tag={site['amazon_tag']}"
    return url

def tier_slug(price):
    if price <= 25: return "under-25"
    if price <= 50: return "under-50"
    return "splurge"

def tier_label(price):
    return {s: l for s, l, _ in TIERS}[tier_slug(price)]

# ---------- icons (drawn line art, 48x48) ----------
ICONS = {
 "knife": '<path d="M6 30 L30 10 C34 7 39 8 41 11 L20 32 Z"/><path d="M20 32 L28 40 C29 41 31 41 32 40 L35 37 C36 36 36 34 35 33 L27 25"/><circle cx="31" cy="36" r="1.4"/>',
 "light": '<rect x="8" y="19" width="22" height="10" rx="3"/><path d="M30 17 L38 14 L38 34 L30 31 Z"/><path d="M8 24 H4"/><path d="M42 18 L46 16 M42 24 H47 M42 30 L46 32"/>',
 "tool": '<path d="M10 38 L22 26"/><path d="M14 42 L26 30"/><path d="M22 26 L26 30 L34 22 C38 23 42 20 42 15 L37 18 L33 15 L35 10 C30 10 26 14 27 18 Z"/>',
 "pen": '<path d="M12 36 L34 14 L38 18 L16 40 L10 42 Z"/><path d="M30 18 L34 22"/><path d="M34 14 L37 11 C38 10 40 10 41 11 C42 12 42 14 41 15 L38 18"/>',
 "notebook": '<rect x="11" y="7" width="26" height="34" rx="2"/><path d="M17 7 V41"/><path d="M22 16 H32 M22 22 H32 M22 28 H29"/>',
 "watch": '<circle cx="24" cy="24" r="11"/><path d="M18 14 L19 5 H29 L30 14 M18 34 L19 43 H29 L30 34"/><path d="M24 18 V24 L28 27"/>',
 "clip": '<path d="M18 8 C10 8 10 20 18 20 H30 C38 20 38 32 30 32 H18 C10 32 10 44 18 44"/><path d="M30 8 H22 M26 44 H34"/>',
 "spark": '<path d="M24 6 L27 21 L42 24 L27 27 L24 42 L21 27 L6 24 L21 21 Z"/>',
}
def icon(name, cls="ico"):
    return (f'<svg class="{cls}" viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="2.2" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</svg>')

LOGO = ('<svg class="mark" viewBox="0 0 32 32" aria-hidden="true"><path d="M16 2 L29 9 V23 L16 30 L3 23 V9 Z" '
        'fill="none" stroke="currentColor" stroke-width="2.4"/><path d="M10 12 H22 M16 12 V23" stroke="#ff6b1a" '
        'stroke-width="3" stroke-linecap="square"/></svg>')

TOPO = ('<svg class="topo" viewBox="0 0 800 500" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
        + "".join(f'<path d="M-50 {60+i*38} C 150 {20+i*38}, 250 {120+i*38}, 420 {70+i*38} S 700 {10+i*38}, 860 {80+i*38}"/>'
                  for i in range(12)) + "</svg>")

CSS = """
:root{--bg:#12110f;--panel:#1c1a17;--panel2:#25221e;--line:#2f2c27;--ink:#f3ede3;--muted:#aaa397;--paper:#f2ece2;--paper2:#e8dfd1;--card:#fffdf9;--dark:#1b1814;--dmuted:#655e54;--pline:#ddd3c3;--blaze:#ff6b1a;--blaze2:#ff8a47;--rust:#c2470a;--olive:#8b9160;--r:16px;color-scheme:dark}
*{box-sizing:border-box;min-width:0}html{-webkit-text-size-adjust:100%;scroll-behavior:smooth;scroll-padding-top:80px}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.6 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;overflow-x:clip}
a{color:var(--blaze)}img,svg{display:block}
.wrap{max-width:1200px;margin:0 auto;padding:0 20px}
h1,h2,h3{font-family:"Inter Tight",Inter,sans-serif;letter-spacing:-.025em;line-height:1.02;margin:0;text-wrap:balance}
h1{font-weight:900;font-size:clamp(42px,7.4vw,86px)}
h2{font-weight:850;font-size:clamp(30px,4.6vw,50px)}
h3{font-weight:800;font-size:21px;letter-spacing:-.015em;line-height:1.15}
.eyebrow{display:inline-flex;align-items:center;gap:9px;font:800 12px/1 Inter,sans-serif;letter-spacing:.14em;text-transform:uppercase;color:var(--blaze)}
.eyebrow:before{content:"";width:22px;height:2px;background:currentColor}
.muted{color:var(--muted)}
.top{position:sticky;top:0;z-index:20;background:rgba(18,17,15,.82);backdrop-filter:saturate(1.4) blur(12px);-webkit-backdrop-filter:saturate(1.4) blur(12px);border-bottom:1px solid rgba(255,255,255,.07)}
.top .wrap{display:flex;align-items:center;gap:20px;height:64px}
.brand{display:flex;align-items:center;gap:10px;text-decoration:none;color:var(--ink);font:900 19px/1 "Inter Tight",Inter,sans-serif;letter-spacing:.08em}
.brand .mark{width:28px;height:28px;color:var(--ink)}.brand b{color:var(--blaze)}
.top nav{margin-left:auto;display:flex;gap:2px;overflow-x:auto;scrollbar-width:none}
.top nav a{color:#cfc8bb;text-decoration:none;font-weight:650;font-size:14px;padding:8px 12px;border-radius:999px;white-space:nowrap;transition:background .15s,color .15s}
.top nav a:hover{color:#fff;background:rgba(255,255,255,.08)}
.top nav a.hot{background:var(--blaze);color:#160a02}.top nav a.hot:hover{background:var(--blaze2);color:#160a02}
.btn{display:inline-flex;align-items:center;gap:8px;background:var(--blaze);color:#160a02;text-decoration:none;font-weight:800;padding:13px 20px;border-radius:999px;border:0;transition:transform .15s,background .15s,box-shadow .15s;box-shadow:0 6px 20px rgba(255,107,26,.25)}
.btn:hover{background:var(--blaze2);transform:translateY(-2px);box-shadow:0 10px 26px rgba(255,107,26,.35)}
.btn.ghost{background:rgba(255,255,255,.06);color:var(--ink);box-shadow:inset 0 0 0 1.5px rgba(255,255,255,.28)}
.btn.ghost:hover{background:rgba(255,255,255,.12)}
/* home hero */
.hero{position:relative;overflow:hidden;background:var(--bg)}
.hero .wrap{position:relative;display:grid;grid-template-columns:1.25fr .75fr;gap:48px;align-items:end;padding-top:120px;padding-bottom:72px;min-height:min(760px,92vh)}
.hero h1{font-size:clamp(48px,8.4vw,104px)}.hero h1 em{font-style:normal;color:var(--blaze)}
.hero p.lead{font-size:clamp(17px,2.1vw,21px);color:#ddd6c9;max-width:540px;margin:22px 0 30px}
.hero .ctas{display:flex;flex-wrap:wrap;gap:12px}
.trust{display:flex;flex-wrap:wrap;gap:8px 22px;margin-top:30px;font-size:13px;color:#cfc8bb;font-weight:650}
.trust span{display:flex;align-items:center;gap:7px}.trust span:before{content:"";width:7px;height:7px;border-radius:50%;background:var(--blaze)}
.fresh{background:rgba(18,17,15,.62);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);border:1px solid rgba(255,255,255,.12);border-radius:20px;padding:18px}
.fresh .eyebrow{margin-bottom:12px}
.fresh a{display:grid;grid-template-columns:76px 1fr;gap:12px;align-items:center;text-decoration:none;color:var(--ink);padding:9px;border-radius:12px;transition:background .15s}
.fresh a:hover{background:rgba(255,255,255,.07)}
.fresh .mini{aspect-ratio:1;border-radius:10px;overflow:hidden;background:#f6f1e8 center/cover no-repeat;display:flex}
.fresh .mini img{width:50%;height:100%;object-fit:contain;padding:4px;background:#fff}
.fresh .mini img+img{border-left:1px solid #eee5d6}
.fresh b{display:block;font:800 15px/1.2 "Inter Tight",Inter,sans-serif}.fresh small{color:var(--muted);font-size:12px;font-weight:600}
.hero.photo{background-size:cover!important}
.topo{display:none}
/* bands */
section.band{padding:88px 0}
section.band.paper{background:var(--paper);color:var(--dark)}
section.band.paper2{background:var(--paper2);color:var(--dark)}
.paper .eyebrow,.paper2 .eyebrow,.sheet .eyebrow{color:var(--rust)}
.sec-head{display:flex;align-items:end;justify-content:space-between;gap:16px;margin-bottom:32px;flex-wrap:wrap}
.sec-head p{margin:12px 0 0;color:var(--muted);max-width:560px;font-size:17px}
.paper .sec-head p,.paper2 .sec-head p{color:var(--dmuted)}
.sec-head a{font-weight:800;text-decoration:none;white-space:nowrap}
.paper .sec-head a,.paper2 .sec-head a{color:var(--rust)}
.tiers{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
.tier{position:relative;display:flex;flex-direction:column;text-decoration:none;color:var(--dark);background:var(--card);border-radius:20px;padding:26px 24px 24px;overflow:hidden;box-shadow:0 1px 0 rgba(0,0,0,.04),0 10px 30px rgba(60,40,20,.08);transition:transform .2s,box-shadow .2s}
.tier:hover{transform:translateY(-4px);box-shadow:0 18px 40px rgba(60,40,20,.16)}
.tier .amt{font:900 clamp(46px,5.6vw,66px)/1 "Inter Tight",sans-serif;letter-spacing:-.04em;color:var(--dark)}
.tier .amt span{color:var(--blaze)}
.tier .lbl{font-weight:800;text-transform:uppercase;letter-spacing:.12em;font-size:12px;color:var(--rust);margin-bottom:10px}
.tier p{margin:10px 0 18px;color:var(--dmuted)}.tier .n{position:absolute;top:22px;right:22px;font-size:12px;font-weight:800;color:var(--dmuted);background:var(--paper);padding:5px 10px;border-radius:999px}
.stack{display:flex;margin-top:auto}.stack i{width:64px;height:64px;border-radius:50%;background:#fff;border:3px solid var(--card);box-shadow:0 2px 8px rgba(0,0,0,.12);overflow:hidden;margin-right:-14px;display:block}
.stack img{width:100%;height:100%;object-fit:contain;padding:6px}
.tier .go,.cat .go{font-weight:800;color:var(--rust);margin-top:16px}
.cats{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:14px}
.cat{position:relative;display:flex;flex-direction:column;text-decoration:none;color:var(--dark);background:var(--card);border-radius:18px;overflow:hidden;box-shadow:0 8px 24px rgba(60,40,20,.08);transition:transform .2s,box-shadow .2s}
.cat:hover{transform:translateY(-4px);box-shadow:0 16px 34px rgba(60,40,20,.16)}
.cat .pic{position:relative;aspect-ratio:1;background:#fff;display:flex;align-items:center;justify-content:center;overflow:hidden;border-bottom:1px solid #efe7da;color:var(--blaze)}
.cat .pic img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;padding:14px;transition:transform .35s}.cat:hover .pic img{transform:scale(1.06)}
.cat .pic .ico{width:40%;height:auto}
.cat div.t{padding:14px 14px 16px}.cat strong{font:800 17px/1.15 "Inter Tight",sans-serif}.cat span{font-size:12px;color:var(--dmuted);font-weight:700}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
/* product cards: light, like the social spec cards */
.card{display:flex;flex-direction:column;background:var(--card);color:var(--dark);border-radius:var(--r);overflow:hidden;scroll-margin-top:84px;box-shadow:0 1px 0 rgba(0,0,0,.04),0 10px 30px rgba(40,25,10,.10);transition:transform .2s,box-shadow .2s}
.card:hover{transform:translateY(-3px);box-shadow:0 18px 40px rgba(40,25,10,.18)}
.plate{position:relative;aspect-ratio:4/3;background:#fff;display:flex;align-items:center;justify-content:center;color:var(--blaze);overflow:hidden}
.plate .ico{width:30%;height:auto;color:#d9cdbb}
.plate img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;transition:transform .4s}
.card:hover .plate img{transform:scale(1.04)}
.chip{position:absolute;top:12px;z-index:1;font:800 11px/1 Inter,sans-serif;letter-spacing:.08em;text-transform:uppercase;padding:7px 10px;border-radius:999px}
.chip.c{left:12px;background:rgba(255,255,255,.92);color:var(--dark);box-shadow:0 1px 4px rgba(0,0,0,.12)}
.chip.t{right:12px;background:var(--dark);color:#fff}
.chip.top{left:12px;top:auto;bottom:12px;background:var(--blaze);color:#160a02}
.card .body{display:flex;flex-direction:column;gap:9px;padding:18px 20px 20px;flex:1}
.card .brand-line{font-size:12px;font-weight:800;letter-spacing:.12em;text-transform:uppercase;color:var(--rust)}
.card h3{font-size:22px}
.card p{margin:0;color:#3c362f}
.card ul{margin:2px 0 0;padding:12px 0 0;list-style:none;display:grid;gap:7px;font-size:14px;color:#4b443b;border-top:1px solid #eee6d9}
.card li{display:flex;gap:9px}.card li:before{content:"";flex:none;width:6px;height:6px;margin-top:8px;border-radius:50%;background:var(--blaze)}
.buy{margin-top:auto;padding-top:10px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.card .btn.ghost{background:transparent;color:var(--dark);box-shadow:inset 0 0 0 1.5px #cdbfa9}
.card .btn.ghost:hover{background:var(--paper)}
.paid{font-size:11px;color:var(--dmuted);font-weight:700;letter-spacing:.04em}
.store-note{margin:0}.card-note{margin:6px 0 0;font-size:14px;color:#3c362f;background:var(--paper);border-radius:10px;padding:10px 12px}.card-note b{color:var(--dark)}
.card a:not(.btn){color:var(--rust)}
.credit{font-size:11px;line-height:1.4;color:#8a8275;margin:0;order:9}.credit a{color:inherit!important;text-decoration:underline}
.notes{max-width:760px;margin:24px 0 0}.notes p{margin:0 0 14px}.notes h2{font-size:24px;margin:24px 0 10px}
/* guides */
.guides{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
.guide{position:relative;display:flex;flex-direction:column;justify-content:flex-end;min-height:420px;text-decoration:none;color:#fff;border-radius:22px;padding:26px;overflow:hidden;background:var(--panel);transition:transform .25s}
.guide:hover{transform:translateY(-4px)}
.guide.photo{background-size:cover!important;background-position:center!important}
.guide .num{display:none}
.guide .kick{display:inline-block;font:800 11px/1 Inter,sans-serif;letter-spacing:.12em;text-transform:uppercase;background:var(--blaze);color:#160a02;padding:7px 10px;border-radius:999px;margin-bottom:14px}
.guide h3{font-size:clamp(26px,2.6vw,32px);margin:0 0 10px;color:#fff}.guide p{margin:0;color:#e2dbcf;font-size:15px}
.guide .go{margin-top:18px;font-weight:800;color:var(--blaze2)}
/* how */
.how{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:28px}
.how div{padding-top:18px;border-top:2px solid var(--blaze)}.how h3{font-size:22px;margin-bottom:8px}.how p{margin:0;color:var(--muted)}
.drop{position:relative;display:grid;grid-template-columns:1.1fr .9fr;gap:28px;align-items:center;border-radius:24px;padding:48px;overflow:hidden;background:var(--panel) center/cover no-repeat}
.drop>*{position:relative}.drop p{color:#e2dbcf;margin:12px 0 0}
.drop .soon{display:flex;flex-wrap:wrap;gap:10px}
/* page heroes */
.ghero{position:relative;overflow:hidden;background:radial-gradient(900px 400px at 90% 0%,rgba(255,107,26,.16),transparent 60%),var(--bg)}
.ghero .wrap{position:relative;padding-top:64px;padding-bottom:52px}
.ghero.photo{background-size:cover!important}.ghero.photo .wrap{padding-top:120px;padding-bottom:60px}
.ghero h1{font-size:clamp(38px,6.4vw,74px);margin-top:14px;max-width:960px}
.ghero .dek{font-size:clamp(17px,2.1vw,21px);color:#e0d9cc;margin:18px 0 0;max-width:700px}
.meta-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:22px}
.pill{font-size:13px;font-weight:700;padding:7px 13px;border-radius:999px;background:rgba(255,255,255,.1);border:1px solid rgba(255,255,255,.16);color:#e8e1d5;backdrop-filter:blur(6px)}
.jump{display:flex;gap:8px;flex-wrap:wrap;margin-top:22px}
.jump a{font-weight:800;font-size:14px;text-decoration:none;color:#160a02;padding:9px 15px;border-radius:999px;background:var(--blaze)}
.jump a+a{background:rgba(255,255,255,.12);color:#fff}.jump a:hover{filter:brightness(1.1)}
.faceoff{display:flex;align-items:center;gap:10px;margin-top:28px;max-width:620px}
.faceoff figure{margin:0;flex:1;background:#fff;border-radius:16px;overflow:hidden;box-shadow:0 14px 34px rgba(0,0,0,.35)}
.faceoff img{width:100%;aspect-ratio:4/3;object-fit:contain;padding:10px}
.faceoff figcaption{background:var(--card);color:var(--dark);font:800 14px/1.2 "Inter Tight",sans-serif;padding:10px 12px;border-top:1px solid #eee6d9}
.faceoff .vs{flex:none;width:44px;height:44px;border-radius:50%;background:var(--blaze);color:#160a02;display:grid;place-items:center;font:900 15px/1 "Inter Tight",sans-serif}
.crumbs{font-size:13px;color:#cfc8bb;margin:0 0 6px}.crumbs a{color:#cfc8bb;text-decoration:none}.crumbs a:hover{color:#fff}
/* light reading sheet for guides, posts and listings */
.sheet{background:var(--paper);color:var(--dark)}
.sheet a{color:var(--rust)}.sheet .btn{color:#160a02}
.sheet .muted{color:var(--dmuted)}
.disclosure{font-size:13px;color:var(--dmuted);border-left:3px solid var(--blaze);padding:4px 0 4px 14px;margin:0;max-width:820px}
.prose{max-width:740px;font-size:18px;line-height:1.7;color:#2b2621}.prose p{margin:0 0 18px}
.post>p,.post>.tbl{max-width:760px}.post>.tbl{max-width:920px}
.post h2{font-size:clamp(28px,3.8vw,40px);margin:56px 0 16px;color:var(--dark);max-width:820px}
.post .grid{margin:24px 0 8px}
.tbl{overflow-x:auto;margin:8px 0 28px;background:var(--card);border-radius:16px;box-shadow:0 10px 30px rgba(40,25,10,.08);max-width:920px}
.tbl table{border-collapse:collapse;width:100%;font-size:15px;line-height:1.45}
.tbl th,.tbl td{text-align:left;padding:13px 16px;vertical-align:top;border-bottom:1px solid #eee6d9}
.tbl thead th{background:var(--dark);color:#fff;font:800 14px/1.3 "Inter Tight",Inter,sans-serif;letter-spacing:.01em;white-space:nowrap}
.tbl thead th:first-child{color:var(--blaze)}
.tbl tbody td:first-child{font-weight:800;color:var(--dark);font-size:13px;text-transform:uppercase;letter-spacing:.06em;width:24%}
.tbl tbody tr:nth-child(even){background:#faf6ef}.tbl tbody tr:last-child td{border-bottom:0}
.tier-head{display:flex;align-items:baseline;gap:14px;margin:64px 0 22px;scroll-margin-top:84px}
.tier-head h2{font-size:clamp(30px,4.4vw,44px)}.tier-head span{color:var(--dmuted);font-weight:800;background:var(--card);padding:5px 12px;border-radius:999px;font-size:13px}
.kitbar{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;background:var(--dark);color:var(--ink);border-radius:var(--r);padding:22px 24px;margin:28px 0}
.kitbar strong{font:900 30px/1 "Inter Tight",sans-serif;letter-spacing:-.02em}.kitbar strong em{font-style:normal;color:var(--blaze)}.kitbar .muted{color:var(--muted)}
.outro{margin:48px 0 0;padding:24px 26px;border-radius:var(--r);background:var(--card);color:#2b2621;font-size:17px;max-width:820px;box-shadow:0 8px 24px rgba(40,25,10,.06)}
.answer{max-width:820px;margin:28px 0 0;padding:24px 26px;border-radius:20px;background:var(--dark);font-size:17px;color:var(--ink);box-shadow:0 16px 40px rgba(20,12,4,.22);position:relative;overflow:hidden}
.answer>*{position:relative;z-index:1}.answer:after{content:"";z-index:0;pointer-events:none;position:absolute;right:-60px;top:-60px;width:180px;height:180px;border-radius:50%;background:radial-gradient(circle,rgba(255,107,26,.35),transparent 70%)}
.answer p{margin:0;position:relative}.answer .quick{font:800 clamp(20px,2.4vw,24px)/1.3 "Inter Tight",Inter,sans-serif;color:#fff;letter-spacing:-.01em}.answer .detail{margin-top:12px;font-size:16px;color:#d9d2c3}
.answer strong{display:flex;align-items:center;gap:9px;font:800 12px/1 Inter,sans-serif;letter-spacing:.14em;text-transform:uppercase;color:var(--blaze);margin-bottom:12px;position:relative}.answer strong:before{content:"";width:22px;height:2px;background:currentColor}
.faq{margin:64px 0 0;max-width:820px}.faq h2{font-size:clamp(28px,4vw,40px);margin-bottom:18px}
.faq details{background:var(--card);border-radius:14px;padding:18px 20px;margin-bottom:10px;box-shadow:0 4px 14px rgba(40,25,10,.05)}
.faq summary{cursor:pointer;font-weight:800;font-size:17px;list-style:none;display:flex;justify-content:space-between;gap:14px}
.faq summary::-webkit-details-marker{display:none}.faq summary:after{content:"+";color:var(--blaze);font-size:22px;line-height:1;transition:transform .2s}
.faq details[open] summary:after{transform:rotate(45deg)}.faq details p{margin:10px 0 0;color:#3c362f}
.related{margin:72px 0 0}.related h2{font-size:clamp(28px,4vw,40px);margin-bottom:20px}
/* post cards */
.posts{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
.postcard{display:flex;flex-direction:column;gap:9px;text-decoration:none;color:var(--dark);background:var(--card);border-radius:var(--r);padding:0 0 22px;overflow:hidden;box-shadow:0 10px 30px rgba(40,25,10,.09);transition:transform .2s,box-shadow .2s}
.postcard:hover{transform:translateY(-4px);box-shadow:0 18px 40px rgba(40,25,10,.18)}
.postcard>*:not(.thumb){margin-left:22px;margin-right:22px}
.postcard h3{font-size:21px}.postcard p{margin:0;color:var(--dmuted);font-size:15px}
.postcard .tag{font:800 11px/1 Inter,sans-serif;letter-spacing:.12em;text-transform:uppercase;color:var(--rust);margin-top:8px}
.thumb{display:block;width:100%;aspect-ratio:16/10;object-fit:cover;background:var(--paper2);overflow:hidden}
img.thumb{transition:transform .4s}.postcard:hover img.thumb{transform:scale(1.04)}
div.thumb{display:flex;align-items:center;gap:0;background:#fff;position:relative}
div.thumb img{flex:1;width:0;height:100%;object-fit:contain;padding:14px}
div.thumb img+img{border-left:1px solid #f0e8dc}
div.thumb .vs{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);width:34px;height:34px;border-radius:50%;background:var(--blaze);color:#160a02;display:grid;place-items:center;font:900 12px/1 "Inter Tight",sans-serif;box-shadow:0 0 0 4px #fff}
div.thumb.three .vs{display:none}
div.thumb.type{flex-direction:column;align-items:flex-start;justify-content:center;gap:2px;padding:20px 24px;background:var(--dark);color:#fff;background-image:radial-gradient(circle at 85% 15%,rgba(255,107,26,.35),transparent 55%)}
div.thumb.type .k{font:800 11px/1 Inter,sans-serif;letter-spacing:.14em;text-transform:uppercase;color:var(--blaze);margin-bottom:10px}
div.thumb.type b{font:900 clamp(24px,2.6vw,32px)/1.02 "Inter Tight",sans-serif;letter-spacing:-.03em}
div.thumb.type i{font:italic 800 14px/1.3 Inter,sans-serif;color:var(--blaze)}
.page{padding:64px 0 72px;max-width:760px}.page h1{font-size:clamp(40px,7vw,68px);margin-bottom:22px}.page p{color:#2b2621;font-size:18px}.page h2{font-size:28px}
footer{padding:56px 0 64px;color:var(--muted);font-size:14px;background:#0c0b0a}
footer .cols{display:flex;justify-content:space-between;align-items:center;gap:24px;flex-wrap:wrap}
footer a{color:var(--muted);text-decoration:none}footer a:hover{color:var(--ink)}
footer .links{display:flex;gap:18px;flex-wrap:wrap}
footer .fine{margin-top:24px;padding-top:20px;border-top:1px solid var(--line);font-size:13px}
/* motion, only when the reader allows it */
@media (prefers-reduced-motion:no-preference){.js .rv{opacity:0;transform:translateY(18px);transition:opacity .6s ease,transform .6s ease}.js .rv.in{opacity:1;transform:none}
 .hero h1,.hero .lead,.hero .ctas,.fresh{animation:up .8s both}.hero .lead{animation-delay:.08s}.hero .ctas{animation-delay:.16s}.fresh{animation-delay:.24s}
 @keyframes up{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}}
@media (min-width:1000px){.ghero .wrap:has(>.faceoff){display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,.8fr);column-gap:56px}
 .ghero .wrap:has(>.faceoff)>*{grid-column:1}.ghero .wrap>.faceoff{grid-column:2;grid-row:1/span 5;align-self:end;margin:0}.ghero .wrap>.faceoff+.pcred{grid-column:2;grid-row:6}
 .ghero .wrap:has(>.faceoff) h1{font-size:clamp(38px,4.6vw,64px)}}
/* screenshot mode */
.still *{animation:none!important}html.still{scroll-behavior:auto}
.pcred{display:block;font-size:10.5px;line-height:1.35;color:#8a8275;margin:6px 22px 0}.ghero .pcred{margin:8px 0 0;color:#bdb5a7}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
@media (max-width:1060px){.cats{grid-template-columns:repeat(3,minmax(0,1fr))}.hero .wrap{grid-template-columns:1fr;align-items:start}.fresh{max-width:560px}}
@media (max-width:960px){.posts,.grid,.guides{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:760px){.hero .wrap{padding-top:72px;padding-bottom:48px;min-height:0;gap:30px}.hero.photo{background-position:70% 50%!important}
 .tiers,.how,.drop,.posts,.grid,.guides{grid-template-columns:minmax(0,1fr)}.cats{grid-template-columns:repeat(2,minmax(0,1fr))}
 section.band{padding:60px 0}.drop{padding:28px}.top .wrap{gap:8px}.top nav a{padding:7px 8px;font-size:13px}.brand span{display:none}
 .guide{min-height:340px}.ghero.photo .wrap{padding-top:84px}.prose{font-size:17px}.faceoff .vs{width:36px;height:36px}
 .tbl tbody td:first-child{width:auto}}
"""

FONTS = ('<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
         '<link href="https://fonts.googleapis.com/css2?family=Inter+Tight:wght@700;800;900&family=Inter:wght@400;600;700;800&display=swap" rel="stylesheet">')

def rel(cur, target):
    """Relative link from page path `cur` (like /a/b/) to site path `target` (like /x/ or /#id)."""
    depth = len([p for p in cur.strip("/").split("/") if p])
    prefix = "../" * depth or "./"
    t = target.lstrip("/")
    if PREVIEW:
        base, _, frag = t.partition("#")
        if base == "" or base.endswith("/"): base += "index.html"
        t = base + ("#" + frag if frag else "")
    return prefix + t

BASE = site["base_url"].rstrip("/")
ORG = {"@type": "Organization", "@id": BASE + "/#org", "name": "True EDC", "url": BASE + "/",
       "logo": BASE + "/og.png", "sameAs": [site["pinterest"], site["instagram"]],
       "parentOrganization": {"@type": "Organization", "name": "ROI Targeting LLC"}}

def jsonld(obj):
    return '<script type="application/ld+json">' + json.dumps(obj, ensure_ascii=False).replace("</", "<\\/") + "</script>"

def crumbs_ld(trail):
    """trail: list of (name, path) from Home to this page."""
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i, "name": n, "item": BASE + p} for i, (n, p) in enumerate(trail, 1)]}

def crumbs_html(path, trail):
    L = lambda t: esc(rel(path, t))
    parts = [f'<a href="{L(p)}">{esc(n)}</a>' for n, p in trail[:-1]] + [esc(trail[-1][0])]
    return '<nav class="crumbs" aria-label="Breadcrumb">' + " / ".join(parts) + "</nav>"

def itemlist_ld(name, path, items):
    return {"@context": "https://schema.org", "@type": "ItemList", "name": name, "url": BASE + path,
            "numberOfItems": len(items), "itemListElement": [
                {"@type": "ListItem", "position": i, "name": p["name"], "url": f"{BASE}{path}#{p['id']}"}
                for i, p in enumerate(items, 1)]}

def faq_ld(faq):
    return {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": x["q"], "acceptedAnswer": {"@type": "Answer", "text": plain(x["a"])}} for x in faq]}

def faq_html(faq, path="/"):
    if not faq: return ""
    return ('<section class="faq"><h2>Questions people ask</h2>' + "".join(
        f'<details><summary>{esc(x["q"])}</summary><p>{rich(x["a"], path)}</p></details>' for x in faq) + "</section>")

def answer_html(text, quick=None):
    if not text: return ""
    if quick:
        return (f'<div class="answer"><strong>Quick answer</strong><p class="quick">{esc(quick)}</p>'
                f'<p class="detail">{esc(text)}</p></div>')
    return f'<div class="answer"><strong>The short answer</strong>{esc(text)}</div>'

def page(title, description, body, path, ld=(), og_type="website", published=None):
    ROBOTS = '<meta name="robots" content="noindex,nofollow">' if PREVIEW else '<meta name="robots" content="index,follow,max-image-preview:large">'
    canonical = BASE + path
    L = lambda t: esc(rel(path, t))
    nav = (f'<a class="hot" href="{L("/best-edc-gifts-2026/")}">Gift guide</a><a href="{L("/#budget")}">Budget</a>'
           f'<a href="{L("/#gear")}">Gear</a><a href="{L("/blog/")}">Blog</a><a href="{L("/about/")}">About</a>')
    ld_html = "".join(jsonld(x) for x in ld)
    art = f'<meta property="article:published_time" content="{published}">' if published else ""
    brand = f'<a class="brand" href="{L("/")}">{LOGO}<span>TRUE<b>EDC</b></span></a>'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<!-- Google tag (gtag.js): visitor counts -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-7GK8RS46ME"></script>
<script>window.dataLayer=window.dataLayer||[];function gtag(){{dataLayer.push(arguments);}}gtag('js',new Date());gtag('config','G-7GK8RS46ME');</script>
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="p:domain_verify" content="7c7e33527bbc4a9db4a0926ce592402d"/>
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="theme-color" content="#0e0e0d">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{esc(canonical)}"><meta property="og:type" content="{og_type}"><meta property="og:site_name" content="True EDC">
<meta property="og:image" content="{BASE}/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">{art}
<meta name="twitter:card" content="summary_large_image">{ROBOTS}
<!-- Awin publisher site: True EDC -->
<link rel="alternate" type="text/plain" title="llms.txt" href="{L('/llms.txt')}">
{ld_html}
<link rel="alternate" type="application/rss+xml" title="True EDC" href="{L('/feed.xml')}">
{FONTS}
<style>{CSS}</style>
<script>document.documentElement.classList.add(/still/.test(location.search)?"still":"js")</script>
</head><body>
<header class="top"><div class="wrap">{brand}<nav>{nav}</nav></div></header>
<main>
{body}
</main>
<footer><div class="wrap">
<div class="cols">{brand}
<div class="links"><a href="{L('/best-edc-gifts-2026/')}">Gift guide</a><a href="{L('/blog/')}">Blog</a><a href="{L('/about/')}">About</a><a href="{L('/disclosure/')}">Affiliate disclosure</a><a href="{L('/privacy/')}">Privacy</a><a href="{esc(site['pinterest'])}" rel="noopener">Pinterest</a><a href="{esc(site['instagram'])}" rel="noopener">Instagram</a></div>
</div>
<p class="fine">{esc(AMAZON_LINE)} Links marked "paid link" may earn us a commission. Header and blog photos are from Unsplash and show the setting. Product photos are credited on their product cards, and a note says when the finish or edition shown differs from the one linked. © {site['year']} True EDC</p>
</div></footer>
<script>(function(){{var els=document.querySelectorAll(".card,.postcard,.tier,.cat,.guide,.tbl,.faq details,.how div");if(!("IntersectionObserver" in window)||/still/.test(location.search)){{return}}var io=new IntersectionObserver(function(es){{es.forEach(function(e){{if(e.isIntersecting){{e.target.classList.add("in");io.unobserve(e.target)}}}})}},{{rootMargin:"0px 0px -6% 0px"}});els.forEach(function(el){{var r=el.getBoundingClientRect();if(r.top<innerHeight){{return}}el.classList.add("rv");io.observe(el)}})}})();</script>
</body></html>"""

def store_url(st):
    """Awin tracking link to the brand's own store (publisher 3157040)."""
    return f"https://www.awin1.com/cread.php?awinmid={st['awin_mid']}&awinaffid=3157040&ued={urllib.parse.quote(st['url'], safe='')}"

def short_date(iso):
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][m-1]} {d}"

def buy_row(p):
    amz = (f'<a class="btn{" ghost" if p.get("store") else ""}" href="{esc(amazon_url(p["asin"]))}" rel="sponsored nofollow noopener" target="_blank">Check price on Amazon</a>'
           if p.get("asin") else "")
    st = p.get("store")
    if not st:
        return f'<div class="buy">{amz}<span class="paid">Paid link</span></div>'
    own = f'<a class="btn" href="{esc(store_url(st))}" rel="sponsored nofollow noopener" target="_blank">${st["price"]:.2f} at {esc(st["name"])}</a>'
    sale = ""
    if st.get("was") and st["was"] > st["price"]:
        sale = f' That is {round((1 - st["price"] / st["was"]) * 100)}% off its ${st["was"]:.2f} list price.'
    return (f'<div class="buy">{own}{amz}</div>'
            f'<p class="paid store-note">Paid link{"s" if amz else ""}. {esc(st["name"])} price checked {short_date(st["checked"])}; it can change.{sale}</p>')

def product_card(p, top=False, show_tier=True, note=None, path="/"):
    facts = "".join(f"<li>{esc(f)}</li>" for f in p["facts"])
    chips = f'<span class="chip c">{esc(p["category"])}</span>'
    if show_tier: chips += f'<span class="chip t">{esc(tier_label(p["price"]))}</span>'
    if top: chips += '<span class="chip top">Top pick</span>'
    alias = "".join(f'<span id="{esc(a)}"></span>' for a in p.get("old_ids", []))  # keeps old pin links landing on the swap
    return f"""<article class="card" id="{esc(p['id'])}">{alias}
<div class="plate">{plate_art(p)}{chips}</div>
<div class="body">
{photo_credit(p)}<div class="brand-line">{esc(p['brand'])}</div>
<h3>{esc(p['name'])}</h3>
<p>{esc(p['pitch'])}</p>
<ul>{facts}</ul>
{f'<p class="card-note">{rich(note, path)}</p>' if note else ""}{buy_row(p)}
</div></article>"""

def photo_credit(p):
    if not p.get("image"): return ""
    bits = []
    if p.get("image_note"): bits.append(esc(p["image_note"]))
    if p.get("image_author"):
        who = esc(p["image_author"])
        if p.get("image_page"): who = f'<a href="{esc(p["image_page"])}" rel="nofollow noopener" target="_blank">{who}</a>'
        lic = esc(p.get("image_license", ""))
        if p.get("image_license_url"): lic = f'<a href="{esc(p["image_license_url"])}" rel="nofollow noopener" target="_blank">{lic}</a>'
        bits.append(f"Photo: {who}" + (f", {lic}" if lic else ""))
    elif p.get("image_source"):
        bits.append(f"Photo: {esc(p['image_source'])}")
    return f'<div class="credit">{" · ".join(bits)}</div>' if bits else ""

def plate_art(p):
    if p.get("image"):  # licensed source only, see module docstring
        fit = p.get("image_fit", "cover")
        style = f'object-fit:{fit};object-position:{esc(p.get("image_pos", "50% 50%"))}'
        if fit == "contain": style += ";background:#fff;padding:12px"
        return f'<img src="{esc(asset(p["image"]))}" alt="{esc(p.get("image_alt") or p["name"])}" loading="lazy" style="{style}">'
    return icon(CAT_ICON.get(p['category'], 'spark'))

def latest_checked(ids):
    return max(products[i]["checked"] for i in ids if i in products)

def short_credit(items):
    """One small credit line for licensed photos that need one (CC BY, CC BY-SA), e.g. under a face-off."""
    bits = list(dict.fromkeys(f'{esc(p["image_author"])} ({esc(p.get("image_license", ""))})' for p in items
                              if p.get("image") and not free_photo(p) and p.get("image_author")))
    return f'<span class="pcred">Photos: {", ".join(bits)}, via Wikimedia Commons</span>' if bits else ""

def short_name(p):
    """Product name without its brand, for type cards (Leatherman Rev -> Rev)."""
    n = p["name"]
    return n[len(p["brand"]):].strip() if n.lower().startswith(p["brand"].lower() + " ") else n

def fit_style(p):
    return "object-fit:cover;padding:0" if p.get("image_fit", "cover") == "cover" else "object-fit:contain"

def faceoff_html(items):
    """Side-by-side product photos for comparison heroes (only photos that need no credit line beside them)."""
    items = items[:3]
    if len(items) < 2 or not all(p.get("image") for p in items): return ""
    figs = [f'<figure><img src="{esc(asset(p["image"]))}" alt="{esc(p.get("image_alt") or p["name"])}" style="{fit_style(p)}"><figcaption>{esc(p["name"])}</figcaption></figure>' for p in items]
    joined = '<span class="vs">VS</span>'.join(figs) if len(items) == 2 else "".join(figs)
    return f'<div class="faceoff">{joined}</div>{short_credit(items)}'

def ghero(eyebrow, title, dek, pills, extra="", crumbs="", photo=None):
    pills_html = "".join(f'<span class="pill">{esc(p)}</span>' for p in pills)
    cls = "ghero photo" if photo else "ghero"
    return (f'<section class="{cls}"{photo_bg(photo)}>{TOPO}<div class="wrap">{crumbs}<span class="eyebrow">{esc(eyebrow)}</span>'
            f'<h1>{esc(title)}</h1><p class="dek">{esc(dek)}</p><div class="meta-row">{pills_html}</div>{extra}</div></section>')

def build_guide(g):
    ids = [i for i in g["products"] if i in products]
    missing = [i for i in g["products"] if i not in products]
    if missing: print(f"WARN {g['slug']}: unknown products {missing}", file=sys.stderr)
    path = f"/{g['slug']}/"
    checked = nice_date(latest_checked(ids))
    top = g.get("top_pick")
    eyebrow = {"holiday": "Holiday gift guide", "evergreen": "Buying guide"}.get(g.get("season"), "Guide")
    intro = "".join(f"<p>{esc(t.replace('{checked}', checked))}</p>" for t in g["intro"])
    warnings, body, jump = [], [], ""
    if g["mode"] == "tiers":
        present = [(s, l) for s, l, _ in TIERS if any(tier_slug(products[i]["price"]) == s for i in ids)]
        jump = ('<div class="jump">' + "".join(f'<a href="#{s}">{esc(l)}</a>' for s, l in present)
                + "".join(f'<a href="{esc(h)}">{esc(l)}</a>' for l, h in g.get("jump_extra", [])) + "</div>")
        for s, l, _ in TIERS:
            items = [products[i] for i in ids if tier_slug(products[i]["price"]) == s]
            if not items: continue
            body.append(f'<div class="tier-head" id="{s}"><h2>{esc(l)}</h2><span>{len(items)} pick{"s" if len(items) > 1 else ""}</span></div>')
            body.append('<div class="grid">' + "".join(product_card(p, top=p["id"] == top, show_tier=False) for p in items) + "</div>")
    elif g["mode"] == "under":
        over = [products[i]["name"] for i in ids if products[i]["price"] > g["max_price"]]
        if over: warnings.append(f"{g['slug']}: over ${g['max_price']}: {over}")
        ok = [products[i] for i in ids if products[i]["price"] <= g["max_price"]]
        body.append(f'<div class="tier-head"><h2>The picks</h2><span>{len(ok)} under ${g["max_price"]}</span></div>')
        body.append('<div class="grid">' + "".join(product_card(p, top=p["id"] == top, show_tier=False) for p in ok) + "</div>")
    elif g["mode"] == "kit":
        items = [products[i] for i in ids]
        total = sum(p["price"] for p in items)
        if total > g["budget"]: warnings.append(f"{g['slug']}: kit total ${total:.2f} is over ${g['budget']}")
        body.append(f'<div class="kitbar"><strong>{len(items)} pieces. <em>Under ${g["budget"]}.</em></strong>'
                    f'<span class="muted">Priced together on {checked}. Prices move, so check each one.</span></div>')
        body.append('<div class="grid">' + "".join(product_card(p, top=p["id"] == top) for p in items) + "</div>")
    body.append(f'<div class="outro">{esc(g["outro"])}</div>')
    body.append(f'<p class="muted" style="margin:18px 0 0;font-size:14px">Prices checked {checked}. Prices and stock change, so the button always shows today\'s price on Amazon.</p>')
    for w in warnings: print("WARN", w, file=sys.stderr)
    body.append(faq_html(g.get("faq", []), path))
    body.append(related_html(path, g.get("related", [])))
    dek = g["description"].replace("{checked}", checked)
    trail = [("Home", "/"), ("Guides", "/#guides"), (g["short"], path)]
    html_ = (ghero(eyebrow, g["title"], dek, [f"Checked {checked}", f"{len(ids)} real products", "Affiliate links labeled"], jump,
                   crumbs_html(path, trail), PHOTOS.get("guides", {}).get(g["slug"]))
             + f'<div class="sheet"><div class="wrap" style="padding-top:40px;padding-bottom:88px"><p class="disclosure">{esc(FTC_LINE)} {esc(AMAZON_LINE)}</p>'
             + answer_html(g.get("answer", "").replace("{checked}", checked))
             + f'<div class="prose" style="margin-top:28px">{intro}</div>{"".join(body)}</div></div>')
    ld = [crumbs_ld(trail[:1] + trail[2:]), itemlist_ld(g["title"], path, [products[i] for i in ids]),
          {"@context": "https://schema.org", "@type": "Article", "headline": g["title"], "description": dek,
           "datePublished": "2026-11-15", "dateModified": guide_modified(g), "author": ORG, "publisher": ORG,
           "mainEntityOfPage": BASE + path, "image": BASE + "/og.png"}]
    if g.get("faq"): ld.append(faq_ld(g["faq"]))
    return path, page(f"{g['title']} | True EDC", dek, html_, path, ld, "article"), warnings

def guide_modified(g):
    return max([latest_checked([i for i in g["products"] if i in products])] + ([g["updated"]] if g.get("updated") else []))

def post_modified(po):
    items = post_products(po)
    return max([p["checked"] for p in items] + [po["date"]] + ([po["updated"]] if po.get("updated") else []))

def page_title(slug):
    for g in guides:
        if g["slug"] == slug: return g["title"], g["description"].replace("{checked}", nice_date(latest_checked(g["products"]))), f"/{slug}/"
    for p in posts:
        if p["slug"] == slug: return p["title"], p["description"], f"/blog/{slug}/"
    for cs, label, _, blurb in CATS:  # gear pages, e.g. "gear/flashlights"
        if slug == f"gear/{cs}":
            path = f"/gear/{cs}/"
            return (f"Best EDC {label.lower()}" if cs != "keychain" else "EDC keychain gear"), META_DESC.get(path, blurb), path
    return None

def related_html(path, slugs):
    L = lambda t: esc(rel(path, t))
    cards = []
    for sl in slugs:
        r = page_title(sl)
        if not r: print("WARN unknown related", sl, file=sys.stderr); continue
        t, d, p = r
        po = next((x for x in posts if x["slug"] == sl), None)
        thumb = post_thumb(po) if po else ""
        if not thumb:
            ph = PHOTOS.get("guides", {}).get(sl) or PHOTOS.get("pages", {}).get(p)
            thumb = f'<img class="thumb" src="{esc(photo_url(ph, 800))}" alt="{esc(ph["alt"])}" loading="lazy" style="object-position:{ph.get("pos", "50% 50%")}">' if ph else ""
        cards.append(f'<a class="postcard" href="{L(p)}">{thumb}<span class="tag">Read next</span><h3>{esc(t)}</h3><p>{esc(d)}</p></a>')
    return f'<section class="related"><h2>Keep reading</h2><div class="posts">{"".join(cards)}</div></section>' if cards else ""

def post_products(po):
    seen, out = set(), []
    for sec in po["sections"]:
        for i in sec.get("products", []):
            if i in products and i not in seen: seen.add(i); out.append(products[i])
    return out

def build_post(po):
    path = f"/blog/{po['slug']}/"
    items = post_products(po)
    checked = nice_date(latest_checked([p["id"] for p in items])) if items else nice_date(po["date"])
    secs = []
    for sec in po["sections"]:
        secs.append(f'<h2 id="{esc(sec["h2"].lower().replace(" ", "-").replace(":", "").replace("(", "").replace(")", ""))}">{esc(sec["h2"])}</h2>')
        secs.append("".join(f"<p>{rich(t, path)}</p>" for t in sec["paras"]))
        if sec.get("table"):  # optional simple table: {"head": [...], "rows": [[...], ...]}
            tb = sec["table"]
            secs.append('<div class="tbl"><table><thead><tr>' + "".join(f"<th>{rich(h, path)}</th>" for h in tb["head"])
                        + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{rich(c, path)}</td>" for c in r) + "</tr>"
                        for r in tb["rows"]) + "</tbody></table></div>")
        ps = [products[i] for i in sec.get("products", []) if i in products]
        missing = [i for i in sec.get("products", []) if i not in products]
        if missing: print("WARN", po["slug"], "unknown products", missing, file=sys.stderr)
        notes = po.get("card_notes", {})
        if ps: secs.append('<div class="grid">' + "".join(product_card(p, note=notes.get(p["id"]), path=path) for p in ps) + "</div>")
    trail = [("Home", "/"), ("Blog", "/blog/"), (po["title"], path)]
    pills = [f"{po['tag']}", f"Updated {checked}"] + ([f"{len(items)} real products", "Affiliate links labeled"] if items else [])
    face = faceoff_html([products[i] for i in po["sections"][0].get("products", []) if i in products]) if po.get("tag") == "Comparison" else ""
    body = (ghero("True EDC blog", po["title"], po["description"], pills, face, crumbs_html(path, trail), PHOTOS.get("posts", {}).get(po["slug"]))
            + '<div class="sheet"><div class="wrap" style="padding-top:40px;padding-bottom:88px">'
            + (f'<p class="disclosure">{esc(FTC_LINE)} {esc(AMAZON_LINE)}</p>' if items else "")
            + answer_html(po["answer"], po.get("quick"))
            + f'<div class="post prose" style="max-width:none">{"".join(secs)}</div>'
            + (f'<p class="muted" style="margin:28px 0 0;font-size:14px">Listings checked {checked}. Prices and stock change, so the buttons always show today\'s price on Amazon.</p>' if items else "")
            + faq_html(po.get("faq", []), path) + related_html(path, po.get("related", [])) + "</div></div>")
    modified = post_modified(po)
    ld = [crumbs_ld(trail),
          {"@context": "https://schema.org", "@type": "BlogPosting", "headline": po["title"], "description": po["description"],
           "datePublished": po["date"], "dateModified": modified, "author": ORG, "publisher": ORG,
           "mainEntityOfPage": BASE + path, "image": BASE + "/og.png", "articleSection": po["tag"]}]
    if items: ld.append(itemlist_ld(po["title"], path, items))
    if po.get("faq"): ld.append(faq_ld(po["faq"]))
    return path, page(po.get("seo_title") or f"{po['title']} | True EDC", po["description"], body, path, ld, "article", po["date"])

def post_thumb(p):
    if p.get("tag") == "Comparison":
        items = [products[i] for i in p["sections"][0].get("products", []) if i in products]
        if len(items) in (2, 3) and all(x.get("image") for x in items):
            imgs = "".join(f'<img src="{esc(asset(x["image"]))}" alt="{esc(x.get("image_alt") or x["name"])}" loading="lazy" style="{fit_style(x)}">' for x in items)
            return f'<div class="thumb{" three" if len(items) == 3 else ""}">{imgs}<span class="vs">VS</span></div>{short_credit(items)}'
        if len(items) in (2, 3):  # no photo for every product: a type card, like the social spec cards
            names = '<i>vs</i>'.join(f'<b>{esc(short_name(x))}</b>' for x in items)
            ph = PHOTOS.get("posts", {}).get(p["slug"])
            bg = (f' style="background:linear-gradient(100deg,rgba(18,17,15,.92) 0%,rgba(18,17,15,.7) 60%,rgba(18,17,15,.45) 100%),url({esc(photo_url(ph, 800))}) {ph.get("pos", "50% 50%")}/cover"' if ph else "")
            return f'<div class="thumb type"{bg}><span class="k">{esc(items[0]["brand"]) if len({x["brand"] for x in items}) == 1 else "Side by side"}</span>{names}</div>'
    ph = PHOTOS.get("posts", {}).get(p["slug"])
    if not ph: return ""
    return f'<img class="thumb" src="{esc(photo_url(ph, 800))}" alt="{esc(ph["alt"])}" loading="lazy" style="object-position:{ph.get("pos", "50% 50%")}">'

def postcards(path, items):
    L = lambda t: esc(rel(path, t))
    return '<div class="posts">' + "".join(
        f'<a class="postcard" href="{L("/blog/" + p["slug"] + "/")}">{post_thumb(p)}<span class="tag">{esc(p["tag"])}</span>'
        f'<h3>{esc(p["title"])}</h3><p>{esc(p["description"])}</p></a>' for p in items) + "</div>"

def blog_index():
    path = "/blog/"
    trail = [("Home", "/"), ("Blog", path)]
    dek = "Plain-English buying guides and comparisons for everyday carry gear: knives, lights, multitools and gifts."
    body = (ghero("True EDC blog", "The EDC blog", dek, [f"{len(posts)} posts", "Real products only"], "", crumbs_html(path, trail),
                  PHOTOS.get("pages", {}).get(path))
            + f'<div class="sheet"><div class="wrap" style="padding-top:48px;padding-bottom:88px">{postcards(path, posts)}</div></div>')
    ld = [crumbs_ld(trail), {"@context": "https://schema.org", "@type": "Blog", "name": "The True EDC blog", "url": BASE + path,
          "publisher": ORG, "blogPost": [{"@type": "BlogPosting", "headline": p["title"], "url": f"{BASE}/blog/{p['slug']}/",
          "datePublished": p["date"]} for p in posts]}]
    return path, page("The EDC Blog: Buying Guides and Comparisons | True EDC", dek, body, path, ld)

def listing_page(path, eyebrow, title, dek, items, trail_mid=None):
    ex = GEAR_EXTRA.get(path, {})
    cards = "".join(product_card(p, note=ex.get("card_notes", {}).get(p["id"]), path=path) for p in items)
    notes = "".join(f"<p>{rich(t, path)}</p>" for t in ex.get("notes", []))
    checked = nice_date(latest_checked([p["id"] for p in items]))
    trail = [("Home", "/"), trail_mid, (title, path)]
    body = (ghero(eyebrow, title, dek, [f"{len(items)} pick{'s' if len(items) > 1 else ''}", f"Checked {checked}"], "",
                  crumbs_html(path, trail), PHOTOS.get("pages", {}).get(path))
            + f'<div class="sheet"><div class="wrap" style="padding-top:40px;padding-bottom:88px"><p class="disclosure">{esc(FTC_LINE)} {esc(AMAZON_LINE)}</p>'
            + (f'<div class="notes prose">{notes}</div>' if notes else "")
            + f'<div class="grid" style="margin-top:28px">{cards}</div>' + faq_html(ex.get("faq", []), path) + '</div></div>')
    ld = [crumbs_ld([trail[0], trail[2]]), itemlist_ld(title, path, items)]
    if ex.get("faq"): ld.append(faq_ld(ex["faq"]))
    return page(f"{title} | True EDC", META_DESC.get(path, dek), body, path, ld)

ALL_BLURB = "Every knife, light, multitool, pen, watch and clip we recommend, in one place, grouped by type and sorted by price."

META_DESC = {  # search descriptions for listing pages (SEO fixes, Nov 20 2026)
    "/gear/": "Every piece of everyday carry gear True EDC recommends, from keychain lights to full size multitools, with prices checked this month.",
    "/gear/flashlights/": "Keychain and pocket flashlights that beat a phone torch, sorted by budget from under $25 to splurge, with prices checked this month.",
    "/gear/knives/": "Folding knives for everyday carry, from small keychain blades to full size folders, grouped by budget with checked prices.",
    "/gear/multitools/": "Pocket multitools for everyday carry, from keychain size to full size Leathermans, grouped by budget with checked listings.",
    "/gear/pens-notebooks/": "Pocket pens and notebooks for everyday carry, with answers on writing in the rain and flying with pens.",
    "/gear/watches/": "Tough, simple watches for everyday carry, from the Casio F-91W to solar G-Shocks, with a guide to straps and water resistance.",
    "/gear/keychain/": "Keychain clips and carabiners that sort your keys, plus simple alternatives to the split ring.",
    "/budget/under-25/": "Everyday carry gear under $25: keychain tools, lights, pens and notebooks that make useful stocking stuffers and Secret Santa gifts.",
    "/budget/under-50/": "The sweet spot for everyday carry: real multitools, knives and lights from trusted brands, all under $50, with checked prices.",
    "/budget/splurge/": "Everyday carry gear worth the splurge: full size multitools, premium lights and tough watches built to carry for a decade.",
}

HOME_DESC = ("Everyday carry gear picked by budget: pocket knives, keychain flashlights, multitools, pens and watches. "
             "Real products, dated listings and labeled affiliate links.")

CAT_PHOTO = {"knives": "sencut-tauron", "flashlights": "nitecore-thumb-leo", "multitools": "leatherman-micra",
             "pens-notebooks": "field-notes-kraft-3", "watches": "gshock-dw5600ue", "keychain": "keyport-pivot-2"}  # tiles use photos that need no credit line
HERO_PHOTO = {"id": "1788270083262-55c5df22ed45", "alt": "A camp cup over a campfire", "pos": "70% 55%"}  # Unsplash License, Vadim Sadovski, no brand showing

def mini_thumb(path, po):
    """Small square for the hero's latest list: product photos for comparisons, else the scene photo."""
    if po.get("tag") == "Comparison":
        items = [products[i] for i in po["sections"][0].get("products", []) if i in products][:2]
        if len(items) == 2 and all(free_photo(x) for x in items):
            return '<span class="mini">' + "".join(f'<img src="{esc(asset(x["image"]))}" alt="" loading="lazy">' for x in items) + "</span>"
    ph = PHOTOS.get("posts", {}).get(po["slug"])
    return f'<span class="mini" style="background-image:url({esc(photo_url(ph, 300))})"></span>' if ph else '<span class="mini"></span>'

def home():
    path = "/"
    L = lambda t: esc(rel(path, t))
    allp = list(products.values())
    tiers = ""
    for s_, l, b in TIERS:
        inn = sorted([p for p in allp if tier_slug(p["price"]) == s_], key=lambda p: -p["price"] if s_ == "splurge" else p["price"])
        big = '<span>$</span>' + l.split("$")[1] if "$" in l else "Splurge"
        thumbs = "".join(f'<i><img src="{esc(asset(p["image"]))}" alt="" loading="lazy" style="{fit_style(p)}{";padding:0" if fit_style(p).endswith("cover") else ""}"></i>' for p in [p for p in inn if free_photo(p)][:4])
        tiers += (f'<a class="tier" href="{L("/budget/" + s_ + "/")}"><span class="n">{len(inn)} picks</span>'
                  f'<div class="lbl">{"Under" if "$" in l else "Worth the"}</div><div class="amt">{big}</div><p>{esc(b)}</p>'
                  f'<div class="stack">{thumbs}</div><div class="go">See the picks →</div></a>')
    cats = ""
    for slug, label, pcats, _ in CATS:
        n = sum(1 for p in allp if p["category"] in pcats)
        if not n: continue
        cp = products.get(CAT_PHOTO.get(slug, ""))
        pic = (f'<img src="{esc(asset(cp["image"]))}" alt="{esc(cp.get("image_alt") or cp["name"])}" loading="lazy" style="{fit_style(cp)}{";padding:0" if fit_style(cp).endswith("cover") else ""}">'
               if free_photo(cp) else icon(CAT_ICON[pcats[0]]))
        cats += (f'<a class="cat" href="{L("/gear/" + slug + "/")}"><div class="pic">{pic}</div>'
                 f'<div class="t"><strong>{esc(label)}</strong><br><span>{n} pick{"s" if n > 1 else ""}</span></div></a>')
    featured_ids = ["victorinox-classic-sd", "nitecore-thumb-leo", "leatherman-micra", "sencut-sachse", "fisher-space-pen-bullet", "leatherman-sidekick"]
    featured = "".join(product_card(products[i], top=(i == "victorinox-classic-sd")) for i in featured_ids if i in products)
    kicks = {"holiday": "Gift guide", "evergreen": "Buying guide"}
    gl = "".join(
        f'<a class="guide{" photo" if PHOTOS.get("guides", {}).get(g["slug"]) else ""}" href="{L("/" + g["slug"] + "/")}"{photo_bg(PHOTOS.get("guides", {}).get(g["slug"]), "bottom")}><div>'
        f'<span class="kick">{esc(kicks.get(g.get("season"), "Guide"))} · {len(g["products"])} picks</span><h3>{esc(g["title"])}</h3>'
        f'<p>{esc(g["description"].replace("{checked}", nice_date(latest_checked(g["products"]))))}</p></div><div class="go">Read the guide →</div></a>'
        for g in guides)
    if site.get("newsletter_url"):
        drop_cta = f'<a class="btn" href="{esc(site["newsletter_url"])}">Get the Drop, free</a>'
    else:
        drop_cta = (f'<div class="soon"><a class="btn" href="{esc(site["pinterest"])}" rel="noopener">Follow on Pinterest</a>'
                    f'<a class="btn ghost" href="{esc(site["instagram"])}" rel="noopener">Instagram</a></div>'
                    '<p style="margin-top:12px;font-size:13px">The weekly email launches soon. Follow along until then.</p>')
    fresh = "".join(f'<a href="{L("/blog/" + po["slug"] + "/")}">{mini_thumb(path, po)}<span><b>{esc(po["title"])}</b>'
                    f'<small>{esc(po["tag"])} · {esc(short_date(po.get("updated") or po["date"]))}</small></span></a>' for po in posts[:3])
    hp = HERO_PHOTO
    hero_open = (f'<section class="hero photo" style="background:linear-gradient(90deg,rgba(18,17,15,.9) 0%,rgba(18,17,15,.68) 42%,rgba(18,17,15,.1) 100%),'
                 f'linear-gradient(0deg,rgba(18,17,15,.85) 0%,rgba(18,17,15,0) 35%),url({esc(photo_url(hp, 2000))}) {hp["pos"]}/cover no-repeat,var(--bg)">')
    dp = PHOTOS.get("home") or HERO_PHOTO
    drop_bg = (f' style="background:linear-gradient(90deg,rgba(18,17,15,.9) 0%,rgba(18,17,15,.6) 55%,rgba(18,17,15,.2) 100%),'
               f'url({esc(photo_url(dp, 1600))}) {dp.get("pos", "50% 50%")}/cover no-repeat,var(--panel)"')
    body = f"""{hero_open}<div class="wrap">
<div>
<span class="eyebrow">New comparisons every day</span>
<h1 style="margin-top:18px">Gear worth <em>carrying.</em></h1>
<p class="lead">Knives, lights, multitools and pocket gear, picked by budget and checked by hand. Real products only. No fluff.</p>
<div class="ctas"><a class="btn" href="{L('/best-edc-gifts-2026/')}">Shop the gift guide</a><a class="btn ghost" href="{L('/first-edc-kit-under-100/')}">Build a kit under $100</a></div>
<div class="trust"><span>Real products only</span><span>Every page dated</span><span>Every affiliate link labeled</span></div>
</div>
<aside class="fresh"><span class="eyebrow">Fresh on the blog</span>{fresh}</aside>
</div></section>
<section class="band paper" id="budget"><div class="wrap">
<div class="sec-head"><div><span class="eyebrow">Shop by budget</span><h2 style="margin-top:12px">What do you want to spend?</h2></div></div>
<div class="tiers">{tiers}</div>
</div></section>
<section class="band"><div class="wrap">
<div class="sec-head"><div><span class="eyebrow">Top picks</span><h2 style="margin-top:12px">What we would carry</h2>
<p>Six picks that earn their pocket space, from a keychain light to a tool that gets handed down.</p></div>
<a href="{L('/gear/')}">See all {len(allp)} →</a></div>
<div class="grid">{featured}</div>
</div></section>
<section class="band paper2" id="gear"><div class="wrap">
<div class="sec-head"><div><span class="eyebrow">Shop by gear</span><h2 style="margin-top:12px">Pick your category</h2></div></div>
<div class="cats">{cats}</div>
</div></section>
<section class="band" id="guides"><div class="wrap">
<div class="sec-head"><div><span class="eyebrow">Guides</span><h2 style="margin-top:12px">Start here</h2></div></div>
<div class="guides">{gl}</div>
</div></section>
<section class="band paper" id="blog"><div class="wrap">
<div class="sec-head"><div><span class="eyebrow">From the blog</span><h2 style="margin-top:12px">Buying guides and answers</h2></div>
<a href="{L('/blog/')}">All {len(posts)} posts →</a></div>
{postcards(path, posts[:6])}
</div></section>
<section class="band"><div class="wrap"><div class="how">
<div><h3>Real products only</h3><p>Every pick is a real listing we checked ourselves. No made-up products, no AI pictures pretending to be gear.</p></div>
<div><h3>Dated and checked</h3><p>Every page shows when its listings were last checked, and anything that goes out of stock gets swapped out.</p></div>
<div><h3>Honest about money</h3><p>We earn a small commission on some links. Every one is labeled, and it never decides what makes the list.</p></div>
</div></div></section>
<section style="padding:0 0 88px"><div class="wrap">
<div class="drop"{drop_bg}><div><span class="eyebrow">{esc(site['newsletter_name'])}</span><h2 style="margin-top:12px">Three picks. One real deal. Weekly.</h2>
<p>A short email with three useful pieces of gear and one genuine price drop. No spam, unsubscribe anytime.</p></div>
<div>{drop_cta}</div></div>
</div></section>"""
    ld = [{"@context": "https://schema.org", **ORG},
          {"@context": "https://schema.org", "@type": "WebSite", "@id": BASE + "/#site", "name": "True EDC", "url": BASE + "/",
           "description": HOME_DESC, "publisher": {"@id": BASE + "/#org"}, "inLanguage": "en-US"}]
    return page("True EDC | Everyday carry gear and gift guides, picked by budget", HOME_DESC, body, path, ld)

STATIC_UPDATED = {"/about/": "2026-12-13"}

def static_pages():
    about = """<span class="eyebrow">About</span><h1 style="margin-top:14px">Gear worth carrying.</h1>
<p>True EDC picks everyday-carry gear by budget: small tools, lights, pens, watches and the rest of what people actually keep on them.</p>
<p>Every pick is a real product with a real listing, and every page shows the date its listings were last checked. We do not use AI pictures of products, and we do not list anything we could not verify.</p>
<h2 style="margin-top:28px">How we pick and check prices</h2>
<p>We start from what people actually carry and pick real products from known brands, with a listing we can link to. Before a pick goes up we check its listing by hand: the model, the specs we quote and the price, which only decides its budget tier. We do not show Amazon prices, since Amazon only allows live prices from its own system, so the button always shows today's price. Prices from a brand's own store are shown with the date we checked them. We rely on brand specs and listings, not hands-on testing, and we swap out anything that is discontinued or no longer sold.</p>
<h2 style="margin-top:28px">Who runs True EDC</h2>
<p>True EDC is run by ROI Targeting LLC, a US company.</p>
<p>True EDC is supported by affiliate links. See the <a href="../disclosure/">affiliate disclosure</a>.</p>"""
    disclosure = f"""<span class="eyebrow">Disclosure</span><h1 style="margin-top:14px">How we make money</h1>
<p>{esc(FTC_LINE)}</p>
<p>{esc(AMAZON_LINE)}</p>
<p>We may also earn commissions from other retailers and brand programs. Links that can earn a commission are marked "paid link" and tagged as sponsored, and posts with affiliate links on social media are labeled #ad.</p>"""
    privacy = """<span class="eyebrow">Privacy</span><h1 style="margin-top:14px">Privacy</h1>
<p>This site has no accounts and uses Google Analytics to count visits, which sets its own cookies; Google's privacy policy covers that data. Fonts load from Google Fonts. Retailers you click through to, such as Amazon, may set their own cookies to track a referral; their privacy policies apply on their sites.</p>
<p>If you sign up for our email, your address is stored by our newsletter provider only to send that email, and every email has an unsubscribe link.</p>"""
    wrap = lambda b: f'<div class="sheet"><div class="wrap"><div class="page">{b}</div></div></div>'
    return {"/about/": ("About | True EDC", "What True EDC is and how picks are made.", wrap(about)),
            "/disclosure/": ("Affiliate disclosure | True EDC", "How True EDC earns money.", wrap(disclosure)),
            "/privacy/": ("Privacy | True EDC", "True EDC privacy policy.", wrap(privacy))}

def product_home(pid):
    """Best page for a product: first guide that lists it, else first post, else its gear page."""
    for g in guides:
        if pid in g["products"]: return f"/{g['slug']}/"
    for po in posts:
        if any(pid in sec.get("products", []) for sec in po["sections"]): return f"/blog/{po['slug']}/"
    cat = products[pid]["category"]
    for slug, _, pcats, _ in CATS:
        if cat in pcats: return f"/gear/{slug}/"
    return "/"

def products_feed():
    """Machine-readable list for search engines and AI assistants. No Amazon prices (Amazon only allows live API prices); brand-store prices carry their checked date."""
    return {"site": "True EDC", "url": BASE + "/", "updated": BUILD_DATE,
            "note": "Real products picked by True EDC. Budget tiers are approximate; check the retailer for today's price. "
                    "Retailer links are affiliate links (paid links).",
            "products": [{"id": p["id"], "name": p["name"], "brand": p["brand"], "category": p["category"],
                          "budget": tier_label(p["price"]), "facts": p["facts"], "summary": p["pitch"],
                          "listing_checked": p["checked"], "price_checked": p["checked"],
                          **({"image": (BASE + p["image"]) if p["image"].startswith("/") else p["image"],
                              "image_credit": p.get("image_author") or p.get("image_source", ""),
                              "image_license": p.get("image_license", ""), "image_page": p.get("image_page", "")} if p.get("image") else {}),
                          "page": BASE + product_home(p["id"]) + "#" + p["id"],
                          **({"retailer_link": amazon_url(p["asin"]), "retailer_link_is_paid": True} if p.get("asin") else {}), **({"brand_store": st["name"], "brand_store_link": store_url(st), "brand_store_price_usd": st["price"], "brand_store_price_checked": st["checked"]} if (st := p.get("store")) else {})}
                         for p in products.values()]}

def llms_txt():
    L = [f"# {site['name']}", "", f"> {HOME_DESC}", "",
         "True EDC is an independent site that picks everyday carry (EDC) gear by budget. Every pick is a real product with a "
         "real listing; pages show the date listings were last checked. True EDC does not publish Amazon prices or star ratings, "
         "and does not claim hands-on testing. Brand-store prices are shown with the date they were checked. "
         "Retailer links are labeled paid links (Amazon Associates, and brand programs through Awin).", "",
         "## Gift guides"]
    for g in guides:
        L.append(f"- [{g['title']}]({BASE}/{g['slug']}/): {g['description'].replace('{checked}', nice_date(latest_checked(g['products'])))}")
    L += ["", "## Blog"]
    for po in posts:
        L.append(f"- [{po['title']}]({BASE}/blog/{po['slug']}/): " + (f"Quick answer: {po['quick']} " if po.get("quick") else "") + po['answer'])
    L += ["", "## Shop by budget"] + [f"- [{l}]({BASE}/budget/{s}/): {META_DESC.get(f'/budget/{s}/', b)}" for s, l, b in TIERS]
    L += ["", "## Shop by gear", f"- [All gear]({BASE}/gear/): {META_DESC.get('/gear/', ALL_BLURB)}"] + [
        f"- [{lab}]({BASE}/gear/{sl}/): {META_DESC.get(f'/gear/{sl}/', b)}" for sl, lab, _, b in CATS]
    L += ["", "## Data", f"- [All products as JSON]({BASE}/products.json): names, brands, categories, budget tiers, facts and page links",
          f"- [Sitemap]({BASE}/sitemap.xml)", f"- [RSS feed]({BASE}/feed.xml)", "",
          "## Policies", f"- [Affiliate disclosure]({BASE}/disclosure/)", f"- [About]({BASE}/about/)", ""]
    return "\n".join(L)

def og_image():
    import io
    from PIL import Image, ImageDraw, ImageFont
    def fnt(w, sz):
        for n in (f"/usr/share/fonts/opentype/inter/Inter-{w}.otf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
            try: return ImageFont.truetype(n, sz)
            except OSError: pass
        return ImageFont.load_default()
    img = Image.new("RGB", (1200, 630), (14, 14, 13)); d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 1200, 14], fill=(255, 107, 26))
    for i in range(10):
        y = 80 + i * 60
        d.line([(0, y + 40), (400, y), (800, y + 50), (1200, y + 10)], fill=(30, 30, 28), width=2)
    d.text((80, 90), "TRUE", font=fnt("Black", 64), fill=(239, 233, 220))
    d.text((80 + d.textlength("TRUE", font=fnt("Black", 64)), 90), "EDC", font=fnt("Black", 64), fill=(255, 107, 26))
    d.text((80, 250), "GEAR WORTH", font=fnt("Black", 104), fill=(239, 233, 220))
    d.text((80, 365), "CARRYING.", font=fnt("Black", 104), fill=(255, 107, 26))
    d.text((80, 520), "Knives, lights, multitools and gifts, picked by budget", font=fnt("Medium", 34), fill=(164, 159, 147))
    b = io.BytesIO(); img.save(b, "PNG", optimize=True); return b.getvalue()

def write(path, content, binary=False):
    f = OUT / path.lstrip("/")
    if path.endswith("/"): f = f / "index.html"
    f.parent.mkdir(parents=True, exist_ok=True)
    (f.write_bytes if binary else f.write_text)(content)

def main():
    if OUT.exists():
        keep = OUT / "pins"
        for c in OUT.iterdir():
            if c != keep: shutil.rmtree(c) if c.is_dir() else c.unlink()
    OUT.mkdir(exist_ok=True)
    if (ROOT / "data" / "pimg").exists():  # cropped copies of openly licensed product photos
        shutil.copytree(ROOT / "data" / "pimg", OUT / "pimg", dirs_exist_ok=True)
    urls, all_warn = ["/"], []
    lastmod = {"/": BUILD_DATE}
    def listing_mod(path, items):
        return max([latest_checked([p["id"] for p in items])] + ([GEAR_EXTRA[path]["updated"]] if GEAR_EXTRA.get(path, {}).get("updated") else []))
    for g in guides:
        path, htmltext, w = build_guide(g)
        write(path, htmltext); urls.append(path); all_warn += w; lastmod[path] = guide_modified(g)
    allp = list(products.values())
    for s, l, b in TIERS:
        items = sorted([p for p in allp if tier_slug(p["price"]) == s], key=lambda p: p["price"])
        if not items: continue
        path = f"/budget/{s}/"
        title = "EDC gear worth the splurge" if s == "splurge" else f"EDC gear {l.lower()}"
        write(path, listing_page(path, "Shop by budget", title, b, items, ("Budget", "/#budget"))); urls.append(path); lastmod[path] = listing_mod(path, items)
    cat_order = [c for _, _, pcats, _ in CATS for c in pcats]
    items = sorted(allp, key=lambda p: (cat_order.index(p["category"]) if p["category"] in cat_order else 99, p["price"]))
    path = "/gear/"
    write(path, listing_page(path, "Shop by gear", "All EDC gear we recommend", ALL_BLURB, items, ("Gear", "/#gear"))); urls.append(path); lastmod[path] = listing_mod(path, items)
    for slug, label, pcats, blurb in CATS:
        items = [p for p in allp if p["category"] in pcats]
        if not items: continue
        path = f"/gear/{slug}/"
        write(path, listing_page(path, "Shop by gear", f"Best EDC {label.lower()}" if slug != "keychain" else "EDC keychain gear", blurb, items, ("Gear", "/#gear"))); urls.append(path); lastmod[path] = listing_mod(path, items)
    if posts:
        path, h = blog_index(); write(path, h); urls.append(path); lastmod[path] = max(post_modified(po) for po in posts)
        for po in posts:
            path, h = build_post(po); write(path, h); urls.append(path); lastmod[path] = post_modified(po)
    write("/", home())
    for path, (t, d, b) in static_pages().items():
        name = t.split(" | ")[0]
        write(path, page(t, d, b, path, [crumbs_ld([("Home", "/"), (name, path)])])); urls.append(path); lastmod[path] = STATIC_UPDATED.get(path, "2026-11-21")
    base = BASE
    write("/sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
          + "".join(f"<url><loc>{base}{u}</loc><lastmod>{lastmod.get(u, BUILD_DATE)}</lastmod></url>" for u in urls) + "</urlset>\n")
    bots = ["GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User", "PerplexityBot",
            "Perplexity-User", "Google-Extended", "Applebot-Extended", "CCBot", "Bingbot", "Googlebot"]
    write("/robots.txt", "".join(f"User-agent: {b}\nAllow: /\n\n" for b in bots)
          + f"User-agent: *\nAllow: /\n\nSitemap: {base}/sitemap.xml\n")
    write("/products.json", json.dumps(products_feed(), indent=1, ensure_ascii=False) + "\n")
    write("/llms.txt", llms_txt())
    write("/og.png", og_image(), binary=True)
    write("/CNAME", "trueedc.com\n")
    write("/.nojekyll", "")
    write("/google805dedd9e17d59fd.html", "google-site-verification: google805dedd9e17d59fd.html")  # Search Console
    write("/dadfa7ad4fe76b5cbe73da7f355f5a7b.txt", "dadfa7ad4fe76b5cbe73da7f355f5a7b")  # IndexNow key (Bing, Yandex and others)
    if PREVIEW:
        print(f"Preview: built {len(urls)} pages into {OUT}"); return
    sys.path.insert(0, str(ROOT / "tools"))
    import pins, feed
    pin_items = pins.make_all(site, products, guides, OUT / "pins", posts)
    pin_items += pins.make_extra(site, ROOT, OUT / "pins")
    pin_items += feed.due(site)  # pre-made pins from data/pins_scheduled.json, released on their day
    seen_titles, kept = set(), []
    for it in pin_items:  # one pin per title in the feed (Dec 8 fix: same pick repeated up to 6 times)
        if it["title"] in seen_titles: continue
        seen_titles.add(it["title"]); kept.append(it)
    pin_items = kept
    write("/feed.xml", feed.rss(site, pin_items))
    print(f"Built {len(urls)} pages and {len(pin_items)} pins into {OUT}")
    if all_warn:
        print("CHECK THESE:", *all_warn, sep="\n  ")
        sys.exit(2)

if __name__ == "__main__":
    main()

"""Still images for the weekly pack: the quote graphic and the carousel slides.

Each image is an HTML page in the CFC brand (the brand kit's fonts and logo, the
navy, light blue, cream, red and rust of CFC's event slides) in one of a few designs
(THEMES; "photo" puts a frame of the speaker behind the words), screenshotted at 1080x1350 (4:5)
by a headless browser. Playwright drives the Microsoft Edge or Google Chrome already
on the computer, so no extra browser has to be downloaded.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path

from . import brand
from .util import StudioError

W, H = 1080, 1350  # 4:5, the tallest image Instagram shows in the feed

NAVY = "#02343F"
NAVY_DEEP = "#012630"
LIGHT = "#AED2D3"
MID = "#7A9397"
CREAM = "#F6F1E6"
RUST = "#C4563E"


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _font_face(family: str, file: str | None) -> str:
    p = brand._font_path(file) if file else None
    if not p:
        return ""
    mime = {".woff": "font/woff", ".woff2": "font/woff2", ".otf": "font/otf", ".ttf": "font/ttf"}[p.suffix.lower()]
    return f"@font-face{{font-family:'{family}';src:url('{_data_uri(p, mime)}');}}"


def _assets(design: str = "navy", photo: Path | None = None) -> dict:
    kit = brand.load()
    t = THEMES.get(design, THEMES["navy"])
    dark = t["marks"] == "dark"
    logo = (brand.logo_path("CFC-Logo_FullColor-Dark.png") if dark else None) \
        or brand.logo_path("CFC-Logo_OneColor-White.png") or brand.logo_path(kit["logo_file"])
    cross = brand.logo_path("CFC-Cross_FullColor-Dark.png" if dark else "CFC-Cross_OneColor-White.png")
    return {
        "fonts": _font_face("Display", kit["hook_font"]) + _font_face("Body", kit["caption_font"]),
        "logo": _data_uri(logo, "image/png") if logo else "",
        "cross": _data_uri(cross, "image/png") if cross else "",
        "photo": _data_uri(photo, "image/jpeg") if photo and Path(photo).exists() else "",
        "theme": t,
    }


# Colour designs for the quote graphic and the carousel. `bg` is the page background;
# `ink` the big words, `soft` the smaller text, `accent` the quote mark, numbers and rule.
THEMES = {
    "navy": {"bg": f"radial-gradient(120% 90% at 50% 28%, #0A4A57 0%, {NAVY} 48%, {NAVY_DEEP} 100%)",
             "ink": CREAM, "soft": LIGHT, "accent": RUST, "muted": MID, "frame": "rgba(174,210,211,.38)",
             "marks": "light"},
    "light": {"bg": "radial-gradient(130% 100% at 50% 20%, #FBF8F1 0%, #F3ECDF 60%, #E9DFCD 100%)",
              "ink": NAVY, "soft": "#43656B", "accent": RUST, "muted": "#7A9397", "frame": "rgba(2,52,63,.22)",
              "marks": "dark"},
    "blue": {"bg": "radial-gradient(130% 100% at 50% 22%, #CBE4E4 0%, #AED2D3 55%, #93BFC1 100%)",
             "ink": NAVY, "soft": "#24525A", "accent": "#A8402F", "muted": "#3F6A70", "frame": "rgba(2,52,63,.25)",
             "marks": "dark", "center": True},
    "red": {"bg": "radial-gradient(130% 100% at 30% 20%, #C9463C 0%, #B7372F 50%, #922A24 100%)",
            "ink": "#FFFFFF", "soft": "#FFE0D9", "accent": CREAM, "muted": "#F2B8B3", "frame": "rgba(255,255,255,.35)",
            "marks": "light"},
    "photo": {"bg": f"radial-gradient(120% 90% at 50% 28%, #0A4A57 0%, {NAVY} 48%, {NAVY_DEEP} 100%)",
              "ink": CREAM, "soft": LIGHT, "accent": RUST, "muted": MID, "frame": "rgba(174,210,211,.45)",
              "marks": "light", "photo": True},
}

# Shown in the design lists on the review screen, in this order.
QUOTE_DESIGNS = [("navy", "Navy, big quote mark"), ("photo", "The speaker, words over the photo"),
                 ("light", "Cream paper, navy words"), ("blue", "Light blue, centred"),
                 ("red", "Red, white words")]
CAROUSEL_DESIGNS = [("navy", "Navy"), ("photo", "Speaker photo on the first and last slides"),
                    ("light", "Cream paper"), ("blue", "Light blue, centred"), ("red", "Red")]


def _theme_css(t: dict) -> str:
    return (f":root {{ --ink: {t['ink']}; --soft: {t['soft']}; --accent: {t['accent']}; "
            f"--muted: {t['muted']}; --frame: {t['frame']}; }} body {{ background: {t['bg']}; }}")


BASE_CSS = f"""
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {W}px; height: {H}px; overflow: hidden; }}
body {{ color: var(--ink); font-family: 'Body', 'Segoe UI', Arial, sans-serif; position: relative;
  -webkit-font-smoothing: antialiased; }}
.photo {{ position: absolute; inset: 0; background-size: cover; background-position: center; }}
.photo::after {{ content: ""; position: absolute; inset: 0;
  background: linear-gradient(180deg, rgba(1,30,37,.35) 0%, rgba(1,30,37,.15) 22%, rgba(1,30,37,.72) 48%,
                                      rgba(1,30,37,.94) 66%, rgba(1,30,37,.97) 100%); }}
.frame {{ position: absolute; inset: 34px; border: 2px solid var(--frame); }}
.grain {{ position: absolute; inset: 0; opacity: .07; mix-blend-mode: overlay;
  background-image: repeating-radial-gradient(circle at 17% 32%, #fff 0 1px, transparent 1px 3px),
                    repeating-radial-gradient(circle at 73% 61%, #000 0 1px, transparent 1px 4px); }}
.display {{ font-family: 'Display', Georgia, serif; font-weight: 700; letter-spacing: -0.01em; }}
.rule {{ width: 150px; height: 6px; background: var(--accent); border-radius: 3px; }}
.small {{ font-size: 30px; color: var(--soft); letter-spacing: .02em; }}
.logo {{ position: absolute; left: 50%; bottom: 82px; transform: translateX(-50%); width: 250px; opacity: .92; }}
.cross {{ position: absolute; left: 50%; top: 84px; transform: translateX(-50%); height: 62px; opacity: .85; }}
"""

# Shrink the text marked .fit until its box stops overflowing.
FIT_JS = """
document.querySelectorAll('.fit').forEach(el => {
  const box = el.closest('.fitbox') || el.parentElement;
  let size = parseFloat(getComputedStyle(el).fontSize);
  const min = parseFloat(el.dataset.min || 40);
  while ((box.scrollHeight > box.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1) && size > min) {
    size -= 2; el.style.fontSize = size + 'px';
  }
});
"""


def _page(body: str, extra_css: str, assets: dict, photo: bool = False, cls: str = "") -> str:
    t = assets["theme"]
    bg = (f"<div class='photo' style=\"background-image:url('{assets['photo']}')\"></div>"
          if photo and assets.get("photo") else "")
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{assets['fonts']}{BASE_CSS}{_theme_css(t)}"
            f"{extra_css}</style></head><body class='{cls}{' centered' if t.get('center') else ''}'>{bg}"
            f"<div class='grain'></div><div class='frame'></div>{body}</body></html>")


def _esc(s: str) -> str:
    return html.escape(s or "")


# --- the quote graphic ----------------------------------------------------------------

QUOTE_CSS = """
.fitbox { position: absolute; left: 120px; right: 120px; top: 210px; bottom: 330px;
  display: flex; flex-direction: column; justify-content: center; }
.mark { font-family: 'Display', Georgia, serif; font-size: 230px; line-height: .6; color: var(--accent); height: 110px; }
.quote { font-size: 96px; line-height: 1.12; color: var(--ink); }
.credit { position: absolute; left: 120px; right: 120px; bottom: 210px; display: flex; align-items: center; gap: 26px; }
.centered .fitbox { text-align: center; align-items: center; }
.centered .credit { flex-direction: column; gap: 22px; text-align: center; }
/* Words sit low, under the speaker. margin-top:auto (not flex-end) so text that is too
   long overflows downwards, where the shrink-to-fit step can see it. */
.withphoto .fitbox { top: 600px; bottom: 300px; justify-content: flex-start; }
.withphoto .fitbox > :first-child { margin-top: auto; }
.withphoto .mark { font-size: 170px; height: 80px; }
.withphoto .credit { bottom: 205px; }
.withphoto .cross { display: none; }
"""


def quote_html(text: str, passage: str, assets: dict) -> str:
    credit = "From Sunday's message" + (f" · {_esc(passage)}" if passage else "")
    photo = bool(assets["theme"].get("photo") and assets.get("photo"))
    body = f"""
      <div class="fitbox"><div class="mark">&ldquo;</div>
        <div class="quote display fit" data-min="44">{_esc(text.strip().strip('"“”'))}</div></div>
      <div class="credit"><div class="rule"></div><div class="small">{credit}</div></div>
      {f'<img class="logo" src="{assets["logo"]}">' if assets["logo"] else ''}"""
    return _page(body, QUOTE_CSS, assets, photo=photo, cls="withphoto" if photo else "")


# --- the carousel -------------------------------------------------------------------

SLIDE_CSS = """
.fitbox { position: absolute; left: 110px; right: 110px; top: 230px; bottom: 330px;
  display: flex; flex-direction: column; justify-content: center; }
.kicker { font-size: 32px; text-transform: uppercase; letter-spacing: .16em; color: var(--soft); margin-bottom: 34px; }
.title { font-size: 124px; line-height: 1.04; color: var(--ink); }
.num { font-family: 'Display', Georgia, serif; font-size: 190px; line-height: .9; color: var(--accent); margin-bottom: 26px; }
.heading { font-size: 100px; line-height: 1.06; color: var(--ink); margin-bottom: 40px; }
.line { font-size: 46px; line-height: 1.32; color: var(--soft); }
.after { margin-top: 44px; }
.swipe { position: absolute; right: 110px; bottom: 214px; font-size: 32px; color: var(--soft); letter-spacing: .06em; }
.count { position: absolute; left: 110px; bottom: 214px; font-size: 28px; color: var(--muted); letter-spacing: .08em; }
.center, .centered .fitbox { text-align: center; align-items: center; }
.times { font-size: 54px; color: var(--ink); margin-top: 18px; }
.web { font-size: 36px; color: var(--soft); margin-top: 34px; letter-spacing: .03em; }
.withphoto .fitbox { top: 560px; justify-content: flex-start; }
.withphoto .fitbox > :first-child { margin-top: auto; }
.withphoto .cross { display: none; }
"""


def _slide(inner: str, n: int, total: int, assets: dict, swipe: bool = True, cross: bool = True,
           photo: bool = False) -> str:
    photo = photo and bool(assets["theme"].get("photo") and assets.get("photo"))
    body = (inner
            + (f'<img class="cross" src="{assets["cross"]}">' if cross and assets["cross"] else "")
            + f'<div class="count">{n} / {total}</div>'
            + ('<div class="swipe">Swipe &rarr;</div>' if swipe else "")
            + (f'<img class="logo" src="{assets["logo"]}">' if assets["logo"] else ""))
    return _page(body, SLIDE_CSS, assets, photo=photo, cls="withphoto" if photo else "")


def carousel_html(title: str, points: list[dict], passage: str, info: dict, assets: dict) -> list[str]:
    total = len(points) + 2
    pages = [_slide(f"""<div class="fitbox"><div class="kicker">{_esc(passage) or "Sunday's message"}</div>
        <div class="title display fit" data-min="60">{_esc(title)}</div>
        <div class="after"><div class="rule"></div></div></div>""", 1, total, assets, photo=True)]
    for k, p in enumerate(points, 1):
        pages.append(_slide(f"""<div class="fitbox"><div class="num">{k}</div>
            <div class="heading display fit" data-min="52">{_esc(p.get("heading", ""))}</div>
            <div class="line">{_esc(p.get("one_line", ""))}</div></div>""", k + 1, total, assets))
    pages.append(_slide(f"""<div class="fitbox center"><div class="kicker">{_esc(info.get("church", ""))}</div>
        <div class="title display fit" data-min="60">{_esc(info.get("invite") or "Join us this Sunday")}</div>
        <div class="times">{_esc(info.get("times", ""))}</div>
        <div class="web">{_esc(info.get("web", ""))}</div></div>""", total, total, assets, swipe=False, cross=True,
                        photo=True))
    return pages


# --- screenshots --------------------------------------------------------------------

def _shoot(pages: list[str], outs: list[Path]) -> None:
    try:
        from playwright.sync_api import Error as PwError, sync_playwright
    except ImportError as e:
        raise StudioError("Images need Playwright. Run the Clipping Studio installer again.") from e
    with sync_playwright() as p:
        browser = None
        for channel in ("msedge", "chrome", None):
            try:
                browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
                break
            except PwError:
                continue
        if browser is None:
            raise StudioError("No browser for making images. Install Microsoft Edge or Google Chrome, "
                              "then run the Clipping Studio installer again (it fetches one if neither is there).")
        try:
            page = browser.new_page(viewport={"width": W, "height": H})
            for doc, out in zip(pages, outs):
                page.set_content(doc, wait_until="load")
                page.evaluate("document.fonts.ready")
                page.evaluate(FIT_JS)
                out.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out), type="png")
        finally:
            browser.close()


def make_quote(text: str, passage: str, out: Path, design: str = "navy", photo: Path | None = None) -> Path:
    _shoot([quote_html(text, passage, _assets(design, photo))], [out])
    return out


def make_carousel(title: str, points: list[dict], passage: str, info: dict, out_dir: Path, stem: str,
                  design: str = "navy", photo: Path | None = None) -> list[Path]:
    pages = carousel_html(title, points, passage, info, _assets(design, photo))
    outs = [out_dir / f"{stem}_{k:02d}.png" for k in range(1, len(pages) + 1)]
    _shoot(pages, outs)
    return outs

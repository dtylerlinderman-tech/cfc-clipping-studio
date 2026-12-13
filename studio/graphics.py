"""Still images for the weekly pack: the quote graphic and the carousel slides.

Each image is an HTML page in the CFC brand (the brand kit's fonts and logo, the
navy, light blue and rust of CFC's event slides), screenshotted at 1080x1350 (4:5)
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


def _assets() -> dict:
    kit = brand.load()
    logo = brand.logo_path("CFC-Logo_OneColor-White.png") or brand.logo_path(kit["logo_file"])
    cross = brand.logo_path("CFC-Cross_OneColor-White.png")
    return {
        "fonts": _font_face("Display", kit["hook_font"]) + _font_face("Body", kit["caption_font"]),
        "logo": _data_uri(logo, "image/png") if logo else "",
        "cross": _data_uri(cross, "image/png") if cross else "",
    }


BASE_CSS = f"""
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{ width: {W}px; height: {H}px; overflow: hidden; }}
body {{
  background: radial-gradient(120% 90% at 50% 28%, #0A4A57 0%, {NAVY} 48%, {NAVY_DEEP} 100%);
  color: {CREAM}; font-family: 'Body', 'Segoe UI', Arial, sans-serif; position: relative;
  -webkit-font-smoothing: antialiased;
}}
.frame {{ position: absolute; inset: 34px; border: 2px solid rgba(174,210,211,.38); }}
.grain {{ position: absolute; inset: 0; opacity: .07; mix-blend-mode: overlay;
  background-image: repeating-radial-gradient(circle at 17% 32%, #fff 0 1px, transparent 1px 3px),
                    repeating-radial-gradient(circle at 73% 61%, #000 0 1px, transparent 1px 4px); }}
.display {{ font-family: 'Display', Georgia, serif; font-weight: 700; letter-spacing: -0.01em; }}
.rule {{ width: 150px; height: 6px; background: {RUST}; border-radius: 3px; }}
.small {{ font-size: 30px; color: {LIGHT}; letter-spacing: .02em; }}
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


def _page(body: str, extra_css: str, assets: dict) -> str:
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><style>{assets['fonts']}{BASE_CSS}{extra_css}</style>"
            f"</head><body><div class='grain'></div><div class='frame'></div>{body}</body></html>")


def _esc(s: str) -> str:
    return html.escape(s or "")


# --- the quote graphic ----------------------------------------------------------------

QUOTE_CSS = f"""
.fitbox {{ position: absolute; left: 120px; right: 120px; top: 210px; bottom: 330px;
  display: flex; flex-direction: column; justify-content: center; }}
.mark {{ font-family: 'Display', Georgia, serif; font-size: 230px; line-height: .6; color: {RUST}; height: 110px; }}
.quote {{ font-size: 96px; line-height: 1.12; color: {CREAM}; }}
.credit {{ position: absolute; left: 120px; right: 120px; bottom: 210px; display: flex; align-items: center; gap: 26px; }}
"""


def quote_html(text: str, passage: str, assets: dict) -> str:
    credit = "From Sunday's message" + (f" · {_esc(passage)}" if passage else "")
    body = f"""
      <div class="fitbox"><div class="mark">&ldquo;</div>
        <div class="quote display fit" data-min="44">{_esc(text.strip().strip('"“”'))}</div></div>
      <div class="credit"><div class="rule"></div><div class="small">{credit}</div></div>
      {f'<img class="logo" src="{assets["logo"]}">' if assets["logo"] else ''}"""
    return _page(body, QUOTE_CSS, assets)


# --- the carousel -------------------------------------------------------------------

SLIDE_CSS = f"""
.fitbox {{ position: absolute; left: 110px; right: 110px; top: 230px; bottom: 330px;
  display: flex; flex-direction: column; justify-content: center; }}
.kicker {{ font-size: 32px; text-transform: uppercase; letter-spacing: .16em; color: {LIGHT}; margin-bottom: 34px; }}
.title {{ font-size: 124px; line-height: 1.04; color: {CREAM}; }}
.num {{ font-family: 'Display', Georgia, serif; font-size: 190px; line-height: .9; color: {RUST}; margin-bottom: 26px; }}
.heading {{ font-size: 100px; line-height: 1.06; color: {CREAM}; margin-bottom: 40px; }}
.line {{ font-size: 46px; line-height: 1.32; color: {LIGHT}; }}
.after {{ margin-top: 44px; }}
.swipe {{ position: absolute; right: 110px; bottom: 214px; font-size: 32px; color: {LIGHT}; letter-spacing: .06em; }}
.count {{ position: absolute; left: 110px; bottom: 214px; font-size: 28px; color: {MID}; letter-spacing: .08em; }}
.center {{ text-align: center; align-items: center; }}
.times {{ font-size: 54px; color: {CREAM}; margin-top: 18px; }}
.web {{ font-size: 36px; color: {LIGHT}; margin-top: 34px; letter-spacing: .03em; }}
"""


def _slide(inner: str, n: int, total: int, assets: dict, swipe: bool = True, cross: bool = True) -> str:
    body = (inner
            + (f'<img class="cross" src="{assets["cross"]}">' if cross and assets["cross"] else "")
            + f'<div class="count">{n} / {total}</div>'
            + ('<div class="swipe">Swipe &rarr;</div>' if swipe else "")
            + (f'<img class="logo" src="{assets["logo"]}">' if assets["logo"] else ""))
    return _page(body, SLIDE_CSS, assets)


def carousel_html(title: str, points: list[dict], passage: str, info: dict, assets: dict) -> list[str]:
    total = len(points) + 2
    pages = [_slide(f"""<div class="fitbox"><div class="kicker">{_esc(passage) or "Sunday's message"}</div>
        <div class="title display fit" data-min="60">{_esc(title)}</div>
        <div class="after"><div class="rule"></div></div></div>""", 1, total, assets)]
    for k, p in enumerate(points, 1):
        pages.append(_slide(f"""<div class="fitbox"><div class="num">{k}</div>
            <div class="heading display fit" data-min="52">{_esc(p.get("heading", ""))}</div>
            <div class="line">{_esc(p.get("one_line", ""))}</div></div>""", k + 1, total, assets))
    pages.append(_slide(f"""<div class="fitbox center"><div class="kicker">{_esc(info.get("church", ""))}</div>
        <div class="title display fit" data-min="60">{_esc(info.get("invite") or "Join us this Sunday")}</div>
        <div class="times">{_esc(info.get("times", ""))}</div>
        <div class="web">{_esc(info.get("web", ""))}</div></div>""", total, total, assets, swipe=False, cross=True))
    return pages


# --- screenshots --------------------------------------------------------------------

def _shoot(pages: list[str], outs: list[Path]) -> None:
    try:
        from playwright.sync_api import Error as PwError, sync_playwright
    except ImportError as e:
        raise StudioError("Images need Playwright. Run: .venv\\Scripts\\pip install playwright") from e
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
                              "or run: .venv\\Scripts\\playwright install chromium")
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


def make_quote(text: str, passage: str, out: Path) -> Path:
    _shoot([quote_html(text, passage, _assets())], [out])
    return out


def make_carousel(title: str, points: list[dict], passage: str, info: dict, out_dir: Path, stem: str) -> list[Path]:
    pages = carousel_html(title, points, passage, info, _assets())
    outs = [out_dir / f"{stem}_{k:02d}.png" for k in range(1, len(pages) + 1)]
    _shoot(pages, outs)
    return outs

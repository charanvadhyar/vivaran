"""Make every brand asset from the mark (mark.svg): the favicon, app icons, the icon MCP clients
show for the connector, and the share image. Run after changing the mark, then rebuild the panel
(shell/panel: node build.mjs), which inlines mark.svg:

    python platform/brand/build.py

Needs Playwright with Chromium (to draw the SVG) and Pillow (for favicon.ico).
"""
import asyncio
import base64
import io
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "web"
MARK = (HERE / "mark.svg").read_text(encoding="utf-8")
URI = "data:image/svg+xml;base64," + base64.b64encode(MARK.encode()).decode()

SHARE = f"""<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;width:1200px;height:630px;background:#101114;color:#eef0f4;overflow:hidden}}
.wrap{{position:absolute;inset:0;padding:84px 96px;display:flex;flex-direction:column;justify-content:space-between}}
.top{{display:flex;align-items:center;gap:28px}}
.top img{{width:128px;height:128px;border-radius:28px;box-shadow:0 0 0 2px rgba(255,255,255,.08)}}
.name{{font-family:'Iowan Old Style','Palatino Linotype',Palatino,'Liberation Serif',Georgia,serif;font-size:96px;font-weight:600;letter-spacing:-0.01em}}
.native{{font-family:'Noto Sans Telugu','Noto Sans Devanagari',sans-serif;font-size:30px;color:#aab2c2;margin-top:6px}}
.tag{{font-family:'Iowan Old Style','Palatino Linotype',Palatino,'Liberation Serif',Georgia,serif;font-size:58px;line-height:1.15}}
.tag span{{background:linear-gradient(transparent 62%,rgba(242,176,61,.85) 62%,rgba(242,176,61,.85) 92%,transparent 92%)}}
.sub{{font-family:'Geist','Noto Sans',system-ui,sans-serif;font-size:26px;color:#aab2c2;margin-top:18px}}
</style></head><body><div class="wrap">
<div class="top"><img src="{URI}"><div><div class="name">Vivaran</div><div class="native">వివరణ · विवरण</div></div></div>
<div><div class="tag">Every step, <span>shown.</span></div>
<div class="sub">Animated, narrated explanations of CS and maths, in English, Telugu and Hindi.</div></div>
</div></body></html>"""


async def png(page, html: str, w: int, h: int) -> bytes:
    await page.set_viewport_size({"width": w, "height": h})
    await page.set_content(html)
    await page.wait_for_timeout(150)
    return await page.screenshot(type="png", omit_background=True)


def icon_html(size: int) -> str:
    return f'<html><body style="margin:0;background:transparent"><img src="{URI}" width="{size}" height="{size}" style="display:block"></body></html>'


async def main():
    (WEB / "public").mkdir(exist_ok=True)
    # Served at /icon.svg (Next's icon convention): the favicon, the header, the Allow page, the MCP icon.
    (WEB / "app" / "icon.svg").write_text(MARK, encoding="utf-8")
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        (WEB / "public" / "icon-512.png").write_bytes(await png(page, icon_html(512), 512, 512))
        (WEB / "app" / "apple-icon.png").write_bytes(await png(page, icon_html(180), 180, 180))
        big = Image.open(io.BytesIO(await png(page, icon_html(256), 256, 256)))
        big.save(WEB / "app" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
        share = await png(page, SHARE, 1200, 630)
        (WEB / "app" / "opengraph-image.png").write_bytes(share)
        (WEB / "app" / "twitter-image.png").write_bytes(share)
        await browser.close()
    print("wrote public/icon-512.png, app/icon.svg, app/apple-icon.png, app/favicon.ico, "
          "app/opengraph-image.png, app/twitter-image.png")


asyncio.run(main())

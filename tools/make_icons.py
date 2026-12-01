#!/usr/bin/env python3
"""Render assets/icon/icon.svg to the PNG icons that build.py embeds.

  icon-32.png          tab favicon fallback (rounded corners, transparent outside)
  apple-touch-180.png  iPhone home-screen icon (full-bleed square; iOS rounds the corners itself)
  art-512.png          "Now Playing" artwork (lock screen, iPhone Dynamic Island; full-bleed square)

Run after changing icon.svg: python tools/make_icons.py   (needs Playwright; set CHROME=... to use a system browser)
"""
import asyncio, os, pathlib
from playwright.async_api import async_playwright

ICON = pathlib.Path(__file__).resolve().parent.parent / "assets/icon"

async def main():
    svg = (ICON / "icon.svg").read_text(encoding="utf-8")
    square = svg.replace('rx="14" ', "")  # full bleed for the apple-touch icon
    async with async_playwright() as p:
        kw = {"executable_path": os.environ["CHROME"]} if os.environ.get("CHROME") else {}
        b = await p.chromium.launch(**kw)
        for name, src, size in (("icon-32.png", svg, 32), ("apple-touch-180.png", square, 180), ("art-512.png", square, 512)):
            pg = await b.new_page(viewport={"width": size, "height": size})
            await pg.set_content(f'<style>*{{margin:0}}svg{{display:block;width:{size}px;height:{size}px}}</style>{src}')
            await pg.screenshot(path=str(ICON / name), omit_background=True)
            await pg.close()
            print("wrote", ICON / name)
        await b.close()

asyncio.run(main())

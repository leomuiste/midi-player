#!/usr/bin/env python3
"""Build dist/index.html: a single self-contained page.

Embeds the piano samples (assets/piano/*.mp3), the icons (assets/icon; PNGs made by tools/make_icons.py)
and, optionally, one built-in song.

  python build.py                              # built-in song: assets/songs/moto-B2.mid
  python build.py --song assets/songs/x.mid    # different built-in song
  python build.py --no-song                    # no built-in song; users open their own .mid
"""
import argparse, base64, datetime, glob, json, os

ROOT = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--song", default=os.path.join(ROOT, "assets/songs/moto-B2.mid"))
ap.add_argument("--no-song", action="store_true")
ap.add_argument("--out", default=os.path.join(ROOT, "dist/index.html"))
a = ap.parse_args()

t = open(os.path.join(ROOT, "src/template.html"), encoding="utf-8").read()
piano = {os.path.basename(f)[:-4]: base64.b64encode(open(f, "rb").read()).decode()
         for f in sorted(glob.glob(os.path.join(ROOT, "assets/piano/*.mp3")))}
assert len(piano) == 30, f"expected 30 piano samples, found {len(piano)}"
song_b64, song_name = "", ""
if not a.no_song:
    song_b64 = base64.b64encode(open(a.song, "rb").read()).decode()
    song_name = os.path.basename(a.song)
b64 = lambda p: base64.b64encode(open(os.path.join(ROOT, "assets/icon", p), "rb").read()).decode()
for k, v in {"__PIANO__": json.dumps(piano, separators=(",", ":")),
             "__SONG_B64__": song_b64, "__SONG_NAME__": song_name,
             "__BUILD__": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
             "__ICON_SVG__": b64("icon.svg"), "__ICON_PNG__": b64("icon-32.png"), "__APPLE_ICON__": b64("apple-touch-180.png"), "__ART_PNG__": b64("art-512.png")}.items():
    assert t.count(k) == 1, k
    t = t.replace(k, v)
os.makedirs(os.path.dirname(a.out), exist_ok=True)
open(a.out, "w", encoding="utf-8").write(t)
print(f"wrote {a.out} ({len(t)/1e6:.2f} MB, song: {song_name or 'none'})")

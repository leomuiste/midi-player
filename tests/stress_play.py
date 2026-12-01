#!/usr/bin/env python3
"""Stress test: start and stop playback over and over in several browser windows at once, and count page crashes.

  BROWSER=chromium|firefox|webkit   (default webkit)
  STRESS_SECONDS=120                how long to run
  WORKERS=3                         browser windows running at the same time
  STRESS_MODE=player|lfo-new|lfo-old   (default player)
      player   press Play and Stop over and over, with every instrument
      lfo-new  no song: make about 2000 very short vibrato notes a second with the page's own lfo() and let them be
               garbage-collected. This is the wiring the WebKit crash comes from, hammered directly.
      lfo-old  the same, with the wiring as it was before the fix (nodes dropped while still wired together)

Why: in CI, WebKit's page process died twice in 72 runs of ui_smoke.py, both times within half a second of pressing Play
(Dec 1, 2026). This repeats that moment a few hundred times, with every instrument, and says what was happening at each crash.
Exits non-zero if a page crashed. Needs dist/index.html (python build.py --no-song is fine: it loads a synthetic song).
"""
import asyncio, os, pathlib, sys, time

os.environ.setdefault("BROWSER", "webkit")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from ui_smoke import BROWSER, FAKE_AUDIO, MK_MIDI, PAGE, PROFILES  # noqa: E402
from playwright.async_api import async_playwright  # noqa: E402

SECONDS = float(os.environ.get("STRESS_SECONDS", "120"))
WORKERS = int(os.environ.get("WORKERS", "3"))
MODE = os.environ.get("STRESS_MODE", "player")
INSTS = ["synth", "piano", "organ", "choir", "duu"]
# lfo modes: 20 notes of 30 ms every 10 ms, each an oscillator with a vibrato oscillator wired into its pitch, plus garbage so the collector runs often.
# As in the synth voice, the vibrato oscillator stops 0.1 s after the note's oscillator: the crash needs the vibrato to outlive it.
HAMMER = """(old)=>{
  if(old)lfo=function(param,owner,rate,amount,t0,t1){const l=ctx.createOscillator(),g=ctx.createGain();l.frequency.value=rate;g.gain.value=amount;l.connect(g).connect(param);l.start(t0);l.stop(t1)};
  const sink=ctx.createGain();sink.gain.value=0;sink.connect(ctx.destination);window.__made=0;
  setInterval(()=>{const t=ctx.currentTime+0.01;
    for(let i=0;i<20;i++){const o=ctx.createOscillator();o.frequency.value=200+i;lfo(o.frequency,o,6,2,t,t+0.13);o.connect(sink);o.start(t);o.stop(t+0.03);__made++}
    window.__junk=Array.from({length:20000},(_,i)=>({i}));
  },10)}"""

async def worker(p, wid, deadline, stats):
    kw = {}
    if BROWSER == "chromium": kw["args"] = ["--autoplay-policy=no-user-gesture-required"]
    if BROWSER == "firefox": kw["firefox_user_prefs"] = {"media.autoplay.default": 0, "media.autoplay.blocking_policy": 0}
    prof = dict(PROFILES["phone"])
    if BROWSER == "firefox": prof.pop("is_mobile", None)
    while time.time() < deadline:
        b = await getattr(p, BROWSER).launch(**kw)
        at = {"step": "opening the page", "n": 0, "crashed": False}
        try:
            cx = await b.new_context(**prof)
            await cx.add_init_script(FAKE_AUDIO)
            pg = await cx.new_page()
            pg.on("crash", lambda _: at.update(crashed=True))
            pg.on("pageerror", lambda e: stats["errors"].append(str(e)))
            await pg.goto(PAGE)
            if await pg.evaluate("!!window.__fakeAudio"): stats["fake"] = True
            await pg.evaluate(f"load(({MK_MIDI})(4,false,40),'stress.mid')")
            if MODE != "player":
                await pg.click("#play"); await pg.wait_for_timeout(300); await pg.click("#stop")  # starts the audio
                at["step"] = f"while hammering the vibrato wiring ({MODE})"
                await pg.evaluate(HAMMER, MODE == "lfo-old")
                while time.time() < deadline:
                    await pg.wait_for_timeout(1000)
                    made = await pg.evaluate("__made"); stats["cycles"] += made - at["n"]; at["n"] = made
                continue
            while time.time() < deadline:
                i = at["n"]; inst = INSTS[i % 4]
                at["step"] = f"choosing {inst}"; await pg.select_option("#inst", inst)
                at["step"] = f"0.5 s after Play ({inst})"
                await pg.evaluate(f"offset={(i % 5) * 2};draw()"); await pg.click("#play"); await pg.wait_for_timeout(500)
                if i % 3 == 0:
                    at["step"] = f"solo on/off while playing ({inst})"
                    await pg.click(".lane:nth-child(1) .s"); await pg.wait_for_timeout(120); await pg.click(".lane:nth-child(1) .s")
                at["step"] = f"after {'Stop' if i % 2 else 'Pause'} ({inst})"
                await pg.click("#stop" if i % 2 else "#play"); await pg.wait_for_timeout(150)
                at["n"] += 1; stats["cycles"] += 1
        except Exception as e:
            if at["crashed"] or time.time() < deadline:
                msg = str(e).splitlines()[0][:120]
                stats["crashes" if at["crashed"] or "crash" in msg.lower() else "other"].append(
                    f"window {wid}: {'PAGE CRASHED' if at['crashed'] else 'error'} {at['step']}, after {at['n']} {UNIT} in this window ({msg})")
                print(stats["crashes"][-1] if at["crashed"] else "  " + msg, flush=True)
        finally:
            try: await b.close()
            except Exception: pass

UNIT = "play/stop cycles" if MODE == "player" else "notes"

async def main():
    stats = {"cycles": 0, "crashes": [], "other": [], "errors": [], "fake": False}
    async with async_playwright() as p:
        deadline = time.time() + SECONDS
        await asyncio.gather(*(worker(p, w + 1, deadline, stats) for w in range(WORKERS)))
    print(f"\n{BROWSER}: {stats['cycles']} {UNIT} ({MODE}) in {WORKERS} windows over {SECONDS:.0f} s, {len(stats['crashes'])} page crashes"
          + ("  (no Web Audio in this build: stand-in clock, so this run says nothing about audio crashes)" if stats["fake"] else ""))
    for c in stats["crashes"]: print("  " + c)
    for o in stats["other"]: print("  other: " + o)
    if stats["errors"]: print(f"  {len(stats['errors'])} JS errors, first: {stats['errors'][0][:200]}")
    return 1 if stats["crashes"] or stats["other"] or stats["errors"] else 0

if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

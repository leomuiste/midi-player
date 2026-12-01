#!/usr/bin/env python3
"""Run tests/ui_smoke.py for every browser engine and device profile, a few at a time, and print a summary table.

  python tests/run_matrix.py                      # all engines x all profiles, on the current dist/index.html
  python tests/run_matrix.py webkit               # one engine
  python tests/run_matrix.py chromium,firefox phone,desktop

Full logs go to tests/out_matrix_<browser>_<profile>.log. Exits non-zero if any run fails.
Build first: `python build.py` (built-in song) or `python build.py --no-song` (the public build; uses a synthetic song).
"""
import os, pathlib, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = pathlib.Path(__file__).resolve().parent
ENGINES = ["chromium", "firefox", "webkit"]
PROFILES = ["phone", "small", "android", "tablet", "landscape", "desktop"]

def run(engine, profile):
    env = dict(os.environ, BROWSER=engine, PROFILE=profile, PYTHONIOENCODING="utf-8")
    env.pop("CHROME", None)
    r = subprocess.run([sys.executable, str(HERE / "ui_smoke.py")], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = r.stdout + r.stderr
    (HERE / f"out_matrix_{engine}_{profile}.log").write_text(out, encoding="utf-8")
    lines = out.splitlines()
    return engine, profile, r.returncode, sum(l.startswith("PASS") for l in lines), [l for l in lines if l.startswith("FAIL")], \
        any("stand-in audio" in l for l in lines), (lines[-1] if r.returncode and not any(l.startswith("FAIL") for l in lines) else "")

if __name__ == "__main__":
    engines = sys.argv[1].split(",") if len(sys.argv) > 1 else ENGINES
    profiles = sys.argv[2].split(",") if len(sys.argv) > 2 else PROFILES
    with ThreadPoolExecutor(max_workers=3) as ex:  # more in parallel makes the timing checks flaky
        results = list(ex.map(lambda a: run(*a), [(e, p) for p in profiles for e in engines]))
    bad = 0
    for e, p, rc, npass, fails, fake, crash in results:
        status = "ok  " if rc == 0 else "FAIL"
        bad += rc != 0
        print(f"{status} {e:9} {p:10} {npass:3} passed, {len(fails)} failed{'  (no Web Audio: sound checks skipped)' if fake else ''}")
        for f in fails: print("       " + f[:230])
        if crash: print("       crashed: " + crash[:230])
    print(f"\n{len(results) - bad} of {len(results)} runs passed")
    sys.exit(1 if bad else 0)

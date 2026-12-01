#!/usr/bin/env python3
"""Headless UI smoke test for dist/index.html, for one browser engine and one device profile.

  BROWSER=chromium|firefox|webkit   (default chromium; webkit is Safari's engine)
  PROFILE=phone|small|android|tablet|landscape|desktop   (default phone; see PROFILES)
  CHROME=/path/to/chrome            (chromium only: use a system Chrome/Edge)

Needs: pip install playwright && playwright install chromium firefox webkit.  Run every combination: tests/run_matrix.py.
Checks layout, controls, drag/drop, tempo, unison, and real audio output (signal level and pitch per instrument).
Screenshots go to tests/out_<browser>_<profile>_*.png. Exits non-zero if any check fails.
"""
import asyncio, os, pathlib, sys
from playwright.async_api import async_playwright

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # check names contain ♪ and −; some consoles aren't UTF-8
ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGE = (ROOT / "dist/index.html").as_uri()
OUT = ROOT / "tests"
BROWSER = os.environ.get("BROWSER", "chromium")
PROFILE = os.environ.get("PROFILE", "phone")
PROFILES = {  # viewport in CSS px; touch profiles also get real touch taps
    "phone":     dict(viewport={"width": 390, "height": 844}, device_scale_factor=3, has_touch=True, is_mobile=True),
    "small":     dict(viewport={"width": 320, "height": 568}, device_scale_factor=2, has_touch=True, is_mobile=True),
    "android":   dict(viewport={"width": 412, "height": 915}, device_scale_factor=2.625, has_touch=True, is_mobile=True),
    "tablet":    dict(viewport={"width": 820, "height": 1180}, device_scale_factor=2, has_touch=True, is_mobile=True),
    "landscape": dict(viewport={"width": 844, "height": 390}, device_scale_factor=3, has_touch=True, is_mobile=True),
    "desktop":   dict(viewport={"width": 1280, "height": 800}, device_scale_factor=1),
}
W = PROFILES[PROFILE]["viewport"]["width"]
shot = lambda name: str(OUT / f"out_{BROWSER}_{PROFILE}_{name}.png")
fails = []

# Playwright's WebKit build for Windows has no Web Audio. This stand-in gives the page an audio clock and inert nodes,
# so layout, controls and transport logic can still be tested there. Sound checks are skipped (window.__fakeAudio).
FAKE_AUDIO = """if(!window.AudioContext&&!window.webkitAudioContext){window.__fakeAudio=true;
const P=v=>({value:v,setValueAtTime(x){this.value=x},linearRampToValueAtTime(x){this.value=x},exponentialRampToValueAtTime(x){this.value=x},setTargetAtTime(x){this.value=x}});
const N=x=>Object.assign({connect(d){return d},disconnect(){},start(){},stop(){}},x);
window.AudioContext=class{
  constructor(){this.state='suspended';this.sampleRate=48000;this._t0=null;this.destination=N({})}
  get currentTime(){return this._t0===null?0:(performance.now()-this._t0)/1000}
  resume(){if(this._t0===null)this._t0=performance.now();this.state='running';return Promise.resolve()}
  createGain(){return N({gain:P(1)})}
  createOscillator(){return N({frequency:P(440),detune:P(0),setPeriodicWave(){}})}
  createBiquadFilter(){return N({frequency:P(350),Q:P(1),type:'lowpass'})}
  createDynamicsCompressor(){return N({})}
  createBufferSource(){return N({playbackRate:P(1),buffer:null})}
  createPeriodicWave(){return{}}
  decodeAudioData(ab,ok){const b={sampleRate:48000,duration:6,length:288000,getChannelData(){return new Float32Array(2000).fill(0.5)}};if(ok)ok(b);return Promise.resolve(b)}
}}"""

# RMS level of the master output (a test-only AnalyserNode tapped off the master gain).
RMS = """()=>{if(!window.__an){__an=ctx.createAnalyser();__an.fftSize=8192;master.connect(__an)}
  const b=new Float32Array(2048);__an.getFloatTimeDomainData(b);let s=0;for(const x of b)s+=x*x;return Math.sqrt(s/b.length)}"""
# Waits for the middle of a note, then returns [measured fundamental (Hz, strongest peak in 200-350 Hz), expected Hz, RMS].
PITCH = """async()=>{if(!window.__an){__an=ctx.createAnalyser();__an.fftSize=8192;master.connect(__an)}__an.smoothingTimeConstant=0;
  const t0=performance.now();let n=null;
  while(performance.now()-t0<4000){const t=pos();n=song.notes.find(m=>t>m.start+0.25&&t<m.end-0.02);if(n)break;await new Promise(r=>setTimeout(r,10))}
  if(!n)return null;const f=new Float32Array(__an.frequencyBinCount);__an.getFloatFrequencyData(f);const hz=ctx.sampleRate/__an.fftSize;
  let k=Math.ceil(200/hz);for(let i=k;i*hz<=350;i++)if(f[i]>f[k])k=i;
  const a=f[k-1],b=f[k],c=f[k+1],d=(a-c)/(2*(a-2*b+c)||1);
  const tb=new Float32Array(2048);__an.getFloatTimeDomainData(tb);let s=0;for(const x of tb)s+=x*x;
  return[(k+d)*hz,440*Math.pow(2,(n.n-69)/12),Math.sqrt(s/tb.length)]}"""

def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  ({detail})" if detail else ""))
    if not ok: fails.append(name)

# Builds a type-0 MIDI file in the page with nch channels, cnt notes each (default 8), one every 0.5 s.
# uni=true: every channel plays the same pitches at the same times (unison).
MK_MIDI = """(nch,uni,cnt=8)=>{const vlq=v=>{const o=[v&127];while(v>>=7)o.unshift((v&127)|128);return o};
  const ev=[];for(let c=0;c<nch;c++)for(let k=0;k<cnt;k++){const st=k*480,n=uni?60+(k%3):48+c*4+(k%3);ev.push([st,0x90|c,n,90],[st+400,0x80|c,n,0])}
  ev.sort((a,b)=>a[0]-b[0]||a[3]-b[3]);const t=[];let last=0;for(const e of ev){t.push(...vlq(e[0]-last),e[1],e[2],e[3]);last=e[0]}
  t.push(0,0xFF,0x2F,0);const L=t.length;
  return new Uint8Array([0x4D,0x54,0x68,0x64,0,0,0,6,0,0,0,1,1,0xE0,0x4D,0x54,0x72,0x6B,L>>>24&255,L>>16&255,L>>8&255,L&255,...t]).buffer}"""

# Layout facts about the lane panel inside the roll.
GEOM = """()=>{const roll=document.querySelector('.roll').getBoundingClientRect(),pan=document.getElementById('lanes').getBoundingClientRect();
  const rows=[...document.querySelectorAll('#lanes .lane')],inR=r=>r.left>=roll.left-.5&&r.right<=roll.right+.5&&r.top>=roll.top-.5&&r.bottom<=roll.bottom+.5;
  const btns=[...document.querySelectorAll('#lanes .lane button')].map(b=>b.getBoundingClientRect());
  const sq=btns.every(b=>Math.abs(b.width-b.height)<.6&&Math.abs(b.width-btns[0].width)<.6);
  const corner=[...document.querySelectorAll('#lanes .lnc button')].map(b=>b.getBoundingClientRect());
  const rowsNoOverlap=rows.every((r,i)=>i===0||rows[i-1].getBoundingClientRect().bottom<=r.getBoundingClientRect().top+.5);
  const cornerBelowRows=!rows.length||corner.every(c=>c.top>=rows[rows.length-1].getBoundingClientRect().bottom-.5);
  const textFits=[...document.querySelectorAll('#lanes button')].every(b=>b.scrollWidth<=b.clientWidth+1);
  return{rows:rows.length,lanes:laneChans().length,rowsInRoll:rows.every(r=>inR(r.getBoundingClientRect())),
    cornerInRoll:corner.length===2&&corner.every(inR),cornerBelowRows,rowsNoOverlap,square:sq,btn:Math.round(btns[0].width),textFits,
    playheadAtPanelEdge:Math.abs((pan.right-roll.left)-laneW)<1,ahead:Math.round(roll.right-pan.right),rollW:Math.round(roll.width),rollH:Math.round(roll.height),
    pageOverflowX:document.documentElement.scrollWidth>innerWidth}}"""

# Simulates dragging a file over the roll and dropping it. Args: [file name, MIME type, lanes (0 = not a MIDI file)].
DROP = """async ([name,type,lanes])=>{const roll=document.querySelector('.roll'),mk=(MK);
  const dt=new DataTransfer();dt.items.add(new File([lanes?mk(lanes):'not midi'],name,{type}));
  roll.dispatchEvent(new DragEvent('dragenter',{dataTransfer:dt,bubbles:true,cancelable:true}));const highlighted=roll.classList.contains('drop');
  roll.dispatchEvent(new DragEvent('drop',{dataTransfer:dt,bubbles:true,cancelable:true}));
  await new Promise(r=>setTimeout(r,300));
  return{highlighted,cleared:!roll.classList.contains('drop'),title:document.getElementById('title').textContent,
    info:document.getElementById('info').textContent,rows:document.querySelectorAll('#lanes .lane').length,
    disabled:document.querySelectorAll(':disabled').length,nosong:document.body.classList.contains('nosong')}}""".replace("(MK)", "(" + MK_MIDI + ")")

def mk_midi(nch):
    """Same synthetic type-0 MIDI as MK_MIDI, as bytes (for the real file chooser)."""
    def vlq(v):
        o = [v & 127]; v >>= 7
        while v: o.insert(0, (v & 127) | 128); v >>= 7
        return o
    ev = [e for c in range(nch) for k in range(8)
          for e in ((k * 480, 0x90 | c, 48 + c * 4 + k % 3, 90), (k * 480 + 400, 0x80 | c, 48 + c * 4 + k % 3, 0))]
    ev.sort(key=lambda e: (e[0], e[3]))
    t, last = [], 0
    for e in ev: t += vlq(e[0] - last) + list(e[1:]); last = e[0]
    t += [0, 0xFF, 0x2F, 0]
    return b"MThd" + bytes([0, 0, 0, 6, 0, 0, 0, 1, 1, 0xE0]) + b"MTrk" + len(t).to_bytes(4, "big") + bytes(t)

def check_geom(tag, g, lanes):
    check(f"[{tag}] {lanes} lane rows render in the roll", g["rows"] == lanes == g["lanes"] and g["rowsInRoll"], str(g))
    check(f"[{tag}] ♪ All / Reset inside roll, below the rows", g["cornerInRoll"] and g["cornerBelowRows"])
    check(f"[{tag}] S, M and note buttons square and equal size", g["square"], f"{g['btn']} px")
    check(f"[{tag}] rows don't overlap, button text fits", g["rowsNoOverlap"] and g["textFits"])
    check(f"[{tag}] playhead at panel edge, music ahead visible", g["playheadAtPanelEdge"] and g["ahead"] >= g["rollW"] * 0.5,
          f"ahead {g['ahead']} of {g['rollW']} px, roll height {g['rollH']}")
    check(f"[{tag}] no horizontal page overflow", not g["pageOverflowX"])

async def main():
    async with async_playwright() as p:
        kw = {}
        if BROWSER == "chromium":
            kw["args"] = ["--autoplay-policy=no-user-gesture-required"]
            if os.environ.get("CHROME"): kw["executable_path"] = os.environ["CHROME"]
        if BROWSER == "firefox": kw["firefox_user_prefs"] = {"media.autoplay.default": 0, "media.autoplay.blocking_policy": 0}
        b = await getattr(p, BROWSER).launch(**kw)
        prof = dict(PROFILES[PROFILE])
        if BROWSER == "firefox": prof.pop("is_mobile", None)  # not supported by Firefox
        touch = bool(prof.get("has_touch"))
        cx = await b.new_context(**prof)
        await cx.add_init_script(FAKE_AUDIO)
        pg = await cx.new_page()
        print(f"== {BROWSER} {b.version} / {PROFILE} {W}x{prof['viewport']['height']} @{prof['device_scale_factor']}x{' touch' if touch else ''} ==")
        errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.on("crash", lambda _: print("PAGE CRASHED (the browser's page process died) after the last check above", flush=True))
        await pg.goto(PAGE)
        fake = await pg.evaluate("!!window.__fakeAudio")
        if fake: print("NOTE this engine build has no Web Audio: using a stand-in audio clock, sound checks are skipped")
        if not await pg.evaluate("!!song"):
            n = await pg.evaluate('document.querySelectorAll(":disabled").length')
            check("no-song: controls disabled", n > 0 and await pg.evaluate('document.body.classList.contains("nosong")'), f"{n} disabled")
            await pg.screenshot(path=shot("nosong"), full_page=True)
            check("no-song: header Open .mid hidden", not await pg.locator("label.open").is_visible())
            check("no-song: info button visible and usable, tempo and transpose buttons disabled",
                  await pg.locator("#infob").is_enabled() and await pg.locator("#infob").is_visible()
                  and await pg.evaluate('["tdn","tup","bpm","trdn","trup","trv"].every(id=>document.getElementById(id).disabled)'))
            async with pg.expect_file_chooser(timeout=3000) as fc:
                await pg.click(".roll")
            await (await fc.value).set_files({"name": "picked-2-lanes.mid", "mimeType": "audio/midi", "buffer": mk_midi(2)})
            await pg.wait_for_timeout(300)
            st = await pg.evaluate('[document.getElementById("title").textContent,document.querySelectorAll("#lanes .lane").length]')
            check("no-song: tapping the empty roll opens the file chooser and loads the file", st == ["picked-2-lanes.mid", 2], str(st))
            check("after loading: header Open .mid visible, roll tap layer gone",
                  await pg.locator("label.open").is_visible() and not await pg.locator("label.pick").is_visible())
            await pg.reload()
            d = await pg.evaluate(DROP, ["dropped-4-lanes.mid", "audio/midi", 4])
            check("no-song: dropping a .mid on the roll opens it and enables controls",
                  d["highlighted"] and d["cleared"] and d["title"] == "dropped-4-lanes.mid" and d["rows"] == 4 and d["disabled"] == 0 and not d["nosong"], str(d))
            # no built-in song (the public build, CI): run everything below on a synthetic 4-lane, 20 s song
            await pg.reload()
            await pg.evaluate(f"load(({MK_MIDI})(4,false,40),'synthetic-4-lanes.mid')")

        # --- icons: all three embedded data URIs decode as images of the right size ---
        ic = await pg.evaluate("""async()=>Promise.all([...document.querySelectorAll('link[rel=icon],link[rel=apple-touch-icon]')].map(l=>new Promise(r=>{
          const i=new Image();i.onload=()=>r([l.rel,l.type||'png',i.naturalWidth,i.naturalHeight]);i.onerror=()=>r([l.rel,l.type,0,0]);i.src=l.href})))""")
        check("favicon (PNG 32 + SVG) and iPhone home-screen icon (180) are embedded and load",
              len(ic) == 3 and ic[0][2] == 32 and ic[1][2] > 0 and ic[2][2] == 180 and all(x[2] == x[3] for x in ic), str(ic))  # SVG: scalable, any size

        # --- Now Playing (lock screen, iPhone Dynamic Island): song name and embedded 512 px artwork ---
        np = await pg.evaluate("""async()=>{const m=navigator.mediaSession&&navigator.mediaSession.metadata;if(!m)return null;
          const a=m.artwork[0],sz=await new Promise(r=>{const i=new Image();i.onload=()=>r([i.naturalWidth,i.naturalHeight]);i.onerror=()=>r([0,0]);i.src=a.src});
          return[m.title,document.getElementById('title').textContent,m.artist,a.sizes,a.src.slice(0,22),sz]}""")
        if np is None: print("SKIP Now Playing checks: this engine build has no Media Session")
        else: check("Now Playing: song name, 'MIDI Player' and the embedded 512 px artwork are set",
                    np[0] == np[1] and np[2] == "MIDI Player" and np[3] == "512x512" and np[4] == "data:image/png;base64," and np[5] == [512, 512], str(np))

        # --- layout with the built-in song ---
        check("song loaded: header Open .mid visible, roll tap layer gone",
              await pg.locator("label.open").is_visible() and not await pg.locator("label.pick").is_visible())
        check_geom(f"{W}px song", await pg.evaluate(GEOM), await pg.evaluate("laneChans().length"))

        # --- count-in ---
        await pg.select_option("#inst", "piano")
        await pg.click("#met"); await pg.click("#cin"); await pg.click("#play")
        try: await pg.wait_for_function("document.getElementById('cnt').textContent!==''", timeout=8000)  # Play first waits for the piano samples;
        except Exception: pass                                                                            # a fixed wait ran past the bar on a slow CI machine
        await pg.wait_for_timeout(300)
        ci = await pg.evaluate("[countMarks.length, seg.c0-ctx.currentTime]")
        check("count-in clicks scheduled, music starts later", ci[0] >= 2 and ci[1] > 0, f"marks {ci[0]}, music in {ci[1]:.2f}s")
        cn = await pg.evaluate("""()=>{const e=document.getElementById('cnt'),r=e.getBoundingClientRect(),l=document.getElementById('lanes').getBoundingClientRect();
          return{txt:e.textContent,dx:(r.left+r.right)/2-document.documentElement.clientWidth/2,abovePanel:+getComputedStyle(e).zIndex>+getComputedStyle(document.getElementById('lanes')).zIndex}}""")
        check("count-in number shows, centred on the page, above the lane panel", cn["txt"].isdigit() and abs(cn["dx"]) < 1 and cn["abovePanel"], str(cn))
        await pg.screenshot(path=shot("countin"))
        await pg.wait_for_timeout(int(ci[1] * 1000) + 300)
        check("count-in number disappears when the music starts", await pg.evaluate("document.getElementById('cnt').textContent") == "")
        await pg.click("#play")  # pause
        await pg.click("#cin"); await pg.click("#met")

        # --- note buttons: current note while sounding, next note when the lane is silent ---
        nb = await pg.evaluate("""()=>{const c=laneChans()[0],ns=laneNotes[c],btn=()=>document.querySelector(`.lane[data-ch="${c}"] .pt`).textContent;
          const r={};const n=ns.find(n=>n.end-n.start>0.2);offset=(n.start+n.end)/2;draw();
          r.sounding=btn();r.soundingOk=ns.filter(m=>m.start<=offset&&m.end>offset).map(m=>noteName(m.n)).includes(r.sounding);
          let gap=null;if(ns[0].start>0.1)gap=[0,ns[0]];else for(let i=1;i<ns.length;i++)if(ns[i].start>ns[i-1].end+0.1&&ns.slice(0,i).every(m=>m.end<ns[i].start-0.05)){gap=[ns[i-1].end,ns[i]];break}
          if(gap){offset=(gap[0]+gap[1].start)/2;draw();r.silent=btn();r.silentOk=r.silent===noteName(gap[1].n)}
          r.allLabels=[...document.querySelectorAll('.lane .pt')].map(b=>b.textContent);return r}""")
        check("note button shows the sounding note", nb["soundingOk"], nb["sounding"])
        if "silentOk" in nb: check("note button shows the next note when lane is silent", nb["silentOk"], nb["silent"])
        else: print("SKIP next-note check: lane 1 has no silent gap")
        check("note button labels are bare note names", all(l == "–" or (2 <= len(l) <= 4 and l[-1].isdigit()) for l in nb["allLabels"]), " | ".join(nb["allLabels"]))
        await pg.evaluate("prevOut=null")
        await pg.click(".lane .pt")
        await pg.wait_for_timeout(300)
        check("tapping a note button plays it", await pg.evaluate("prevOut!==null"))
        await pg.click("#pall"); await pg.wait_for_timeout(200)
        check("♪ All plays", await pg.evaluate("prevOut!==null"))

        # --- solo / mute while playing ---
        await pg.select_option("#inst", "synth")
        await pg.evaluate("offset=0"); await pg.click("#play"); await pg.wait_for_timeout(300)
        # lanes: per-lane UI state; voices: the gain of every voice sounding right now must be 1 iff any of its lanes is audible.
        # Only sounding voices count: Chromium stops updating the gain readback of a node whose note hasn't started or has ended.
        state = """()=>{const now=ctx.currentTime,lv=live.filter(v=>ctxOf(v.members[0].start)<now-0.05&&v.end-1>now+0.05);
          return{lanes:laneChans().map(c=>({c,aud:audible(c),off:document.querySelector(`.lane[data-ch="${c}"]`).classList.contains('off'),
            s:document.querySelector(`.lane[data-ch="${c}"] .s`).classList.contains('on'),m:document.querySelector(`.lane[data-ch="${c}"] .m`).classList.contains('on')})),
          nLive:lv.length,wrong:lv.filter(v=>Math.abs(v.g.gain.value-(v.members.some(m=>audible(m.ch))?1:0))>0.05).length}}"""
        async def lane_state():  # between two short notes nothing sounds for a moment: look again
            for _ in range(5):
                st = await pg.evaluate(state)
                if st["nLive"]: break
                await pg.wait_for_timeout(110)
            return st
        await pg.click(".lane:nth-child(1) .s"); await pg.wait_for_timeout(300)
        st = await lane_state(); L = st["lanes"]
        check("solo lane 1: only lane 1 audible, others dimmed, voice gains follow", L[0]["aud"] and L[0]["s"] and not L[0]["off"]
              and all(not x["aud"] and x["off"] for x in L[1:]) and st["nLive"] > 0 and st["wrong"] == 0,
              f"{[(x['aud'], x['off']) for x in L]}, {st['nLive']} live voices, {st['wrong']} wrong gains")
        await pg.screenshot(path=shot("solo"))
        await pg.click(".lane:nth-child(1) .s"); await pg.click(".lane:nth-child(2) .m"); await pg.wait_for_timeout(300)
        st = await lane_state(); L = st["lanes"]
        check("mute lane 2: lane 2 silent and dimmed, others audible, voice gains follow", not L[1]["aud"] and L[1]["m"] and L[1]["off"]
              and all(x["aud"] and not x["off"] for i, x in enumerate(L) if i != 1) and st["nLive"] > 0 and st["wrong"] == 0,
              f"{[(x['aud'], x['off']) for x in L]}, {st['nLive']} live voices, {st['wrong']} wrong gains")
        await pg.click("#play")
        await pg.screenshot(path=shot("page"), full_page=True)
        await pg.click("#reset")
        st = await pg.evaluate(state)
        check("Reset clears solo/mute", not any(x["off"] or x["s"] or x["m"] for x in st["lanes"]))

        # --- real sound: the master output carries signal, muting every lane silences it ---
        if not fake:
            await pg.evaluate("prevOut&&prevOut.disconnect()")  # the ♪ All chord from the note-button checks may still ring
            await pg.evaluate("offset=0"); await pg.click("#play"); await pg.evaluate(RMS)  # first call attaches the meter
            await pg.wait_for_timeout(700)
            loud = max([await pg.evaluate(RMS) for _ in range(3)])
            for i in range(await pg.evaluate("laneChans().length")): await pg.click(f".lane:nth-child({i + 1}) .m")
            await pg.wait_for_timeout(600)
            quiet = max([await pg.evaluate(RMS) for _ in range(3)])
            check("sound: playing produces signal; muting every lane silences it", loud > 0.003 and quiet < loud * 0.05, f"RMS playing {loud:.4f}, all muted {quiet:.5f}")
            await pg.click("#reset"); await pg.wait_for_timeout(500)
            back = max([await pg.evaluate(RMS) for _ in range(3)])
            check("sound: Reset brings it back while playing", back > 0.003, f"RMS {back:.4f}")

            # --- the audio clock gets interrupted (phone call, lock screen): pause in place, Play resumes ---
            await pg.wait_for_timeout(600)
            await pg.evaluate("ctx.suspend()"); await pg.wait_for_timeout(300)
            it = await pg.evaluate("[playing,offset,document.getElementById('play').textContent]")
            check("interrupted audio pauses at the current position", it[0] is False and it[1] > 0.5 and "Play" in it[2], str(it))
            await pg.click("#play"); await pg.wait_for_timeout(400)
            it2 = await pg.evaluate("[playing,ctx.state,pos()]")
            check("Play after an interruption resumes from there", it2[0] and it2[1] == "running" and it2[2] > it[1], str(it2))
            await pg.click("#play")
        # --- background tab: timers slow down, so the scheduler looks further ahead ---
        await pg.evaluate("offset=0"); await pg.click("#play"); await pg.wait_for_timeout(300)
        bg = await pg.evaluate("""()=>{const lead=()=>ni?song.groups[ni-1].start-pos():0,a=lead();
          Object.defineProperty(document,'hidden',{get:()=>true,configurable:true});document.dispatchEvent(new Event('visibilitychange'));
          const b=lead();delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));return[a,b,playing]}""")
        check("hidden page: notes are scheduled further ahead (1.5 s+), playback continues", bg[0] < 0.6 and bg[1] > 1.5 and bg[2], f"lead {bg[0]:.2f}s visible, {bg[1]:.2f}s hidden")
        await pg.click("#stop")

        # --- keyboard: Space/Enter work on the buttons; tempo steps once per key press ---
        b0 = await pg.evaluate("bpm")
        await pg.focus("#tup"); await pg.keyboard.press("Enter")
        k1 = await pg.evaluate("[bpm,speed===bpm/song.bpm]")
        await pg.click("#tup"); await pg.focus("#tup"); await pg.keyboard.press("Enter")  # Safari doesn't focus a button on click
        k2 = await pg.evaluate("bpm")
        check("keyboard: Enter on + adds exactly 1; a click then Enter adds exactly 2 more", k1 == [b0 + 1, True] and k2 == b0 + 3, f"{b0} -> {k1[0]} -> {k2}")
        await pg.click("#bpm")
        await pg.focus("#play"); await pg.keyboard.press("Space"); await pg.wait_for_timeout(300)
        kp = await pg.evaluate("playing"); await pg.keyboard.press("Space"); await pg.wait_for_timeout(100)
        check("keyboard: Space on Play starts and pauses", kp and not await pg.evaluate("playing"))
        await pg.click("#stop")

        # --- real touch taps (touch profiles): one tap = one action, no page zoom on quick double taps ---
        if touch:
            b0 = await pg.evaluate("bpm")
            await pg.tap("#tup"); await pg.wait_for_timeout(150)
            t1 = await pg.evaluate("bpm")
            await pg.tap("#tdn"); await pg.wait_for_timeout(150)
            check("touch: a tap on + adds exactly 1 BPM, a tap on - takes it back", t1 == b0 + 1 and await pg.evaluate("[bpm,speed]") == [b0, 1], f"{b0} -> {t1}")
            await pg.tap(".lane:nth-child(1) .s"); s1 = await pg.evaluate("solo.size")
            await pg.tap(".lane:nth-child(1) .s"); await pg.tap(".lane:nth-child(1) .s"); await pg.tap(".lane:nth-child(1) .s")
            zs = await pg.evaluate("[solo.size,window.visualViewport?visualViewport.scale:1]")
            check("touch: S toggles on each tap; quick repeated taps don't zoom the page", s1 == 1 and zs == [0, 1], f"solo {s1} -> {zs[0]}, zoom {zs[1]}")
            await pg.tap("#play"); await pg.wait_for_timeout(400)
            tp = await pg.evaluate("playing"); await pg.tap("#play"); await pg.wait_for_timeout(100)
            check("touch: tapping Play starts, tapping again pauses", tp and not await pg.evaluate("playing"))
            await pg.tap(".lane:nth-child(2) .pt"); await pg.wait_for_timeout(100)
            await pg.tap("#infob"); await pg.wait_for_timeout(150); io = await pg.evaluate("about.open")
            await pg.tap("#about .dh button"); await pg.wait_for_timeout(150)
            check("touch: info opens and closes by tap", io and not await pg.evaluate("about.open"))
            await pg.click("#stop")

        # --- end of song stops playback ---
        await pg.evaluate("(()=>{offset=song.duration-1})()"); await pg.click("#play"); await pg.wait_for_timeout(2500)
        check("stops at end", await pg.evaluate("!playing && offset===0"))

        # --- drag the roll to move through the song ---
        await pg.evaluate("scrollTo(0,0)")  # mouse sequences use fixed coordinates: keep the roll and timeline in view
        box = await pg.locator("#roll").bounding_box()
        y = box["y"] + box["height"] / 2
        lw, pxs = await pg.evaluate("[laneW,(cv.clientWidth-laneW)/AHEAD]")  # px per second
        async def drag_roll(x0, dx, mid=None):
            await pg.mouse.move(x0, y); await pg.mouse.down()
            for i in range(1, 11): await pg.mouse.move(x0 + dx * i / 10, y)
            r = await pg.evaluate(mid) if mid else None
            await pg.mouse.up(); return r
        await pg.evaluate("offset=2;draw()")
        await drag_roll(box["x"] + box["width"] - 20, -100)
        o = await pg.evaluate("offset")
        check("drag left moves forward by the dragged distance", abs(o - (2 + 100 / pxs)) < 0.05, f"offset {o:.2f}, expected {2 + 100 / pxs:.2f}")
        await drag_roll(box["x"] + box["width"] - 120, 60)
        o2 = await pg.evaluate("offset")
        check("drag right moves back", abs(o2 - (o - 60 / pxs)) < 0.05, f"offset {o2:.2f}")
        await pg.evaluate("offset=0.5;draw()")
        await drag_roll(box["x"] + lw + 10, min(200, box["width"] - lw - 20))  # stay inside the window
        check("dragging back stops at the start", await pg.evaluate("offset") == 0)
        await pg.evaluate("offset=2;draw()"); await pg.click("#play"); await pg.wait_for_timeout(400)
        await pg.evaluate("scrollTo(0,0)")  # clicking Play can scroll a short viewport
        await pg.mouse.click(box["x"] + box["width"] - 60, y); await pg.wait_for_timeout(100)
        check("a tap on the roll doesn't pause playback", await pg.evaluate("playing"))
        before = await pg.evaluate("pos()")
        during = await drag_roll(box["x"] + box["width"] - 20, -100, "playing")
        await pg.wait_for_timeout(300)
        after = await pg.evaluate("[playing,pos()]")
        check("drag while playing pauses, then resumes from the new spot",
              during is False and after[0] and after[1] > before + 100 / pxs * 0.8, f"before {before:.2f}, after {after[1]:.2f}")
        await pg.click("#play")

        # --- header: Open .mid left of the always-visible info button; info window holds help + piano credit ---
        hb = await pg.evaluate("""()=>{const o=document.querySelector('label.open').getBoundingClientRect(),i=document.getElementById('infob').getBoundingClientRect(),
          m=document.querySelector('main').getBoundingClientRect();return[o.right<=i.left,Math.round(m.right-i.right),Math.round(i.width),Math.round(i.height)]}""")
        check("header: Open .mid sits left of the round info button at the top right", hb[0] and hb[1] == 16 and hb[2] == hb[3], str(hb))
        check("credit and help text are gone from the page itself",
              not await pg.evaluate("[...document.querySelectorAll('main *')].some(e=>e.textContent.includes('Salamander'))"))
        await pg.click("#infob")
        dl = await pg.evaluate("[about.open,about.textContent.includes('Salamander Grand Piano by Alexander Holm'),about.textContent.includes('CC BY 3.0')]")
        check("info button opens the info window with the piano credit", all(dl), str(dl))
        hs = await pg.evaluate("[[...about.querySelectorAll('h3')].map(h=>h.textContent),about.textContent.includes('iPhone')]")
        by_ = await pg.evaluate("(()=>{const c=about.querySelector('.credit');return[c.nextElementSibling&&c.nextElementSibling.textContent,!c.nextElementSibling.nextElementSibling]})()")
        check("info window ends with the 'Made by' line right after the piano credit",
              by_ == ["Made by Leo Muiste with some help from Claude Code.", True], str(by_))
        check("info window explains Transpose", "Transpose" in hs[0], str(hs[0]))
        check("info window: no Play/Stop, Metronome or Sound titles, not iPhone-specific",
              not any(h in hs[0] for h in ("Play and Stop", "Metronome and Count-in", "Sound")) and not hs[1], str(hs))
        await pg.screenshot(path=shot("info"))
        await pg.click("#about .dh button"); await pg.wait_for_timeout(100)
        check("✕ closes the info window", not await pg.evaluate("about.open"))
        await pg.click("#infob"); await pg.mouse.click(5, 5); await pg.wait_for_timeout(100)
        check("tapping outside closes the info window", not await pg.evaluate("about.open"))

        # --- tempo: original shown top left; − [BPM] + ; tap = ±1, hold repeats ~3-4/s, applied on release ---
        orig = await pg.evaluate("Math.round(song.bpm)")
        info = await pg.evaluate("document.getElementById('info').textContent")
        check("info line starts with the file's original tempo as 'N BPM'", info.startswith(f"{orig} BPM · "), info)
        # one row: tempo in the left half, transpose in the right half; square − and + buttons; the unit sits under the number
        gaps = await pg.evaluate("""()=>{const r=id=>document.getElementById(id).getBoundingClientRect(),d=r('tdn'),b=r('bpm'),u=r('tup'),e=r('trdn'),v=r('trv'),f=r('trup');
          const m=document.querySelector('.ctl').getBoundingClientRect(),mid=document.documentElement.clientWidth/2,sm=id=>document.querySelector('#'+id+' small').getBoundingClientRect();
          return{gaps:[b.left-d.right,u.left-b.right,v.left-e.right,f.left-v.right],edges:[d.left-m.left,m.right-f.right],halves:[mid-u.right,e.left-mid],
            sameRow:[d,b,u,e,v,f].every(x=>Math.abs(x.top-d.top)<1&&Math.abs(x.height-d.height)<1),square:[d,u,e,f].map(x=>[Math.round(x.width),Math.round(x.height)]),
            widths:[Math.round(b.width),Math.round(v.width)],unitBelow:[sm('bpm').top-b.top,sm('trv').top-v.top],
            fits:['bpm','trv'].map(id=>{const el=document.getElementById(id);return el.scrollWidth<=el.clientWidth&&el.scrollHeight<=el.clientHeight})}}""")
        check("tempo and transpose share one row: tempo fills the left half, transpose the right half",
              gaps["sameRow"] and all(abs(x) < 1 for x in gaps["edges"]) and all(2 <= x <= 6 for x in gaps["halves"]) and abs(gaps["widths"][0] - gaps["widths"][1]) <= 1, str(gaps))
        check("− and + sit right next to their number", all(0 <= x <= 8 for x in gaps["gaps"]), str(gaps["gaps"]))
        check("the four − and + buttons are square and the same size", all(x[0] == x[1] == gaps["square"][0][0] and x[0] >= 40 for x in gaps["square"]), str(gaps["square"]))
        check("BPM and semitones sit under their numbers and fit", all(x > 12 for x in gaps["unitBelow"]) and all(gaps["fits"]), f"{gaps['unitBelow']}, fits {gaps['fits']}")
        lbl = await pg.evaluate("[...document.querySelectorAll('.row')].map(r=>[...r.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent.trim()).join(''))")
        check("no 'Tempo' / 'Sound' text labels next to the fields", not any(lbl), str(lbl))
        check("tempo starts at the original", await pg.evaluate("[bpm,speed]") == [orig, 1])
        await pg.click("#tup")
        st = await pg.evaluate("[bpm,speed,song.bpm,document.getElementById('bpm').textContent]")
        check("tap + adds 1 BPM and changes speed", st[0] == orig + 1 and abs(st[1] - (orig + 1) / st[2]) < 1e-9 and st[3] == f"{orig + 1}BPM", str(st))
        await pg.click("#tdn")
        check("tap − takes it back to exactly the original speed", await pg.evaluate("[bpm,speed]") == [orig, 1])
        await pg.evaluate("document.getElementById('tup').scrollIntoView({block:'center'})")
        tb = await pg.locator("#tup").bounding_box()
        await pg.mouse.move(tb["x"] + tb["width"] / 2, tb["y"] + tb["height"] / 2); await pg.mouse.down()
        await pg.wait_for_timeout(2000)
        mid = await pg.evaluate("[bpm,speed]")
        await pg.mouse.up()
        steps = mid[0] - orig  # expected: 1 at press + 1 at 450 ms + every 125 ms after = 14 in 2 s
        check("hold + repeats at 8 per second", 12 <= steps <= 15, f"{steps} steps in 2.0 s")
        rel = await pg.evaluate("[bpm,speed,song.bpm]")
        check("while held, only the number changes; speed applies on release",
              mid[1] == 1 and abs(rel[1] - rel[0] / rel[2]) < 1e-9, f"held {mid}, released {rel}")
        await pg.click("#bpm")
        check("tapping the number resets to the original tempo", await pg.evaluate("[bpm,speed]") == [orig, 1])
        await pg.evaluate("bpm=Math.floor(song.bpm*1.5);tempoLabel()"); await pg.click("#tup")
        await pg.evaluate("bpm=Math.ceil(song.bpm*0.5);tempoLabel()"); await pg.click("#tdn")
        check("tempo stops at half and 1.5 times the original", await pg.evaluate("bpm===Math.ceil(song.bpm*0.5)"))
        await pg.click("#bpm")

        # --- transpose: − [semitones] + right of the tempo; moves what is played and the note names; tap the number to reset ---
        tg = await pg.evaluate("[document.getElementById('trv').textContent,tr]")
        check("transpose starts at 0", tg == ["0semitones", 0], str(tg))
        await pg.evaluate("()=>{offset=0;draw();window.trCalls=[];window.trVoice=voice;voice=(n,t0,t1,out)=>{trCalls.push(n.n);trVoice(n,t0,t1,out)}}")
        n0 = await pg.evaluate("nextNote(laneChans()[0],0).n")
        await pg.click("#trup"); await pg.click("#trup")
        t2 = await pg.evaluate("[tr,document.getElementById('trv').textContent,document.querySelector('.lane .pt').textContent]")
        SH, FL = "C C♯ D D♯ E F F♯ G G♯ A A♯ B".split(), "C D♭ D E♭ E F G♭ G A♭ A B♭ B".split()
        want = {x[(n0 + 2) % 12] + str((n0 + 2) // 12 - 1) for x in (SH, FL)}
        check("two taps on + give +2 semitones; the note button shows the note two semitones up", t2[:2] == [2, "+2semitones"] and t2[2] in want, f"{t2}, file note {n0}")
        await pg.click(".lane .pt"); await pg.wait_for_timeout(100)
        tp1 = await pg.evaluate("trCalls.slice()")
        await pg.evaluate("trCalls.length=0"); await pg.click("#play"); await pg.wait_for_timeout(500)
        tp2 = await pg.evaluate("[trCalls.slice(),song.groups.map(g=>g.n),navigator.mediaSession?navigator.mediaSession.playbackState:null]")
        await pg.click("#trdn"); await pg.wait_for_timeout(300)  # while playing: playback restarts in the new key
        tp3 = await pg.evaluate("[tr,playing,trCalls[trCalls.length-1]]")
        await pg.click("#play"); await pg.wait_for_timeout(100)
        check("transposed: the note button and the song play two semitones up", tp1 == [n0 + 2] and len(tp2[0]) > 0 and all(x - 2 in tp2[1] for x in tp2[0]), f"{tp1}, {tp2[0][:6]}")
        check("changing it while playing keeps playing, in the new key", tp3[0] == 1 and tp3[1] and tp3[2] - 1 in tp2[1], str(tp3))
        if tp2[2] is not None:
            check("Now Playing: state follows Play and Pause", tp2[2] == "playing" and await pg.evaluate("navigator.mediaSession.playbackState") == "paused", tp2[2])
        await pg.click("#trv")
        check("tapping the number goes back to the original key", await pg.evaluate("[tr,document.getElementById('trv').textContent,document.querySelector('.lane .pt').textContent===noteName(nextNote(laneChans()[0],pos()).n)]") == [0, "0semitones", True])
        lim = await pg.evaluate("""()=>{const b=document.getElementById('trv'),r=[];for(const[v,id]of[[12,'trup'],[-12,'trdn']]){tr=v;trLabel();document.getElementById(id).click();r.push([tr,b.textContent,b.scrollWidth<=b.clientWidth&&b.scrollHeight<=b.clientHeight])}
          tr=-1;trLabel();r.push(b.textContent);const sf=song.sf;song.sf=0;r.push([1,2,-2,5,7].map(v=>{tr=v;return useFlats()}));song.sf=sf;tr=0;trLabel();draw();voice=trVoice;return r}""")
        check("transpose stops at an octave up and down, the text fits; −1 reads 'semitone'",
              lim[0] == [12, "+12semitones", True] and lim[1] == [-12, "−12semitones", True] and lim[2] == "−1semitone", str(lim[:3]))
        check("note names follow the transposed key (from C: +1 flats, +2 sharps, −2 flats, +5 flats, +7 sharps)", lim[3] == [True, False, True, True, False], str(lim[3]))
        await pg.click("#trup")

        # --- unison: the same pitch starting together in several lanes plays as ONE voice ---
        await pg.evaluate(f"""()=>{{load(({MK_MIDI})(4,true),'unison-4.mid');window.calls=[];window.origVoice=voice;
          voice=(n,t0,t1,out)=>{{calls.push([n.n,+t0.toFixed(3),out]);origVoice(n,t0,t1,out)}}}}""")
        check("opening another song resets the transposition", await pg.evaluate("[tr,document.getElementById('trv').textContent]") == [0, "0semitones"])
        await pg.click("#play"); await pg.wait_for_timeout(1300)
        u = await pg.evaluate("""()=>{const keys=calls.map(c=>c[0]+'@'+c[1]);
          return{calls:calls.length,unique:new Set(keys).size,groups:song.groups.length,notes:song.notes.length,
            members:song.groups.map(g=>g.members.length)}}""")
        check("unison: 4 lanes on the same note are grouped into one voice each", u["groups"] * 4 == u["notes"] and set(u["members"]) == {4}, str(u))
        check("unison: each onset is played once, not 4 times", u["calls"] >= 2 and u["calls"] == u["unique"], f"{u['calls']} voices started for {u['calls']} onsets")
        await pg.click(".lane:nth-child(1) .m"); await pg.wait_for_timeout(250)
        st = await lane_state()
        check("unison: muting one of the lanes keeps the shared note sounding",
              st["nLive"] > 0 and st["wrong"] == 0 and await pg.evaluate("live.filter(v=>v.end>ctx.currentTime).some(v=>v.g.gain.value>0.95)"))
        await pg.click("#play"); await pg.click("#reset")
        await pg.evaluate("calls.length=0"); await pg.click("#pall"); await pg.wait_for_timeout(100)
        check("unison: ♪ All plays a shared pitch once", await pg.evaluate("calls.length") == 1, str(await pg.evaluate("calls.length")))
        await pg.evaluate("()=>{voice=origVoice}")

        # --- every instrument plays the right pitch at a sane level (measured from the output, 4 lanes in unison) ---
        if not fake:
            await pg.evaluate(f"load(({MK_MIDI})(4,true,16),'unison-4.mid')")
            for name in ("synth", "piano", "organ", "choir", "duu"):
                await pg.select_option("#inst", name); await pg.evaluate("offset=0"); await pg.click("#play")
                seen = []  # one reading can land on a dropout of a loaded CI machine: up to 3 readings, all shown
                for _ in range(3):
                    m = await pg.evaluate(PITCH); seen.append(m)
                    ok = m is not None and abs(m[0] - m[1]) / m[1] < 0.02 and 0.003 < m[2] < 0.7
                    if ok: break
                    await pg.wait_for_timeout(400)
                await pg.click("#stop"); await pg.wait_for_timeout(250)
                check(f"sound: {name} plays the right pitch at a sane level", ok,
                      "; ".join("no note found" if m is None else f"measured {m[0]:.1f} Hz, expected {m[1]:.1f} Hz, RMS {m[2]:.3f}" for m in seen)
                      + (f"  ({len(seen)} readings)" if len(seen) > 1 else ""))
            await pg.select_option("#inst", "synth")
            await pg.click("#trup"); await pg.click("#trup"); await pg.evaluate("offset=0"); await pg.click("#play")
            seen = []
            for _ in range(3):
                m = await pg.evaluate(PITCH); seen.append(m)
                ok = m is not None and abs(m[0] - m[1] * 2 ** (2 / 12)) / m[1] < 0.02
                if ok: break
                await pg.wait_for_timeout(400)
            await pg.click("#stop"); await pg.wait_for_timeout(250)
            check("sound: transposed +2, the output is two semitones above the file's note", ok,
                  "; ".join("no note found" if m is None else f"measured {m[0]:.1f} Hz, file note {m[1]:.1f} Hz, +2 = {m[1] * 2 ** (2 / 12):.1f} Hz" for m in seen))
            await pg.evaluate(f"load(({MK_MIDI})(4,true),'unison-4.mid')")

        # --- timeline: knob, tap and drag (paused and playing), larger touch target ---
        await pg.evaluate("document.getElementById('bar').scrollIntoView({block:'center'})")
        bb = await pg.locator("#bar").bounding_box(); by = bb["y"] + bb["height"] / 2; dur = await pg.evaluate("song.duration")
        bx = lambda f: bb["x"] + bb["width"] * f
        await pg.evaluate("halt();offset=0;draw()")
        await pg.mouse.move(bx(0.2), by); await pg.mouse.down()
        for i in range(1, 9): await pg.mouse.move(bx(0.2 + 0.4 * i / 8), by)
        kn = await pg.evaluate("(()=>{const k=document.getElementById('knob').getBoundingClientRect();return[(k.left+k.right)/2,k.width,offset]})()")
        await pg.mouse.up()
        check("timeline drag (paused) moves the position and the knob follows", abs(kn[2] - 0.6 * dur) < 0.05 * dur and abs(kn[0] - bx(0.6)) < 2
              and not await pg.evaluate("playing"), f"offset {kn[2]:.2f} of {dur:.2f}, knob x {kn[0]:.0f} vs {bx(0.6):.0f}, knob {kn[1]:.0f} px")
        await pg.mouse.click(bx(0.3), by - 11)
        check("a tap just above the thin bar still seeks (larger touch target)", abs(await pg.evaluate("offset") - 0.3 * dur) < 0.03 * dur)
        await pg.click("#play"); await pg.wait_for_timeout(300)
        await pg.mouse.move(bx(0.3), by); await pg.mouse.down()
        for i in range(1, 6): await pg.mouse.move(bx(0.3 + 0.2 * i / 5), by)
        during = await pg.evaluate("playing"); await pg.mouse.up(); await pg.wait_for_timeout(300)
        after = await pg.evaluate("[playing,pos()]")
        check("timeline drag while playing pauses, then resumes from the new spot", during is False and after[0] and 0.5 * dur <= after[1] < 0.5 * dur + 1, f"after {after}")
        await pg.click("#play")

        # --- Play / Stop row: two 44 px buttons, no back-to-start button; Stop returns to the start ---
        rr = await pg.evaluate("""()=>{const r=id=>document.getElementById(id).getBoundingClientRect();
          return[document.querySelectorAll('.ctl button').length,Math.round(r('play').height),Math.round(r('stop').height),!document.getElementById('rew')]}""")
        check("Play/Stop row has just Play and Stop, 44 px tall", rr == [2, 44, 44, True], str(rr))
        await pg.evaluate("offset=5;draw()"); await pg.click("#play"); await pg.wait_for_timeout(300); await pg.click("#stop")
        check("Stop stops and goes back to the start", await pg.evaluate("[offset,playing]") == [0, False])
        await pg.screenshot(path=shot("controls"))

        # --- drop a file on the roll ---
        d = await pg.evaluate(DROP, ["dropped-3-lanes.mid", "audio/midi", 3])
        check("dropping a .mid on the roll opens it", d["highlighted"] and d["cleared"] and d["title"] == "dropped-3-lanes.mid" and d["rows"] == 3, str(d))
        d = await pg.evaluate(DROP, ["notes.txt", "text/plain", 0])
        check("dropping a non-MIDI file is refused", d["info"].startswith("Not a MIDI file") and d["title"] == "dropped-3-lanes.mid" and d["cleared"], d["info"])

        # --- 1 and 8 lanes, 390 and 320 px wide ---
        for w in (390, 320):
            await pg.set_viewport_size({"width": w, "height": 844})
            for n in (1, 8):
                await pg.evaluate(f"load(({MK_MIDI})({n}),'synthetic-{n}-lanes.mid')")
                await pg.wait_for_timeout(100)
                check_geom(f"{w}px {n} lanes", await pg.evaluate(GEOM), n)
                await pg.screenshot(path=shot(f"{w}_{n}lanes"))

        # --- fonts: buttons and the dropdown use the page font (engines differ in their default for form controls) ---
        ff = await pg.evaluate("""()=>{const f=e=>getComputedStyle(e).fontFamily,b=f(document.body);
          return[b,[...document.querySelectorAll('button,select,label.btn')].filter(e=>f(e)!==b).map(e=>e.id||e.className||e.textContent)]}""")
        check("buttons and the Sound dropdown use the page font", not ff[1], str(ff))

        # --- info window opens without a focus ring on the close button ---
        await pg.click("#infob"); await pg.wait_for_timeout(100)
        fr = await pg.evaluate("[document.activeElement===about,getComputedStyle(about.querySelector('.dh button')).outlineStyle]")
        check("info window takes focus itself (no focus ring on the close button)", fr[0] and fr[1] == "none", str(fr))
        await pg.keyboard.press("Escape"); await pg.wait_for_timeout(100)
        check("Esc closes the info window", not await pg.evaluate("about.open"))
        check("no device check without ?debug", await pg.evaluate("!document.querySelector('.dbg')"))

        check("no JS errors", not errs, str(errs))

        # --- device check (?debug): the built-in self-test for real phones runs to the end and reports sane numbers ---
        await pg.goto(PAGE + "?debug")
        if not await pg.evaluate("!!song"): await pg.evaluate(f"load(({MK_MIDI})(4,false,40),'synthetic-4-lanes.mid')")
        await pg.click("#infob"); await pg.click("#dbgrun")
        try: await pg.wait_for_function("document.getElementById('dbgout').textContent.includes('done')", timeout=20000)
        except Exception: pass
        rpt = await pg.evaluate("document.getElementById('dbgout').textContent")
        got = dict(l.split(": ", 1) for l in rpt.splitlines() if ": " in l)
        if fake:
            check("device check: runs and reports missing audio pieces instead of breaking", "done" in rpt and "browser" in got, rpt[-200:])
        else:
            clock = float(got.get("clock", "0").split()[0])
            pit = {k: float(got[k].split()[0]) for k in ("synth", "piano", "organ", "choir", "duu") if k in got}
            lvl = {k: float(got[k].split("level ")[1]) for k in pit}
            check("device check: finishes, audio clock runs at real time", "done" in rpt and "CHECK FAILED" not in rpt and 0.95 < clock < 1.05,
                  f"{got.get('clock start')} | {got.get('clock')}")
            check("device check: all five instruments measured at middle C with a sane level",
                  len(pit) == 5 and all(abs(v - 261.63) / 261.63 < 0.02 for v in pit.values()) and all(0.003 < v < 0.7 for v in lvl.values()), f"{pit} {lvl}")
            check("device check: piano decoded, no errors reported", "30 samples" in got.get("piano samples", "") and got.get("errors") == "none", f"{got.get('piano samples')} | errors: {got.get('errors')}")
        (OUT / f"out_{BROWSER}_{PROFILE}_devicecheck.txt").write_text(rpt, encoding="utf-8")
        check("no JS errors (device check page)", not errs, str(errs))
        await b.close()

if __name__ == "__main__":
    asyncio.run(main())
    if fails:
        print(f"\n{len(fails)} check(s) failed"); sys.exit(1)
    print("\nall checks passed")

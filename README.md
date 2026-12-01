# MIDI Player for choir practice

A single web page for practising choir parts on a phone. Open a `.mid` file and it shows a scrolling piano roll. Each MIDI channel plays as its own lane.

**Live:** https://leomuiste.github.io/midi-player/

Everything runs in the browser. Nothing is uploaded, and the page makes no network requests.

## Use

- **Open a song:** tap the empty piano roll, or drag a `.mid` file onto it. Once a song is open, **Open .mid** (top right) loads another one, and dropping a file on the roll still works.
- **Move through the song:** drag the piano roll left or right with a finger or the mouse, or tap or drag the timeline (it has a round knob). Dragging during playback pauses it, and playback continues from where you let go. **Stop** stops and goes back to the start.
- **Lanes:** the controls are on the left of the roll. **S** solos a lane, **M** mutes it, and the note button shows and plays the note the lane is singing now (or its next note). **♪ All** plays every audible lane's note; **Reset** clears solo and mute. When several lanes sing the same note at the same time, it's played once, so unisons sound clean.
- **Tempo:** the file's original tempo is shown at the top (e.g. "96 BPM"). **−** and **+** change the tempo by 1 BPM; hold them to keep changing it (8 steps a second). Tap the number to go back to the original. The range is half to 1.5 times the original.
- **Transpose:** the **−** and **+** right of the tempo lower or raise the whole song by a semitone per tap, up to an octave either way. Tap the number to go back to the original key. The note buttons show the transposed notes.
- **Lock screen / Now Playing:** phones show the song's file name and the player's icon in their media controls, with play, pause and the position.
- **Also:** metronome, one-bar count-in, and synth, piano, organ and two choir sounds ("Ooh" and "Düü").
- **Help:** the **ⓘ** button (top right) explains the controls and holds the piano credit.
- **While playing:** the screen stays on. If the sound gets interrupted (a call, locking the phone, switching apps), the player pauses where it was, and **Play** carries on from there.

## Something not working on your device?

Open the page with `?debug` at the end of the address (https://leomuiste.github.io/midi-player/?debug), tap **ⓘ**, scroll down and tap **Run check**. It plays a few short test notes and lists what your browser reports (browser, screen, audio clock, the measured pitch of every instrument, errors). **Copy** puts the report on the clipboard so it can be sent along with a description of the problem.

## Build and test

```
python build.py --no-song            # -> dist/index.html (no built-in song)
pip install playwright && playwright install chromium firefox webkit
python tests/ui_smoke.py             # one engine and device: BROWSER=chromium|firefox|webkit  PROFILE=phone|small|android|tablet|landscape|desktop
python tests/run_matrix.py           # every engine on every device profile, with a summary table
python tests/stress_play.py          # press Play/Stop over and over in three windows and count page crashes (BROWSER, STRESS_SECONDS, STRESS_MODE)
```

The tests check layout, every control, drag and drop, touch and keyboard input, and the actual sound: signal level and measured pitch of all four instruments. Playwright's WebKit (Safari's engine) has no Web Audio on Windows, so sound is tested there only on macOS and Linux; the manual **Browser tests** workflow (`.github/workflows/tests.yml`) runs the suite on macOS WebKit.

Pushing to `main` builds the page and deploys it to GitHub Pages (`.github/workflows/pages.yml`).

## Credits

Piano samples: Salamander Grand Piano by Alexander Holm, licensed [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/). The samples have been resampled to mono 32 kHz, trimmed to 6 s and faded out.

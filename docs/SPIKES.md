# Stage 4 spike results

Short answers to the open questions in the improvement plan. Each spike was a
throwaway script (run on Windows 11, Python 3.11, real VLC 3.0.24, 64-bit);
nothing here is feature code. **No feature code is written until the owner
agrees to a spike.** Re-run instructions are at the bottom.

| Spike | Question | Answer | Evidence |
|---|---|---|---|
| A. Titles over HTTPS | Does VLC 3 deliver song titles from https streams? | **No (not on this setup).** HTTP streams deliver ICY titles via `Meta.NowPlaying`; 6/6 HTTPS stations (India + generic) returned only the URL basename as `Meta.Title` and never `NowPlaying`. HLS gave no title either. | Run during Stage 2 before Task 15. Affects the live now-playing bar and track history: titles show for http streams, not https ones. |
| B. Non-UTF-8 titles | Do Indian stations send titles VLC cannot read? | **Not reproduced.** 10 Indian http stations sampled: every ICY `StreamTitle` was valid UTF-8 and VLC reported it correctly (no `(null)`, no mojibake). | Raw ICY bytes decoded as UTF-8 vs what VLC returned. |
| C. `.pls` / `.m3u` URLs | Does the plain `MediaPlayer` follow them? | **No.** A local http server serving `.m3u` and `.pls` pointing at a working stream both immediately end in `State.Ended`. `.m3u8` (HLS) is a media format and plays fine. | Confirms the inference: a stream URL that is a playlist must be fetched and parsed in Python (the app's `import` already parses M3U text) before playback. |
| D. Media keys | Does `RegisterHotKey` work from the console app? | **Yes, with a dedicated message-loop thread.** `RegisterHotKey(None, id, MOD_NOREPEAT, VK_MEDIA_PLAY_PAUSE)` succeeded; a thread with a `PeekMessage`/`DispatchMessage` loop received a posted `WM_HOTKEY`. It can fail if another app owns the key, so it would have to be opt-in. | Volatile registration released on exit (`UnregisterHotKey`). |
| E. Notifications | Toast on title change, opt-in? | **Available but not verified here.** `Windows-Toasts` 1.4.0 is on PyPI; neither it nor `winrt` is installed in this venv. Needs a short install-and-toast test on a Windows 11 desktop before any feature work. | `pip index versions Windows-Toasts` → 1.4.0. |
| F. Record without a second connection | Is it worth it? | **No built-in option in libvlc 3.** `vlc.MediaPlayer` exposes no record toggle; the app's current `sout=duplicate` transcoder instance is the built-in path and does open a second connection. An own stream reader is a multi-day project. | `dir(vlc.MediaPlayer)` has no record API. |
| G. Wake-up alarm | `alarm 07:00 <station>` while the app is running | **Feasible and cheap.** A timer thread sleeping on a wall-clock target (≤1 s slices) fires within ~1 ms; it can reuse `utils/power.keep_awake` so the PC does not sleep before the alarm. | 2 s test alarm fired 0.001 s late. |
| H. Install without git | `pipx`, winget, Scoop | `pipx` is not on this machine. `pipx install` needs a package on PyPI (or a git URL), so it only works once the project is published; winget/Scoop manifests depend on VLC separately and must not bundle it without checking plugin licences. | `which pipx` → none. |

## Re-running

The scripts were throwaway and are not committed. Each is a small Python
script that imports `radio_ps`, calls the real `vlc` module (not the test
fake), and prints the answers above. Spikes A and C play audio briefly; B, D,
F, G and H are non-audio or local-only.

## What the answers change

- **A**: the live now-playing bar and `history` work for http streams; https
  streams show the station name only. No new feature code proposed.
- **C**: a proposed "follow `.m3u`/`.pls` stream URLs" feature would need a
  small Python playlist resolver — owner's call.
- **D/E**: media keys and toasts are both opt-in proposals; E needs one more
  install-and-toast check first.
- **F**: leave recording on the second instance; not worth an own stream reader.
- **G**: an `alarm HH:MM <station>` command is small and safe on top of the
  existing sleep-timer timer thread and `keep_awake`.
- **H**: defer packaging to a PyPI publish decision.

"""Real-libvlc smoke test: play/stop a local tone through dummy audio.

Run where actual VLC is installed (CI vlc-smoke job, local verification).
Exits non-zero on failure.
"""

import logging
import math
import os
import struct
import sys
import tempfile
import threading
import time
import wave
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format, *args):
        pass


def _write_tone(path, seconds=5.0, rate=44100):
    frames = bytearray()
    for i in range(int(rate * seconds)):
        sample = int(32767 * 0.2 * math.sin(2 * math.pi * 440 * i / rate))
        frames.extend(struct.pack("<h", sample))
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="radio_vlc_smoke_") as tmp:
        os.environ["RADIO_PS_DATA_DIR"] = os.path.join(tmp, "data")
        import vlc
        from radio_ps.core import player as player_mod

        version = vlc.libvlc_get_version()
        if isinstance(version, bytes):
            version = version.decode("utf-8", "replace")
        print(f"libvlc: {version}")

        _write_tone(os.path.join(tmp, "tone.wav"))
        handler = partial(QuietHandler, directory=tmp)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}/tone.wav"

        # Dummy audio output keeps headless CI independent of audio devices.
        player_mod.VLC_INSTANCE_ARGS = list(player_mod.VLC_INSTANCE_ARGS) + ["--aout=dummy"]
        player = player_mod.RadioPlayer()
        try:
            if not player.play(url):
                print("FAIL: play() returned False")
                return 1
            deadline = time.time() + 20
            while time.time() < deadline:
                label = player.get_state_label()
                if label == "playing":
                    break
                if label == "error":
                    print(f"FAIL: VLC entered error state ({label})")
                    return 1
                time.sleep(0.1)
            else:
                print(f"FAIL: timed out waiting for playback, state={player.get_state_label()}")
                return 1
            print("Playing local tone (dummy audio) ...")
            player.stop()
            time.sleep(0.2)
            if player.get_current_url() is not None:
                print("FAIL: stop() did not clear current URL")
                return 1
            print("Stopped cleanly")
        finally:
            player.shutdown()
            httpd.shutdown()
            httpd.server_close()
            logger = logging.getLogger("radio_ps")
            for handler in list(logger.handlers):
                handler.close()
                logger.removeHandler(handler)
    return 0


if __name__ == "__main__":
    sys.exit(main())

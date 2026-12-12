#!/usr/bin/env python3
"""Watch the phone's screen on this computer, in a browser: the nearest thing here to scrcpy.

The phone's framebuffer comes over USB with `xl screenshot` (the loader's own command, which works while a run is
going), and this serves those pictures to a page that refreshes them: http://127.0.0.1:7777/ . Nothing is installed
on the phone, nothing is flashed, and this side needs only python3 and a browser (no ffmpeg, no GUI toolkit).

    ./xl live                    # the phone's screen in a browser window (Ctrl-C ends it; the phone runs on)
    tools/live.py --fps 4        # more pictures a second (each one is a USB round trip: 2 is the usual)
    tools/live.py --once f.png   # one screenshot to FILE (what `xl screenshot` does; no server)
    tools/live.py --selftest     # check this tool alone, without a phone

It is a viewer, not a controller: scrcpy also sends the phone's touch and keys, and the loader has no way in for
those. The phone's own touch screen is the input.

--xl CMD is what takes a picture (default ./xl, so run it from the repository's top); --host 0.0.0.0 lets another
machine on the network look; --open opens the browser here. Ctrl-C stops it.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import zlib
import struct
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
DEFAULT_XL = os.path.join(TOP, "xl")


def tiny_png():
    """A 4x4 dark grey PNG: what the page shows before the first picture (or while the phone is not there)."""
    rows = b"".join(b"\x00" + b"\x22\x22\x26" * 4 for _ in range(4))

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 4, 4, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>HakiOS: the phone's screen</title>
<style>
  html, body { height: 100%; margin: 0; background: #0f1113; color: #cfd6dd;
               font: 14px/1.4 system-ui, -apple-system, "Segoe UI", sans-serif; }
  #wrap { height: calc(100% - 34px); display: flex; align-items: center; justify-content: center; overflow: hidden; }
  img { max-width: 100%; max-height: 100%; box-shadow: 0 0 0 1px #262b31; }
  #bar { height: 34px; display: flex; gap: 16px; align-items: center; padding: 0 12px; color: #92a0ac; font-size: 13px; }
  #bar b { color: #cfd6dd; font-weight: 600; }
</style></head>
<body>
<div id="wrap"><img id="frame" alt="the phone's screen" src="/frame.png"></div>
<div id="bar"><b>HakiOS</b><span id="state">starting</span><span>Ctrl-C in the terminal ends this</span></div>
<script>
  const every = Math.max(100, Math.round(1000 / __FPS__));
  const frame = document.getElementById('frame');
  const state = document.getElementById('state');
  function picture() { frame.src = '/frame.png?t=' + Date.now(); }
  setInterval(picture, every);
  picture();
  async function status() {
    try {
      const s = await (await fetch('/status.json', {cache: 'no-store'})).json();
      state.textContent = s.frames === 0
        ? 'waiting for the first picture' + (s.error ? ': ' + s.error : '')
        : s.frames + ' pictures, the last ' + s.age_s.toFixed(1) + ' s ago, ' + s.fps + '/s'
          + (s.error ? ' \\u2014 now: ' + s.error : '');
    } catch (e) { state.textContent = 'the viewer stopped (see the terminal)'; }
  }
  setInterval(status, 1000); status();
</script>
</body></html>
"""


class Screen:
    """The newest picture `xl screenshot` made, and what happened around it."""

    def __init__(self, xl, fps):
        self.xl = xl
        self.fps = fps
        self.lock = threading.Lock()
        self.png = tiny_png()
        self.frames = 0
        self.when = 0.0
        self.error = ""
        self.stop = threading.Event()

    def picture(self, path):
        """One screenshot to PATH; the reason why not, or ''."""
        try:
            done = subprocess.run([self.xl, "screenshot", path], cwd=TOP, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=120, text=True)
        except (OSError, subprocess.TimeoutExpired) as e:
            return str(e)
        if done.returncode != 0:
            words = " ".join(done.stdout.split())
            return words[-300:] if words else "xl screenshot failed (%d)" % done.returncode
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as e:
            return str(e)
        if not data.startswith(b"\x89PNG"):
            return "what came back is not a PNG"
        with self.lock:
            self.png = data
            self.frames += 1
            self.when = time.time()
            self.error = ""
        return ""

    def loop(self):
        while not self.stop.is_set():
            began = time.time()
            with tempfile.NamedTemporaryFile(prefix="hakios-live-", suffix=".png", delete=False) as tmp:
                path = tmp.name
            try:
                trouble = self.picture(path)
            finally:
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if trouble:
                with self.lock:
                    self.error = trouble
            left = (1.0 / self.fps) - (time.time() - began)
            if left > 0:
                self.stop.wait(left)

    def status(self):
        with self.lock:
            age = (time.time() - self.when) if self.when else -1.0
            return {"frames": self.frames, "age_s": age, "fps": self.fps, "error": self.error}


def serve(screen, host, port, fps):
    page = PAGE.replace("__FPS__", str(fps)).encode()

    class Handler(BaseHTTPRequestHandler):
        def _send(self, body, kind):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._send(page, "text/html; charset=utf-8")
            elif path == "/frame.png":
                with screen.lock:
                    self._send(screen.png, "image/png")
            elif path == "/status.json":
                self._send(json.dumps(screen.status()).encode(), "application/json")
            elif path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
            else:
                self.send_error(404)

        def log_message(self, fmt, *args):
            pass                                  # a picture a second is not worth a line each

    server = ThreadingHTTPServer((host, port), Handler)
    print("live: the phone's screen on http://%s:%d/ (Ctrl-C stops it)" % ("127.0.0.1" if host == "0.0.0.0" else host, port))
    try:
        server.serve_forever()
    finally:
        server.server_close()


def selftest():
    screen = Screen("/nonexistent", 2)
    png = tiny_png()
    ok = png.startswith(b"\x89PNG") and b"IHDR" in png and b"IEND" in png
    page = PAGE.replace("__FPS__", "3")
    ok = ok and "/frame.png" in page and "/status.json" in page and "1000 / 3" in page
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(png)
        path = tmp.name
    try:
        with open(path, "rb") as f:
            ok = ok and f.read() == screen.png
    finally:
        os.unlink(path)
    status = screen.status()
    ok = ok and status["frames"] == 0 and status["error"] == ""
    trouble = screen.picture(os.path.join(tempfile.gettempdir(), "no-such-dir-hakios", "x.png"))
    ok = ok and bool(trouble)
    print("live: selftest %s" % ("ok" if ok else "FAILED"))
    return 0 if ok else 1


class ArgumentError(Exception):
    pass


def value(args, flag, default, kind=str):
    """The value after FLAG, which must be there and must not be the last word: `--fps` alone is a mistake, not 0 fps."""
    if flag not in args:
        return default
    at = args.index(flag)
    if at + 1 >= len(args) or args[at + 1].startswith("--"):
        raise ArgumentError("%s wants a value after it" % flag)
    try:
        return kind(args[at + 1])
    except ValueError:
        raise ArgumentError("%s wants a %s, not %r" % (flag, kind.__name__, args[at + 1]))


def main(argv):
    args = argv[1:]

    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    if "--selftest" in args:
        return selftest()

    try:
        xl = value(args, "--xl", DEFAULT_XL)
        fps = value(args, "--fps", 2.0, float)
        port = value(args, "--port", 7777, int)
        host = value(args, "--host", "127.0.0.1")
        once = value(args, "--once", None) if "--once" in args else None
    except ArgumentError as e:
        print("live: %s (--help says what they are)" % e, file=sys.stderr)
        return 2
    if fps <= 0:
        print("live: --fps wants more than 0", file=sys.stderr)
        return 2

    if not os.access(xl, os.X_OK):
        print("live: %s is not there or is not executable (--xl: another copy of xl)" % xl, file=sys.stderr)
        return 1

    screen = Screen(xl, fps)
    if "--once" in args:
        out = once or os.path.join(TOP, "logs", "live.png")
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)      # xl writes into logs/ too
        trouble = screen.picture(out)
        if trouble:
            print("live: %s" % trouble, file=sys.stderr)
            return 1
        print("live: %s" % out)
        return 0

    thread = threading.Thread(target=screen.loop, name="screenshot", daemon=True)
    thread.start()
    if "--open" in args:
        import webbrowser
        threading.Timer(1.5, lambda: webbrowser.open("http://127.0.0.1:%d/" % port)).start()
    try:
        serve(screen, host, port, fps)
    except KeyboardInterrupt:
        pass
    except OSError as e:
        print("live: cannot serve on %s:%d (%s); --port N picks another" % (host, port, e), file=sys.stderr)
        return 1
    finally:
        screen.stop.set()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

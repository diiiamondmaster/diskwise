#!/usr/bin/env python3
"""Headless UI test harness for DiskWise.

Starts Xvfb manually (no xauth in sandbox), runs the app in demo mode,
drives it through resize cycles, and grabs PNG screenshots.

Usage:  python3 ui_harness.py <script.py> [args...]
Where <script.py> gets globals: app, root, shot(path), resize(w,h), sleep(ms)
"""
import os
import subprocess
import sys
import time
from pathlib import Path

DISP = ":77"
HERE = Path(__file__).parent


def main():
    script = sys.argv[1]
    code = Path(script).read_text()
    xvfb = subprocess.Popen(
        ["Xvfb", DISP, "-screen", "0", "1920x1200x24"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.5)
    env = {**os.environ, "DISPLAY": DISP}
    try:
        p = subprocess.run(
            [sys.executable, "-c", f"""
import sys, time, os
sys.path.insert(0, {str(HERE.parent / 'src')!r})
from diskwise import config
cfg = dict(config.DEFAULTS)
cfg['demo_mode'] = True
import tkinter as tk
from diskwise.app import App
from PIL import ImageGrab

root = tk.Tk()
root.geometry('1180x760+0+0')
app = App(root, cfg=cfg, demo=True)

def sleep(ms):
    for _ in range(int(ms / 50)):
        root.update()
        time.sleep(0.05)

def shot(path):
    sleep(700)  # let animations settle
    img = ImageGrab.grab(xdisplay={DISP!r})
    # crop to window (root at 0,0)
    w, h = root.winfo_width(), root.winfo_height()
    img = img.crop((0, 0, w, h))
    img.save(path)
    print('shot', path, img.size)

def resize(w, h):
    root.geometry(f'{{w}}x{{h}}+0+0')
    sleep(400)

globals().update(app=app, root=root, shot=shot, resize=resize, sleep=sleep, cfg=cfg)
sleep(1500)
exec({code!r})
app.monitor.stop()
root.destroy()
print('HARNESS-DONE')
"""],
            env=env, timeout=240, capture_output=True, text=True)
        print(p.stdout)
        if p.returncode != 0:
            print("STDERR:", p.stderr[-4000:], file=sys.stderr)
            return p.returncode
    finally:
        xvfb.terminate()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

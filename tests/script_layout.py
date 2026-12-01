# Layout invariants at many sizes + drive counts.
import os
os.makedirs("/tmp/shots", exist_ok=True)

failures = []

def check(cond, msg):
    if not cond:
        failures.append(msg)
        print("FAIL:", msg)

SIZES = [
    (560, 420),    # minimum
    (700, 500),    # small landscape
    (800, 1280),   # portrait / tall (like a phone rotated or side panel)
    (480, 900),    # narrow portrait (near min width but tall)
    (1180, 760),   # default
    (1600, 900),   # large
    (1920, 1080),  # full HD
    (2560, 1440),  # QHD
    (3840, 1600),  # ultrawide
    (900, 480),    # wide and short
]

for (w, h) in SIZES:
    resize(w, h)
    shot(f"/tmp/shots/layout_{w}x{h}.png")
    cards = list(app.grid_page.cards.values())
    canvas_w = app.grid_page.canvas.winfo_width()
    cols = getattr(app.grid_page, "_cols", None)
    cw = getattr(app.grid_page, "_cw", None)
    print(f"size {w}x{h}: {len(cards)} cards, cols={cols}, cardw={cw}, canvas_w={canvas_w}")
    check(cols is not None and cols >= 1, f"{w}x{h}: no columns computed")
    check(cw and cw >= 200, f"{w}x{h}: card width too small {cw}")
    check(len(cards) == 8, f"{w}x{h}: expected 8 cards, got {len(cards)}")
    # all cards inside the visible canvas width
    for c in cards:
        x0 = c.winfo_rootx() - app.grid_page.canvas.winfo_rootx()
        check(x0 >= -1, f"{w}x{h}: card at negative x {x0}")
        check(c.winfo_width() > 150, f"{w}x{h}: card width {c.winfo_width()}")
    # cards are gridded in `inner` whose window width is forced to the
    # canvas width; the interesting check is that each card fits in it
    inner_w = app.grid_page.canvas.winfo_width()
    for c in cards:
        check(c.winfo_x() + c.winfo_width() <= inner_w + 2,
              f"{w}x{h}: card overflows canvas ({c.winfo_x()}+{c.winfo_width()} > {inner_w})")

# detail page at two sizes
resize(1180, 760)
app.open_detail("dw2")
sleep(600)
shot("/tmp/shots/detail_1180x760.png")
resize(700, 500)
shot("/tmp/shots/detail_700x500.png")
app.show_grid()
sleep(300)

# settings panel opens and closes
app.open_settings()
sleep(600)
shot("/tmp/shots/settings_1180x760.png")
app.settings_win.destroy()
app.settings_win = None

print("FAILURES:", len(failures))

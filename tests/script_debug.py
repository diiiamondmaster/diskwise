# Debug: inspect one card's actual widget tree and colors.
resize(1280, 800)
sleep(2000)
card = app.grid_page.cards.get("dw0")
print("card", card)
print("status_lbl", card.status_lbl.cget("text"), card.status_lbl.cget("bg"), card.status_lbl.cget("fg"))
print("spark size", card.spark.winfo_width(), card.spark.winfo_height())
print("spark data len", len(card.spark.data))
print("spark color", card.spark.color)
print("temp_hist len", len(card.snap.temp_history))
print("gauge drawn", card.gauge._drawn)
# children of chips
for c in card._chips:
    print("chip:", c.cget("text"), c.cget("bg"))
print("DONE-DEBUG")

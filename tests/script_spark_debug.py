resize(1280, 800)
sleep(9000)   # let ~10+ polls accumulate for visible waves
card = app.grid_page.cards.get("dw0")
print("hist:", [round(t,1) for t in card.snap.temp_history])
print("spark size:", card.spark.winfo_width(), card.spark.winfo_height())
shot("/tmp/shots/spark_long.png")
print("DONE")

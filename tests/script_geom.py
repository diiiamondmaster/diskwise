resize(1280, 800)
sleep(2000)
for k, c in app.grid_page.cards.items():
    print(k, "card", c.winfo_width(), "x", c.winfo_height(),
          "spark", c.spark.winfo_width(), "x", c.spark.winfo_height(),
          "gauge", c.gauge.winfo_width(), "x", c.gauge.winfo_height())
print("rows visible check: card y positions:")
for k, c in list(app.grid_page.cards.items())[:4]:
    print(k, "y=", c.winfo_y())
print("DONE-GEOM")

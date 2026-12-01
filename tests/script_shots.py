import os
os.makedirs("/tmp/shots", exist_ok=True)
shot("/tmp/shots/grid_1180x760.png")
resize(1600, 900)
shot("/tmp/shots/grid_1600x900.png")
resize(700, 500)
shot("/tmp/shots/grid_700x500.png")

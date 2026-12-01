# Final screenshots for the README after visual fixes.
import os
os.makedirs("/tmp/shots", exist_ok=True)
# let several poll cycles run so sparklines fill
sleep(7000)
resize(1280, 800)
shot("/tmp/shots/final_grid_1280x800.png")
resize(1600, 900)
shot("/tmp/shots/final_grid_1600x900.png")
resize(720, 760)
shot("/tmp/shots/final_grid_720x760.png")
# detail page of the failing drive
resize(1280, 800)
app.open_detail("dw2")
sleep(800)
shot("/tmp/shots/final_detail_1280x800.png")
# NVMe detail
app.open_detail("dw3")
sleep(400)
shot("/tmp/shots/final_detail_nvme.png")
app.show_grid()
sleep(200)
# settings panel
app.open_settings()
sleep(700)
shot("/tmp/shots/final_settings.png")
if app.settings_win:
    app.settings_win.destroy()
    app.settings_win = None
print("DONE-SHOTS")

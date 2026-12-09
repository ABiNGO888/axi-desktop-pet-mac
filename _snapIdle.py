"""渲染 idle 态，检查手掌位置与手臂可见性。"""
import sys
from PIL import Image
import main as M
from PySide6.QtWidgets import QApplication

cfg = M.load_config()
cfg["auto_follow"] = False
cfg["debug"] = False
app = QApplication(sys.argv)
w = M.PetWindow(cfg)
w.show()
app.processEvents()
w.current = "idle"
for _ in range(4):
    w.repaint()
w.grab().save("q_idle_now.png")
im = Image.open("q_idle_now.png").convert("RGBA")
bg = Image.new("RGBA", im.size, (255, 140, 0, 255))
bg.alpha_composite(im)
bg.convert("RGB").resize((im.width * 2, im.height * 2), Image.LANCZOS).save("q_idle_zoom.png")
print("ok", im.size)

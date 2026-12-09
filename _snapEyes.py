"""离线渲染：眨眼闭合帧 + 吐舌嘴部特写，检查眼皮与撕裂。"""
import sys
import time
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

outs = []

# 1) 闭眼帧（模拟眨眼）
w.current = "idle"
w.eye_mode = "normal"
w.eye_blink_until = time.time() + 3.0
for _ in range(2):
    w.repaint()
w.grab().save("q_blink.png")
im = Image.open("q_blink.png").convert("RGBA")
c = Image.new("RGBA", im.size, (255, 140, 0, 255))
c.alpha_composite(im)
c.convert("RGB").save("q_blink.png")
outs.append("q_blink.png")
w.eye_blink_until = 0.0

# 2) 吐舌嘴部
w.current = "mouse"
w.tongue_t = 1.0
w.mouse_prop_pos = {"x": cfg["props"]["mouse"]["x"], "y": cfg["props"]["mouse"]["y"]}
for _ in range(3):
    w.repaint()
w.grab().save("q_mouse_now.png")
im = Image.open("q_mouse_now.png").convert("RGBA")
c = Image.new("RGBA", im.size, (255, 140, 0, 255))
c.alpha_composite(im)
c.convert("RGB").save("q_mouse_now.png")

# 眼睛特写
a = Image.open("q_blink.png").convert("RGB")
ww, hh = a.size
box = (int(ww * 0.14), int(hh * 0.30), int(ww * 0.88), int(hh * 0.56))
a.crop(box).resize(((box[2] - box[0]) * 5, (box[3] - box[1]) * 5), Image.LANCZOS).save("q_blink_zoom.png")

b = Image.open("q_mouse_now.png").convert("RGB")
box2 = (int(ww * 0.16), int(hh * 0.46), int(ww * 0.88), int(hh * 0.72))
b.crop(box2).resize(((box2[2] - box2[0]) * 5, (box2[3] - box2[1]) * 5), Image.LANCZOS).save("q_mouth_now.png")
print("ok")

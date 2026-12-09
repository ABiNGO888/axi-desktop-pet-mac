# -*- coding: utf-8 -*-
"""配色校正：把素材身体绿 / 描边绿对齐定稿 HSV，保留肚皮黄、腮红粉、舌头红、眼白黑瞳与明暗渐变。
在去背之前对原图运行；仅按色相区间替换身体与描边的色相/饱和度，明度(V)保留以维持平涂渐变。"""
import os

import cv2
import numpy as np
from PIL import Image

# 定稿三视图采样得到的目标色（RGB）
BODY_GREEN = np.array([101, 221, 118], dtype=np.uint8)   # 身体草绿 #65DD76
OUTLINE = np.array([15, 74, 25], dtype=np.uint8)        # 描边深绿 #0F4A19


def _rgb_to_hsv_pixel(rgb):
    return cv2.cvtColor(np.uint8([[rgb]]), cv2.COLOR_RGB2HSV)[0, 0].astype(np.float32)


def correct_colors(src, dst):
    if os.path.exists(dst):
        return dst
    im = Image.open(src).convert("RGBA")
    arr = np.array(im).astype(np.float32)
    rgb = arr[..., :3]

    hsv = cv2.cvtColor(rgb.astype(np.uint8), cv2.COLOR_RGB2HSV).astype(np.float32)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]

    green_hue = (h >= 35) & (h <= 80)
    body = green_hue & (s >= 60) & (v >= 120)      # 身体亮绿
    outline = green_hue & (v < 120)                # 描边深绿

    gray = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]

    def recolor(mask, base):
        if not mask.any():
            return
        lmean = gray[mask].mean()
        if lmean <= 0:
            return
        scale = np.clip(gray / lmean, 0.7, 1.15)
        for c in range(3):
            rgb[..., c][mask] = np.clip(base[c] * scale[mask], 0, 255)

    recolor(body, BODY_GREEN.astype(np.float32))
    recolor(outline, OUTLINE.astype(np.float32))

    arr[..., :3] = rgb
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    Image.fromarray(arr.astype(np.uint8)).save(dst)
    return dst

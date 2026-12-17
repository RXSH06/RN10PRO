#!/usr/bin/env python3
"""
Generate ultra-high-definition, glassmorphism version card banner images
for Settings.apk in RXSH OS (HyperOS 4.0 Special Edition).
Dimensions: 1774 x 887 (matching stock HyperOS 4.0 Settings version card assets).
"""

import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter

PATCHES_DIR = Path(__file__).resolve().parent.parent / "3_BUILD_WORKSPACE" / "patches" / "brand_assets"
PATCHES_DIR.mkdir(parents=True, exist_ok=True)

WIDTH = 1774
HEIGHT = 887

def get_font(size, bold=False):
    # Search common system TTF fonts
    font_candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]
    for fc in font_candidates:
        if os.path.exists(fc):
            try:
                return ImageFont.truetype(fc, size)
            except Exception:
                pass
    return ImageFont.load_default()

def create_card(dark=True):
    img = Image.new("RGB", (WIDTH, HEIGHT), color=(10, 12, 18) if dark else (240, 244, 250))
    draw = ImageDraw.Draw(img)

    # Gradient background
    for y in range(HEIGHT):
        ratio = y / HEIGHT
        if dark:
            r = int(10 + (22 - 10) * ratio)
            g = int(14 + (28 - 14) * ratio)
            b = int(24 + (46 - 24) * ratio)
        else:
            r = int(235 + (248 - 235) * ratio)
            g = int(242 + (252 - 242) * ratio)
            b = int(252 + (255 - 252) * ratio)
        draw.line([(0, y), (WIDTH, y)], fill=(r, g, b))

    # Glass container rectangle with soft rounded corners and subtle border
    margin_x = 70
    margin_y = 50
    box_rect = [margin_x, margin_y, WIDTH - margin_x, HEIGHT - margin_y]
    glass_fill = (22, 28, 42) if dark else (255, 255, 255)
    border_fill = (45, 60, 95) if dark else (210, 225, 245)
    draw.rounded_rectangle(box_rect, radius=48, fill=glass_fill, outline=border_fill, width=3)

    # Accent decorative glow element (top-right curved ribbon)
    glow_color = (0, 110, 255) if dark else (0, 130, 255)
    draw.rounded_rectangle([WIDTH - 380, margin_y + 40, WIDTH - margin_x - 40, margin_y + 90],
                           radius=25, fill=glow_color)
    f_badge = get_font(26, bold=True)
    draw.text((WIDTH - 355, margin_y + 51), "HYPEROS 4.0", fill=(255, 255, 255), font=f_badge)

    # Title: RXSH OS
    f_title = get_font(108, bold=True)
    title_text = "RXSH OS"
    title_color = (255, 255, 255) if dark else (18, 24, 38)
    draw.text((margin_x + 60, margin_y + 80), title_text, fill=title_color, font=f_title)

    # Subtitle: SPECIAL EDITION • SWEET / SWEETIN
    f_sub = get_font(38, bold=True)
    sub_text = "HYPEROS 4.0 SPECIAL EDITION  •  ANDROID 17"
    sub_color = (0, 160, 255) if dark else (0, 100, 230)
    draw.text((margin_x + 65, margin_y + 220), sub_text, fill=sub_color, font=f_sub)

    # Device line
    f_device = get_font(32, bold=False)
    dev_text = "Redmi Note 10 Pro / Pro Max  (Qualcomm Snapdragon 732G)"
    dev_color = (180, 195, 215) if dark else (80, 95, 120)
    draw.text((margin_x + 65, margin_y + 285), dev_text, fill=dev_color, font=f_device)

    # Horizontal divider
    div_y = margin_y + 355
    div_color = (40, 52, 75) if dark else (225, 235, 248)
    draw.line([(margin_x + 65, div_y), (WIDTH - margin_x - 65, div_y)], fill=div_color, width=2)

    # Feature badges grid
    features = [
        ("⚡ 120Hz Dynamic DFPS", "Smart touch boost & 250ms idle drop"),
        ("🚀 4GB LZ4 ZRAM", "Zero-stutter background multitasking"),
        ("🛡️ Zero Xiaomi AI Bloat", "Clean, private, background-free OS"),
        ("🔋 Deep Sleep Battery", "Doze fast hibernation + MiuiGreeze"),
    ]

    f_feat_title = get_font(30, bold=True)
    f_feat_sub = get_font(24, bold=False)

    col_coords = [
        (margin_x + 65, div_y + 40),
        (margin_x + 750, div_y + 40),
        (margin_x + 65, div_y + 190),
        (margin_x + 750, div_y + 190),
    ]

    badge_bg = (30, 40, 60) if dark else (240, 245, 255)
    badge_border = (50, 70, 100) if dark else (205, 220, 240)
    text_color1 = (245, 250, 255) if dark else (25, 35, 50)
    text_color2 = (140, 160, 185) if dark else (100, 115, 135)

    for idx, (ftitle, fdesc) in enumerate(features):
        x, y = col_coords[idx]
        draw.rounded_rectangle([x, y, x + 600, y + 115], radius=20, fill=badge_bg, outline=badge_border, width=2)
        draw.text((x + 25, y + 20), ftitle, fill=text_color1, font=f_feat_title)
        draw.text((x + 25, y + 65), fdesc, fill=text_color2, font=f_feat_sub)

    # Footer note
    f_footer = get_font(24, bold=True)
    foot_text = "CRAFTED WITH PRECISION BY RXSH  •  ROCK-SOLID STABILITY"
    foot_color = (90, 115, 145) if dark else (130, 145, 170)
    draw.text((margin_x + 65, HEIGHT - margin_y - 65), foot_text, fill=foot_color, font=f_footer)

    out_file = PATCHES_DIR / ("version_card_img_dark.png" if dark else "version_card_img_light.png")
    img.save(out_file, "PNG", optimize=True)
    print(f"Generated {out_file.name} ({out_file.stat().st_size:,} bytes)")

def main():
    print("Generating RXSH OS Version Card Images...")
    create_card(dark=True)
    create_card(dark=False)
    print("Done!")

if __name__ == "__main__":
    main()


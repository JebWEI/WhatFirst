"""生成应用图标 assets/icon.ico。"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "assets"
SIZE = 256


def draw(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    drawer = ImageDraw.Draw(img)
    pad = int(size * 0.06)
    drawer.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=int(size * 0.22),
        fill=(77, 156, 245, 255),
    )
    # 左上角高光，让图标不那么平
    drawer.ellipse(
        [int(size * 0.1), int(size * 0.06), int(size * 0.7), int(size * 0.5)],
        fill=(140, 190, 255, 40),
    )

    try:
        face = ImageFont.truetype("arialbd.ttf", int(size * 0.56))
    except OSError:
        face = ImageFont.load_default()

    text = "W"
    box = drawer.textbbox((0, 0), text, font=face)
    width = box[2] - box[0]
    height = box[3] - box[1]
    drawer.text(
        ((size - width) / 2 - box[0], (size - height) / 2 - box[1] - size * 0.02),
        text,
        font=face,
        fill=(255, 255, 255, 255),
    )
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    big = draw(SIZE)
    big.save(
        OUT / "icon.ico",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    big.save(OUT / "icon.png")
    print("icon written:", OUT / "icon.ico")


if __name__ == "__main__":
    main()

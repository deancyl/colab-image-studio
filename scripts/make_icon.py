"""Generate a clean multi-size Windows .ico icon for Colab Image Studio."""

from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw


def main() -> None:
    out_path = Path(__file__).resolve().parent.parent / "assets" / "colab-image-studio.ico"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark-blue studio badge background
    draw.rounded_rectangle((12, 12, size - 12, size - 12), radius=52, fill=(24, 34, 58, 255), outline=(79, 140, 255, 255), width=8)
    # Stylized sun + mountain image frame
    draw.rounded_rectangle((46, 54, size - 46, size - 54), radius=24, fill=(38, 56, 94, 255), outline=(147, 197, 253, 255), width=6)
    draw.ellipse((74, 76, 114, 116), fill=(251, 191, 36, 255))
    draw.polygon([(56, 192), (118, 126), (168, 192)], fill=(79, 140, 255, 255))
    draw.polygon([(122, 192), (170, 142), (204, 192)], fill=(129, 140, 248, 255))

    img.save(out_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"ICON_CREATED={out_path}")


if __name__ == "__main__":
    main()

from pathlib import Path
from PIL import Image, ImageDraw


def generate_dragon_icon(out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded obsidian black badge with crimson border
    margin = 10
    draw.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=52,
        fill=(11, 11, 15, 255),
        outline=(220, 38, 38, 255),
        width=8,
    )

    # Inner dark crimson glow ring
    draw.ellipse([34, 34, size - 34, size - 34], outline=(127, 29, 29, 180), width=4)

    # Stylized Dragon Wings (crimson)
    left_wing = [(122, 134), (56, 72), (34, 98), (54, 114), (32, 136), (64, 144), (48, 170), (104, 154)]
    right_wing = [(134, 134), (200, 72), (222, 98), (202, 114), (224, 136), (192, 144), (208, 170), (152, 154)]
    draw.polygon(left_wing, fill=(185, 28, 28, 255), outline=(255, 77, 77, 255))
    draw.polygon(right_wing, fill=(185, 28, 28, 255), outline=(255, 77, 77, 255))

    # Dragon Body & Tail
    body = [(128, 214), (108, 166), (116, 128), (128, 106), (140, 128), (148, 166)]
    draw.polygon(body, fill=(220, 38, 38, 255), outline=(252, 165, 165, 255))

    # Dragon Head & Horns
    head = [
        (128, 40), (112, 64), (94, 46), (102, 76), (92, 92),
        (112, 114), (128, 124), (144, 114), (164, 92), (154, 76),
        (162, 46), (144, 64)
    ]
    draw.polygon(head, fill=(239, 68, 68, 255), outline=(254, 202, 202, 255))

    # Glowing white eyes
    draw.polygon([(112, 86), (122, 92), (114, 97)], fill=(255, 255, 255, 255))
    draw.polygon([(144, 86), (134, 92), (142, 97)], fill=(255, 255, 255, 255))

    # Core flame
    draw.polygon([(128, 124), (120, 146), (128, 162), (136, 146)], fill=(255, 237, 213, 255))

    img.save(
        out_path,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )


if __name__ == "__main__":
    generate_dragon_icon(Path(__file__).resolve().parent / "assets" / "azotimizer.ico")

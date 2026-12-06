"""Create the Youtube downloader Windows icon in a few standard sizes."""

from pathlib import Path

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "app_icon.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int) -> Image.Image:
    scale = size / 256
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def box(values):
        return tuple(round(value * scale) for value in values)

    # Deep navy rounded tile with a subtle inner highlight.
    draw.rounded_rectangle(box((8, 8, 248, 248)), radius=round(48 * scale), fill="#0F172A")
    draw.rounded_rectangle(box((15, 15, 241, 241)), radius=round(42 * scale), outline="#334155", width=max(1, round(4 * scale)))

    # Crimson play button.
    draw.rounded_rectangle(box((42, 48, 214, 166)), radius=round(28 * scale), fill="#E11D48")
    draw.polygon((
        (round(104 * scale), round(76 * scale)),
        (round(104 * scale), round(138 * scale)),
        (round(166 * scale), round(107 * scale)),
    ), fill="#FFFFFF")

    # White download arrow and tray.
    draw.line((round(128 * scale), round(168 * scale), round(128 * scale), round(207 * scale)), fill="#FFFFFF", width=max(1, round(13 * scale)))
    draw.polygon((
        (round(102 * scale), round(195 * scale)),
        (round(128 * scale), round(221 * scale)),
        (round(154 * scale), round(195 * scale)),
    ), fill="#FFFFFF")
    draw.rounded_rectangle(box((76, 218, 180, 232)), radius=round(7 * scale), fill="#FFFFFF")
    return image


if __name__ == "__main__":
    images = [render(size) for size in SIZES]
    images[-1].save(
        OUTPUT,
        format="ICO",
        sizes=[(size, size) for size in SIZES],
    )
    print(f"Created {OUTPUT}")

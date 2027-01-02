"""Cut phone-sized images (top of page, rounded corners) and the welcome illustration from the screenshots."""
from pathlib import Path
from PIL import Image, ImageDraw

HERE = Path(__file__).parent
SHOTS, OUT = HERE / "shots", HERE / "assets"
OUT.mkdir(exist_ok=True)
VIEW_H = 1830  # 915 CSS px at 2x


def rounded(im: Image.Image, r: int = 56) -> Image.Image:
    im = im.convert("RGBA")
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1), r, fill=255)
    im.putalpha(mask)
    return im


def phone(name: str, top: int = 0, height: int = VIEW_H) -> None:
    src = next(SHOTS.glob(f"*-{name}.png"))
    im = Image.open(src)
    top = min(top, max(0, im.height - height))
    crop = im.crop((0, top, im.width, min(im.height, top + height)))
    if crop.height < height:  # short page: pad with the page background
        pad = Image.new("RGB", (im.width, height), im.getpixel((5, im.height - 5)))
        pad.paste(crop, (0, 0)); crop = pad
    rounded(crop).save(OUT / f"phone-{name}.png")


for name, top in [("welcome-en", 0), ("welcome-hi", 0), ("placement", 700), ("level", 0), ("dashboard", 0),
                  ("lesson", 0), ("test-result", 0), ("test-pass", 0), ("today", 0), ("readback", 0),
                  ("accepted", 0), ("library", 0), ("simulator", 0), ("academy-sim", 0), ("lesson-hi", 0),
                  ("settings", 0), ("course", 0), ("entry", 0), ("academy-cases", 0), ("dashboard-hi", 0)]:
    phone(name, top)

# the illustration on the welcome page
w = Image.open(next(SHOTS.glob("*-welcome-en.png")))
rounded(w.crop((28, 184, 796, 767)), 40).save(OUT / "illustration.png")

# the "Your data" card on Settings
s = Image.open(next(SHOTS.glob("*-settings.png")))
print("settings height", s.height)
print("done", sorted(p.name for p in OUT.iterdir()))

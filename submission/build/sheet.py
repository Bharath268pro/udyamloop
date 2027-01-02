"""Contact sheet of screenshots (top part of each), for review. Usage: python sheet.py out.jpg shot1.png ..."""
import sys
from PIL import Image, ImageDraw

out, files = sys.argv[1], sys.argv[2:]
W, H, cols = 412, 1100, 6
sheet = Image.new("RGB", (cols * W, ((len(files) + cols - 1) // cols) * (H + 30)), "white")
d = ImageDraw.Draw(sheet)
for i, f in enumerate(files):
    im = Image.open(f).convert("RGB")
    im = im.resize((W, int(im.height * W / im.width)))
    x, y = (i % cols) * W, (i // cols) * (H + 30)
    sheet.paste(im.crop((0, 0, W, min(H, im.height))), (x, y + 30))
    d.text((x + 5, y + 8), f.split("/")[-1].split("\\")[-1] + f"  h={im.height}", fill="black")
sheet.save(out, quality=80)

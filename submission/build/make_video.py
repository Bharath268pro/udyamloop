"""Builds the demo video from storyboard.py, the screenshots, the slide images and the narration.

Steps: python make_video.py text   -> narration.txt (then run tts.ps1 to make audio/scene-NN.wav)
       python make_video.py video  -> ../UdyamiSaathi_GHCI27_Demo.mp4
"""
from __future__ import annotations

import subprocess
import sys
import wave
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

from storyboard import SCENES

HERE = Path(__file__).parent
OUT = HERE.parent / "UdyamiSaathi_GHCI27_Demo.mp4"
W, H, FPS = 1920, 1080, 24
PAD_S = 0.4        # silence after each scene's narration
FADE = 8           # frames of cross-fade between scenes
BG = (243, 239, 253)
PURPLE, INK, MUTED = (51, 35, 122), (31, 26, 51), (90, 84, 112)
SCREEN_H = 940     # phone screen height on the frame
DPR = 2            # screenshots were taken at 2x
VIEW_CSS = 915     # phone viewport height in CSS px


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype("C:/Windows/Fonts/" + ("segoeuib.ttf" if bold else "segoeui.ttf"), size)


def shot(name: str) -> Image.Image:
    return Image.open(next((HERE / "shots").glob(f"*-{name}.png"))).convert("RGB")


def wrap(draw: ImageDraw.ImageDraw, text: str, f, width: int) -> list[str]:
    lines, line = [], ""
    for word in text.split():
        trial = (line + " " + word).strip()
        if draw.textlength(trial, font=f) <= width:
            line = trial
        else:
            lines.append(line); line = word
    return lines + [line]


def app_base(scene: dict, index: int) -> Image.Image:
    """Background, heading and points for an app scene (the phone screen is added per frame)."""
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    sw = int(SCREEN_H * 412 / VIEW_CSS)
    x0, y0 = 250, (H - SCREEN_H) // 2
    d.rounded_rectangle((x0 - 18, y0 - 18, x0 + sw + 18, y0 + SCREEN_H + 18), 46, fill=(255, 255, 255), outline=(206, 196, 240), width=3)
    tx = x0 + sw + 150
    d.text((tx, 250), "LIVE PROTOTYPE · DEMO", font=font(26, True), fill=(106, 79, 200))
    y = 300
    for line in wrap(d, scene["head"], font(64, True), W - tx - 120):
        d.text((tx, y), line, font=font(64, True), fill=PURPLE); y += 82
    y += 30
    for p in scene["points"]:
        d.ellipse((tx, y + 20, tx + 16, y + 36), fill=(106, 79, 200))
        for k, line in enumerate(wrap(d, p, font(38), W - tx - 160)):
            d.text((tx + 40, y), line, font=font(38), fill=INK); y += 52
        y += 18
    d.text((tx, H - 120), "Sunita and her tea stall are invented for this demo.", font=font(24), fill=MUTED)
    return im


def app_frames(scene: dict, n: int):
    base = app_base(scene, 0)
    sw = int(SCREEN_H * 412 / VIEW_CSS)
    x0, y0 = 250, (H - SCREEN_H) // 2
    pages = [shot(scene["src"])] + ([shot(scene["alt"])] if scene.get("alt") else [])
    mask = Image.new("L", (sw, SCREEN_H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, sw - 1, SCREEN_H - 1), 30, fill=255)
    top, end = scene.get("top", 0), scene.get("end", 0)
    for i in range(n):
        t = i / max(1, n - 1)
        page = pages[0] if (len(pages) == 1 or t < 0.5) else pages[1]
        local = t if len(pages) == 1 else (t * 2 if t < 0.5 else (t - 0.5) * 2)
        hold = 0.18  # hold still at the start and end of the scroll
        k = min(1.0, max(0.0, (local - hold) / (1 - 2 * hold)))
        k = k * k * (3 - 2 * k)  # ease in and out
        max_top = max(0, page.height // DPR - VIEW_CSS)
        a, b = min(top, max_top), min(end, max_top) if page is pages[0] else 0
        css = a + (max(a, b) - a) * k if page is pages[0] else 0
        y = int(css * DPR)
        crop = page.crop((0, y, page.width, y + VIEW_CSS * DPR))
        if crop.height < VIEW_CSS * DPR:
            pad = Image.new("RGB", (page.width, VIEW_CSS * DPR), page.getpixel((5, page.height - 5)))
            pad.paste(crop, (0, 0)); crop = pad
        frame = base.copy()
        frame.paste(crop.resize((sw, SCREEN_H), Image.LANCZOS), (x0, y0), mask)
        yield frame


def slide_frames(scene: dict, n: int):
    im = Image.open(HERE / "slides" / f"slide-{scene['src']:02d}.png").convert("RGB").resize((W, H), Image.LANCZOS)
    for _ in range(n):
        yield im


def wav_seconds(p: Path) -> float:
    with wave.open(str(p)) as w:
        return w.getnframes() / w.getframerate()


def build_audio(durations: list[float]) -> Path:
    out = HERE / "audio" / "narration.wav"
    with wave.open(str(out), "wb") as dst:
        for i, dur in enumerate(durations):
            with wave.open(str(HERE / "audio" / f"scene-{i + 1:02d}.wav")) as src:
                if i == 0:
                    dst.setparams(src.getparams())
                rate, width = src.getframerate(), src.getsampwidth()
                frames = src.readframes(src.getnframes())
            dst.writeframes(frames)
            total = int(round(dur * rate))
            dst.writeframes(b"\x00" * width * max(0, total - len(frames) // width))
    return out


def main() -> None:
    if sys.argv[1:] == ["text"]:
        (HERE / "narration.txt").write_text("\n".join(s["say"] for s in SCENES) + "\n", encoding="utf-8")
        print("wrote narration.txt,", sum(len(s["say"].split()) for s in SCENES), "words")
        return
    # each scene lasts its narration plus a pause, rounded to whole frames
    durations = [round((wav_seconds(HERE / "audio" / f"scene-{i + 1:02d}.wav") + PAD_S) * FPS) / FPS
                 for i in range(len(SCENES))]
    total = sum(durations)
    print(f"{len(SCENES)} scenes, {total:.1f} s ({int(total // 60)}:{total % 60:04.1f})")
    audio = build_audio(durations)
    cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(audio), "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(OUT)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    prev = None
    for scene, dur in zip(SCENES, durations):
        n = int(round(dur * FPS))
        gen = slide_frames(scene, n) if scene["kind"] == "slide" else app_frames(scene, n)
        for i, frame in enumerate(gen):
            if prev is not None and i < FADE:
                frame = Image.blend(prev, frame, (i + 1) / (FADE + 1))
            enc.stdin.write(frame.tobytes())
            last = frame
        prev = last
    enc.stdin.close()
    enc.wait()
    print("wrote", OUT, f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()

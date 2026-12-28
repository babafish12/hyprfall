"""gifs.py STAGE OUT SCENE...: the recordings as GIFs, with what is being said
in a line below the picture. Needs ffmpeg and Pillow."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT = "/usr/share/fonts/Adwaita/AdwaitaSans-Regular.ttf"
WIDTH, LINE = 1280, 64  # of the recording, and of the line below it
FPS, SHOWN = 12, 960


def caption(text: str, path: Path, size: tuple[int, int], font: int, left: int) -> None:
    picture = Image.new("RGB", size, "#101319")
    draw = ImageDraw.Draw(picture)
    if text:
        draw.text((left, size[1] / 2), text, "#f2f3f5", ImageFont.truetype(FONT, font), anchor="lm")
    picture.save(path)


def make(stage: Path, out: Path, name: str) -> None:
    video, told = stage / f"{name}.mkv", json.loads((stage / f"{name}.json").read_text())
    probe = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(video)]
    # The recorder needs a moment to begin, and both end together.
    late = max(0.0, float(subprocess.check_output(probe, text=True)) - told["length"])
    states = name == "states"
    with tempfile.TemporaryDirectory() as folder:
        size, font, left = ((480, 96), 27, 24) if states else ((WIDTH, LINE), 27, 30)
        inputs, chain, last = [], [], "base"
        said = [(0.0, "")] + [(start, text if states else f"You: “{text}”") for start, _, text in told["said"]]
        for n, (start, text) in enumerate(said):
            caption(text, Path(folder) / f"{n}.png", size, font, left)
            inputs += ["-i", f"{folder}/{n}.png"]
            at = "400:0" if states else "0:main_h-overlay_h"
            chain.append(f"[{last}][{n + 1}:v]overlay={at}:enable='gte(t,{start})'[v{n}]")
            last = f"v{n}"
        if states:  # the end of the bar, twice as large
            first = "crop=200:48:1080:0,scale=400:96:flags=lanczos,pad=880:96:0:0"
            size_out = "null"
        else:
            first = f"pad=iw:ih+{LINE}"
            size_out = f"scale={SHOWN}:-2:flags=lanczos"
        graph = f"[0:v]trim=start={late},setpts=PTS-STARTPTS,fps={FPS},{first}[base];{';'.join(chain)};"
        graph += f"[{last}]{size_out},split[a][b];[a]palettegen=stats_mode=full[p];"
        graph += "[b][p]paletteuse=dither=none:diff_mode=rectangle"
        target = out / f"{name}.gif"
        command = ["ffmpeg", "-v", "error", "-y", "-i", str(video), *inputs, "-filter_complex", graph, str(target)]
        subprocess.run(command, check=True)
    print(target, f"{target.stat().st_size / 1e6:.2f} MB")


if __name__ == "__main__":
    for scene in sys.argv[3:]:
        make(Path(sys.argv[1]) / "out", Path(sys.argv[2]), scene)

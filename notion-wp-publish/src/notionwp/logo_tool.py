"""고객사 로고 파일을 썸네일에 쓸 수 있게 다듬습니다 (누끼·자르기·색 바꾸기).

    # 흰(또는 단색) 배경을 지우고 여백을 잘라 투명 PNG 로
    python -m notionwp.logo_tool cutout --in logo.jpg --out designs/logos/<고객사>.png

    # 흰색 로고처럼 밝은 배경에서 안 보이는 로고를 한 가지 색으로 칠함 (모양·투명도는 그대로)
    python -m notionwp.logo_tool recolor --in logo.png --out designs/logos/<고객사>.png --color '#023E8A'

결과는 반드시 눈으로 열어 원본과 비교하세요. 원본이 너무 작아(가로 400px 미만) 키우면 흐려지면
더 큰 원본을 찾고, 없으면 벡터로 다시 따서(potrace) 원본과 나란히 놓고 확인한 뒤에만 씁니다.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageChops


def _bg_color(im: Image.Image) -> tuple[int, int, int]:
    """네 모서리에서 가장 흔한 색을 배경으로 봅니다."""
    rgb = im.convert("RGB")
    w, h = rgb.size
    corners = [rgb.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]
    return max(set(corners), key=corners.count)


def cutout(src: Path, out: Path, tolerance: int = 40) -> Path:
    """배경색과 가까운 픽셀을 투명하게(경계는 부드럽게) 하고 내용만 남게 자릅니다."""
    im = Image.open(src).convert("RGBA")
    if im.getextrema()[3][0] < 250:  # 이미 투명 배경
        rgba = im
    else:
        bg = Image.new("RGB", im.size, _bg_color(im))
        diff = ImageChops.difference(im.convert("RGB"), bg).convert("L")
        # tolerance 아래는 투명, 그 위로 2배까지는 서서히 불투명 — 안티앨리어싱 경계 보존
        alpha = diff.point(lambda v: 0 if v < tolerance / 2 else min(255, int((v - tolerance / 2) * 255 / tolerance)))
        rgba = im.copy()
        rgba.putalpha(alpha)
    box = rgba.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox()
    if box:
        rgba = rgba.crop(box)
    out.parent.mkdir(parents=True, exist_ok=True)
    rgba.save(out)
    return out


def recolor(src: Path, out: Path, color: str) -> Path:
    im = Image.open(src).convert("RGBA")
    c = color.lstrip("#")
    solid = Image.new("RGBA", im.size, (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255))
    solid.putalpha(im.getchannel("A"))
    out.parent.mkdir(parents=True, exist_ok=True)
    solid.save(out)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m notionwp.logo_tool", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("cutout", "recolor"):
        p = sub.add_parser(name)
        p.add_argument("--in", dest="src", required=True)
        p.add_argument("--out", required=True)
        if name == "recolor":
            p.add_argument("--color", required=True)
    args = ap.parse_args(argv)
    src, out = Path(args.src), Path(args.out)
    if args.cmd == "cutout":
        res = cutout(src, out)
    else:
        res = recolor(src, out, args.color)
    with Image.open(res) as im:
        print(f"{res}  {im.size[0]}x{im.size[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

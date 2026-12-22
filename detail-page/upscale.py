"""Upscale low-resolution photos in detail-page/assets with Real-ESRGAN (x4plus).

Default rule: any real photo (asset name starting with "real-") whose longest side is
below MIN_W gets upscaled locally, without changing what the photo shows.
No generative redraw: this is pixel super-resolution only, safe for real
hospital/facility photos.

    python3 detail-page/upscale.py            # upscale every low-res real-* asset
    python3 detail-page/upscale.py real-mri   # just these
    python3 detail-page/upscale.py --check    # list what would be upscaled

Needs: torch (CPU is fine), Pillow, numpy. Weights are downloaded once to
~/.cache/detail-page/RealESRGAN_x4plus.pth. Originals are kept as
assets/_orig/<name>.webp.
"""
import os, sys, shutil, urllib.request
from pathlib import Path
from PIL import Image

HERE = Path(__file__).resolve().parent
ASSETS = HERE / 'assets'
MIN_W = 1600      # photos whose longest side is below this are treated as low-res
TARGET = 2000     # final longest side after upscale (downsampled from x4 output)
WEIGHTS_URL = 'https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth'
WEIGHTS = Path.home() / '.cache' / 'detail-page' / 'RealESRGAN_x4plus.pth'


def build_model():
    import torch
    from torch import nn
    import torch.nn.functional as F

    class RDB(nn.Module):
        def __init__(s, nf=64, gc=32):
            super().__init__()
            s.conv1 = nn.Conv2d(nf, gc, 3, 1, 1); s.conv2 = nn.Conv2d(nf + gc, gc, 3, 1, 1)
            s.conv3 = nn.Conv2d(nf + 2 * gc, gc, 3, 1, 1); s.conv4 = nn.Conv2d(nf + 3 * gc, gc, 3, 1, 1)
            s.conv5 = nn.Conv2d(nf + 4 * gc, nf, 3, 1, 1); s.lrelu = nn.LeakyReLU(0.2, True)

        def forward(s, x):
            x1 = s.lrelu(s.conv1(x)); x2 = s.lrelu(s.conv2(torch.cat((x, x1), 1)))
            x3 = s.lrelu(s.conv3(torch.cat((x, x1, x2), 1))); x4 = s.lrelu(s.conv4(torch.cat((x, x1, x2, x3), 1)))
            return s.conv5(torch.cat((x, x1, x2, x3, x4), 1)) * 0.2 + x

    class RRDB(nn.Module):
        def __init__(s, nf=64):
            super().__init__(); s.rdb1 = RDB(nf); s.rdb2 = RDB(nf); s.rdb3 = RDB(nf)

        def forward(s, x):
            return s.rdb3(s.rdb2(s.rdb1(x))) * 0.2 + x

    class RRDBNet(nn.Module):
        def __init__(s, nf=64, nb=23):
            super().__init__()
            s.conv_first = nn.Conv2d(3, nf, 3, 1, 1)
            s.body = nn.Sequential(*[RRDB(nf) for _ in range(nb)])
            s.conv_body = nn.Conv2d(nf, nf, 3, 1, 1)
            s.conv_up1 = nn.Conv2d(nf, nf, 3, 1, 1); s.conv_up2 = nn.Conv2d(nf, nf, 3, 1, 1)
            s.conv_hr = nn.Conv2d(nf, nf, 3, 1, 1); s.conv_last = nn.Conv2d(nf, 3, 3, 1, 1)
            s.lrelu = nn.LeakyReLU(0.2, True)

        def forward(s, x):
            f = s.conv_first(x); f = f + s.conv_body(s.body(f))
            f = s.lrelu(s.conv_up1(F.interpolate(f, scale_factor=2, mode='nearest')))
            f = s.lrelu(s.conv_up2(F.interpolate(f, scale_factor=2, mode='nearest')))
            return s.conv_last(s.lrelu(s.conv_hr(f)))

    if not WEIGHTS.exists():
        WEIGHTS.parent.mkdir(parents=True, exist_ok=True)
        print('downloading weights...')
        urllib.request.urlretrieve(WEIGHTS_URL, WEIGHTS)
    sd = torch.load(WEIGHTS, map_location='cpu', weights_only=True)
    sd = sd.get('params_ema', sd.get('params', sd))
    m = RRDBNet(); m.load_state_dict(sd, strict=True); m.eval()
    torch.set_num_threads(os.cpu_count() or 4)
    return m


def upscale(model, im, tile=256, pad=12):
    import numpy as np, torch
    a = torch.from_numpy(np.asarray(im.convert('RGB'), dtype=np.float32) / 255.).permute(2, 0, 1)[None]
    _, _, H, W = a.shape
    out = torch.zeros(1, 3, H * 4, W * 4)
    with torch.inference_mode():
        for y in range(0, H, tile):
            for x in range(0, W, tile):
                y0, x0 = max(y - pad, 0), max(x - pad, 0)
                y1, x1 = min(y + tile + pad, H), min(x + tile + pad, W)
                o = model(a[:, :, y0:y1, x0:x1])
                th, tw = min(tile, H - y), min(tile, W - x)
                oy, ox = (y - y0) * 4, (x - x0) * 4
                out[:, :, y * 4:(y + th) * 4, x * 4:(x + tw) * 4] = o[:, :, oy:oy + th * 4, ox:ox + tw * 4]
    arr = (out[0].clamp(0, 1).permute(1, 2, 0).numpy() * 255).round().astype('uint8')
    return Image.fromarray(arr)


def targets(names):
    files = [ASSETS / f'{n}.webp' for n in names] if names else sorted(ASSETS.glob('real-*.webp'))
    return [f for f in files if f.exists() and max(Image.open(f).size) < MIN_W]


def main():
    args = sys.argv[1:]
    check = '--check' in args
    names = [a for a in args if not a.startswith('--')]
    todo = targets(names)
    for f in todo:
        print(f.stem, Image.open(f).size)
    if check or not todo:
        return
    model = build_model()
    (ASSETS / '_orig').mkdir(exist_ok=True)
    for f in todo:
        orig = ASSETS / '_orig' / f.name
        if not orig.exists():
            shutil.copy2(f, orig)
        src = Image.open(orig)
        big = upscale(model, src)
        k = TARGET / max(big.size)
        size = (round(big.width * k), round(big.height * k))
        big.resize(size, Image.LANCZOS).save(f, quality=86, method=6)
        print('upscaled', f.stem, src.size, '->', size)


if __name__ == '__main__':
    main()

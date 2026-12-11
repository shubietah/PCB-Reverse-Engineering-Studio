"""Generate the application icon (PNG + ICO) from code, so no binary artwork is stored in the repository."""
import sys
from pathlib import Path
from PIL import Image, ImageDraw


def icon(size=256):
    im = Image.new('RGBA', (size, size), (0, 0, 0, 0)); d = ImageDraw.Draw(im); s = size / 256
    d.rounded_rectangle([8 * s, 8 * s, 248 * s, 248 * s], radius=36 * s, fill=(24, 92, 66, 255))
    for x in (64, 128, 192):                      # traces
        d.line([(x * s, 40 * s), (x * s, 216 * s)], fill=(214, 170, 82, 255), width=int(10 * s))
    d.line([(64 * s, 128 * s), (192 * s, 128 * s)], fill=(214, 170, 82, 255), width=int(10 * s))
    for x in (64, 128, 192):                      # pads
        for y in (40, 216):
            d.ellipse([(x - 16) * s, (y - 16) * s, (x + 16) * s, (y + 16) * s], fill=(238, 206, 120, 255))
    d.rectangle([96 * s, 100 * s, 160 * s, 156 * s], fill=(30, 30, 30, 255))  # IC
    return im


if __name__ == '__main__':
    out = Path(sys.argv[1] if len(sys.argv) > 1 else 'build/icon'); out.parent.mkdir(parents=True, exist_ok=True)
    im = icon(); im.save(out.with_suffix('.png'))
    im.save(out.with_suffix('.ico'), sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(out.with_suffix('.png'), out.with_suffix('.ico'))

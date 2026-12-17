"""Create seamless, deterministic PBR maps for the bundled room finishes."""
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1] / "frontend/public/materials/interior"
root.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(20261210)
size = 1024
y, x = np.mgrid[0:size, 0:size]
u, v = x / size, y / size


def noise(grid, strength=1):
    pixels = rng.integers(0, 256, (grid, grid), dtype=np.uint8)
    # Wrap the edge samples so image repetition has no discontinuity.
    pixels[-1] = pixels[0]
    pixels[:, -1] = pixels[:, 0]
    return (np.asarray(Image.fromarray(pixels).resize((size, size), Image.Resampling.BICUBIC), dtype=float) / 255 - .5) * strength


def write(name, color, height, roughness, normal_strength):
    Image.fromarray(np.uint8(np.clip(color, 0, 255))).save(root / f"{name}-color.webp", quality=91)
    # Downsample an actual patch of the albedo map so fine joints remain visible.
    span = {"oak": 560, "subway": 512, "slats": 448, "terrazzo": 610}.get(name, size)
    with Image.open(root / f"{name}-color.webp") as image:
        patch = image.crop((0, 0, span, span))
        patch.resize((144, 144), Image.Resampling.LANCZOS).save(root / f"{name}-sample.webp", quality=94)
    dx = (np.roll(height, -1, 1) - np.roll(height, 1, 1)) * normal_strength
    dy = (np.roll(height, -1, 0) - np.roll(height, 1, 0)) * normal_strength
    normal = np.stack((-dx, dy, np.ones_like(dx)), axis=-1)
    normal /= np.linalg.norm(normal, axis=-1, keepdims=True)
    Image.fromarray(np.uint8((normal * .5 + .5) * 255)).save(root / f"{name}-normal.webp", quality=95)
    Image.fromarray(np.uint8(np.clip(roughness, 0, 1) * 255)).save(root / f"{name}-roughness.webp", quality=90)


# A 2.4 metre square contains sixteen 15 cm wide, staggered oak planks.
row = np.floor(v * 16).astype(int)
along = np.mod(u * 2 + (row % 2) * .5, 1)
plank = np.floor(u * 2 + (row % 2) * .5).astype(int)
tones = rng.normal(0, 6, (16, 3))[row, plank]
warp = .013 * np.sin(u * np.pi * 8) + .006 * np.sin(u * np.pi * 22)
grain = np.sin((v * 16 + warp) * np.pi * 35) * 2.8 + np.sin((v * 16 + warp) * np.pi * 119) * 1.1
cloud = noise(36, 8) + noise(150, 3)
seam = ((np.mod(v * 16, 1) < .014) | (along < .0025)).astype(float)
shade = tones + grain + cloud - seam * 43
wood = np.stack((193 + shade, 165 + shade * .88, 127 + shade * .7), axis=-1)
write("oak", wood, grain * .12 + cloud * .07 - seam * 4, .48 + noise(65, .07) + seam * .18, .14)

# Pale limestone tiles, 60 cm square. The vein is a low-contrast mineral feature.
vein_field = np.sin((u * 3 + v * 2) * np.pi * 2 + noise(8, 1.7))
veins = np.maximum(0, vein_field - .92) * 70
grout = ((np.mod(u * 4, 1) < .006) | (np.mod(v * 4, 1) < .006)).astype(float)
variation = noise(16, 7) + noise(95, 2) - veins
stone = np.stack((221 + variation, 215 + variation, 203 + variation), axis=-1) - grout[..., None] * 35
write("limestone", stone, variation * .025 - grout * 2.8, .56 + noise(40, .06) + grout * .18, .23)

# Fine plaster has deliberately subtle albedo; most texture comes from normals.
plaster_noise = noise(110, 3) + noise(400, 1.7)
plaster = np.stack((235 + plaster_noise, 231 + plaster_noise, 222 + plaster_noise), axis=-1)
write("plaster", plaster, plaster_noise, .86 + noise(64, .04), .07)

# Four-by-one parquet boards turn at right angles on a diagonal grid.
a, b = 8 * (u + v), 8 * (v - u)
i, j = np.floor(a).astype(int), np.floor(b).astype(int)
phase = (i + j) % 8
horizontal = phase < 4
board = np.where(horizontal, j, i) % 8
strip = np.where(horizontal, i - phase, j - phase + 4) % 8
tone = rng.normal(0, 12, (2, 8, 8))[horizontal.astype(int), board, strip]
along = phase % 4 + np.where(horizontal, a % 1, b % 1)
across = np.where(horizontal, b % 1, a % 1)
edge = np.minimum.reduce([along, 4 - along, across, 1 - across])
bevel = np.clip(1 - edge / .023, 0, 1)
lines = across + .025 * np.sin(4 * along + board) + .015 * noise(25)
fibre = 3.6 * np.sin(62 * lines) + 2.3 * np.sin(145 * lines) + 5 * noise(280)
shade = tone + fibre + noise(30, 10) - bevel * 57
parquet = [172, 126, 86] + shade[..., None] * [1, .85, .72]
write("parquet", parquet, fibre * .08 - bevel * 3, .42 + noise(60, .07) + bevel * .26, .25)

# Polished marble with branching mineral veins and a faint crystalline haze.
warp = noise(6, .29) + noise(13, .13) + noise(40, .044) + noise(120, .015) + noise(370, .007)
field = np.abs(np.sin(np.pi * (u + 2 * v + warp * 1.8)))
branches = np.abs(np.sin(np.pi * (3 * u - v + warp * 2.2)))
veins = 62 * np.exp(-field * 23) + 18 * np.exp(-field * 3) + 32 * np.exp(-branches * 38 - field * 2)
shade = noise(9, 17) + noise(55, 4) - veins
marble = [238, 237, 234] + shade[..., None] * [1.09, 1, .92]
write("marble", marble, shade * .008, .26 + noise(32, .04) + veins * .0007, .11)

# Rounded stone fragments in a warm cement matrix. Draw through each edge.
aggregate = Image.new("RGB", (size, size), (207, 199, 187))
draw = ImageDraw.Draw(aggregate)
for _ in range(2200):
    cx, cy = rng.uniform(0, size, 2)
    radius = 2.5 + 15 * rng.random() ** 2
    count = rng.integers(5, 10)
    angles = np.arange(count) * (2 * np.pi / count) + rng.uniform(0, 6)
    radii = radius * rng.uniform(.58, 1.15, count)
    aspect = rng.uniform(.45, 1)
    color = rng.choice(["#f7f4eb", "#fff8eb", "#b39e86", "#877b70", "#677371", "#bd8a68", "#534f4b"])
    for px in [cx, cx + (size if cx < 20 else -size)] if min(cx, size - cx) < 21 else [cx]:
        for py in [cy, cy + (size if cy < 20 else -size)] if min(cy, size - cy) < 21 else [cy]:
            draw.polygon(list(zip(px + radii * np.cos(angles), py + aspect * radii * np.sin(angles))), fill=color)
shade = noise(35, 6) + noise(360, 9)
write("terrazzo", np.asarray(aggregate) + shade[..., None], shade * .03, .46 + noise(52, .07), .12)

# Oak battens on a recessed backing, with narrow bevels and vertical grain.
t = (u * 16) % 1
profile = np.clip((np.minimum(t, 1 - t) - .078) / .045, 0, 1)
grain = 4 * np.sin(94 * t + np.sin(2 * np.pi * v + 3 * np.sin(2 * np.pi * u))) + noise(180, 5)
shade = grain + rng.normal(0, 8, 16)[np.floor(16 * u).astype(int)] + noise(20, 6)
slats = [54, 43, 35] + profile[..., None] * ([137, 111, 81] + shade[..., None] * [1, .86, .71])
write("slats", slats, profile * 8 + grain * .04, .49 + .3 * (1 - profile), .42)

# Glazed brick tiles with a half-tile offset, bevel and matte grout.
row = np.floor(v * 10).astype(int)
s = (u * 4 + (row % 2) * .5) % 4
edge = np.minimum(.25 * np.abs((s + .5) % 1 - .5), .1 * np.abs((v * 10 + .5) % 1 - .5))
bevel = np.clip((edge - .0016) / .004, 0, 1)
shade = rng.normal(0, 4, (10, 4))[row, np.floor(s).astype(int)] + noise(36, 4)
ceramic = [238, 240, 234] + (shade - (1 - bevel) ** 2 * 76)[..., None]
write("subway", ceramic, 3 * bevel + noise(25, .3), .24 + .55 * (1 - bevel), .38)

(root / "README.md").write_text("""# Bundled interior finishes

Original procedural textures generated by `scripts/generate_interior_materials.py`.
No third-party images or runtime network requests. The seed is fixed.

- Oak uses 15 cm wide staggered planks in a 2.4 m repeat.
- Limestone uses 60 cm square tiles in a 2.4 m repeat.
- Plaster has a 1 m repeat.
- Parquet uses 15 × 60 cm herringbone boards.
- Marble has a 2.4 m repeat.
- Terrazzo has a 1.2 m repeat.
- Slats use 7.5 cm centres.
- Subway uses 10 × 25 cm staggered glazed tiles.

Each finish includes sRGB colour, linear OpenGL normal and roughness maps, and a thumbnail.
""", encoding="utf-8")
print(json.dumps({p.name: p.stat().st_size for p in root.glob("*.webp")}, indent=2))

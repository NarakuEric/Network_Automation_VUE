"""生成 Network Automation 桌面应用图标（PNG + 多尺寸 ICO）。

设计：深蓝圆角方块 + 青色网络拓扑（三节点互联 + 中心控制节点），
与侧边栏品牌色一致，在小尺寸下仍保持清晰轮廓。
运行：python scripts/gen-icon.py
"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / 'build'
OUT.mkdir(exist_ok=True)
(ROOT / 'frontend' / 'public').mkdir(exist_ok=True)

S = 1024  # 超采样画布
img = Image.new('RGBA', (S, S), (0, 0, 0, 0))

# 圆角底板 + 竖向渐变（左上亮蓝 → 右下深海军蓝）
bg = Image.new('RGBA', (S, S), (0, 0, 0, 0))
grad = Image.new('RGBA', (S, S))
px = grad.load()
top = (37, 99, 235)      # #2563EB
bottom = (15, 23, 42)    # #0F172A
for y in range(S):
    t = y / (S - 1)
    c = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)) + (255,)
    for x in range(S):
        px[x, y] = c
mask = Image.new('L', (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle((40, 40, S - 40, S - 40), radius=210, fill=255)
img.paste(grad, (0, 0), mask)

# 内描边高光
edge = Image.new('RGBA', (S, S), (0, 0, 0, 0))
ImageDraw.Draw(edge).rounded_rectangle((56, 56, S - 56, S - 56), radius=196, outline=(147, 197, 253, 95), width=8)
img = Image.alpha_composite(img, edge)

# 光晕层
glow = Image.new('RGBA', (S, S), (0, 0, 0, 0))
gd = ImageDraw.Draw(glow)

# 网络拓扑：中心节点 + 三台外接设备
C = (S // 2, int(S * 0.50))
NODES = [
    (int(S * 0.28), int(S * 0.28), 62),
    (int(S * 0.72), int(S * 0.28), 62),
    (int(S * 0.50), int(S * 0.78), 62),
]
CENTER_R = 96
LINK_COLOR = (125, 211, 252, 235)
GLOW_COLOR = (56, 189, 248, 110)

for nx, ny, _ in NODES:
    gd.line([C, (nx, ny)], fill=GLOW_COLOR, width=46)
    ImageDraw.Draw(glow).ellipse((nx - 78, ny - 78, nx + 78, ny + 78), fill=GLOW_COLOR)
glow = glow.filter(ImageFilter.GaussianBlur(28))
img = Image.alpha_composite(img, glow)

links = Image.new('RGBA', (S, S), (0, 0, 0, 0))
ld = ImageDraw.Draw(links)
for nx, ny, _ in NODES:
    ld.line([C, (nx, ny)], fill=LINK_COLOR, width=20)
img = Image.alpha_composite(img, links)

# 节点：白色描边 + 深蓝内核 + 青色高光点
nodes_layer = Image.new('RGBA', (S, S), (0, 0, 0, 0))
nd = ImageDraw.Draw(nodes_layer)
for nx, ny, r in NODES:
    nd.ellipse((nx - r, ny - r, nx + r, ny + r), fill=(224, 242, 254, 255), outline=(255, 255, 255, 255), width=6)
    nd.ellipse((nx - r + 18, ny - r + 18, nx + r - 18, ny + r - 18), fill=(29, 78, 216, 255))
    nd.ellipse((nx - 12, ny - 12, nx + 12, ny + 12), fill=(103, 232, 249, 255))

# 中心控制节点
cx, cy = C
nd.ellipse((cx - CENTER_R - 10, cy - CENTER_R - 10, cx + CENTER_R + 10, cy + CENTER_R + 10),
           fill=(255, 255, 255, 45))
nd.ellipse((cx - CENTER_R, cy - CENTER_R, cx + CENTER_R, cy + CENTER_R),
           fill=(248, 250, 252, 255), outline=(186, 230, 253, 255), width=8)
nd.ellipse((cx - CENTER_R + 24, cy - CENTER_R + 24, cx + CENTER_R - 24, cy + CENTER_R - 24),
           fill=(14, 116, 144, 255))
# 中心节点内的终端提示符 ">_"
nd.line([(cx - 34, cy - 26), (cx - 6, cy), (cx - 34, cy + 26)], fill=(224, 242, 254, 255), width=13, joint='curve')
nd.line([(cx + 8, cy + 28), (cx + 42, cy + 28)], fill=(103, 232, 249, 255), width=13)
img = Image.alpha_composite(img, nodes_layer)

# 输出 PNG 与多尺寸 ICO
png = img.resize((256, 256), Image.Resampling.LANCZOS)
png.save(OUT / 'icon.png')
png.save(ROOT / 'frontend' / 'public' / 'favicon.png')
img.resize((256, 256), Image.Resampling.LANCZOS).save(
    OUT / 'icon.ico', format='ICO',
    sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
)
print('generated:', OUT / 'icon.ico', OUT / 'icon.png')

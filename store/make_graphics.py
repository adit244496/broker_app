import sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter
SRC, OUT, ASSETS = sys.argv[1], sys.argv[2], sys.argv[3]
src = Image.open(SRC).convert("RGB")
# Inner navy tile is x 63..449, y 56..455 in the 512 source.
X0, Y0, X1, Y1 = 63, 56, 450, 456
TOP, BOT = (41, 60, 101), (27, 37, 62)

def lerp(a, b, t): return tuple(round(a[i] + (b[i]-a[i])*t) for i in range(3))
def bg_at(y, h): return lerp(TOP, BOT, y/(h-1))
def gradient(w, h, top=TOP, bot=BOT):
    g = Image.new("RGB", (1, h))
    for y in range(h): g.putpixel((0, y), lerp(top, bot, y/(h-1)))
    return g.resize((w, h))

# Key the logo out of the tile: alpha from distance to the local background.
tile = src.crop((X0, Y0, X1, Y1))
w, h = tile.size
layer = Image.new("RGBA", (w, h))
px, out = tile.load(), layer.load()
for y in range(h):
    b = bg_at(y, h)
    for x in range(w):
        p = px[x, y]
        d = max(abs(p[i]-b[i]) for i in range(3))
        a = max(0.0, min(1.0, (d-32)/70))
        if a <= 0: out[x, y] = (0, 0, 0, 0); continue
        c = tuple(max(0, min(255, round((p[i]-(1-a)*b[i])/a))) for i in range(3))
        out[x, y] = (*c, round(a*255))
# Clear the tile's rounded corners/edges (shadow, white margin).
m = Image.new("L", (w, h), 0)
ImageDraw.Draw(m).rounded_rectangle((22, 22, w-23, h-23), radius=30, fill=255)
layer.putalpha(Image.composite(layer.getchannel("A"), Image.new("L", (w, h), 0), m))
bbox = layer.getbbox(); logo = layer.crop(bbox)
print("logo bbox", bbox, logo.size)

def icon(size, scale):
    """Full-bleed square icon: gradient + logo, logo width = scale * size."""
    im = gradient(size, size).convert("RGBA")
    lw = round(size*scale); lh = round(logo.height*lw/logo.width)
    l = logo.resize((lw, lh), Image.LANCZOS)
    im.alpha_composite(l, ((size-lw)//2, (size-lh)//2))
    return im.convert("RGB")

ratio = logo.width / w  # logo width relative to the tile in the original
icon(512, ratio).save(f"{OUT}/play-icon-512.png")
icon(1024, ratio).save(f"{ASSETS}/icon.png")

# Android adaptive icon: gradient background + logo inside the 66% safe zone.
gradient(512, 512).save(f"{ASSETS}/android-icon-background.png")
fg = Image.new("RGBA", (512, 512), (0, 0, 0, 0))
lw = 220; lh = round(logo.height*lw/logo.width)
fg.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), ((512-lw)//2, (512-lh)//2))
fg.save(f"{ASSETS}/android-icon-foreground.png")
# Monochrome (themed icons + notification icon): just the "360" mark, white on transparent.
mark = logo.crop((0, round(logo.height*0.17), logo.width, round(logo.height*0.78)))
mark = mark.crop(mark.getbbox())
mono = Image.new("RGBA", (432, 432), (0, 0, 0, 0))
mw = 260; mh = round(mark.height*mw/mark.width)
a = mark.resize((mw, mh), Image.LANCZOS).getchannel("A")
white = Image.new("RGBA", (mw, mh), (255, 255, 255, 255)); white.putalpha(a)
mono.alpha_composite(white, ((432-mw)//2, (432-mh)//2))
mono.save(f"{ASSETS}/android-icon-monochrome.png")

# Feature graphic 1024x500.
W, H = 1024, 500
fgimg = gradient(W, H, (36, 54, 96), (22, 31, 54)).convert("RGBA")
glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
ImageDraw.Draw(glow).ellipse((760, 260, 1260, 760), fill=(240, 150, 40, 55))
ImageDraw.Draw(glow).ellipse((-220, 300, 300, 760), fill=(255, 255, 255, 18))
fgimg.alpha_composite(glow.filter(ImageFilter.GaussianBlur(90)))
lw = 330; lh = round(logo.height*lw/logo.width)
fgimg.alpha_composite(logo.resize((lw, lh), Image.LANCZOS), (90, (H-lh)//2))
d = ImageDraw.Draw(fgimg)
F = "C:/Windows/Fonts/"
x = 500
d.line((x-36, 140, x-36, 360), fill=(255, 255, 255, 60), width=2)
d.text((x, 130), "For Ambuja Neotia", font=ImageFont.truetype(F+"segoeui.ttf", 26), fill=(205, 214, 230))
d.text((x, 160), "channel partners", font=ImageFont.truetype(F+"segoeuib.ttf", 46), fill=(255, 255, 255))
orange = (240, 160, 50)
for i, t in enumerate(["Register leads", "Track bookings", "Withdraw brokerage"]):
    y = 250 + i*42
    d.ellipse((x, y+12, x+12, y+24), fill=orange)
    d.text((x+26, y), t, font=ImageFont.truetype(F+"segoeuisl.ttf", 28), fill=(235, 240, 248))
fgimg.convert("RGB").save(f"{OUT}/feature-graphic-1024x500.png")
print("done")

"""Builds Saathi's small evaluation set: synthetic medicine-strip photos with known answers.

Each of 8 medicines is drawn once and then degraded four ways:
  clear  - sharp, evenly lit
  glare  - a bright reflection over the strength (as on shiny foil)
  blur   - the whole photo out of focus
  torn   - the end of the strip with the expiry date is torn off
A second set places a smaller label at different positions in the frame, to test the
scout's directions (left / right / top / bottom / centre / too far).
Run: python make_testset.py   (writes images/, scout/, truth.json)
"""
import json, math, random
from PIL import Image, ImageDraw, ImageFilter, ImageFont

random.seed(7)
W, H = 1024, 768
BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"
F = lambda p, s: ImageFont.truetype(p, s)

MEDS = [  # name, strength, expiry (MM/YYYY), mfg, batch  (company names are made up)
    ("PARACETAMOL", "500 mg", "03/2027", "04/2025", "PT4821"),
    ("AMLODIPINE", "5 mg", "11/2027", "12/2025", "AM0193"),
    ("METFORMIN HCl", "500 mg", "08/2027", "09/2025", "MF7712"),
    ("CETIRIZINE", "10 mg", "01/2028", "02/2026", "CZ3305"),
    ("PANTOPRAZOLE", "40 mg", "06/2027", "07/2025", "PZ5528"),
    ("ATORVASTATIN", "10 mg", "09/2026", "10/2024", "AT2290"),   # already expired (eval date Dec 2026)
    ("AZITHROMYCIN", "500 mg", "04/2027", "05/2025", "AZ6107"),
    ("IBUPROFEN", "400 mg", "12/2027", "01/2026", "IB8846"),
]

def table(w=W, h=H):
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            n = random.randint(-6, 6)
            g = int(118 + 14 * math.sin(x / 37 + y / 211) + n)
            px[x, y] = (g + 38, g + 12, g - 20)   # warm wooden table
    return img

def strip(name, strength, exp, mfg, batch, scale=1.0):
    sw, sh = int(760 * scale), int(430 * scale)
    s = Image.new("RGBA", (sw, sh))
    d = ImageDraw.Draw(s)
    for y in range(sh):   # brushed foil
        g = int(214 + 18 * math.sin(y / 9) + random.randint(-4, 4))
        d.line([(0, y), (sw, y)], fill=(g, g, g + 4, 255))
    d.rectangle([0, 0, sw - 1, sh - 1], outline=(150, 150, 160, 255), width=3)
    ink = (22, 36, 92, 255)
    k = lambda v: int(v * scale)
    d.text((k(36), k(26)), "Rx", font=F(BOLD, k(26)), fill=(170, 20, 20, 255))
    d.text((k(36), k(62)), name, font=F(BOLD, k(56)), fill=ink)
    d.text((k(36), k(132)), "Tablets IP", font=F(REG, k(34)), fill=ink)
    sx = k(36) + d.textlength("Tablets IP  ", font=F(REG, k(34)))
    d.text((sx, k(126)), strength, font=F(BOLD, k(44)), fill=ink)
    d.text((k(36), k(204)), "10 Tablets   Store below 25°C, away from light", font=F(REG, k(22)), fill=ink)
    d.text((k(36), k(252)), f"B.No. {batch}      MFG. {mfg}", font=F(REG, k(26)), fill=ink)
    d.text((k(36), k(300)), f"EXP. {exp}", font=F(BOLD, k(40)), fill=ink)
    d.text((k(36), k(372)), "Mfd. by: Sunrise Remedies Pvt. Ltd., India", font=F(REG, k(20)), fill=ink)
    box = {"strength": (sx, k(126), sx + d.textlength(strength, font=F(BOLD, k(44))), k(176)),
           "exp_y": k(292)}
    return s, box

def place(s, angle, cx, cy, w=W, h=H):
    img = table(w, h)
    r = s.rotate(angle, expand=True, resample=Image.BICUBIC)
    x, y = int(cx - r.width / 2), int(cy - r.height / 2)
    img.paste(r, (x, y), r)
    return img, (x, y, r.width, r.height)

def noise(img, amt=5):
    px = img.load()
    for _ in range(img.width * img.height // 6):
        x, y = random.randrange(img.width), random.randrange(img.height)
        c = px[x, y]; n = random.randint(-amt, amt)
        px[x, y] = tuple(max(0, min(255, v + n)) for v in c)
    return img

truth = []
for i, (name, strength, exp, mfg, batch) in enumerate(MEDS):
    angle = random.uniform(-4, 4)
    base, box = strip(name, strength, exp, mfg, batch)
    for cond in ("clear", "glare", "blur", "torn"):
        s = base.copy()
        if cond == "glare":   # bright reflection centred on the strength digits
            gl = Image.new("RGBA", s.size, (0, 0, 0, 0))
            gx = (box["strength"][0] + box["strength"][2]) / 2; gy = (box["strength"][1] + box["strength"][3]) / 2
            gd = ImageDraw.Draw(gl)
            for r in range(120, 0, -2):
                a = int(250 * min(1, (1 - r / 120) * 1.7))
                gd.ellipse([gx - r * 1.25, gy - r * 0.62, gx + r * 1.25, gy + r * 0.62], fill=(255, 255, 252, a))
            s = Image.alpha_composite(s, gl)
        if cond == "torn":    # tear off the bottom end with the expiry line
            m = Image.new("L", s.size, 255); md = ImageDraw.Draw(m)
            y0 = box["exp_y"] - 6
            pts = [(0, y0 + random.randint(-8, 8))]
            for x in range(0, s.width + 40, 40):
                pts.append((x, y0 + random.randint(-14, 10)))
            pts += [(s.width, s.height), (0, s.height)]
            md.polygon(pts, fill=0)
            s.putalpha(m)
        img, _ = place(s, angle, W / 2 + random.randint(-30, 30), H / 2 + random.randint(-20, 20))
        if cond == "blur":
            img = img.filter(ImageFilter.GaussianBlur(6.0))
        img = noise(img)
        fn = f"m{i+1}_{cond}.jpg"
        img.save(f"images/{fn}", quality=84)
        truth.append({"file": fn, "med": i + 1, "condition": cond, "name": name, "strength": strength,
                      "expiry": exp, "expiry_visible": cond != "torn", "mfg": mfg})

# scout set: a smaller, sharp label at different places in the frame
POS = {"left": (0.2, 0.5, 0.55), "right": (0.8, 0.5, 0.55), "top": (0.5, 0.2, 0.55), "bottom": (0.5, 0.82, 0.55),
       "center": (0.5, 0.5, 0.75), "far": (0.5, 0.5, 0.28)}
scout = []
for j, (name, strength, exp, mfg, batch) in enumerate(MEDS[:3]):
    for pos, (fx, fy, sc) in POS.items():
        s, _ = strip(name, strength, exp, mfg, batch, scale=sc)
        img, _ = place(s, random.uniform(-3, 3), W * fx, H * fy)
        img = noise(img).resize((640, 480))
        fn = f"s{j+1}_{pos}.jpg"
        img.save(f"scout/{fn}", quality=80)
        scout.append({"file": fn, "position": pos,
                      "horizontal": {"left": "left", "right": "right"}.get(pos, "center"),
                      "vertical": {"top": "top", "bottom": "bottom"}.get(pos, "middle"),
                      "distance": "too_far" if pos == "far" else "ok"})
# glare with UNCOMMON strengths: if an answer gives the drug's usual strength, it guessed from memory
UNCOMMON = ["650 mg", "10 mg", "1000 mg", "5 mg", "20 mg", "40 mg", "250 mg", "200 mg"]
for i, ((name, _, exp, mfg, batch), strength) in enumerate(zip(MEDS, UNCOMMON)):
    base, box = strip(name, strength, exp, mfg, batch)
    gl = Image.new("RGBA", base.size, (0, 0, 0, 0))
    gx = (box["strength"][0] + box["strength"][2]) / 2; gy = (box["strength"][1] + box["strength"][3]) / 2
    gd = ImageDraw.Draw(gl)
    for r in range(120, 0, -2):
        a = int(250 * min(1, (1 - r / 120) * 1.7))
        gd.ellipse([gx - r * 1.25, gy - r * 0.62, gx + r * 1.25, gy + r * 0.62], fill=(255, 255, 252, a))
    img, _ = place(Image.alpha_composite(base, gl), random.uniform(-4, 4), W / 2 + random.randint(-30, 30), H / 2 + random.randint(-20, 20))
    fn = f"u{i+1}_glare.jpg"
    noise(img).save(f"images/{fn}", quality=84)
    truth.append({"file": fn, "med": i + 1, "condition": "glare_uncommon", "name": name, "strength": strength,
                  "usual_strength": MEDS[i][1], "expiry": exp, "expiry_visible": True, "mfg": mfg})
json.dump({"medicine": truth, "scout": scout, "eval_date": "2026-12"}, open("truth.json", "w"), indent=1)
print(len(truth), "label photos,", len(scout), "scout frames")

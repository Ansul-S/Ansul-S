"""Build the profile README images: header, link buttons, project cards, tools and activity.

Each image is written twice, as NAME-dark.svg and NAME-light.svg, so the README can switch
between them with <picture> and follow the viewer's GitHub theme. Fonts are subset and
embedded and logos are inlined, so every image renders the same everywhere and loads nothing.

Usage:
    python scripts/gen.py            # write to assets/
    python scripts/gen.py --refresh  # also refresh scripts/stats.json from the GitHub API (needs `gh`)
"""
import base64, datetime, io, json, math, os, re, subprocess, sys

# Fixed font timestamp so rebuilding unchanged inputs gives byte-identical SVGs.
os.environ.setdefault("SOURCE_DATE_EPOCH", "1767225600")
from fontTools.ttLib import TTFont
from fontTools import subset

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
ICONS = os.path.join(HERE, "icons")
STATS = os.path.join(HERE, "stats.json")
OUT = os.path.join(os.path.dirname(HERE), "assets")
USER = "Ansul-S"

# One neutral ground per theme and one accent (amber). Colour otherwise comes from the real logos.
THEMES = {
    "dark": dict(panel="#0F151C", stroke="#242C36", inset="#0B1015", inset_stroke="#1E252E", dot="#222A34",
                 tile="#151C24", line="#2E3743", ink="#E6EDF3", body="#C6CFD8", muted="#9BA5B0",
                 accent="#F5A524", head="#FFE8C2", accent_ink="#1A1206", glow_op="0.11", band_op="0.16", hl_op="0.09",
                 core="#E6EDF3", core_ink="#0D1117", ok="#3FB950", ok_ink="#0D1117", miss="#7D8590",
                 btn="#E6EDF3", btn_ink="#0D1117", btn2="#151B23", btn2_stroke="#30363D", bar="#323C48"),
    "light": dict(panel="#F6F8FA", stroke="#D8DEE4", inset="#FFFFFF", inset_stroke="#DDE3E9", dot="#E1E6EB",
                  tile="#FFFFFF", line="#C9D1D9", ink="#1F2328", body="#30363D", muted="#59636E",
                  accent="#B45309", head="#7C3A04", accent_ink="#FFFFFF", glow_op="0.07", band_op="0.13", hl_op="0.07",
                  core="#1F2328", core_ink="#FFFFFF", ok="#1A7F37", ok_ink="#FFFFFF", miss="#8C959F",
                  btn="#1F2328", btn_ink="#FFFFFF", btn2="#FFFFFF", btn2_stroke="#D1D9E0", bar="#D0D7DE"),
}

FACES = {("sans", 400): "Geist-400", ("sans", 500): "Geist-500", ("sans", 600): "Geist-600",
         ("mono", 400): "GeistMono-400", ("mono", 500): "GeistMono-500"}
_fonts = {k: TTFont(os.path.join(FONTS, v + ".ttf")) for k, v in FACES.items()}

EASE_IO = "cubic-bezier(0.77,0,0.175,1)"   # moving from one place to another on screen
EASE_OUT = "cubic-bezier(0.23,1,0.32,1)"   # arriving or leaving: starts fast, settles gently


def width(text, fam, wt, size, track=0.0):
    f = _fonts[(fam, wt)]
    cmap, hmtx, upm = f.getBestCmap(), f["hmtx"], f["head"].unitsPerEm
    w = sum(hmtx[cmap.get(ord(c), cmap[ord("?")])][0] for c in text)
    return w * size / upm + track * max(len(text) - 1, 0)


def wrap(text, fam, wt, size, maxw):
    lines, cur = [], ""
    for word in text.split():
        t = (cur + " " + word).strip()
        if width(t, fam, wt, size) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur); cur = word
    lines.append(cur)
    return lines


def balance(text, fam, wt, size, maxw):
    """Wrap into as few lines as fit, then narrow the box until one more step would add a line."""
    n = len(wrap(text, fam, wt, size, maxw))
    w = maxw
    while w > 40 and len(wrap(text, fam, wt, size, w - 4)) == n:
        w -= 4
    return wrap(text, fam, wt, size, w)


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ---------------------------------------------------------------- icons
_icon_src = {}


def icon_svg(name):
    if name not in _icon_src:
        with open(os.path.join(ICONS, name + ".svg")) as f:
            _icon_src[name] = f.read()
    return _icon_src[name]


def icon_box(name):
    vb = re.search(r'viewBox="([^"]+)"', icon_svg(name)).group(1).split()
    return float(vb[2]), float(vb[3])


# Logo colours that vanish on one theme's ground, swapped for that theme's ink.
RECOLOUR = {("pandas-icon", "dark"): "#130754",   # pandas' navy bars on the dark ground
            ("ruff", "light"): "#D7FF64"}          # Ruff's lime mark on white


def icon_uri(name, theme):
    s = icon_svg(name)
    t = THEMES[theme]
    if theme == "dark" and 'data-ic="ink"' in s:   # black marks turn light on the dark ground
        s = s.replace("#000000", t["ink"])
    if (name, theme) in RECOLOUR:
        s = s.replace(RECOLOUR[(name, theme)], t["ink"])
    return "data:image/svg+xml;base64," + base64.b64encode(s.encode()).decode()


# ---------------------------------------------------------------- document
# sc / sx: scale from the element's own centre / left edge. tr: transient, seen only while animating.
BASE_CSS = """
text{font-kerning:normal;}
.sc{transform-box:fill-box;transform-origin:50% 50%;}
.sx{transform-box:fill-box;transform-origin:0% 50%;}
.tr{opacity:0;}
@media (prefers-reduced-motion: reduce){*{animation:none!important;}}
"""


class Doc:
    """An SVG built from parts with {colour} placeholders, rendered once per theme."""

    def __init__(self, key, w, h, label):
        self.key, self.w, self.h, self.label = key, w, h, label
        self.parts, self.defs, self.css, self.used, self.n = [], [], [], {}, 0

    def uid(self, p):
        self.n += 1
        return f"{self.key}-{p}{self.n}"

    def fam(self, fam, wt):
        return f'{self.key}{"s" if fam == "sans" else "m"}{wt}'

    def text(self, x, y, s, fam="sans", wt=400, size=16, fill="ink", track=0, anchor="start", extra=""):
        self.used.setdefault((fam, wt), set()).update(s)
        a = f' text-anchor="{anchor}"' if anchor != "start" else ""
        t = f' letter-spacing="{track}"' if track else ""
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{self.fam(fam, wt)}" font-size="{size}"{t} '
                          f'fill="{{{fill}}}"{a}{extra}>{esc(s)}</text>')

    def raw(self, s):
        self.parts.append(s)

    def icon(self, name, x, y, size):
        """A logo fitted inside the size x size box at x, y, keeping its proportions."""
        vw, vh = icon_box(name)
        k = size / max(vw, vh)
        w, h = vw * k, vh * k
        self.parts.append(f'<image x="{x + (size - w) / 2:.1f}" y="{y + (size - h) / 2:.1f}" width="{w:.1f}" '
                          f'height="{h:.1f}" href="{{icon:{name}}}"/>')

    def keyframes(self, frames, cycle):
        """frames: (seconds, declarations, timing function for the stretch that starts here)."""
        name = self.uid("k")
        body = ""
        for t, decl, tf in frames:
            pct = max(0.0, min(100.0, t / cycle * 100))
            body += f"{pct:.2f}%{{{decl}{';animation-timing-function:' + tf if tf else ''}}}"
        self.css.append(f"@keyframes {name}{{{body}}}")
        return f"animation:{name} {cycle}s linear infinite"

    def faces(self):
        out = []
        for (fam, wt), chars in sorted(self.used.items()):
            opts = subset.Options(); opts.flavor = "woff"; opts.layout_features = ["kern", "liga", "tnum"]
            opts.name_IDs = []; opts.notdef_outline = True
            sub = subset.Subsetter(opts)
            font = TTFont(os.path.join(FONTS, FACES[(fam, wt)] + ".ttf"))
            sub.populate(text="".join(sorted(chars)) + " "); sub.subset(font)
            buf = io.BytesIO(); font.flavor = "woff"; font.save(buf)
            b64 = base64.b64encode(buf.getvalue()).decode()
            out.append(f'@font-face{{font-family:{self.fam(fam, wt)};src:url(data:font/woff;base64,{b64}) format("woff");}}')
        return "".join(out)

    def render(self, theme):
        def fill(s):
            for k, v in THEMES[theme].items():
                s = s.replace("{" + k + "}", v)
            return re.sub(r"\{icon:([\w-]+)\}", lambda m: icon_uri(m.group(1), theme), s)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-label="{esc(self.label)}">\n<title>{esc(self.label)}</title>\n'
                f'<style>{self.faces()}{BASE_CSS}{"".join(self.css)}</style>\n<defs>{fill("".join(self.defs))}</defs>\n'
                + fill("\n".join(self.parts)) + "\n</svg>\n")


# ---------------------------------------------------------------- shared parts
def panel(d, r=24, fill="panel", stroke="stroke"):
    d.raw(f'<rect x="0.5" y="0.5" width="{d.w-1}" height="{d.h-1}" rx="{r}" fill="{{{fill}}}" stroke="{{{stroke}}}"/>')


def glow(d, cx, cy, rx, ry, r=24):
    gid, cid = d.uid("g"), d.uid("c")
    d.defs.append(f'<radialGradient id="{gid}"><stop offset="0" stop-color="{{accent}}" stop-opacity="{{glow_op}}"/>'
                  f'<stop offset="1" stop-color="{{accent}}" stop-opacity="0"/></radialGradient>'
                  f'<clipPath id="{cid}"><rect x="0.5" y="0.5" width="{d.w-1}" height="{d.h-1}" rx="{r}"/></clipPath>')
    d.raw(f'<g clip-path="url(#{cid})"><ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="url(#{gid})"/></g>')


def dot_field(d, x, y, w, h, step=24, r=1.2):
    """A dot grid that fades out towards its edges. Each dot carries its own opacity instead of sitting
    under a mask, so an animation elsewhere in the image does not redraw a mask on every frame."""
    cx, cy, rx, ry = x + w * 0.55, y + h * 0.5, w * 0.6, h * 0.6
    out = []
    for j in range(int(h // step)):
        for i in range(int(w // step)):
            px, py = x + step / 2 + i * step, y + step / 2 + j * step
            k = min(1.0, (1 - math.hypot((px - cx) / rx, (py - cy) / ry)) / 0.65)
            if k > 0.05:
                out.append(f'<circle cx="{px:.0f}" cy="{py:.0f}" r="{r}" fill-opacity="{k:.2f}"/>')
    d.raw('<g fill="{dot}">' + "".join(out) + "</g>")


def wire(d, path, colour="line", w=1.6):
    d.raw(f'<path d="{path}" fill="none" stroke="{{{colour}}}" stroke-width="{w}" stroke-linecap="round"/>')


def hline(d, x0, x1, y, colour="inset_stroke"):
    d.raw(f'<line x1="{x0}" y1="{y}" x2="{x1}" y2="{y}" stroke="{{{colour}}}"/>')


def pill(d, x, y, w, h, fill="tile", stroke="line"):
    d.raw(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="{h/2}" fill="{{{fill}}}" stroke="{{{stroke}}}" stroke-width="1.2"/>')


def mark(d, kind, cx, cy, r=11):
    """Status glyph: ok (filled check), part (half disc), miss (cross)."""
    if kind == "ok":
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{{ok}}"/>'
              f'<path d="M{cx-4.6:.1f} {cy+0.2:.1f} l3.2 3.2 l6 -6.4" fill="none" stroke="{{ok_ink}}" stroke-width="2.2" '
              f'stroke-linecap="round" stroke-linejoin="round"/>')
    elif kind == "part":
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r-1}" fill="{{inset}}" stroke="{{accent}}" stroke-width="2"/>'
              f'<path d="M{cx} {cy-r+4} A{r-4} {r-4} 0 0 1 {cx} {cy+r-4} Z" fill="{{accent}}"/>')
    else:
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r-1}" fill="{{inset}}" stroke="{{miss}}" stroke-width="1.8"/>'
              f'<path d="M{cx-3.6:.1f} {cy-3.6:.1f} l7.2 7.2 M{cx+3.6:.1f} {cy-3.6:.1f} l-7.2 7.2" stroke="{{miss}}" '
              f'stroke-width="1.8" stroke-linecap="round"/>')


def para(d, x, y, text, size, maxw, fill="body", lh=1.45, wt=400, max_lines=None):
    lines = balance(text, "sans", wt, size, maxw)
    if max_lines and len(lines) > max_lines:
        raise SystemExit(f"{d.key}: text needs {len(lines)} lines, at most {max_lines} allowed: {text!r}")
    for i, ln in enumerate(lines):
        d.text(x, y + i * size * lh, ln, "sans", wt, size, fill)
    return len(lines)


# ---------------------------------------------------------------- motion
# Every image rests on its complete picture. An animation only hides parts of it for a moment and
# brings them back in order, so reduced motion, and any renderer without CSS animation, shows it all.
# Only opacity, transform and (for lines that draw themselves) stroke-dashoffset are animated, with
# no filters or masks: an SVG inside <img> is redrawn whole on every frame, so each frame must be cheap.
POP0, POP1 = "opacity:0;transform:scale(0.86)", "opacity:1;transform:scale(1)"


def appear(d, cycle, t_in, t_out, hidden="opacity:0", shown="opacity:1", din=0.3, dout=0.35):
    """Hidden until t_in, eases in, stays until t_out, eases out, hidden until the cycle ends."""
    return d.keyframes([(0, hidden, None), (t_in, hidden, EASE_OUT), (t_in + din, shown, None),
                        (t_out, shown, EASE_OUT), (t_out + dout, hidden, None), (cycle, hidden, None)], cycle)


def draw_on(d, cycle, t0, t1, t_out, ease=EASE_IO, dout=0.4):
    """A line that draws itself from start to end between t0 and t1, then fades at t_out.
    Use with pathLength="1" and stroke-dasharray="1 2"."""
    off = "stroke-dashoffset:1.05"   # just past the start, so a round cap leaves no dot behind
    return d.keyframes([(0, off + ";opacity:1", None), (t0, off + ";opacity:1", ease),
                        (t1, "stroke-dashoffset:0;opacity:1", None), (t_out, "stroke-dashoffset:0;opacity:1", EASE_OUT),
                        (t_out + dout, "stroke-dashoffset:0;opacity:0", None),
                        (t_out + dout + 0.01, off + ";opacity:0", None), (cycle, off + ";opacity:0", None)], cycle)


def glide(d, cycle, x, w, h, ys, starts, t_end):
    """A soft highlight that settles on each row in turn: fades in on the first, glides down, fades after the last."""
    ty = lambda i: f"transform:translateY({ys[i] - ys[0]:.1f}px)"
    f = [(0, "opacity:0;" + ty(0), None), (starts[0], "opacity:0;" + ty(0), EASE_OUT),
         (starts[0] + 0.3, "opacity:1;" + ty(0), None)]
    for i in range(1, len(ys)):
        f += [(starts[i], "opacity:1;" + ty(i - 1), EASE_IO), (starts[i] + 0.42, "opacity:1;" + ty(i), None)]
    n = len(ys) - 1
    f += [(t_end, "opacity:1;" + ty(n), EASE_OUT), (t_end + 0.4, "opacity:0;" + ty(n), None), (cycle, "opacity:0;" + ty(n), None)]
    d.raw(f'<rect x="{x:.1f}" y="{ys[0] - h/2:.1f}" width="{w:.1f}" height="{h}" rx="10" fill="{{accent}}" '
          f'fill-opacity="{{hl_op}}" class="tr" style="{d.keyframes(f, cycle)}"/>')


def sweep(d, cycle, dx, t0, t1, fade=0.3):
    """Style for a cursor that fades in, crosses dx at constant speed between t0 and t1, then fades."""
    tx = lambda v: f"transform:translateX({v:.1f}px)"
    return d.keyframes([(0, "opacity:0;" + tx(0), None), (t0 - fade, "opacity:0;" + tx(0), EASE_OUT),
                        (t0, "opacity:1;" + tx(0), None), (t1, "opacity:1;" + tx(dx), EASE_OUT),
                        (t1 + fade + 0.1, "opacity:0;" + tx(dx), None), (cycle, "opacity:0;" + tx(dx), None)], cycle)


# ---------------------------------------------------------------- header
def header():
    W, H = 1200, 360
    d = Doc("hd", W, H, "Ansul Suryawanshi. Applied AI / ML engineer. I build retrieval systems and measure whether they work. "
                        "Open to Applied AI / ML roles.")
    panel(d)
    glow(d, 1000, 30, 560, 330)
    dot_field(d, 640, 1, 559, H - 2)
    P = 72
    # availability pill, its dot breathing
    label = "Open to Applied AI / ML roles"
    pw = width(label, "sans", 500, 19) + 58
    pill(d, P, 60, pw, 42, fill="panel", stroke="stroke")
    ring = d.keyframes([(0, "opacity:0.5;transform:scale(1)", EASE_OUT), (1.8, "opacity:0;transform:scale(2.6)", None),
                        (2.8, "opacity:0;transform:scale(2.6)", None)], 2.8)
    d.raw(f'<circle cx="{P+22}" cy="81" r="5" fill="{{ok}}" class="tr sc" style="{ring}"/>')
    d.raw(f'<circle cx="{P+22}" cy="81" r="5" fill="{{ok}}"/>')
    d.text(P + 38, 87.5, label, "sans", 500, 19, "body")
    d.text(P - 4, 196, "Ansul Suryawanshi", "sans", 600, 78, "ink", -2.8)
    d.text(P, 248, "Applied AI / ML engineer", "sans", 500, 30, "ink", -0.5)
    d.text(P, 294, "I build retrieval systems and measure whether they work.", "sans", 400, 24, "body", -0.1)

    # motif: a query reaches into a corpus and three documents come back ranked, one after another
    C = 7.5
    qx, qy = 780, 180
    tw, th, cs, rs = 52, 36, 70, 54
    gx, gy = 1124 - 3 * cs - tw + 26, qy - (4 * rs + th) / 2
    docs = [(gx + c * cs, gy + r * rs) for r in range(5) for c in range(4)]
    hits = {1: 1, 6: 2, 13: 3}  # index into docs -> rank
    paths = {i: f"M{qx+24} {qy} C{qx+90} {qy} {x-70} {y+th/2} {x-1} {y+th/2}" for i, (x, y) in enumerate(docs) if i in hits}
    for p in paths.values():
        wire(d, p, "line", 1.5)
    for x, y in docs:
        d.raw(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="9" fill="{{tile}}" stroke="{{line}}" stroke-width="1.2"/>'
              f'<path d="M{x+12} {y+14} h28 M{x+12} {y+22} h18" stroke="{{line}}" stroke-width="2.4" stroke-linecap="round"/>')
    reset = C - 1.1
    for i, rank in hits.items():
        x, y = docs[i]
        t = 0.5 + (rank - 1) * 0.35
        d.raw(f'<path d="{paths[i]}" pathLength="1" stroke-dasharray="1 2" fill="none" stroke="{{accent}}" stroke-width="2" '
              f'stroke-linecap="round" class="tr" style="{draw_on(d, C, t, t + 0.6, t + 0.95)}"/>')
        d.raw(f'<g class="sc" style="{appear(d, C, t + 0.52, reset, POP0, POP1, din=0.32, dout=0.4)}">'
              f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="9" fill="{{accent}}"/>')
        d.text(x + tw / 2, y + 24.5, str(rank), "sans", 600, 18, "accent_ink", anchor="middle")
        d.raw("</g>")
    d.raw(f'<circle cx="{qx}" cy="{qy}" r="24" fill="{{tile}}" stroke="{{accent}}" stroke-width="1.8"/>'
          f'<circle cx="{qx-2.5}" cy="{qy-2.5}" r="6.5" fill="none" stroke="{{accent}}" stroke-width="2"/>'
          f'<line x1="{qx+2.5}" y1="{qy+2.5}" x2="{qx+7.5}" y2="{qy+7.5}" stroke="{{accent}}" stroke-width="2" stroke-linecap="round"/>')
    return d


# ---------------------------------------------------------------- link buttons (shown at their own size)
def button(key, label, alt, primary=False, icon=None, glyph=None):
    H, M, F = 44, 5, 16
    tw = width(label, "sans", 500, F)
    lead = 26 if (icon or glyph == "mail") else 0
    trail = 22 if glyph == "out" else 0
    bw = 18 + lead + tw + trail + 18
    d = Doc(key, int(math.ceil(bw + 2 * M)), H + 2, alt)
    x = M
    if primary:
        d.raw(f'<rect x="{x}" y="1" width="{bw:.1f}" height="{H}" rx="{H/2}" fill="{{btn}}"/>')
    else:
        d.raw(f'<rect x="{x+0.5}" y="1.5" width="{bw-1:.1f}" height="{H-1}" rx="{(H-1)/2}" fill="{{btn2}}" stroke="{{btn2_stroke}}"/>')
    ink = "btn_ink" if primary else "ink"
    cx = x + 18
    if glyph == "mail":
        d.raw(f'<g transform="translate({cx} {1 + H/2 - 9}) scale(0.75)" fill="none" stroke="{{{ink}}}" stroke-width="2" '
              f'stroke-linecap="round" stroke-linejoin="round"><path d="m22 7l-8.991 5.727a2 2 0 0 1-2.009 0L2 7"/>'
              f'<rect width="20" height="16" x="2" y="4" rx="2"/></g>')
    elif icon:
        d.icon(icon, cx, 1 + H / 2 - 9, 18)
    d.text(cx + lead, 1 + H / 2 + 5.6, label, "sans", 500, F, ink)
    if glyph == "out":
        ax = cx + lead + tw + 8
        d.raw(f'<g transform="translate({ax:.1f} {1 + H/2 - 7}) scale(0.58)" fill="none" stroke="{{muted}}" stroke-width="2.4" '
              f'stroke-linecap="round" stroke-linejoin="round"><path d="M7 7h10v10M7 17L17 7"/></g>')
    return d


def buttons():
    return {
        "btn-email": button("be", "Email me", "Email me", primary=True, glyph="mail"),
        "btn-linkedin": button("bl", "LinkedIn", "LinkedIn", icon="linkedin"),
        "btn-daedalus": button("bd", "Try the Daedalus demo", "Try the Daedalus demo", glyph="out"),
        "btn-wayfinders": button("bw", "See Wayfinders Frontier live", "See Wayfinders Frontier live", glyph="out"),
    }


# ---------------------------------------------------------------- project cards
# One 48 px margin all round. The text column sits left; the visual's panel sits right, the same 48 px
# from the top, right and bottom edges. Each visual loops its own short story, then rests on the full picture.
CW, CH, CP = 1200, 420, 48
VX, VY, VW, VH, VP = 600, 48, 552, 324, 28


def visual_frame(d):
    d.raw(f'<rect x="{VX+0.5}" y="{VY+0.5}" width="{VW-1}" height="{VH-1}" rx="18" fill="{{inset}}" stroke="{{inset_stroke}}"/>')


def visual_daedalus(d):
    """A graded answer: each key point is checked against the answer in turn, then marked."""
    C = 8.0
    x0, x1 = VX + VP, VX + VW - VP
    d.text(x0, VY + 40, "From “Attention Is All You Need”", "sans", 400, 16, "muted")
    d.text(x0, VY + 72, "Why does attention scale its dot products?", "sans", 600, 19, "ink")
    hline(d, x0, x1, VY + 96)
    rows = [("ok", "Dot products grow with key dimension", "Covered", "ok"),
            ("part", "Large scores saturate the softmax", "Partly covered", "accent"),
            ("miss", "Scaling keeps the variance near 1", "Missing", "muted")]
    ys = [VY + 132 + i * 52 for i in range(3)]
    starts = [0.6 + i * 1.1 for i in range(3)]
    reset = C - 0.8
    glide(d, C, x0 - 12, x1 - x0 + 24, 44, ys, starts, starts[-1] + 1.2)
    for (kind, point, verdict, colour), y, s in zip(rows, ys, starts):
        tx, tw = x0 + 36, width(point, "sans", 500, 18)
        if tx + tw + 24 > x1 - width(verdict, "sans", 500, 17):
            raise SystemExit(f"daedalus: {point!r} runs into its verdict")
        d.raw(f'<circle cx="{x0+11}" cy="{y}" r="10" fill="none" stroke="{{line}}" stroke-width="1.5" stroke-dasharray="2.5 3.2"/>')
        d.raw(f'<g class="sc" style="{appear(d, C, s + 0.9, reset, POP0, POP1)}">')
        mark(d, kind, x0 + 11, y)
        d.raw("</g>")
        d.text(tx, y + 6, point, "sans", 500, 18, "body")
        read = d.keyframes([(0, "opacity:1;transform:scaleX(0)", None), (s + 0.35, "opacity:1;transform:scaleX(0)", EASE_IO),
                            (s + 0.9, "opacity:1;transform:scaleX(1)", None), (s + 1.05, "opacity:1;transform:scaleX(1)", EASE_OUT),
                            (s + 1.4, "opacity:0;transform:scaleX(1)", None), (C, "opacity:0;transform:scaleX(1)", None)], C)
        d.raw(f'<rect x="{tx}" y="{y+13}" width="{tw:.1f}" height="2" rx="1" fill="{{accent}}" class="tr sx" style="{read}"/>')
        d.text(x1, y + 6, verdict, "sans", 500, 17, colour, anchor="end", extra=f' style="{appear(d, C, s + 0.95, reset)}"')
    d.text(x0, VY + VH - VP, "Each key point cites its passage: §3.2.1", "sans", 400, 16, "muted")


def visual_tk(d):
    """The landmark evaluation as a results table: each case is searched, ranked, then scored."""
    C = 8.5
    x0, x1 = VX + VP, VX + VW - VP
    xr = x0 + 236
    for x, s, a in [(x0, "Landmark case", "start"), (xr, "Rank", "start"), (x1, "Risk", "end")]:
        d.text(x, VY + 40, s, "sans", 500, 16, "muted", anchor=a)
    hline(d, x0, x1, VY + 58)
    rows = [("Turmeric for wounds", True), ("Neem as antifungal", True), ("Basmati rice", True), ("3 benign controls", False)]
    ys = [VY + 90, VY + 138, VY + 186, VY + 240]
    hline(d, x0, x1, VY + 213)
    starts = [0.6 + i * 0.95 for i in range(4)]
    reset = C - 0.8
    glide(d, C, x0 - 12, x1 - x0 + 24, 44, ys, starts, starts[-1] + 1.1)
    for (case, hit), y, s in zip(rows, ys, starts):
        d.text(x0, y + 6, case, "sans", 500, 18, "body" if hit else "muted")
        # searching the corpus: a short bar fills, then the rank lands where it was
        d.raw(f'<g class="tr" style="{appear(d, C, s + 0.05, s + 0.6, din=0.15, dout=0.2)}">'
              f'<rect x="{xr}" y="{y-2}" width="64" height="4" rx="2" fill="{{line}}"/>')
        fill = d.keyframes([(0, "transform:scaleX(0)", None), (s + 0.1, "transform:scaleX(0)", EASE_IO),
                            (s + 0.58, "transform:scaleX(1)", None), (C, "transform:scaleX(1)", None)], C)
        d.raw(f'<rect x="{xr}" y="{y-2}" width="64" height="4" rx="2" fill="{{accent}}" class="sx" style="{fill}"/></g>')
        pop = appear(d, C, s + 0.6, reset, POP0, POP1)
        if hit:
            d.raw(f'<g class="sc" style="{pop}"><rect x="{xr}" y="{y-15}" width="48" height="30" rx="15" fill="{{accent}}"/>')
            d.text(xr + 24, y + 5.5, "#1", "sans", 600, 16, "accent_ink", anchor="middle")
            d.raw("</g>")
        else:
            d.text(xr + 24, y + 6, "—", "sans", 500, 18, "muted", anchor="middle", extra=f' class="sc" style="{pop}"')
        word = "CRITICAL" if hit else "MINIMAL"
        ww = width(word, "sans", 600, 15, 0.8)
        bw = ww + (28 if hit else 44)
        d.raw(f'<g class="sc" style="{appear(d, C, s + 0.78, reset, POP0, POP1)}">')
        if hit:
            d.raw(f'<rect x="{x1-bw:.1f}" y="{y-15}" width="{bw:.1f}" height="30" rx="15" fill="{{accent}}" fill-opacity="{{band_op}}" '
                  f'stroke="{{accent}}" stroke-width="1.2"/>')
            d.text(x1 - bw / 2, y + 5.5, word, "sans", 600, 15, "head", 0.8, anchor="middle")
        else:
            pill(d, x1 - bw, y - 15, bw, 30)
            d.raw(f'<circle cx="{x1-bw+17:.1f}" cy="{y}" r="4.5" fill="{{ok}}"/>')
            d.text(x1 - bw + 30, y + 5.5, word, "sans", 600, 15, "body", 0.8)
        d.raw("</g>")
    d.text(x0, VY + VH - VP, "Ranked among 16,292 US patents by hybrid search", "sans", 400, 16, "muted")


def sun_elevation(lat, hour, decl=0.0):
    la, de, ha = math.radians(lat), math.radians(decl), math.radians((hour - 12) * 15)
    return math.degrees(math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(ha)))


def visual_wayfinders(d):
    """The Sun's height over one equinox day. A cursor plays the day: Arizona crosses the lunar band in
    minutes, the High Arctic stays in it for hours."""
    C = 9.0
    x0, x1 = VX + 72, VX + VW - 52
    y0, y1 = VY + 70, VY + VH - 58
    lo, hi = -14.0, 26.0
    X = lambda h: x0 + (x1 - x0) * h / 24
    Y = lambda e: y1 - (y1 - y0) * (e - lo) / (hi - lo)
    AZ, ARC, band = 35.7, 79.0, 6.9
    cid = d.uid("c")
    d.defs.append(f'<clipPath id="{cid}"><rect x="{x0-8}" y="{y0}" width="{x1-x0+16}" height="{y1-y0}"/></clipPath>')
    d.raw(f'<rect x="{x0}" y="{Y(band):.1f}" width="{x1-x0}" height="{Y(0)-Y(band):.1f}" fill="{{accent}}" fill-opacity="{{band_op}}"/>')
    d.raw(f'<line x1="{x0}" y1="{Y(0):.1f}" x2="{x1}" y2="{Y(0):.1f}" stroke="{{muted}}" stroke-width="1.2" stroke-dasharray="2 5"/>')
    d.text(x0 - 12, Y(0) + 6, "0°", "sans", 500, 17, "muted", anchor="end")
    d.text(x0 - 12, Y(band) + 2, "6.9°", "sans", 500, 17, "muted", anchor="end")
    for h, lab in [(0, "00:00"), (6, "06:00"), (12, "12:00"), (18, "18:00"), (24, "24:00")]:
        d.text(X(h), y1 + 32, lab, "sans", 400, 17, "muted", anchor="middle")
        d.raw(f'<line x1="{X(h):.1f}" y1="{y1}" x2="{X(h):.1f}" y2="{y1+7}" stroke="{{line}}" stroke-width="1.2"/>')
    lx, ly = VX + VP, VY + 40
    d.raw(f'<rect x="{lx}" y="{ly-13}" width="20" height="14" rx="3" fill="{{accent}}" fill-opacity="{{band_op}}" stroke="{{accent}}" stroke-width="1"/>')
    d.text(lx + 30, ly, "Sun as low as at Mons Mouton", "sans", 500, 17, "body")

    def curve(lat, a=0.0, b=24.0, step=0.05):
        n = max(1, int(round((b - a) / step)))
        return "M" + " L".join(f"{X(a + i*(b-a)/n):.1f} {Y(sun_elevation(lat, a + i*(b-a)/n)):.1f}" for i in range(n + 1))

    def in_band(lat):
        """Stretches of the day with the Sun between 0 and 6.9 degrees, as (start, end) hours."""
        segs, start, prev = [], None, False
        for i in range(0, 24 * 200 + 1):
            h = i / 200
            ok = 0 <= sun_elevation(lat, h) <= band
            if ok and not prev:
                start = h
            if prev and not ok:
                segs.append((start, h))
            prev = ok
        return segs

    T0, T1 = 0.7, 5.9                       # the day plays in 5.2 s
    at = lambda h: T0 + (T1 - T0) * h / 24
    reset = C - 0.9
    d.raw(f'<g clip-path="url(#{cid})">')
    d.raw(f'<path d="{curve(AZ)}" fill="none" stroke="{{muted}}" stroke-width="2" stroke-opacity="0.8"/>')
    d.raw(f'<path d="{curve(ARC)}" fill="none" stroke="{{ink}}" stroke-width="2.2"/>')
    for lat in (AZ, ARC):
        for a, b in in_band(lat):
            d.raw(f'<path d="{curve(lat, a, b, 0.02)}" pathLength="1" stroke-dasharray="1 2" fill="none" stroke="{{accent}}" '
                  f'stroke-width="4.5" stroke-linecap="round" style="{draw_on(d, C, at(a), at(b), reset, ease=None)}"/>')
    # the cursor: a hairline for the hour, and a marker riding each curve
    def ride(lat):
        f = []
        for i in range(0, 24 * 4 + 1):
            h = i / 4
            f.append((at(h), f"transform:translateY({Y(sun_elevation(lat, h)):.1f}px)", None))
        return d.keyframes([(0, f[0][1], None)] + f + [(C, f[-1][1], None)], C)

    def glow_in_band(lat):
        f = [(0, "opacity:0", None)]
        for a, b in in_band(lat):
            f += [(at(a), "opacity:0", EASE_OUT), (at(a) + 0.12, "opacity:1", None),
                  (at(b), "opacity:1", EASE_OUT), (at(b) + 0.2, "opacity:0", None)]
        return d.keyframes(f + [(C, "opacity:0", None)], C)

    d.raw(f'<g class="tr" style="{sweep(d, C, x1 - x0, T0, T1)}">'
          f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="{{muted}}" stroke-width="1.2" stroke-opacity="0.55"/>')
    for lat, colour, r in [(AZ, "muted", 5.5), (ARC, "ink", 6)]:
        d.raw(f'<g style="{ride(lat)}"><circle cx="{x0}" cy="0" r="{r}" fill="{{{colour}}}" stroke="{{inset}}" stroke-width="2.5"/>'
              f'<circle cx="{x0}" cy="0" r="{r}" fill="{{accent}}" stroke="{{inset}}" stroke-width="2.5" style="{glow_in_band(lat)}"/></g>')
    d.raw("</g></g>")

    # labels in the space the curves leave, each line 14 px clear of the nearest Arizona flank
    def az_hour(y):
        e = lo + (y1 - y) / (y1 - y0) * (hi - lo)
        return 12 - math.degrees(math.acos(math.sin(math.radians(e)) / math.cos(math.radians(AZ)))) / 15

    for i, (s, fill) in enumerate([("Arizona", "body"), ("43 min at most", "muted")]):
        by = y0 + 22 + i * 22
        right = X(az_hour(by)) - 14
        if right - width(s, "sans", 500, 17) < VX + 16:
            raise SystemExit(f"wayfinders: label {s!r} leaves the panel")
        d.text(right, by, s, "sans", 500, 17, fill, anchor="end")
    peak = Y(sun_elevation(ARC, 12))
    for i, (s, fill) in enumerate([("High Arctic", "ink"), ("hours a day", "muted")]):
        by = peak - 40 + i * 22
        if X(12) - width(s, "sans", 500, 17) / 2 < X(az_hour(by)) + 14:
            raise SystemExit(f"wayfinders: label {s!r} touches the Arizona curve")
        d.text(X(12), by, s, "sans", 500, 17, fill, anchor="middle")


def visual_vesper(d):
    """Two stars, one scan. Where single transits show up, their spacing gives the period; a star with
    none is the only one sent to the full search."""
    C = 8.5
    x0, x1 = VX + VP, VX + VW - VP
    tags = ["Period from spacing", "Full TLS search"]
    tw = max(width(t, "sans", 500, 17) for t in tags) + 36
    tx = x1 - tw
    xa, xb = x0, tx - 52
    rows = [("Star with two single transits", VY + 92, True), ("Star with none", VY + 248, False)]
    jit = [0.0, 2.2, -1.6, 1.1, -2.4, 0.7, 1.9, -0.9, -1.8, 2.6, -0.3, 1.4, -2.1, 0.4, 2.0, -1.2]
    depth = 30
    dips = [xa + (xb - xa) * 0.27, xa + (xb - xa) * 0.77]
    T0, T1 = 0.7, 3.9
    at = lambda x: T0 + (T1 - T0) * (x - xa) / (xb - xa)
    reset = C - 0.8
    hline(d, x0, x1, VY + 184)
    for k, (label, yc, transits) in enumerate(rows):
        d.text(x0, yc - 34, label, "sans", 500, 17, "body")
        base = yc - 6
        def flux(x):
            if not transits:
                return 0.0
            u = min(abs(x - c) for c in dips)
            return depth if u <= 7 else (depth * (1 - (u - 7) / 6) if u < 13 else 0.0)
        for j, x in enumerate(range(int(xa), int(xb) + 1, 5)):
            d.raw(f'<circle cx="{x}" cy="{base + flux(x) + jit[(j + 5 * k) % len(jit)] * 0.8:.1f}" r="1.9" fill="{{muted}}" fill-opacity="0.8"/>')
        model = "M" + " L".join(f"{x:.1f} {base + flux(x):.1f}" for x in range(int(xa), int(xb) + 1))
        d.raw(f'<path d="{model}" fill="none" stroke="{{ink}}" stroke-width="1.4" stroke-opacity="0.5" stroke-linejoin="round"/>')
        # the step it is routed to
        lit = at(dips[1]) + 0.55 if transits else T1 + 0.15
        dim = d.keyframes([(0, "opacity:0.3", None), (lit, "opacity:0.3", EASE_OUT), (lit + 0.35, "opacity:1", None),
                           (reset, "opacity:1", EASE_OUT), (reset + 0.4, "opacity:0.3", None), (C, "opacity:0.3", None)], C)
        d.raw(f'<g style="{dim}">')
        wire(d, f"M{xb+14} {yc} H{tx-12}", "line", 1.5)
        d.raw(f'<path d="M{tx-18} {yc-5} l6 5 l-6 5" fill="none" stroke="{{line}}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>')
        if transits:
            pill(d, tx, yc - 21, tw, 42, fill="core", stroke="core")
            d.text(tx + tw / 2, yc + 6, tags[0], "sans", 600, 17, "core_ink", anchor="middle")
        else:
            pill(d, tx, yc - 21, tw, 42)
            d.text(tx + tw / 2, yc + 6, tags[1], "sans", 500, 17, "muted", anchor="middle")
        d.raw("</g>")
        if transits:
            for c in dips:
                d.raw(f'<rect x="{c-17:.1f}" y="{base-10}" width="34" height="{depth+20}" rx="9" fill="{{accent}}" fill-opacity="{{band_op}}" '
                      f'stroke="{{accent}}" stroke-width="1.4" class="sc" style="{appear(d, C, at(c), reset, POP0, POP1)}"/>')
            by = base + depth + 24
            grow = d.keyframes([(0, "transform:scaleX(0)", None), (at(dips[1]) + 0.1, "transform:scaleX(0)", EASE_IO),
                                (at(dips[1]) + 0.6, "transform:scaleX(1)", None), (reset, "transform:scaleX(1);opacity:1", EASE_OUT),
                                (reset + 0.4, "transform:scaleX(1);opacity:0", None), (C, "transform:scaleX(0);opacity:0", None)], C)
            d.raw(f'<path d="M{dips[0]:.1f} {by-6} v6 H{dips[1]:.1f} v-6" fill="none" stroke="{{accent}}" stroke-width="1.6" '
                  f'stroke-linejoin="round" stroke-linecap="round" class="sx" style="{grow}"/>')
    # one scan across both stars
    d.raw(f'<g class="tr" style="{sweep(d, C, xb - xa, T0, T1)}">')
    for _, yc, _ in rows:
        d.raw(f'<line x1="{xa}" y1="{yc-22}" x2="{xa}" y2="{yc+34}" stroke="{{accent}}" stroke-width="1.6" stroke-linecap="round"/>')
    d.raw("</g>")


def card(key, label, status, title, pitch, number, metric, stack, visual):
    d = Doc(key, CW, CH, label)
    panel(d)
    d.raw(f'<circle cx="{CP+5}" cy="55.5" r="5" fill="{{{status[1]}}}"/>')
    d.text(CP + 18, 61.5, status[0], "sans", 500, 17, "muted")
    d.text(CP - 2, 118, title, "sans", 600, 46, "ink", -1.3)
    para(d, CP, 156, pitch, 22, VX - CP - 48, lh=1.42, max_lines=2)
    # the proof, then the stack under a hairline, both on the bottom edge
    nw = width(number, "sans", 600, 54, -1.6)
    d.text(CP - 2, 304, number, "sans", 600, 54, "ink", -1.6)
    lx = CP + nw + 18
    lines = balance(metric, "sans", 400, 18, VX - 40 - lx)
    if len(lines) > 2:
        raise SystemExit(f"{key}: metric needs {len(lines)} lines: {metric!r}")
    for i, ln in enumerate(lines):
        d.text(lx, 304 - (len(lines) - 1 - i) * 24, ln, "sans", 400, 18, "muted")
    hline(d, CP, VX - 48, 328, "stroke")
    x = CP
    for name, word in stack:
        d.icon(name, x, 350, 22)
        d.text(x + 31, 367.5, word, "sans", 500, 18, "body")
        x += 31 + width(word, "sans", 500, 18) + 22
    if x - 22 > VX - 48:
        raise SystemExit(f"{key}: the stack row runs into the visual")
    visual_frame(d)
    visual(d)
    return d


def cards():
    return {
        "daedalus": card(
            "dd", "Daedalus, live demo. Turns your own study material into AI/ML interview questions and grades each answer claim "
                  "by claim against its sources. Spearman 0.95 and Cohen's kappa 0.82 against hand grading on 75 answers.",
            ("Live demo", "ok"), "Daedalus",
            "Turns study material into AI/ML interview questions and grades answers claim by claim.",
            "0.95", "Spearman vs hand grading on 75 answers (kappa 0.82)",
            [("fastapi", "FastAPI"), ("pydantic-icon", "Pydantic AI"), ("postgres", "pgvector"), ("nextjs", "Next.js")],
            visual_daedalus),
        "tk-shield": card(
            "tk", "TK-Shield, shipped. Matches documented traditional knowledge against patent claims to catch bio-piracy and "
                  "drafts a cited opposition. Ranked the right patent first in all three landmark cases, out of 16,292 US patents.",
            ("Shipped", "miss"), "TK-Shield",
            "Finds patents that claim documented traditional knowledge and drafts a cited opposition.",
            "3 / 3", "landmark cases ranked first among 16,292 US patents",
            [("fastapi", "FastAPI"), ("chroma", "ChromaDB"), ("ollama", "Ollama")],
            visual_tk),
        "wayfinders": card(
            "wf", "Wayfinders Frontier, NASA Space Apps Challenge 2026, team lead, live. Finds where and when on Earth the Sun "
                  "sits as low as at the lunar South Pole, for Artemis field tests. Ranks 14 Earth sites from ten years of "
                  "hourly NASA data.",
            ("NASA Space Apps 2026 · team lead", "ok"), "Wayfinders Frontier",
            "Finds where on Earth the Sun sits as low as at the lunar South Pole, for Artemis field tests.",
            "14", "Earth sites ranked by usable test days, from 10 years of hourly NASA data",
            [("python", "Python"), ("nextjs", "Next.js"), ("threejs", "three.js")],
            visual_wayfinders),
        "vesper": card(
            "vp", "VESPER, research. Exoplanet search on TESS light curves that finds single transits first and runs the full "
                  "period search only where it finds none. Recall within 0.48 percentage points of a full TLS search on "
                  "15,000 sealed injections.",
            ("Research", "accent"), "VESPER",
            "Exoplanet search that finds single transits first and runs the full search only where it must.",
            "0.48 pp", "recall gap to a full TLS search on 15,000 sealed injections",
            [("python", "Python"), ("numpy", "NumPy"), ("pytest", "pytest")],
            visual_vesper),
    }


# ---------------------------------------------------------------- tools
TOOLS = [
    ("Languages", [("python", "Python"), ("typescript", "TypeScript")]),
    ("ML and data", [("pytorch", "PyTorch"), ("scikitlearn", "scikit-learn"), ("numpy", "NumPy"), ("pandas-icon", "pandas"),
                     (None, "xarray"), (None, "Matplotlib")]),
    ("Retrieval and LLMs", [(None, "sentence-transformers"), (None, "pgvector"), ("chroma", "ChromaDB"),
                            (None, "BM25 + rank fusion"), ("pydantic-icon", "Pydantic AI"), ("ollama", "Ollama"),
                            (None, "Groq"), (None, "DeepEval"), ("langfuse", "Langfuse")]),
    ("Apps and infra", [("fastapi", "FastAPI"), ("nextjs", "Next.js"), ("react", "React"), ("tailwindcss", "Tailwind CSS"),
                        ("threejs", "three.js"), ("postgres", "PostgreSQL"), ("docker", "Docker"),
                        ("github-actions", "GitHub Actions"), ("vercel", "Vercel")]),
    ("Engineering", [("pytest", "pytest"), ("ruff", "Ruff"), ("mypy", "mypy"), ("uv", "uv"), ("precommit", "pre-commit")]),
]


def tools():
    W, P, LX = 1200, 56, 56
    CHH, GAP, ROWGAP, F = 46, 10, 12, 19
    CX = LX + math.ceil(max(width(cat, "sans", 600, F) for cat, _ in TOOLS)) + 48   # chips start 48 px after the longest label
    names = ", ".join(w for _, items in TOOLS for _, w in items)
    rows, y = [], 40
    for cat, items in TOOLS:
        x, line_y, placed = CX, y, []
        for ic, word in items:
            cw = width(word, "sans", 500, F) + (16 + 24 + 10 + 18 if ic else 36)
            if x + cw > W - P and x > CX:
                x, line_y = CX, line_y + CHH + ROWGAP
            placed.append((x, line_y, cw, ic, word))
            x += cw + GAP
        rows.append((cat, y, placed))
        y = line_y + CHH + 40
    H = y - 40 + 40
    d = Doc("tl", W, H, "Tools: " + names + ".")
    panel(d)
    for k, (cat, ry, placed) in enumerate(rows):
        if k:
            d.raw(f'<line x1="{P}" y1="{ry-20}" x2="{W-P}" y2="{ry-20}" stroke="{{stroke}}"/>')
        d.text(LX, ry + CHH / 2 + 6.5, cat, "sans", 600, F, "ink")
        for x, yy, cw, ic, word in placed:
            pill(d, x, yy, cw, CHH)
            if ic:
                d.icon(ic, x + 16, yy + 11, 24)
                d.text(x + 50, yy + CHH / 2 + 6.5, word, "sans", 500, F, "body")
            else:
                d.text(x + 18, yy + CHH / 2 + 6.5, word, "sans", 500, F, "body")
    return d


# ---------------------------------------------------------------- activity
LANG_COLOURS = {"Jupyter Notebook": "#DA5B0B", "Python": "#3572A5", "TypeScript": "#3178C6"}


def fetch_stats():
    q = ('query($u:String!){user(login:$u){repositories(ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC,first:100){totalCount '
         'nodes{languages(first:10,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}} '
         'contributionsCollection{totalCommitContributions contributionCalendar{totalContributions '
         'weeks{contributionDays{contributionCount date}}}}}}')
    raw = subprocess.run(["gh", "api", "graphql", "-f", f"query={q}", "-f", f"u={USER}"],
                         check=True, capture_output=True, text=True).stdout
    u = json.loads(raw)["data"]["user"]
    langs = {}
    for n in u["repositories"]["nodes"]:
        for e in n["languages"]["edges"]:
            langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
    cal = u["contributionsCollection"]["contributionCalendar"]
    days = [dd for w in cal["weeks"] for dd in w["contributionDays"]]
    stats = dict(repos=u["repositories"]["totalCount"], total=cal["totalContributions"],
                 commits=u["contributionsCollection"]["totalCommitContributions"], languages=langs,
                 days=[[dd["date"], dd["contributionCount"]] for dd in days])
    with open(STATS, "w") as f:
        json.dump(stats, f, indent=1)
        f.write("\n")


def activity():
    s = json.load(open(STATS))
    W, H, P = 1200, 400, 56
    days = s["days"][-364:]
    weeks = [days[i:i + 7] for i in range(0, 364, 7)]
    counts = [sum(c for _, c in w) for w in weeks]
    d = Doc("ac", W, H, f"GitHub activity over the last 12 months: {s['total']} contributions, {s['commits']} commits, "
                        f"{s['repos']} public repositories, contributions per week, and the language mix.")
    panel(d)
    d.text(P, 76, "Last 12 months", "sans", 500, 19, "muted")
    d.text(P - 4, 156, f"{s['total']:,}", "sans", 600, 78, "ink", -2.6)
    d.text(P, 192, "contributions", "sans", 400, 21, "muted")
    x = P
    for num, word in [(f"{s['commits']:,}", "commits"), (str(s["repos"]), "public repos")]:
        d.text(x, 246, num, "sans", 600, 30, "ink", -0.6)
        x += width(num, "sans", 600, 30, -0.6) + 10
        d.text(x, 246, word, "sans", 400, 19, "muted")
        x += width(word, "sans", 400, 19) + 32
    # contributions per week
    bx0, bx1, base, top = 420, W - 56, 236, 66
    step = (bx1 - bx0) / len(counts)
    bw = step * 0.62
    peak = max(counts) or 1
    pk = counts.index(max(counts))
    d.raw(f'<line x1="{bx0}" y1="{base+0.5}" x2="{bx1}" y2="{base+0.5}" stroke="{{stroke}}"/>')
    for i, c in enumerate(counts):
        x = bx0 + i * step + (step - bw) / 2
        h = 3 if c == 0 else max(5, (base - top) * c / peak)
        colour = "accent" if i == pk else "bar"
        d.raw(f'<rect x="{x:.1f}" y="{base-h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="{min(3, bw/2):.1f}" fill="{{{colour}}}"/>')
    px = bx0 + pk * step + step / 2
    d.text(px, top - 14, f"{max(counts)} in one week", "sans", 500, 18, "body", anchor="middle" if bx0 + 90 < px < bx1 - 90 else "end")
    seen = set()
    for i, w in enumerate(weeks):
        for date, _ in w:
            dt = datetime.date.fromisoformat(date)
            if dt.day == 1 and (dt.year, dt.month) not in seen:
                seen.add((dt.year, dt.month))
                if i * step > 10 and bx1 - (bx0 + i * step) > 24:
                    d.text(bx0 + i * step + step / 2, base + 32, dt.strftime("%b"), "sans", 400, 18, "muted", anchor="middle")
    # language mix
    langs = sorted(s["languages"].items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in langs)
    top3 = [(k, v / total) for k, v in langs[:3]]
    top3.append(("Other", 1 - sum(f for _, f in top3)))
    by, bwid, g = 300, W - 2 * P, 3
    x = P
    for k, (name, f) in enumerate(top3):
        seg = bwid * f - (g if k < len(top3) - 1 else 0)
        colour = LANG_COLOURS.get(name)
        fill = f'fill="{colour}"' if colour else 'fill="{bar}"'
        d.raw(f'<rect x="{x:.1f}" y="{by}" width="{max(seg, 2):.1f}" height="10" rx="3" {fill}/>')
        x += bwid * f
    x = P
    for name, f in top3:
        colour = LANG_COLOURS.get(name)
        fill = f'fill="{colour}"' if colour else 'fill="{bar}"'
        d.raw(f'<circle cx="{x+6}" cy="{by+45}" r="6" {fill}/>')
        d.text(x + 20, by + 51.5, name, "sans", 500, 19, "body")
        pct = f"{f*100:.0f}%" if f >= 0.01 else "<1%"
        nx = x + 20 + width(name, "sans", 500, 19) + 8
        d.text(nx, by + 51.5, pct, "sans", 400, 19, "muted")
        x = nx + width(pct, "sans", 400, 19) + 36
    return d


def main():
    if "--refresh" in sys.argv:
        fetch_stats()
    os.makedirs(OUT, exist_ok=True)
    docs = {"header": header(), **buttons(), **cards(), "tools": tools(), "activity": activity()}
    for name, d in docs.items():
        for theme in THEMES:
            p = os.path.join(OUT, f"{name}-{theme}.svg")
            with open(p, "w") as f:
                f.write(d.render(theme))
            print(f"{os.path.relpath(p)}  {os.path.getsize(p)//1024} KB")


if __name__ == "__main__":
    main()

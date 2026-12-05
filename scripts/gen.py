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
                 accent="#F5A524", head="#FFE8C2", accent_ink="#1A1206", glow_op="0.11", band_op="0.16",
                 core="#E6EDF3", core_ink="#0D1117", ok="#3FB950", ok_ink="#0D1117", miss="#7D8590",
                 btn="#E6EDF3", btn_ink="#0D1117", btn2="#151B23", btn2_stroke="#30363D", bar="#323C48"),
    "light": dict(panel="#F6F8FA", stroke="#D8DEE4", inset="#FFFFFF", inset_stroke="#DDE3E9", dot="#E1E6EB",
                  tile="#FFFFFF", line="#C9D1D9", ink="#1F2328", body="#30363D", muted="#59636E",
                  accent="#B45309", head="#7C3A04", accent_ink="#FFFFFF", glow_op="0.07", band_op="0.13",
                  core="#1F2328", core_ink="#FFFFFF", ok="#1A7F37", ok_ink="#FFFFFF", miss="#8C959F",
                  btn="#1F2328", btn_ink="#FFFFFF", btn2="#FFFFFF", btn2_stroke="#D1D9E0", bar="#D0D7DE"),
}

FACES = {("sans", 400): "Geist-400", ("sans", 500): "Geist-500", ("sans", 600): "Geist-600",
         ("mono", 400): "GeistMono-400", ("mono", 500): "GeistMono-500"}
_fonts = {k: TTFont(os.path.join(FONTS, v + ".ttf")) for k, v in FACES.items()}

EASE_IO = "cubic-bezier(0.65,0,0.35,1)"   # travel along a line
EASE_OUT = "cubic-bezier(0.23,1,0.32,1)"  # a node lighting up, then fading
RUNS = 3                                   # loops play a few times on load, then rest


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
BASE_CSS = f"""
text{{font-kerning:normal;}}
.cm,.fl{{opacity:0;}}
.rg{{opacity:0;transform-box:fill-box;transform-origin:center;}}
@media (prefers-reduced-motion: reduce){{.cm,.fl,.rg{{animation:none!important;opacity:0!important;}}}}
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
        return f"animation:{name} {cycle}s linear {RUNS}"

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


def dots(d, x, y, w, h, step=22, r=1.2, fade=False, rx=0):
    pid = d.uid("p")
    d.defs.append(f'<pattern id="{pid}" width="{step}" height="{step}" patternUnits="userSpaceOnUse" x="{x}" y="{y}">'
                  f'<circle cx="{step/2}" cy="{step/2}" r="{r}" fill="{{dot}}"/></pattern>')
    mask = ""
    if fade:
        gid, mid = d.uid("g"), d.uid("m")
        d.defs.append(f'<radialGradient id="{gid}" cx="0.55" cy="0.5" r="0.6"><stop offset="0.35" stop-color="#fff"/>'
                      f'<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'
                      f'<mask id="{mid}"><rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#{gid})"/></mask>')
        mask = f' mask="url(#{mid})"'
    d.raw(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="url(#{pid})"{mask}/>')


def inset(d, x, y, w, h):
    d.raw(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{{inset}}" stroke="{{inset_stroke}}"/>')
    dots(d, x + 1, y + 1, w - 2, h - 2, step=20, r=1, rx=15)


def hcurve(x1, y1, x2, y2):
    mx = (x1 + x2) / 2
    return f"M{x1:.1f} {y1:.1f} C{mx:.1f} {y1:.1f} {mx:.1f} {y2:.1f} {x2:.1f} {y2:.1f}"


def wire(d, path, colour="line", w=1.6):
    d.raw(f'<path d="{path}" fill="none" stroke="{{{colour}}}" stroke-width="{w}" stroke-linecap="round"/>')


def comet(d, path, t0, dur, cycle, tail=18):
    """A light running along path: a soft tail, a bright core and a head, all ending at the same point."""
    blur = f"{d.key}-blur"
    if not any(blur in x for x in d.defs):
        d.defs.append(f'<filter id="{blur}" x="-20%" y="-20%" width="140%" height="140%">'
                      f'<feGaussianBlur stdDeviation="2.4"/></filter>')
    for dash, colour, sw, extra in [(tail, "accent", 7, f' filter="url(#{blur})" stroke-opacity="0.45"'),
                                    (tail, "accent", 2.2, ' stroke-opacity="0.55"'),
                                    (tail * 0.45, "accent", 2.6, ""),
                                    (2.2, "head", 3, "")]:
        o0, o1 = dash, -100 - tail + dash
        anim = d.keyframes([(0, f"stroke-dashoffset:{o0:.1f};opacity:0", None),
                            (t0 - 0.01, f"stroke-dashoffset:{o0:.1f};opacity:0", None),
                            (t0, f"stroke-dashoffset:{o0:.1f};opacity:1", EASE_IO),
                            (t0 + dur, f"stroke-dashoffset:{o1:.1f};opacity:1", None),
                            (t0 + dur + 0.01, f"stroke-dashoffset:{o1:.1f};opacity:0", None),
                            (cycle, f"stroke-dashoffset:{o1:.1f};opacity:0", None)], cycle)
        d.raw(f'<path d="{path}" pathLength="100" fill="none" stroke="{{{colour}}}" stroke-width="{sw}" stroke-linecap="round" '
              f'stroke-dasharray="{dash:.1f} 400" class="cm"{extra} style="{anim}"/>')


def flash(d, shape, t, cycle, hold=0.9):
    """An accent outline that lights when a pulse arrives, then fades."""
    anim = d.keyframes([(0, "opacity:0", None), (t - 0.01, "opacity:0", None), (t, "opacity:1", EASE_OUT),
                        (t + hold, "opacity:0", None), (cycle, "opacity:0", None)], cycle)
    d.raw(shape.replace("/>", f' class="fl" style="{anim}"/>', 1))


def pill(d, x, y, w, h, fill="tile", stroke="line"):
    d.raw(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="{h/2}" fill="{{{fill}}}" stroke="{{{stroke}}}" stroke-width="1.2"/>')


def outline(x, y, w, h, r):
    return (f'<rect x="{x-3:.1f}" y="{y-3:.1f}" width="{w+6:.1f}" height="{h+6:.1f}" rx="{r+3}" fill="none" '
            f'stroke="{{accent}}" stroke-width="2"/>')


def mark(d, kind, cx, cy, r=11):
    """Status glyph: ok (filled check), part (half disc), miss (cross)."""
    if kind == "ok":
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="{{ok}}"/>'
              f'<path d="M{cx-4.6:.1f} {cy+0.2:.1f} l3.2 3.2 l6 -6.4" fill="none" stroke="{{ok_ink}}" stroke-width="2.2" '
              f'stroke-linecap="round" stroke-linejoin="round"/>')
    elif kind == "part":
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r-1}" fill="none" stroke="{{accent}}" stroke-width="2"/>'
              f'<path d="M{cx} {cy-r+4} A{r-4} {r-4} 0 0 1 {cx} {cy+r-4} Z" fill="{{accent}}"/>')
    else:
        d.raw(f'<circle cx="{cx}" cy="{cy}" r="{r-1}" fill="none" stroke="{{miss}}" stroke-width="1.8"/>'
              f'<path d="M{cx-3.6:.1f} {cy-3.6:.1f} l7.2 7.2 M{cx+3.6:.1f} {cy-3.6:.1f} l-7.2 7.2" stroke="{{miss}}" '
              f'stroke-width="1.8" stroke-linecap="round"/>')


def para(d, x, y, text, size, maxw, fill="body", lh=1.45, wt=400, max_lines=None):
    lines = balance(text, "sans", wt, size, maxw)
    if max_lines and len(lines) > max_lines:
        raise SystemExit(f"{d.key}: text needs {len(lines)} lines, at most {max_lines} allowed: {text!r}")
    for i, ln in enumerate(lines):
        d.text(x, y + i * size * lh, ln, "sans", wt, size, fill)
    return len(lines)


# ---------------------------------------------------------------- header
def header():
    W, H = 1200, 360
    d = Doc("hd", W, H, "Ansul Suryawanshi. Applied AI / ML engineer. I build retrieval systems and measure whether they work. "
                        "Open to Applied AI / ML roles.")
    panel(d)
    glow(d, 1000, 30, 560, 330)
    dots(d, 640, 1, 559, H - 2, step=24, r=1.2, fade=True)
    P = 72
    # availability pill, its dot breathing a few times on load
    label = "Open to Applied AI / ML roles"
    pw = width(label, "sans", 500, 19) + 58
    pill(d, P, 60, pw, 42, fill="panel", stroke="stroke")
    ring = d.keyframes([(0, "opacity:0.55;transform:scale(1)", EASE_OUT), (1.6, "opacity:0;transform:scale(2.6)", None),
                        (2.4, "opacity:0;transform:scale(2.6)", None)], 2.4)
    d.raw(f'<circle cx="{P+22}" cy="81" r="5" fill="{{ok}}" class="rg" style="{ring}"/>')
    d.raw(f'<circle cx="{P+22}" cy="81" r="5" fill="{{ok}}"/>')
    d.text(P + 38, 87.5, label, "sans", 500, 19, "body")
    d.text(P - 4, 196, "Ansul Suryawanshi", "sans", 600, 78, "ink", -2.8)
    d.text(P, 248, "Applied AI / ML engineer", "sans", 500, 30, "ink", -0.5)
    d.text(P, 294, "I build retrieval systems and measure whether they work.", "sans", 400, 24, "body", -0.1)

    # motif: a query fans out into a corpus and three documents come back ranked
    cycle = 4.8
    qx, qy = 780, 180
    tw, th, cs, rs = 52, 36, 70, 54
    gx, gy = 1124 - 3 * cs - tw + 26, qy - (4 * rs + th) / 2
    docs = [(gx + c * cs, gy + r * rs) for r in range(5) for c in range(4)]
    hits = {1: 1, 6: 2, 13: 3}  # index into docs -> rank
    paths = {}
    for i, (x, y) in enumerate(docs):
        if i in hits:
            paths[i] = f"M{qx+24} {qy} C{qx+90} {qy} {x-70} {y+th/2} {x-1} {y+th/2}"
            wire(d, paths[i], "line", 1.5)
    for i, (x, y) in enumerate(docs):
        if i in hits:
            d.raw(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="9" fill="{{accent}}"/>')
            d.text(x + tw / 2, y + 24.5, str(hits[i]), "sans", 600, 18, "accent_ink", anchor="middle")
        else:
            d.raw(f'<rect x="{x}" y="{y}" width="{tw}" height="{th}" rx="9" fill="{{tile}}" stroke="{{line}}" stroke-width="1.2"/>'
                  f'<path d="M{x+12} {y+14} h28 M{x+12} {y+22} h18" stroke="{{line}}" stroke-width="2.4" stroke-linecap="round"/>')
    for i, rank in hits.items():
        x, y = docs[i]
        t0 = 0.35 + (rank - 1) * 0.3
        comet(d, paths[i], t0, 1.05, cycle)
        flash(d, outline(x, y, tw, th, 9), t0 + 1.0, cycle)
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
CW, CH, CP = 1200, 404, 56
IX, IY, IW, IH = 612, 24, 564, 356     # the diagram's inset panel
RELAY = 12.0                            # the four cards take turns: each owns 3 s of a 12 s cycle


def diagram_daedalus(d, t):
    """Sources in, each answer graded claim by claim, every key point marked."""
    cy = IY + IH / 2
    ys = [cy - 100, cy, cy + 100]
    srcs = ["PDF", "Notebook", "arXiv"]          # the README's "PDFs, Jupyter notebooks and arXiv papers"
    sw = max(width(s, "sans", 500, 19) for s in srcs) + 40
    sx = IX + 32
    outs = [("ok", "Covered"), ("part", "Partly covered"), ("miss", "Missing")]
    ow = max(width(o[1], "sans", 500, 19) for o in outs) + 62
    ox = IX + IW - 32 - ow
    core = ["Grade", "claims"]                    # two lines, so the source labels fit at full size
    kw, kh = max(width(c, "sans", 600, 20) for c in core) + 48, 84
    kx = (sx + sw + ox) / 2 - kw / 2
    for y in ys:
        wire(d, hcurve(sx + sw, y, kx, cy))
        wire(d, hcurve(kx + kw, cy, ox, y))
    for y, label in zip(ys, srcs):
        pill(d, sx, y - 24, sw, 48)
        d.text(sx + sw / 2, y + 6.5, label, "sans", 500, 19, "body", anchor="middle")
    d.raw(f'<rect x="{kx:.1f}" y="{cy-kh/2}" width="{kw:.1f}" height="{kh}" rx="18" fill="{{core}}"/>')
    d.text(kx + kw / 2, cy - 5, core[0], "sans", 600, 20, "core_ink", anchor="middle")
    d.text(kx + kw / 2, cy + 19, core[1], "sans", 600, 20, "core_ink", anchor="middle")
    for y, (kind, label) in zip(ys, outs):
        pill(d, ox, y - 24, ow, 48)
        mark(d, kind, ox + 24, y)
        d.text(ox + 44, y + 6.5, label, "sans", 500, 19, "body")
    for i, y in enumerate(ys):
        comet(d, hcurve(sx + sw, y, kx, cy), t + 0.1 + i * 0.12, 0.85, RELAY, tail=24)
    flash(d, outline(kx, cy - kh / 2, kw, kh, 18), t + 1.0, RELAY)
    for i, y in enumerate(ys):
        a = t + 1.05 + i * 0.28
        comet(d, hcurve(kx + kw, cy, ox, y), a, 0.8, RELAY, tail=24)
        flash(d, outline(ox, y - 24, ow, 48, 24), a + 0.78, RELAY)


def diagram_tk(d, t):
    """Three landmark cases through hybrid search; each one's patent comes back first."""
    cy = IY + IH / 2
    ys = [cy - 100, cy, cy + 100]
    cases = ["Turmeric", "Neem", "Basmati"]
    lw = max(width(c, "sans", 500, 19) for c in cases) + 56
    lx = IX + 32
    res = "Ranked first"
    rw = width(res, "sans", 500, 19) + 78
    rx = IX + IW - 32 - rw
    core = "Hybrid search"
    kw = width(core, "sans", 600, 20) + 48
    kx = (lx + lw + rx) / 2 - kw / 2
    for y in ys:
        wire(d, hcurve(lx + lw, y, kx, cy))
        wire(d, hcurve(kx + kw, cy, rx, y))
    for y, c in zip(ys, cases):
        pill(d, lx, y - 24, lw, 48)
        d.raw(f'<circle cx="{lx+24}" cy="{y}" r="5" fill="{{ok}}"/>')
        d.text(lx + 40, y + 6.5, c, "sans", 500, 19, "body")
    d.raw(f'<rect x="{kx:.1f}" y="{cy-32}" width="{kw:.1f}" height="64" rx="16" fill="{{core}}"/>')
    d.text(kx + kw / 2, cy + 7, core, "sans", 600, 20, "core_ink", anchor="middle")
    for y in ys:
        pill(d, rx, y - 24, rw, 48)
        d.raw(f'<rect x="{rx+8}" y="{y-16}" width="44" height="32" rx="16" fill="{{accent}}"/>')
        d.text(rx + 30, y + 6, "#1", "sans", 600, 17, "accent_ink", anchor="middle")
        d.text(rx + 64, y + 6.5, res, "sans", 500, 19, "body")
    for i, y in enumerate(ys):
        a = t + 0.1 + i * 0.3
        comet(d, hcurve(lx + lw, y, kx, cy), a, 0.8, RELAY, tail=24)
        comet(d, hcurve(kx + kw, cy, rx, y), a + 0.85, 0.8, RELAY, tail=24)
        flash(d, outline(rx, y - 24, rw, 48, 24), a + 1.62, RELAY)
    flash(d, outline(kx, cy - 32, kw, 64, 16), t + 0.9, RELAY, hold=1.2)


def sun_elevation(lat, hour, decl=0.0):
    la, de, ha = math.radians(lat), math.radians(decl), math.radians((hour - 12) * 15)
    return math.degrees(math.asin(math.sin(la) * math.sin(de) + math.cos(la) * math.cos(de) * math.cos(ha)))


def diagram_wayfinders(d, t):
    """The Sun's height over one equinox day: Arizona crosses the lunar band, the High Arctic stays in it."""
    x0, x1 = IX + 76, IX + IW - 56          # room for the centred "24:00" inside the inset
    y0, y1 = IY + 74, IY + IH - 60
    lo, hi = -14.0, 26.0
    X = lambda h: x0 + (x1 - x0) * h / 24
    Y = lambda e: y1 - (y1 - y0) * (e - lo) / (hi - lo)
    cid = d.uid("c")
    d.defs.append(f'<clipPath id="{cid}"><rect x="{x0-4}" y="{y0}" width="{x1-x0+8}" height="{y1-y0}"/></clipPath>')
    band = 6.9
    d.raw(f'<rect x="{x0}" y="{Y(band):.1f}" width="{x1-x0}" height="{Y(0)-Y(band):.1f}" fill="{{accent}}" fill-opacity="{{band_op}}"/>')
    d.raw(f'<line x1="{x0}" y1="{Y(0):.1f}" x2="{x1}" y2="{Y(0):.1f}" stroke="{{muted}}" stroke-width="1.2" stroke-dasharray="2 5"/>')
    d.text(x0 - 12, Y(0) + 6, "0°", "sans", 500, 18, "muted", anchor="end")
    d.text(x0 - 12, Y(band) + 2, "6.9°", "sans", 500, 18, "muted", anchor="end")
    for h, lab in [(0, "00:00"), (6, "06:00"), (12, "12:00"), (18, "18:00"), (24, "24:00")]:
        d.text(X(h), y1 + 34, lab, "sans", 400, 18, "muted", anchor="middle")
        d.raw(f'<line x1="{X(h):.1f}" y1="{y1}" x2="{X(h):.1f}" y2="{y1+8}" stroke="{{line}}" stroke-width="1.2"/>')
    # legend
    lx, ly = IX + 32, IY + 42
    d.raw(f'<rect x="{lx}" y="{ly-14}" width="20" height="14" rx="3" fill="{{accent}}" fill-opacity="{{band_op}}" stroke="{{accent}}" stroke-width="1"/>')
    d.text(lx + 30, ly, "Sun as low as at Mons Mouton", "sans", 500, 18, "body")

    def curve(lat, a=0.0, b=24.0, step=0.05):
        n = int(round((b - a) / step))
        pts = [(X(a + i * step), Y(sun_elevation(lat, a + i * step))) for i in range(n + 1)]
        return "M" + " L".join(f"{p:.1f} {q:.1f}" for p, q in pts)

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

    AZ, ARC = 35.7, 79.0
    d.raw(f'<g clip-path="url(#{cid})">')
    d.raw(f'<path d="{curve(AZ)}" fill="none" stroke="{{muted}}" stroke-width="2" stroke-opacity="0.8"/>')
    d.raw(f'<path d="{curve(ARC)}" fill="none" stroke="{{ink}}" stroke-width="2.2"/>')
    for lat in (AZ, ARC):
        for a, b in in_band(lat):
            d.raw(f'<path d="{curve(lat, a, b, 0.02)}" fill="none" stroke="{{accent}}" stroke-width="4.5" stroke-linecap="round"/>')
    d.raw("</g>")
    # labels in the clear space the curves leave: Arizona left of its rising flank, the High Arctic over its
    # noon peak and between Arizona's two flanks. Each line keeps a 14 px gap from the nearest Arizona flank.
    def az_hour(y):
        """Morning hour at which Arizona's curve passes height y."""
        e = lo + (y1 - y) / (y1 - y0) * (hi - lo)
        c = math.sin(math.radians(e)) / math.cos(math.radians(AZ))
        return 12 - math.degrees(math.acos(c)) / 15

    for i, (s, fill) in enumerate([("Arizona", "body"), ("43 min at most", "muted")]):
        by = y0 + 22 + i * 22
        d.text(X(az_hour(by)) - 14, by, s, "sans", 500, 18, fill, anchor="end")
    peak = Y(sun_elevation(ARC, 12))
    for i, (s, fill) in enumerate([("High Arctic", "ink"), ("hours a day", "muted")]):
        by = peak - 40 + i * 22
        if X(12) - width(s, "sans", 500, 18) / 2 < X(az_hour(by)) + 14:
            raise SystemExit(f"wayfinders: label {s!r} touches the Arizona curve")
        d.text(X(12), by, s, "sans", 500, 18, fill, anchor="middle")
    for i, (a, b) in enumerate(in_band(ARC)):
        comet(d, curve(ARC, a, b, 0.02), t + 0.15 + i * 1.2, 1.1, RELAY, tail=30)


def diagram_vesper(d, t):
    """A light curve with two transits: found events give the period; stars with none get the full search."""
    x0, x1 = IX + 32, IX + IW - 32
    base, depth = IY + 70, 40
    dips = [IX + 168, IX + 402]
    jit = [0.0, 2.2, -1.6, 1.1, -2.4, 0.7, 1.9, -0.9, -1.8, 2.6, -0.3, 1.4, -2.1, 0.4, 2.0, -1.2]
    pts = []
    for k, x in enumerate(range(x0, x1 + 1, 7)):
        dip = 0.0
        for c in dips:
            u = abs(x - c)
            dip = max(dip, depth if u <= 10 else (depth * (1 - (u - 10) / 8) if u < 18 else 0))
        pts.append((x, base + dip + jit[k % len(jit)]))
    for x, y in pts:
        d.raw(f'<circle cx="{x}" cy="{y:.1f}" r="2.1" fill="{{muted}}" fill-opacity="0.75"/>')
    model = "M" + " L".join(f"{x:.1f} {base + max([depth if abs(x-c) <= 10 else (depth*(1-(abs(x-c)-10)/8) if abs(x-c) < 18 else 0) for c in dips]):.1f}"
                            for x in range(x0, x1 + 1, 2))
    d.raw(f'<path d="{model}" fill="none" stroke="{{ink}}" stroke-width="1.6" stroke-opacity="0.55"/>')
    for c in dips:
        d.raw(f'<rect x="{c-22}" y="{base-16}" width="44" height="{depth+32}" rx="10" fill="{{accent}}" fill-opacity="{{band_op}}" stroke="{{accent}}" stroke-width="1.4"/>')
    by = base + depth + 44
    d.raw(f'<path d="M{dips[0]} {by-8} v8 H{dips[1]} v-8" fill="none" stroke="{{muted}}" stroke-width="1.4" stroke-linejoin="round"/>')
    d.text((dips[0] + dips[1]) / 2, by + 26, "Period from the spacing", "sans", 500, 18, "body", anchor="middle")
    # routing: evidence first, the full search only where none is found
    rows = [("Transits found", "Period confirmed", True), ("None found", "Full TLS search", False)]
    aw = max(width(r[0], "sans", 500, 18) for r in rows) + 56
    bw = max(width(r[1], "sans", 500, 18) for r in rows) + 40
    gap = 64
    rx0 = (IX + IX + IW) / 2 - (aw + gap + bw) / 2
    ys = [IY + IH - 104, IY + IH - 46]
    for y, (a, b, hit) in zip(ys, rows):
        pill(d, rx0, y - 21, aw, 42)
        d.raw(f'<circle cx="{rx0+22}" cy="{y}" r="5" fill="{{{"accent" if hit else "miss"}}}"/>')
        d.text(rx0 + 38, y + 6, a, "sans", 500, 18, "body")
        wire(d, f"M{rx0+aw} {y} H{rx0+aw+gap}")
        d.raw(f'<path d="M{rx0+aw+gap-7} {y-5} l6 5 l-6 5" fill="none" stroke="{{line}}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>')
        if hit:
            pill(d, rx0 + aw + gap, y - 21, bw, 42, fill="core", stroke="core")
            d.text(rx0 + aw + gap + bw / 2, y + 6, b, "sans", 600, 18, "core_ink", anchor="middle")
        else:
            pill(d, rx0 + aw + gap, y - 21, bw, 42)
            d.text(rx0 + aw + gap + bw / 2, y + 6, b, "sans", 500, 18, "muted", anchor="middle")
    scan = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
    comet(d, scan, t + 0.1, 1.7, RELAY, tail=12)
    for c in dips:
        flash(d, outline(c - 22, base - 16, 44, depth + 32, 10), t + 0.1 + 1.7 * (c - x0) / (x1 - x0), RELAY)
    comet(d, f"M{rx0+aw} {ys[0]} H{rx0+aw+gap}", t + 1.85, 0.5, RELAY, tail=40)
    flash(d, outline(rx0 + aw + gap, ys[0] - 21, bw, 42, 21), t + 2.3, RELAY)


def card(key, slot, label, status, title, pitch, number, metric, stack, diagram):
    d = Doc(key, CW, CH, label)
    panel(d)
    d.raw(f'<circle cx="{CP+5}" cy="69.5" r="5" fill="{{{status[1]}}}"/>')
    d.text(CP + 20, 76, status[0], "sans", 500, 19, "muted")
    d.text(CP - 2, 134, title, "sans", 600, 46, "ink", -1.3)
    para(d, CP, 182, pitch, 23, IX - CP - 32, lh=1.45, max_lines=2)
    nw = width(number, "sans", 600, 58, -1.8)
    d.text(CP - 2, 290, number, "sans", 600, 58, "ink", -1.8)
    lx = CP + nw + 20
    lines = balance(metric, "sans", 400, 19, IX - 48 - lx)
    if len(lines) > 2:
        raise SystemExit(f"{key}: metric needs {len(lines)} lines: {metric!r}")
    for i, ln in enumerate(lines):
        d.text(lx, (272 if len(lines) > 1 else 284) + i * 26, ln, "sans", 400, 19, "muted")
    x = CP
    for name, word in stack:
        d.icon(name, x, 330, 24)
        d.text(x + 34, 349, word, "sans", 500, 19, "body")
        x += 34 + width(word, "sans", 500, 19) + 28
    inset(d, IX, IY, IW, IH)
    diagram(d, 0.4 + slot * RELAY / 4)
    return d


def cards():
    return {
        "daedalus": card(
            "dd", 0, "Daedalus, live demo. Turns your own study material into AI/ML interview questions and grades each answer claim "
                     "by claim against its sources. Spearman 0.95 and Cohen's kappa 0.82 against hand grading on 75 answers.",
            ("Live demo", "ok"), "Daedalus",
            "Turns study material into AI/ML interview questions and grades answers claim by claim.",
            "0.95", "Spearman vs hand grading on 75 answers (kappa 0.82)",
            [("fastapi", "FastAPI"), ("pydantic-icon", "Pydantic AI"), ("postgres", "pgvector"), ("nextjs", "Next.js")],
            diagram_daedalus),
        "tk-shield": card(
            "tk", 1, "TK-Shield, shipped. Matches documented traditional knowledge against patent claims to catch bio-piracy and "
                     "drafts a cited opposition. Ranked the right patent first in all three landmark cases, out of 16,292 US patents.",
            ("Shipped", "miss"), "TK-Shield",
            "Finds patents that claim documented traditional knowledge and drafts a cited opposition.",
            "3 / 3", "landmark cases ranked first among 16,292 US patents",
            [("fastapi", "FastAPI"), ("chroma", "ChromaDB"), ("ollama", "Ollama")],
            diagram_tk),
        "wayfinders": card(
            "wf", 2, "Wayfinders Frontier, NASA Space Apps Challenge 2026, team lead, live. Finds where and when on Earth the Sun "
                     "sits as low as at the lunar South Pole, for Artemis field tests. Ranks 14 Earth sites from ten years of "
                     "hourly NASA data.",
            ("NASA Space Apps 2026 · team lead", "ok"), "Wayfinders Frontier",
            "Finds where on Earth the Sun sits as low as at the lunar South Pole, for Artemis field tests.",
            "14", "Earth sites ranked by usable test days, from 10 years of hourly NASA data",
            [("python", "Python"), ("nextjs", "Next.js"), ("threejs", "three.js")],
            diagram_wayfinders),
        "vesper": card(
            "vp", 3, "VESPER, research. Exoplanet search on TESS light curves that finds single transits first and runs the full "
                     "period search only where it finds none. Recall within 0.48 percentage points of a full TLS search on "
                     "15,000 sealed injections.",
            ("Research", "accent"), "VESPER",
            "Exoplanet search that finds single transits first and runs the full search only where it must.",
            "0.48 pp", "recall gap to a full TLS search on 15,000 sealed injections",
            [("python", "Python"), ("numpy", "NumPy"), ("pytest", "pytest")],
            diagram_vesper),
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

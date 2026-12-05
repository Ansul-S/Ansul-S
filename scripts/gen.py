"""Build the profile README images: header, project cards and activity card.

Each image is written twice, as NAME-dark.svg and NAME-light.svg, so the README can
switch between them with <picture> and follow the viewer's GitHub theme. Fonts are
subset and embedded, so the images render the same everywhere.

Usage:
    python scripts/gen.py            # write to assets/
    python scripts/gen.py --refresh  # also refresh scripts/stats.json from the GitHub API (needs `gh`)
"""
import base64, io, json, os, subprocess, sys

# Fixed font timestamp so rebuilding unchanged inputs gives byte-identical SVGs.
os.environ.setdefault("SOURCE_DATE_EPOCH", "1767225600")
from fontTools.ttLib import TTFont
from fontTools import subset

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
STATS = os.path.join(HERE, "stats.json")
OUT = os.path.join(os.path.dirname(HERE), "assets")
USER = "Ansul-S"

THEMES = {
    "dark": dict(panel="#0F141A", stroke="#232A33", ink="#E6EDF3", muted="#9AA3AD", faint="#6A737D",
                 line="#2A313B", accent="#8C9EFF", accent_ink="#0F141A", ok="#3FB950", glow="#8C9EFF",
                 glow_op="0.16", cell0="#161C24", grid="#1A2028"),
    "light": dict(panel="#F7F8FA", stroke="#DDE1E6", ink="#1F2328", muted="#59636E", faint="#8A939D",
                  line="#D5DAE0", accent="#4F5FD8", accent_ink="#FFFFFF", ok="#1A7F37", glow="#4F5FD8",
                  glow_op="0.10", cell0="#ECEFF3", grid="#E6E9ED"),
}

FACES = {("sans", 400): "Geist-400", ("sans", 500): "Geist-500", ("sans", 600): "Geist-600",
         ("mono", 400): "GeistMono-400", ("mono", 500): "GeistMono-500"}
_fonts = {k: TTFont(os.path.join(FONTS, v + ".ttf")) for k, v in FACES.items()}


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


BASE_CSS = f"""
text{{font-kerning:normal;}}
.flow{{stroke-dasharray:8 92;animation:flow 2.8s cubic-bezier(0.65,0,0.35,1) infinite;}}
@keyframes flow{{0%{{stroke-dashoffset:8;opacity:0;}}10%{{opacity:1;}}75%{{stroke-dashoffset:-92;opacity:1;}}85%,100%{{stroke-dashoffset:-92;opacity:0;}}}}
@media (prefers-reduced-motion: reduce){{.flow{{animation:none;opacity:0;}}}}
"""


class Doc:
    """An SVG built from parts with {colour} placeholders, rendered once per theme."""

    def __init__(self, key, w, h, label):
        self.key, self.w, self.h, self.label = key, w, h, label
        self.parts, self.defs, self.used = [], [], {}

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
            return s
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-label="{esc(self.label)}">\n<title>{esc(self.label)}</title>\n'
                f'<style>{self.faces()}{BASE_CSS}</style>\n<defs>{fill("".join(self.defs))}</defs>\n'
                + fill("\n".join(self.parts)) + "\n</svg>\n")


def panel(d, r=18):
    d.raw(f'<rect x="0.5" y="0.5" width="{d.w-1}" height="{d.h-1}" rx="{r}" fill="{{panel}}" stroke="{{stroke}}"/>')


def glow(d, cx, cy, rx, ry):
    gid = f"{d.key}-glow"
    d.defs.append(f'<radialGradient id="{gid}"><stop offset="0" stop-color="{{glow}}" stop-opacity="{{glow_op}}"/>'
                  f'<stop offset="1" stop-color="{{glow}}" stop-opacity="0"/></radialGradient>'
                  f'<clipPath id="{d.key}-clip"><rect x="0.5" y="0.5" width="{d.w-1}" height="{d.h-1}" rx="18"/></clipPath>')
    d.raw(f'<g clip-path="url(#{d.key}-clip)"><ellipse cx="{cx}" cy="{cy}" rx="{rx}" ry="{ry}" fill="url(#{gid})"/></g>')


def chip(d, x, y, label, colour):
    """Status label: a dot and a short word, e.g. 'Live demo'."""
    d.raw(f'<circle cx="{x+4}" cy="{y-5}" r="4" fill="{{{colour}}}"/>')
    d.text(x + 16, y, label, "sans", 500, 16, "muted")


def para(d, x, y, text, size, maxw, fill="muted", lh=1.45, wt=400, max_lines=None):
    lines = balance(text, "sans", wt, size, maxw)
    if max_lines and len(lines) > max_lines:
        raise SystemExit(f"{d.key}: text needs {len(lines)} lines, at most {max_lines} allowed: {text!r}")
    for i, ln in enumerate(lines):
        d.text(x, y + i * size * lh, ln, "sans", wt, size, fill)
    return len(lines)


# ---------------------------------------------------------------- header
def header():
    W, H = 1200, 340
    d = Doc("hd", W, H, "Ansul Suryawanshi. Applied AI / ML engineer. I build retrieval systems and measure whether they work. "
                        "Open to Applied AI / ML roles.")
    panel(d, 20)
    glow(d, 1010, 40, 520, 300)
    # dot grid behind the motif
    for gx in range(700, 1170, 24):
        for gy in range(36, 320, 24):
            d.raw(f'<circle cx="{gx}" cy="{gy}" r="1" fill="{{grid}}"/>')
    P = 64
    # availability pill
    label = "Open to Applied AI / ML roles"
    pw = width(label, "sans", 500, 16) + 44
    d.raw(f'<rect x="{P}" y="62" width="{pw:.1f}" height="34" rx="17" fill="none" stroke="{{stroke}}"/>')
    d.raw(f'<circle cx="{P+19}" cy="79" r="4" fill="{{ok}}"/>')
    d.text(P + 32, 85, label, "sans", 500, 16, "muted")
    d.text(P - 3, 178, "Ansul Suryawanshi", "sans", 600, 68, "ink", -2.4)
    d.text(P, 228, "Applied AI / ML engineer", "sans", 500, 26, "ink", -0.4)
    d.text(P, 266, "I build retrieval systems and measure whether they work.", "sans", 400, 22, "muted", -0.2)
    # motif: a query fans out to a corpus, three documents come back ranked
    qx, qy = 790, 172
    docs = [(930 + c * 58, 82 + r * 46) for r in range(5) for c in range(4)]
    hits = {1: 1, 6: 2, 13: 3}  # index into docs -> rank
    for i, (x, y) in enumerate(docs):
        if i in hits:
            path = f"M{qx+16} {qy} C{qx+70} {qy} {x-60} {y+14} {x-2} {y+14}"
            d.raw(f'<path d="{path}" fill="none" stroke="{{line}}" stroke-width="1.4"/>')
            d.raw(f'<path d="{path}" pathLength="100" fill="none" stroke="{{accent}}" stroke-width="2" stroke-linecap="round" '
                  f'class="flow" style="animation-delay:{600 + 260 * hits[i]}ms"/>')
    for i, (x, y) in enumerate(docs):
        hit = i in hits
        d.raw(f'<rect x="{x}" y="{y}" width="40" height="28" rx="6" fill="{{{"accent" if hit else "panel"}}}" '
              f'stroke="{{{"accent" if hit else "line"}}}" stroke-width="1.2"/>')
        if hit:
            d.text(x + 20, y + 19, str(hits[i]), "mono", 500, 14, "accent_ink", anchor="middle")
        else:
            d.raw(f'<line x1="{x+9}" y1="{y+11}" x2="{x+31}" y2="{y+11}" stroke="{{line}}" stroke-width="2" stroke-linecap="round"/>'
                  f'<line x1="{x+9}" y1="{y+18}" x2="{x+24}" y2="{y+18}" stroke="{{line}}" stroke-width="2" stroke-linecap="round"/>')
    d.raw(f'<circle cx="{qx}" cy="{qy}" r="16" fill="{{panel}}" stroke="{{accent}}" stroke-width="1.6"/>'
          f'<circle cx="{qx-2}" cy="{qy-2}" r="5" fill="none" stroke="{{accent}}" stroke-width="1.8"/>'
          f'<line x1="{qx+2}" y1="{qy+2}" x2="{qx+6}" y2="{qy+6}" stroke="{{accent}}" stroke-width="1.8" stroke-linecap="round"/>')
    return d


# ---------------------------------------------------------------- project cards
CW, CH, CP = 600, 380, 40


def motif_daedalus(d, x, y):
    # three graded claims: two supported, one not
    for i, ok in enumerate([True, True, False]):
        cy = y + 14 + i * 26
        col = "accent" if ok else "faint"
        if ok:
            d.raw(f'<circle cx="{x+8}" cy="{cy}" r="8" fill="{{accent}}"/>'
                  f'<path d="M{x+4.5} {cy} l2.5 2.5 l4.5 -5" fill="none" stroke="{{accent_ink}}" stroke-width="1.8" '
                  f'stroke-linecap="round" stroke-linejoin="round"/>')
        else:
            d.raw(f'<circle cx="{x+8}" cy="{cy}" r="7.4" fill="none" stroke="{{faint}}" stroke-width="1.4"/>'
                  f'<path d="M{x+5} {cy-3} l6 6 M{x+11} {cy-3} l-6 6" stroke="{{faint}}" stroke-width="1.6" stroke-linecap="round"/>')
        d.raw(f'<rect x="{x+26}" y="{cy-3}" width="{[86, 66, 76][i]}" height="6" rx="3" fill="{{{"line" if not ok else "line"}}}"/>')


def motif_tk(d, x, y):
    # BM25 and embeddings fused into one ranking
    a, b, m, e = (x + 8, y + 12), (x + 8, y + 64), (x + 66, y + 38), (x + 112, y + 38)
    for p in [a, b]:
        d.raw(f'<path d="M{p[0]} {p[1]} C{p[0]+34} {p[1]} {m[0]-30} {m[1]} {m[0]} {m[1]}" fill="none" stroke="{{line}}" stroke-width="1.6"/>')
    d.raw(f'<line x1="{m[0]}" y1="{m[1]}" x2="{e[0]}" y2="{e[1]}" stroke="{{accent}}" stroke-width="1.8"/>')
    for p in [a, b]:
        d.raw(f'<circle cx="{p[0]}" cy="{p[1]}" r="6" fill="{{panel}}" stroke="{{faint}}" stroke-width="1.6"/>')
    d.raw(f'<rect x="{m[0]-10}" y="{m[1]-10}" width="20" height="20" rx="5" fill="{{panel}}" stroke="{{accent}}" stroke-width="1.6"/>')
    d.raw(f'<circle cx="{e[0]}" cy="{e[1]}" r="7" fill="{{accent}}"/>')


def motif_wayfinders(d, x, y):
    # the Sun's daily path staying low over the horizon
    hy = y + 58
    d.raw(f'<line x1="{x}" y1="{hy}" x2="{x+120}" y2="{hy}" stroke="{{faint}}" stroke-width="1.6" stroke-linecap="round"/>')
    d.raw(f'<path d="M{x+6} {hy+6} Q{x+60} {hy-44} {x+114} {hy+6}" fill="none" stroke="{{line}}" stroke-width="1.6" stroke-dasharray="3 5"/>')
    d.raw(f'<path d="M{x+6} {hy+6} Q{x+60} {hy-18} {x+114} {hy+6}" fill="none" stroke="{{accent}}" stroke-width="1.8"/>')
    d.raw(f'<circle cx="{x+84}" cy="{hy-4}" r="7" fill="{{accent}}"/>')


def motif_vesper(d, x, y):
    # a light curve with one transit dip
    cy = y + 26
    pts = []
    for i in range(0, 121, 4):
        dx = abs(i - 62)
        depth = 26 * max(0.0, 1 - (dx / 12) ** 4) if dx < 12 else 0
        jitter = [0, 1.2, -0.8, 0.6, -1.1, 0.4, 1.0, -0.5][(i // 4) % 8]
        pts.append((x + i, cy + depth + jitter))
    d.raw(f'<rect x="{x+48}" y="{y+6}" width="28" height="62" rx="6" fill="{{accent}}" fill-opacity="0.14"/>')
    d.raw('<path d="M' + " L".join(f"{a:.1f} {b:.1f}" for a, b in pts) + '" fill="none" stroke="{accent}" '
          'stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>')


def card(key, label, status, title, pitch, number, metric, stack, motif):
    d = Doc(key, CW, CH, label)
    panel(d)
    chip(d, CP, 62, *status)
    d.text(CP - 1, 112, title, "sans", 600, 36, "ink", -0.9)
    para(d, CP, 156, pitch, 19, CW - 2 * CP, max_lines=2)
    motif(d, CW - CP - 120, 30)
    d.raw(f'<line x1="{CP}" y1="218" x2="{CW-CP}" y2="218" stroke="{{stroke}}"/>')
    nw = width(number, "sans", 600, 54, -1.6)
    d.text(CP - 2, 294, number, "sans", 600, 54, "ink", -1.6)
    lx = CP + nw + 20
    n = len(balance(metric, "sans", 400, 17, CW - CP - lx))
    para(d, lx, 274 if n > 1 else 286, metric, 17, CW - CP - lx, lh=1.35, max_lines=2)
    d.text(CP, CH - 40, "  ·  ".join(stack), "sans", 400, 16, "faint")
    return d


def cards():
    return {
        "daedalus": card(
            "dd", "Daedalus, live demo. Turns your own study material into AI/ML interview questions and grades each answer claim by "
                  "claim against its sources. Spearman 0.95 and Cohen's kappa 0.82 against hand grading on 75 answers.",
            ("Live demo", "ok"), "Daedalus",
            "Turns your study material into AI/ML interview questions and grades each answer claim by claim.",
            "0.95", "Spearman vs hand grading on 75 answers (kappa 0.82)",
            ["FastAPI", "Pydantic AI", "pgvector", "Next.js"], motif_daedalus),
        "tk-shield": card(
            "tk", "TK-Shield, shipped. Matches documented traditional knowledge against patent claims to catch bio-piracy and drafts "
                  "a cited opposition. Ranked the right patent first in all three landmark cases, out of 16,292 US patents.",
            ("Shipped", "faint"), "TK-Shield",
            "Matches traditional knowledge against patent claims to catch bio-piracy, then drafts a cited opposition.",
            "3 / 3", "landmark cases ranked #1 among 16,292 US patents",
            ["FastAPI", "BM25 + embeddings", "ChromaDB", "Ollama"], motif_tk),
        "wayfinders": card(
            "wf", "Wayfinders Frontier, NASA Space Apps Challenge 2026, team lead, live. Finds where and when on Earth the Sun sits as low "
                  "as at the lunar South Pole, for Artemis field tests. Ranks 14 Earth sites from ten years of hourly NASA data.",
            ("NASA Space Apps 2026 · team lead", "ok"), "Wayfinders Frontier",
            "Finds where on Earth the Sun sits as low as at the lunar South Pole, for Artemis field tests.",
            "14", "Earth sites ranked by usable test days from 10 years of hourly NASA data",
            ["Python", "xarray", "Next.js", "three.js"], motif_wayfinders),
        "vesper": card(
            "vp", "VESPER, research. Exoplanet search on TESS light curves that finds single transits first and runs the full period search "
                  "only where it finds none. Recall within 0.48 percentage points of a full TLS search on 15,000 sealed injections.",
            ("Research", "accent"), "VESPER",
            "Exoplanet search that finds single transits first and runs the full period search only where it must.",
            "0.48 pp", "recall gap to a full TLS search on 15,000 sealed injections",
            ["Python", "NumPy", "TESS SPOC", "pytest"], motif_vesper),
    }


# ---------------------------------------------------------------- activity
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
    W, H = 1200, 330
    days = s["days"][-364:]
    d = Doc("ac", W, H, f"GitHub activity over the last year: {s['total']} contributions, {s['commits']} commits, "
                        f"{s['repos']} public repositories.")
    panel(d, 18)
    P = 48
    d.text(P, 70, "Last 12 months", "sans", 500, 16, "muted")
    d.text(P - 3, 140, f"{s['total']:,}", "sans", 600, 60, "ink", -2)
    d.text(P, 172, "contributions", "sans", 400, 18, "muted")
    x = P
    for num, word in [(f"{s['commits']:,}", "commits"), (str(s["repos"]), "public repos")]:
        d.text(x, 220, num, "sans", 600, 26, "ink", -0.6)
        x += width(num, "sans", 600, 26, -0.6) + 8
        d.text(x, 220, word, "sans", 400, 17, "muted")
        x += width(word, "sans", 400, 17) + 28
    # heatmap, 52 weeks x 7 days, weeks as columns
    nz = sorted(c for _, c in days if c)
    q = [nz[int(len(nz) * f)] for f in (0.25, 0.5, 0.75)] if nz else [1, 2, 3]
    ops = ["", "0.30", "0.55", "0.78", "1"]
    cs, gap = 11, 3.5
    hx, hy = W - P - 52 * (cs + gap) + gap, 52
    for i, (_, c) in enumerate(days):
        wk, dy = divmod(i, 7)
        lvl = 0 if c == 0 else 1 + sum(c > t for t in q)
        x, y = hx + wk * (cs + gap), hy + dy * (cs + gap)
        if lvl == 0:
            d.raw(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cs}" height="{cs}" rx="2.5" fill="{{cell0}}"/>')
        else:
            d.raw(f'<rect x="{x:.1f}" y="{y:.1f}" width="{cs}" height="{cs}" rx="2.5" fill="{{accent}}" fill-opacity="{ops[lvl]}"/>')
    # legend under the heatmap
    ly = hy + 7 * (cs + gap) + 22
    d.text(hx, ly, "Less", "sans", 400, 14, "faint")
    for k in range(5):
        x = hx + 40 + k * (cs + 4)
        attr = 'fill="{cell0}"' if k == 0 else f'fill="{{accent}}" fill-opacity="{ops[k]}"'
        d.raw(f'<rect x="{x}" y="{ly-10}" width="{cs}" height="{cs}" rx="2.5" {attr}/>')
    d.text(hx + 40 + 5 * (cs + 4) + 4, ly, "More", "sans", 400, 14, "faint")
    # language bar
    langs = sorted(s["languages"].items(), key=lambda kv: -kv[1])
    total = sum(v for _, v in langs)
    top = [(k, v / total) for k, v in langs[:3]]
    top.append(("Other", 1 - sum(f for _, f in top)))
    shades = ["1", "0.62", "0.36", "0.16"]
    by, bw = 262, W - 2 * P
    d.defs.append(f'<clipPath id="ac-bar"><rect x="{P}" y="{by}" width="{bw}" height="8" rx="4"/></clipPath>')
    d.raw('<g clip-path="url(#ac-bar)">')
    x = P
    for (name, f), op in zip(top, shades):
        d.raw(f'<rect x="{x:.1f}" y="{by}" width="{bw*f:.1f}" height="8" fill="{{accent}}" fill-opacity="{op}"/>')
        x += bw * f
    d.raw('</g>')
    x = P
    for (name, f), op in zip(top, shades):
        d.raw(f'<circle cx="{x+5}" cy="{by+33}" r="5" fill="{{accent}}" fill-opacity="{op}"/>')
        d.text(x + 18, by + 38, name, "sans", 500, 15, "ink")
        pct = f"{f*100:.0f}%" if f >= 0.01 else "<1%"
        nx = x + 18 + width(name, "sans", 500, 15) + 8
        d.text(nx, by + 38, pct, "sans", 400, 15, "muted")
        x = nx + width(pct, "sans", 400, 15) + 32
    return d


def main():
    if "--refresh" in sys.argv:
        fetch_stats()
    os.makedirs(OUT, exist_ok=True)
    docs = {"header": header(), **cards(), "activity": activity()}
    for name, d in docs.items():
        for theme in THEMES:
            p = os.path.join(OUT, f"{name}-{theme}.svg")
            with open(p, "w") as f:
                f.write(d.render(theme))
            print(f"{os.path.relpath(p)}  {os.path.getsize(p)//1024} KB")


if __name__ == "__main__":
    main()

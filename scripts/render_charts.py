#!/usr/bin/env python3
"""
Solana Pulse — static chart renderer.

Reads data/snapshot.json and writes the two charts that go in the repository, in
both SVG (no dependency, opens anywhere) and PNG (for the README and the
hackathon write-up):

  docs/chart-rotation.svg / .png  — narrative rotation quadrant (7d vs 24h weighted return)
  docs/chart-survival.svg / .png  — survival by pool age (median liquidity, log scale,
                                    and share of the cohort still under $5k)

Every number drawn here is read from the snapshot; nothing is typed in. Each
chart stamps the snapshot's capture time into the image, so a stale picture is
recognisable as stale. Re-run after refreshing the snapshot:

    python3 scripts/fetch_snapshot.py
    python3 scripts/render_charts.py

SVG output needs only the standard library. PNG output additionally uses Pillow
and is skipped (with a notice) when Pillow is unavailable.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SNAP = os.path.join(HERE, "data", "snapshot.json")
OUT = os.path.join(HERE, "docs")

BG = "#0b0e14"
PANEL = "#111725"
GRID = "#1b2333"
AXIS = "#243049"
DASH = "#4a5573"
TXT = "#e8ecf4"
SUB = "#9aa5bd"
MUTE = "#7d879c"
FAINT = "#4f5b78"
GREEN = "#5ee0a0"
RED = "#ff7b8a"
BLUE = "#5b9dff"
AMBER = "#ffb86b"


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


class SvgCanvas:
    def __init__(self, w, h):
        self.w, self.h, self.parts = w, h, []
        self.parts.append(f"<svg xmlns='http://www.w3.org/2000/svg' width='{w}' height='{h}' "
                          f"viewBox='0 0 {w} {h}' font-family='ui-monospace,SFMono-Regular,Menlo,monospace'>")
        self.rect(0, 0, w, h, BG)

    def rect(self, x, y, w, h, fill, opacity=None, stroke=None, sw=1):
        o = f" fill-opacity='{opacity}'" if opacity is not None else ""
        s = f" stroke='{stroke}' stroke-width='{sw}'" if stroke else ""
        self.parts.append(f"<rect x='{x:.1f}' y='{y:.1f}' width='{w:.1f}' height='{h:.1f}' fill='{fill}'{o}{s}/>")

    def line(self, x1, y1, x2, y2, stroke, dash=False, sw=1):
        d = " stroke-dasharray='4 4'" if dash else ""
        self.parts.append(f"<line x1='{x1:.1f}' y1='{y1:.1f}' x2='{x2:.1f}' y2='{y2:.1f}' "
                          f"stroke='{stroke}' stroke-width='{sw}'{d}/>")

    def circle(self, cx, cy, r, fill, opacity=None, stroke=None, sw=2):
        o = f" fill-opacity='{opacity}'" if opacity is not None else ""
        s = f" stroke='{stroke}' stroke-width='{sw}'" if stroke else ""
        self.parts.append(f"<circle cx='{cx:.1f}' cy='{cy:.1f}' r='{r}' fill='{fill}'{o}{s}/>")

    def text(self, x, y, s, fill=TXT, size=12, weight=None, anchor="start"):
        a = {"start": "start", "middle": "middle", "end": "end"}[anchor]
        wgt = f" font-weight='{weight}'" if weight else ""
        self.parts.append(f"<text x='{x:.1f}' y='{y:.1f}' fill='{fill}' font-size='{size}' "
                          f"text-anchor='{a}'{wgt}>{esc(s)}</text>")

    def save(self, path):
        self.parts.append("</svg>")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.parts))
        return os.path.getsize(path)


class PngCanvas:
    """Same primitives as SvgCanvas, rasterised with Pillow."""

    FONTS = [
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/freefont/FreeMono.ttf",
        "/System/Library/Fonts/Menlo.ttc",
    ]

    def __init__(self, w, h):
        from PIL import Image, ImageDraw
        self.w, self.h = w, h
        self.img = Image.new("RGB", (w, h), BG)
        self.d = ImageDraw.Draw(self.img, "RGBA")
        self._pil = (Image, ImageDraw)
        self._font_cache = {}

    def _font(self, size, weight):
        from PIL import ImageFont
        key = (size, weight)
        if key in self._font_cache:
            return self._font_cache[key]
        path = next((p for p in self.FONTS if os.path.exists(p)), None)
        if path and weight == "600":
            bold = path.replace("Mono-Regular.ttf", "Mono-Bold.ttf")
            if os.path.exists(bold):
                path = bold
        try:
            f = ImageFont.truetype(path, size) if path else ImageFont.load_default()
        except Exception:  # noqa: BLE001 - fall back to the default bitmap font
            f = ImageFont.load_default()
        self._font_cache[key] = f
        return f

    @staticmethod
    def _rgba(color, opacity=None):
        c = color.lstrip("#")
        r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
        a = 255 if opacity is None else int(255 * opacity)
        return (r, g, b, a)

    def rect(self, x, y, w, h, fill, opacity=None, stroke=None, sw=1):
        self.d.rectangle([x, y, x + w, y + h], fill=self._rgba(fill, opacity),
                         outline=self._rgba(stroke) if stroke else None, width=sw)

    def line(self, x1, y1, x2, y2, stroke, dash=False, sw=1):
        if dash:
            # short dashes by hand; Pillow has no dash support
            total = math.hypot(x2 - x1, y2 - y1)
            if total == 0:
                return
            ux, uy = (x2 - x1) / total, (y2 - y1) / total
            t = 0.0
            while t < total:
                e = min(t + 4, total)
                self.d.line([x1 + ux * t, y1 + uy * t, x1 + ux * e, y1 + uy * e],
                            fill=self._rgba(stroke), width=sw)
                t += 8
        else:
            self.d.line([x1, y1, x2, y2], fill=self._rgba(stroke), width=sw)

    def circle(self, cx, cy, r, fill, opacity=None, stroke=None, sw=2):
        self.d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=self._rgba(fill, opacity),
                       outline=self._rgba(stroke) if stroke else None, width=sw)

    def text(self, x, y, s, fill=TXT, size=12, weight=None, anchor="start"):
        f = self._font(size, weight)
        bbox = self.d.textbbox((0, 0), s, font=f)
        w = bbox[2] - bbox[0]
        if anchor == "middle":
            x -= w / 2
        elif anchor == "end":
            x -= w
        self.d.text((x, y - size), s, font=f, fill=self._rgba(fill))

    def save(self, path):
        self.img.save(path, "PNG", optimize=True)
        return os.path.getsize(path)


def canvas_pair(w, h):
    """Return (svg_canvas, png_canvas_or_None)."""
    svg = SvgCanvas(w, h)
    png = None
    if os.environ.get("SOLANA_PULSE_NO_PNG") != "1":
        try:
            png = PngCanvas(w, h)
        except Exception as exc:  # noqa: BLE001 - PNG is optional
            print(f"  note: PNG backend unavailable ({type(exc).__name__}), writing SVG only")
    return svg, png


def header(c, title, stamp):
    c.text(28, 36, title, TXT, 19, "600")
    c.text(28, 58, f"snapshot captured {stamp} · every value read from data/snapshot.json", MUTE, 12)


def nice_ticks(lo, hi, target=7):
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / target
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        step = m * mag
        if step >= raw:
            break
    start = math.ceil(lo / step) * step
    ticks, t = [], start
    while t <= hi + 1e-9:
        ticks.append(round(t, 6))
        t += step
    return ticks


def render_rotation(snap, c):
    ns = [n for n in snap.get("narratives", []) if n.get("ret_7d_weighted") is not None]
    if not ns:
        return False
    w, h = c.w, c.h
    left, top, bottom = 62, 92, 66
    legend_w = 292
    pw = w - left - legend_w - 40
    ph = h - top - bottom
    xs = [n["ret_7d_weighted"] for n in ns]
    ys = [n.get("ret_24h_weighted") or 0 for n in ns]
    pad = 1.5
    xmin, xmax = min(xs) - pad, max(xs) + pad
    ymin, ymax = min(ys) - pad, max(ys) + pad
    if xmax - xmin < 4:
        xmin, xmax = xmin - 2, xmax + 2
    if ymax - ymin < 4:
        ymin, ymax = ymin - 2, ymax + 2
    X = lambda v: left + (v - xmin) / (xmax - xmin) * pw
    Y = lambda v: top + (ymax - v) / (ymax - ymin) * ph

    header(c, "Narrative rotation: 7-day vs 24-hour weighted return", snap["meta"]["fetched_at_utc"])
    c.rect(left, top, pw, ph, PANEL, stroke=AXIS)
    c.text(left, top - 8, "y: 24h weighted return   x: 7d weighted return", FAINT, 10)
    for t in nice_ticks(xmin, xmax, 6):
        c.line(X(t), top, X(t), top + ph, GRID)
        c.text(X(t), top + ph + 18, f"{t:g}%", MUTE, 11, anchor="middle")
    for t in nice_ticks(ymin, ymax, 5):
        c.line(left, Y(t), left + pw, Y(t), GRID)
        c.text(left - 8, Y(t) + 4, f"{t:g}%", MUTE, 11, anchor="end")
    if xmin <= 0 <= xmax:
        c.line(X(0), top, X(0), top + ph, DASH, dash=True)
    if ymin <= 0 <= ymax:
        c.line(left, Y(0), left + pw, Y(0), DASH, dash=True)
    c.text(left + 8, top + 16, "7d weak / 24h strong", FAINT, 10)
    c.text(left + pw - 8, top + 16, "both up", FAINT, 10, anchor="end")
    c.text(left + 8, top + ph - 8, "both down", FAINT, 10)
    c.text(left + pw - 8, top + ph - 8, "7d strong / 24h weak", FAINT, 10, anchor="end")
    c.text(left + pw / 2, h - 20, "x: 7-day market-cap-weighted return of the narrative's top 30 constituents",
           SUB, 12, anchor="middle")

    # Numbered markers keep the plot readable; names live in the legend.
    order = sorted(ns, key=lambda n: -(n.get("ret_7d_weighted") or 0))
    for i, n in enumerate(order, 1):
        x, y = X(n["ret_7d_weighted"]), Y(n.get("ret_24h_weighted") or 0)
        col = GREEN if (n.get("ret_7d_weighted") or 0) >= 0 else RED
        c.circle(x, y, 11, col, opacity=0.9, stroke=BG, sw=2)
        c.text(x, y + 4, str(i), BG, 11, "600", anchor="middle")

    lx = left + pw + 26
    c.text(lx, top - 10, "narrative / 7d / 24h", SUB, 11)
    for i, n in enumerate(order, 1):
        y = top + 8 + (i - 1) * 27
        col = GREEN if (n.get("ret_7d_weighted") or 0) >= 0 else RED
        c.circle(lx + 7, y - 4, 8, col, opacity=0.9)
        c.text(lx + 7, y, str(i), BG, 10, "600", anchor="middle")
        drop = n.get("outliers_excluded") or []
        name = n["name"] + (f" (drop {len(drop)})" if drop else "")
        c.text(lx + 24, y, name, TXT, 12)
        c.text(lx + 24, y + 14, f"{n['ret_7d_weighted']:+.1f}% 7d   {n.get('ret_24h_weighted', 0):+.1f}% 24h", MUTE, 10)
    total_drop = sum(len(n.get("outliers_excluded") or []) for n in ns)
    c.text(lx, top + 8 + len(order) * 27 + 10,
           f"{total_drop} constituent print(s) > +/-1000% excluded" if total_drop else
           "no constituent print exceeded the +/-1000% bound", FAINT, 10)
    return True


def render_survival(snap, c):
    cohorts = snap.get("cohorts", [])
    if not cohorts:
        return False
    left, top = 70, 100
    panel_w, panel_h = 380, 300
    header(c, "Launch survival: liquidity by pool age cohort", snap["meta"]["fetched_at_utc"])
    c.text(left, top - 14, "median liquidity (log scale, USD)", SUB, 13)
    c.rect(left, top, panel_w, panel_h, PANEL, stroke=AXIS)
    vals = [x.get("median_liq") for x in cohorts if x.get("median_liq")]
    lo = math.log10(max(min(vals), 100)) - 0.2 if vals else 3
    hi = math.log10(max(vals) * 1.6) if vals else 6
    slot = panel_w / len(cohorts)
    bw = slot * 0.52
    for i, coh in enumerate(cohorts):
        v = coh.get("median_liq")
        cx = left + slot * (i + 0.5)
        if v:
            bh = (math.log10(v) - lo) / (hi - lo) * (panel_h - 46)
            y = top + panel_h - 26 - bh
            c.rect(cx - bw / 2, y, bw, bh, BLUE, opacity=0.85)
            c.text(cx, y - 8, f"${v:,.0f}", TXT, 11, anchor="middle")
        else:
            c.text(cx, top + panel_h - 40, "no pool", MUTE, 11, anchor="middle")
        c.text(cx, top + panel_h - 8, coh["bucket"], MUTE, 11, anchor="middle")
        c.text(cx, top + panel_h + 16, f"n={coh.get('pools')}", FAINT, 10, anchor="middle")
    left2 = left + panel_w + 70
    c.text(left2, top - 14, "share of cohort still under $5k liquidity", SUB, 13)
    c.rect(left2, top, panel_w, panel_h, PANEL, stroke=AXIS)
    for pctv in (0, 25, 50, 75, 100):
        y = top + panel_h - 26 - pctv / 100 * (panel_h - 46)
        c.line(left2, y, left2 + panel_w, y, GRID)
        c.text(left2 - 8, y + 4, f"{pctv}%", MUTE, 10, anchor="end")
    for i, coh in enumerate(cohorts):
        v = coh.get("share_below_5k")
        cx = left2 + slot * (i + 0.5)
        if v is None:
            c.text(cx, top + panel_h - 40, "—", MUTE, 11, anchor="middle")
            continue
        bh = v / 100 * (panel_h - 46)
        y = top + panel_h - 26 - bh
        c.rect(cx - bw / 2, y, bw, bh, AMBER, opacity=0.9)
        c.text(cx, y - 8, f"{v:.0f}%", TXT, 11, anchor="middle")
        c.text(cx, top + panel_h - 8, coh["bucket"], MUTE, 11, anchor="middle")
    sample = snap.get("sample", {})
    c.text(left, c.h - 24, f"cross-section of {sample.get('pools_scanned')} top-volume Solana pools · "
           "survivorship-biased by construction (pools without 24h volume are not indexed)", MUTE, 11)
    return True


def main():
    snap = json.load(open(SNAP, encoding="utf-8"))
    os.makedirs(OUT, exist_ok=True)
    if not (snap.get("meta") or {}).get("fetched_at_utc"):
        print("snapshot has no meta.fetched_at_utc — refusing to draw undated charts")
        return 2
    specs = (("chart-rotation", render_rotation, 940, 560),
             ("chart-survival", render_survival, 940, 520))
    wrote = []
    for name, fn, w, h in specs:
        svg, png = canvas_pair(w, h)
        if not fn(snap, svg):
            print(f"skip {name}: no data")
            continue
        wrote.append((name + ".svg", svg.save(os.path.join(OUT, name + ".svg"))))
        if png is not None:
            svg2, png2 = canvas_pair(w, h)
            fn(snap, png2)
            wrote.append((name + ".png", png2.save(os.path.join(OUT, name + ".png"))))
    for f, size in wrote:
        print(f"wrote docs/{f} ({size:,} bytes)")
    return 0 if wrote else 1


if __name__ == "__main__":
    sys.exit(main())

"""Charts as data and as text, so any chat front end can show them: a Vega-Lite spec, a Mermaid block, an ASCII bar list and a
self-contained SVG string. Pure functions; nothing is rendered by a model."""
from html import escape

PALETTE = ["#2f6b57", "#c0762b", "#3b6ea5", "#a8435f", "#7d5ba6", "#b59a20", "#2e8b9a", "#7a7f87"]


def ascii_bars(items: list[tuple[str, float]], width: int = 28) -> str:
    top = max((v for _, v in items), default=0) or 1
    pad = max((len(k) for k, _ in items), default=0)
    return "\n".join(f"{k[:40]:<{min(pad, 40)}} {'█' * max(1, round(width * v / top)) if v else ''} {v:g}" for k, v in items)


def mermaid_bars(title: str, items: list[tuple[str, float]]) -> str:
    cats = ", ".join('"' + k.replace('"', "'")[:22] + '"' for k, _ in items)
    top = max((v for _, v in items), default=1) or 1
    return f'xychart-beta\n    title "{title[:60]}"\n    x-axis [{cats}]\n    y-axis "value" 0 --> {round(top * 1.1, 2)}\n    bar [{", ".join(str(round(v, 2)) for _, v in items)}]'


def vega_bars(title: str, items: list[tuple[str, float]], label: str, value: str) -> dict:
    return {"$schema": "https://vega.github.io/schema/vega-lite/v5.json", "title": title, "width": 520,
            "data": {"values": [{label: k, value: v} for k, v in items]},
            "mark": "bar", "encoding": {"y": {"field": label, "type": "nominal", "sort": "-x"}, "x": {"field": value, "type": "quantitative"}}}


def svg_bars(title: str, items: list[tuple[str, float]], width: int = 640) -> str:
    top = max((v for _, v in items), default=0) or 1
    h = 34 + 24 * len(items)
    rows = "".join(f'<text x="8" y="{44 + 24 * i}" font-size="12" fill="#333">{escape(k[:30])}</text><rect x="210" y="{31 + 24 * i}" width="{max(1.0, (width - 290) * v / top):.1f}" height="16" rx="3" fill="{PALETTE[i % 8]}"/>'
                   f'<text x="{216 + (width - 290) * v / top:.1f}" y="{44 + 24 * i}" font-size="11" fill="#555">{v:g}</text>' for i, (k, v) in enumerate(items))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h}" width="{width}" height="{h}" font-family="sans-serif"><text x="8" y="16" font-size="14" font-weight="bold">{escape(title[:80])}</text>{rows}</svg>'


def svg_scatter(title: str, pts: list[dict], width: int = 640, height: int = 460) -> str:
    """pts: {x, y, group, label}; groups get palette colours and a legend."""
    xs, ys = [p["x"] for p in pts], [p["y"] for p in pts]
    if not pts:
        return ""
    lo_x, hi_x, lo_y, hi_y = min(xs), max(xs), min(ys), max(ys)
    groups = list(dict.fromkeys(p["group"] for p in pts))
    sx = lambda v: 30 + (v - lo_x) / ((hi_x - lo_x) or 1) * (width - 190)
    sy = lambda v: 30 + (v - lo_y) / ((hi_y - lo_y) or 1) * (height - 50)
    dots = "".join(f'<circle cx="{sx(p["x"]):.1f}" cy="{sy(p["y"]):.1f}" r="3.5" fill="{PALETTE[groups.index(p["group"]) % 8]}" fill-opacity="0.85"/>' for p in pts)
    leg = "".join(f'<rect x="{width - 150}" y="{40 + 18 * i}" width="10" height="10" fill="{PALETTE[i % 8]}"/><text x="{width - 135}" y="{49 + 18 * i}" font-size="11">{escape(str(g)[:20])}</text>' for i, g in enumerate(groups[:16]))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" font-family="sans-serif"><text x="8" y="16" font-size="14" font-weight="bold">{escape(title[:80])}</text>{dots}{leg}</svg>'


def svg_radar(title: str, axes: list[str], series: dict[str, list[float]], size: int = 360) -> str:
    import math
    n, c, r = len(axes), size / 2, size / 2 - 58
    pt = lambda i, v: (c + math.cos(-math.pi / 2 + 2 * math.pi * i / n) * r * v / 10, c + 12 + math.sin(-math.pi / 2 + 2 * math.pi * i / n) * r * v / 10)
    grid = "".join(f'<polygon points="{" ".join(f"{pt(i, 10 * k)[0]:.1f},{pt(i, 10 * k)[1]:.1f}" for i in range(n))}" fill="none" stroke="#ddd"/>' for k in (0.5, 1))
    lab = "".join(f'<text x="{pt(i, 11.8)[0]:.1f}" y="{pt(i, 11.8)[1]:.1f}" font-size="10" text-anchor="middle" fill="#555">{escape(a[:16])}</text>' for i, a in enumerate(axes))
    poly = "".join(f'<polygon points="{" ".join(f"{pt(i, v)[0]:.1f},{pt(i, v)[1]:.1f}" for i, v in enumerate(vals))}" fill="{PALETTE[k % 8]}" fill-opacity="0.18" stroke="{PALETTE[k % 8]}" stroke-width="2"/>' for k, vals in enumerate(series.values()))
    leg = "".join(f'<rect x="8" y="{24 + 14 * k}" width="9" height="9" fill="{PALETTE[k % 8]}"/><text x="21" y="{32 + 14 * k}" font-size="10">{escape(s[:26])}</text>' for k, s in enumerate(series))
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size + 24}" width="{size}" height="{size + 24}" font-family="sans-serif"><text x="8" y="14" font-size="13" font-weight="bold">{escape(title[:60])}</text>{grid}{poly}{lab}{leg}</svg>'

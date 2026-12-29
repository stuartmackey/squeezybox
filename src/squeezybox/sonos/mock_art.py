"""Locally generated placeholder artwork for the mock backend."""

from __future__ import annotations

import colorsys
import hashlib
from html import escape


def _colour(h: float, s: float, v: float) -> str:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return f"#{int(r * 255):02x}{int(g * 255):02x}{int(b * 255):02x}"


def placeholder_svg(title: str, subtitle: str = "") -> str:
    digest = hashlib.sha256(title.encode()).digest()
    hue = digest[0] / 255
    layout = digest[1] % 3
    bg = _colour(hue, 0.55, 0.22 + digest[2] / 255 * 0.2)
    accent = _colour(hue + 0.45 + digest[3] / 2550, 0.75, 0.95)
    band = _colour(hue + 0.08, 0.45, 0.45)
    cx = 160 + digest[4] % 280
    cy = 120 + digest[5] % 220
    radius = 60 + digest[6] % 90

    if layout == 0:
        shapes = f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="{accent}"/>'
    elif layout == 1:
        shapes = (
            f'<rect x="0" y="{cy}" width="600" height="{radius // 2}" fill="{band}"/>'
            f'<circle cx="{cx}" cy="{cy}" r="{radius // 2}" fill="{accent}"/>'
        )
    else:
        shapes = (
            f'<rect x="{cx - radius}" y="{cy - radius}" width="{radius * 2}" '
            f'height="{radius * 2}" fill="none" stroke="{accent}" stroke-width="14"/>'
            f'<rect x="0" y="470" width="600" height="8" fill="{band}"/>'
        )

    label = escape(title[:34])
    sub = escape(subtitle[:40])
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 600" width="600" height="600">'
        f'<rect width="600" height="600" fill="{bg}"/>{shapes}'
        '<g font-family="Nunito, sans-serif" fill="#f4efe6">'
        f'<text x="36" y="530" font-size="34" font-weight="700">{label}</text>'
        f'<text x="36" y="568" font-size="22" opacity="0.75">{sub}</text>'
        "</g></svg>"
    )

# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Color science for Blender Theme Maker (pure Python, no bpy).

Everything here works on display-referred sRGB triples in 0..1, which is what
theme HEX codes mean. Nothing in this module touches Blender data, so it can be
unit tested outside Blender.

Contents
--------
* hex / sRGB / linear / HLS / CIE Lab conversions and color difference
* WCAG 2.x relative luminance, contrast ratio and contrast fixing
* color harmony rules
* palette tokens (the 10 named colors of a palette)
* Smart Theme Generator (deterministic: same inputs + seed => same result)
* image palette extraction (histogram binning + weighted k-means)
* a tiny raster canvas used for preview icons and package preview images
"""

import colorsys
import math
import random
import re

# ---------------------------------------------------------------------------
# Basic conversions
# ---------------------------------------------------------------------------

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")


def clamp01(x):
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else float(x)


def hex_to_rgba(text):
    """'#RGB', '#RGBA', '#RRGGBB', '#RRGGBBAA' -> (r, g, b, a) or raise ValueError."""
    m = _HEX_RE.match((text or "").strip()) if isinstance(text, str) else None
    if not m:
        raise ValueError(f"'{str(text)[:20]}' is not a valid color code")
    h = m.group(1)
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    vals = [int(h[i:i + 2], 16) / 255.0 for i in range(0, len(h), 2)]
    if len(vals) == 3:
        vals.append(1.0)
    return tuple(vals)


def hex_to_rgb(text):
    return hex_to_rgba(text)[:3]


def rgb_to_hex(rgb, alpha=None):
    comps = list(rgb[:3])
    if alpha is not None:
        comps.append(alpha)
    return "#" + "".join(f"{int(round(clamp01(c) * 255)):02X}" for c in comps)


def quantize8(rgb):
    """Round to the 8-bit grid Blender stores theme colors in."""
    return tuple(round(clamp01(c) * 255) / 255.0 for c in rgb)


def srgb_to_linear(c):
    c = clamp01(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c):
    c = max(0.0, c)
    return clamp01(c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055)


def to_hls(rgb):
    return colorsys.rgb_to_hls(*[clamp01(c) for c in rgb[:3]])


def from_hls(h, l, s):
    return tuple(clamp01(c) for c in colorsys.hls_to_rgb(h % 1.0, clamp01(l), clamp01(s)))


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def with_lightness(rgb, lightness):
    h, _l, s = to_hls(rgb)
    return from_hls(h, lightness, s)


def shift_lightness(rgb, delta):
    h, l, s = to_hls(rgb)
    return from_hls(h, l + delta, s)


def scale_saturation(rgb, factor):
    h, l, s = to_hls(rgb)
    return from_hls(h, l, s * factor)


def rotate_hue(rgb, degrees):
    h, l, s = to_hls(rgb)
    return from_hls(h + degrees / 360.0, l, s)


def hue_degrees(rgb):
    return to_hls(rgb)[0] * 360.0


def chroma(rgb):
    return max(rgb[:3]) - min(rgb[:3])


def hue_distance(a, b):
    d = abs(hue_degrees(a) - hue_degrees(b)) % 360.0
    return min(d, 360.0 - d)


# CIE Lab (D65) for perceptual color differences --------------------------------

def rgb_to_lab(rgb):
    r, g, b = (srgb_to_linear(c) for c in rgb[:3])
    x = (0.4124564 * r + 0.3575761 * g + 0.1804375 * b) / 0.95047
    y = (0.2126729 * r + 0.7151522 * g + 0.0721750 * b)
    z = (0.0193339 * r + 0.1191920 * g + 0.9503041 * b) / 1.08883

    def f(t):
        return t ** (1.0 / 3.0) if t > 0.008856 else 7.787 * t + 16.0 / 116.0

    fx, fy, fz = f(x), f(y), f(z)
    return (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz))


def delta_e(a, b):
    """CIE76 color difference. ~1 is barely visible, >10 is clearly different."""
    la, lb = rgb_to_lab(a), rgb_to_lab(b)
    return math.sqrt(sum((la[i] - lb[i]) ** 2 for i in range(3)))


def describe_delta_e(de):
    if de < 1.0:
        return "identical"
    if de < 3.0:
        return "barely visible"
    if de < 10.0:
        return "noticeable"
    if de < 30.0:
        return "clearly different"
    return "very different"


# ---------------------------------------------------------------------------
# WCAG contrast
# ---------------------------------------------------------------------------

WCAG_TEXT = 4.5        # normal text (WCAG 2.x SC 1.4.3)
WCAG_LARGE_TEXT = 3.0  # large text (SC 1.4.3)
WCAG_UI = 3.0          # user interface components (SC 1.4.11)


def relative_luminance(rgb):
    """WCAG 2.x relative luminance of an sRGB color."""
    r, g, b = (srgb_to_linear(c) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a, b):
    la, lb = relative_luminance(a), relative_luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def composite(fg_rgba, bg_rgb):
    """Alpha-blend a (possibly translucent) color over an opaque background."""
    a = fg_rgba[3] if len(fg_rgba) > 3 else 1.0
    return tuple(fg_rgba[i] * a + bg_rgb[i] * (1.0 - a) for i in range(3))


def classify_contrast(ratio, good, warning):
    if ratio >= good - 1e-9:
        return "GOOD"
    if ratio >= warning - 1e-9:
        return "WARNING"
    return "POOR"


def fix_contrast(fg, bg, target):
    """Closest color to fg (same hue/saturation) reaching `target` contrast on bg.

    Searches lighter and darker versions and returns the one with the smallest
    lightness change. Returns (rgb, reached_target).
    """
    if contrast_ratio(fg, bg) >= target:
        return tuple(fg[:3]), True
    h, l, s = to_hls(fg)
    best = None
    for direction in (1.0, -1.0):
        lo, hi = 0.0, (1.0 - l) if direction > 0 else l
        cand_hi = from_hls(h, l + direction * hi, s)
        if contrast_ratio(cand_hi, bg) < target:
            continue
        for _ in range(28):  # binary search for the minimal change
            mid = (lo + hi) / 2.0
            if contrast_ratio(from_hls(h, l + direction * mid, s), bg) >= target:
                hi = mid
            else:
                lo = mid
        cand = quantize8(from_hls(h, l + direction * hi, s))
        # 8-bit rounding can land just below the target: nudge one step
        step = 0
        while contrast_ratio(cand, bg) < target and step < 6:
            hi += 1.0 / 255.0
            cand = quantize8(from_hls(h, l + direction * hi, s))
            step += 1
        if best is None or hi < best[0]:
            best = (hi, cand)
    if best is None:
        white, black = (1.0, 1.0, 1.0), (0.0, 0.0, 0.0)
        cand = white if contrast_ratio(white, bg) >= contrast_ratio(black, bg) else black
        return cand, contrast_ratio(cand, bg) >= target
    return best[1], True


# ---------------------------------------------------------------------------
# Harmony
# ---------------------------------------------------------------------------

HARMONY_RULES = (
    ("COMPLEMENTARY", "Complementary", "Base color and its opposite on the color wheel"),
    ("ANALOGOUS", "Analogous", "Neighbouring hues (±30°): calm and cohesive"),
    ("TRIADIC", "Triadic", "Three hues 120° apart: lively but balanced"),
    ("SPLIT_COMPLEMENTARY", "Split Complementary", "Base plus the two neighbours of its complement"),
    ("MONOCHROMATIC", "Monochromatic", "One hue in different lightness and saturation"),
    ("TETRADIC", "Tetradic", "Two complementary pairs (rectangle: 0°, 60°, 180°, 240°)"),
)
HARMONY_IDS = tuple(r[0] for r in HARMONY_RULES)

_HARMONY_OFFSETS = {
    "COMPLEMENTARY": (0, 180, 0, 180),
    "ANALOGOUS": (0, -30, 30, -60),
    "TRIADIC": (0, 120, 240, 60),
    "SPLIT_COMPLEMENTARY": (0, 150, 210, 180),
    "TETRADIC": (0, 60, 180, 240),
}


def harmony_colors(base, rule):
    """Four colors following the rule, base first. Deterministic."""
    base = tuple(base[:3])
    h, l, s = to_hls(base)
    if rule == "MONOCHROMATIC":
        return [base,
                from_hls(h, l - 0.16, s * 0.9),
                from_hls(h, l + 0.14, s * 0.85),
                from_hls(h, l + 0.26, s * 0.6)]
    offsets = _HARMONY_OFFSETS.get(rule, _HARMONY_OFFSETS["COMPLEMENTARY"])
    out = []
    for i, off in enumerate(offsets):
        # repeated hues (complementary) get a lightness variation
        dl = 0.0 if i < 2 or rule != "COMPLEMENTARY" else 0.12
        out.append(from_hls(h + off / 360.0, l + dl, s))
    return out


# ---------------------------------------------------------------------------
# Palette tokens
# ---------------------------------------------------------------------------

TOKENS = (
    ("primary", "Primary", "Main brand / accent color: active object, highlights"),
    ("secondary", "Secondary", "Second accent: selected objects"),
    ("accent", "Accent", "Small details: text cursor, special selections"),
    ("background", "Background", "Editor and viewport background"),
    ("surface", "Surface", "Panels, menus and region backgrounds"),
    ("text", "Text", "Labels and button text"),
    ("selection", "Selection", "Selected / pressed buttons and list items"),
    ("grid", "Grid", "Viewport and editor grid lines"),
    ("highlight", "Highlight", "Highlighted text"),
    ("border", "Border", "Widget outlines and editor borders"),
)
TOKEN_IDS = tuple(t[0] for t in TOKENS)


def is_dark(tokens):
    return relative_luminance(tokens["background"]) < 0.18


def derive_tokens(background, primary, harmony="COMPLEMENTARY", text=None, selection=None,
                  contrast=1.0, complexity="BALANCED"):
    """Complete set of 10 tokens from a background and a primary color."""
    background = tuple(background[:3])
    primary = tuple(primary[:3])
    dark = relative_luminance(background) < 0.18
    sign = 1.0 if dark else -1.0
    step = 0.05 * max(0.4, min(2.0, contrast))
    h_bg, l_bg, s_bg = to_hls(background)
    surface = from_hls(h_bg, l_bg + sign * step, s_bg * 0.95)
    border = from_hls(h_bg, l_bg - sign * step * 0.9, s_bg)
    grid = from_hls(h_bg, l_bg + sign * step * 1.9, s_bg * 0.8)
    if text is None:
        text = from_hls(h_bg, 0.90 if dark else 0.12, min(0.12, s_bg))
        text, _ok = fix_contrast(text, surface, 7.0)
    hc = harmony_colors(primary, harmony)
    secondary = hc[1]
    accent = hc[2] if len(hc) > 2 else rotate_hue(primary, 30)
    if selection is None:
        if complexity == "SIMPLE":
            selection = shift_lightness(primary, -0.12 * sign)
        elif complexity == "RICH":
            selection = hc[3] if len(hc) > 3 else secondary
        else:
            selection = secondary
    # Keep the interactive colors visible on the background (WCAG UI 3:1, with a small
    # margin so 8-bit rounding in the theme can't drop them just below 3:1).
    ui_target = WCAG_UI + 0.1
    primary, _ = fix_contrast(primary, background, ui_target)
    secondary, _ = fix_contrast(secondary, background, ui_target)
    accent, _ = fix_contrast(accent, background, ui_target)
    # Grid lines and panels must stay distinguishable from the background (design guideline).
    grid, _ = fix_contrast(grid, background, 1.35)
    surface, _ = fix_contrast(surface, background, 1.18)
    selection, _ = fix_contrast(selection, surface, 1.8)
    highlight = mix(text, (1.0, 1.0, 1.0) if dark else (0.0, 0.0, 0.0), 0.5)
    tokens = {
        "primary": primary, "secondary": secondary, "accent": accent,
        "background": background, "surface": surface, "text": tuple(text[:3]),
        "selection": tuple(selection[:3]), "grid": grid, "highlight": highlight, "border": border,
    }
    return {k: quantize8(v) for k, v in tokens.items()}


def tokens_to_theme_palette(tokens):
    """Map the 10 tokens onto the add-on's 11-color theme generator palette."""
    bg = tokens["background"]
    dark = is_dark(tokens)
    sign = 1.0 if dark else -1.0
    h, l, s = to_hls(bg)
    surface = tokens["surface"]
    widget = shift_lightness(surface, sign * 0.08)
    widget_hi = shift_lightness(widget, sign * 0.11)
    # "void" is the darkest role in Blender's factory theme (wireframes, outlines, shadows).
    # Light themes keep it dark too, otherwise wireframes would vanish on the light background.
    void = from_hls(h, l * 0.62, s) if dark else mix(tokens["text"], bg, 0.30)
    pal = {
        "void": void, "bg": bg, "panel": surface, "widget": widget, "widget_hi": widget_hi,
        "text": tokens["text"], "accent": tokens["primary"], "select": tokens["selection"],
        "viewport_top": shift_lightness(bg, sign * 0.04), "viewport_bottom": shift_lightness(bg, -sign * 0.03),
        "grid": tokens["grid"],
    }
    return {k: rgb_to_hex(v) for k, v in pal.items()}


def tokens_to_hex(tokens):
    return {k: rgb_to_hex(tokens[k]) for k in TOKEN_IDS if k in tokens}


def tokens_from_hex(data):
    """Validate {token: hex}. Missing/invalid tokens raise ValueError."""
    if not isinstance(data, dict):
        raise ValueError("palette colors must be an object")
    out = {}
    for k in TOKEN_IDS:
        out[k] = hex_to_rgb(data.get(k))
    return out


# ---------------------------------------------------------------------------
# Smart Theme Generator
# ---------------------------------------------------------------------------
#
# Each style is a set of constraints: background hue/saturation/lightness,
# the hue ranges accents may come from and the default harmony. Randomness
# only ever comes from random.Random(seed), so a given set of options and a
# seed always produce the same theme.

STYLES = {
    "PROFESSIONAL_DARK": dict(label="Professional Dark", bg=(220, 0.08, 0.13), accent=(32, 0.80, 0.58),
                              accent_hues=((20, 45), (200, 225)), harmony="COMPLEMENTARY", dark=True),
    "MINIMAL_DARK": dict(label="Minimal Dark", bg=(0, 0.0, 0.12), accent=(210, 0.25, 0.70),
                         accent_hues=((190, 230), (0, 360)), harmony="MONOCHROMATIC", dark=True, max_sat=0.35),
    "CYBERPUNK": dict(label="Cyberpunk", bg=(275, 0.45, 0.08), accent=(325, 1.0, 0.58),
                      accent_hues=((300, 335), (175, 195)), harmony="COMPLEMENTARY", dark=True),
    "GAMING": dict(label="Gaming", bg=(240, 0.20, 0.09), accent=(130, 0.85, 0.50),
                   accent_hues=((100, 140), (0, 15), (190, 200)), harmony="TRIADIC", dark=True),
    "CINEMATIC": dict(label="Cinematic", bg=(200, 0.30, 0.09), accent=(28, 0.85, 0.55),
                      accent_hues=((20, 40), (180, 200)), harmony="COMPLEMENTARY", dark=True),
    "OCEAN": dict(label="Ocean", bg=(205, 0.45, 0.11), accent=(174, 0.62, 0.48),
                  accent_hues=((165, 195), (200, 220)), harmony="ANALOGOUS", dark=True),
    "FOREST": dict(label="Forest", bg=(130, 0.18, 0.10), accent=(82, 0.62, 0.53),
                   accent_hues=((70, 100), (140, 160)), harmony="ANALOGOUS", dark=True),
    "ARCTIC": dict(label="Arctic", bg=(212, 0.26, 0.15), accent=(200, 0.85, 0.78),
                   accent_hues=((185, 215),), harmony="ANALOGOUS", dark=True),
    "WARM_STUDIO": dict(label="Warm Studio", bg=(25, 0.14, 0.12), accent=(35, 0.85, 0.60),
                        accent_hues=((15, 45),), harmony="ANALOGOUS", dark=True),
    "MONOCHROME": dict(label="Monochrome", bg=(0, 0.0, 0.11), accent=(0, 0.0, 0.82),
                       accent_hues=((0, 360),), harmony="MONOCHROMATIC", dark=True, max_sat=0.0),
    "HIGH_CONTRAST": dict(label="High Contrast", bg=(0, 0.0, 0.03), accent=(50, 1.0, 0.55),
                          accent_hues=((45, 60), (180, 195)), harmony="COMPLEMENTARY", dark=True, contrast=1.8),
    "CREATIVE_STUDIO": dict(label="Creative Studio", bg=(250, 0.18, 0.12), accent=(340, 0.80, 0.62),
                            accent_hues=((330, 360), (260, 290), (40, 55)), harmony="SPLIT_COMPLEMENTARY", dark=True),
    # Light styles: bright backgrounds, darker accents (contrast is enforced against the background).
    "PROFESSIONAL_LIGHT": dict(label="Professional Light", bg=(215, 0.10, 0.88), accent=(212, 0.75, 0.45),
                               accent_hues=((200, 225), (20, 40)), harmony="COMPLEMENTARY", dark=False),
    "MINIMAL_LIGHT": dict(label="Minimal Light", bg=(0, 0.0, 0.91), accent=(210, 0.30, 0.38),
                          accent_hues=((195, 230), (0, 360)), harmony="MONOCHROMATIC", dark=False, max_sat=0.35),
    "PAPER": dict(label="Paper", bg=(40, 0.30, 0.90), accent=(18, 0.70, 0.45),
                  accent_hues=((10, 35), (190, 210)), harmony="ANALOGOUS", dark=False),
    "SOFT_PASTEL": dict(label="Soft Pastel", bg=(270, 0.30, 0.91), accent=(330, 0.60, 0.50),
                        accent_hues=((310, 345), (180, 200), (260, 280)), harmony="TRIADIC", dark=False),
}
STYLE_IDS = tuple(STYLES.keys())

TONES = (
    ("AUTO", "Style Default", "Dark or light, as the style is designed"),
    ("DARK", "Dark", "Dark background, light text"),
    ("LIGHT", "Light", "Light background, dark text"),
)


def style_is_light(style, tone="AUTO"):
    if tone == "LIGHT":
        return True
    if tone == "DARK":
        return False
    return not STYLES.get(style, STYLES["PROFESSIONAL_DARK"]).get("dark", True)

COMPLEXITY = (
    ("SIMPLE", "Simple", "One accent hue; selection is a shade of the primary color"),
    ("BALANCED", "Balanced", "Primary plus one harmony color for selections"),
    ("RICH", "Rich", "Uses more harmony colors across the palette"),
)


def style_defaults(style):
    st = STYLES.get(style, STYLES["PROFESSIONAL_DARK"])
    bh, bs, bl = st["bg"]
    ah, a_s, al = st["accent"]
    return from_hls(bh / 360.0, bl, bs), from_hls(ah / 360.0, al, a_s), st["harmony"]


def _rng(seed, salt):
    return random.Random(f"btm:{int(seed)}:{salt}")


def random_style_color(style, seed, which):
    """A new background ('bg') or accent ('accent') color allowed by the style."""
    st = STYLES.get(style, STYLES["PROFESSIONAL_DARK"])
    rng = _rng(seed, which)
    if which == "bg":
        bh, bs, bl = st["bg"]
        h = (bh + rng.uniform(-25, 25)) % 360 if bs > 0 else 0
        return from_hls(h / 360.0, bl + rng.uniform(-0.025, 0.03), bs * rng.uniform(0.7, 1.2))
    ah, a_s, al = st["accent"]
    lo, hi = rng.choice(st["accent_hues"])
    h = rng.uniform(lo, hi) % 360
    return from_hls(h / 360.0, al + rng.uniform(-0.06, 0.06), a_s * rng.uniform(0.85, 1.1))


def generate_tokens(style, base, accent, brightness=0.0, contrast=1.0, saturation=1.0,
                    harmony=None, complexity="BALANCED", seed=0, tone="AUTO"):
    """Deterministic palette tokens for the Smart Theme Generator.

    base / accent are sRGB triples (user-chosen or style defaults),
    brightness in -1..1 shifts the background lightness, contrast in
    0.5..2 scales lightness steps, saturation in 0..2 scales color.
    tone: AUTO (the style's own), DARK or LIGHT.
    """
    st = STYLES.get(style, STYLES["PROFESSIONAL_DARK"])
    harmony = harmony or st["harmony"]
    max_sat = st.get("max_sat", 1.0)
    contrast = contrast * st.get("contrast", 1.0)
    rng = _rng(seed, "jitter")
    jitter_h = rng.uniform(-6.0, 6.0) if seed else 0.0
    jitter_l = rng.uniform(-0.015, 0.015) if seed else 0.0

    h, l, s = to_hls(base)
    if style_is_light(style, tone):
        if l < 0.6:           # a dark base color used for a light theme: keep its hue, make it light
            l = 0.90
        l = min(0.97, max(0.78, l + 0.04 * brightness + jitter_l))
        s = min(max_sat, s * saturation, 0.35)
    else:
        if tone == "DARK" and l > 0.6:   # a light base color used for a dark theme
            l = 0.13
        l = clamp01(l + 0.08 * brightness + jitter_l)
        l = min(l, 0.30)
        s = min(max_sat, s * saturation, 0.6)
    background = from_hls(h + jitter_h / 360.0, l, s)

    ah, al, a_s = to_hls(accent)
    primary = from_hls(ah + jitter_h / 360.0, al, min(1.0, a_s * saturation) if max_sat > 0 else 0.0)
    tokens = derive_tokens(background, primary, harmony, contrast=contrast, complexity=complexity)
    if max_sat <= 0.0:
        tokens = {k: with_saturation_zero(v) for k, v in tokens.items()}
    return tokens


def with_saturation_zero(rgb):
    h, l, _s = to_hls(rgb)
    return quantize8(from_hls(h, l, 0.0))


def randomize_token(tokens, token, seed, harmony="COMPLEMENTARY"):
    """New harmonious color for one token (deterministic for the seed)."""
    tokens = dict(tokens)
    rng = _rng(seed, f"token:{token}")
    bg = tokens["background"]
    dark = is_dark(tokens)
    if token in ("background", "surface", "border", "grid"):
        h, l, s = to_hls(tokens[token])
        new = from_hls(h + rng.uniform(-20, 20) / 360.0, l + rng.uniform(-0.03, 0.03), s * rng.uniform(0.6, 1.3))
        if token == "background":
            return derive_tokens(new, tokens["primary"], harmony, tokens["text"], tokens["selection"])
    elif token in ("text", "highlight"):
        h, _l, _s = to_hls(bg)
        new = from_hls(h + rng.uniform(-30, 30) / 360.0, rng.uniform(0.82, 0.95) if dark else rng.uniform(0.05, 0.18),
                       rng.uniform(0.0, 0.15))
        new, _ = fix_contrast(new, tokens["surface"], WCAG_TEXT)
    else:
        choices = harmony_colors(tokens["primary"], harmony)
        new = rng.choice(choices[1:] if token != "primary" else choices)
        new = shift_lightness(new, rng.uniform(-0.08, 0.08))
        new = rotate_hue(new, rng.uniform(-12, 12))
        new, _ = fix_contrast(new, bg, WCAG_UI)
    tokens[token] = quantize8(new)
    return tokens


# ---------------------------------------------------------------------------
# Image palette extraction
# ---------------------------------------------------------------------------

def bin_pixels(pixels, channels=4, alpha_threshold=0.5, bits=5):
    """Histogram of sRGB pixels in 2^bits levels per channel.

    `pixels` is a flat sequence (r, g, b[, a], ...) in display sRGB 0..1.
    Translucent pixels (alpha < threshold) are ignored, the rest are weighted
    by alpha. Returns {(r, g, b): weight} with bin-center colors.
    """
    levels = (1 << bits) - 1
    bins = {}
    n = len(pixels) // channels
    for i in range(n):
        o = i * channels
        a = pixels[o + 3] if channels == 4 else 1.0
        if a < alpha_threshold:
            continue
        key = (int(clamp01(pixels[o]) * levels + 0.5), int(clamp01(pixels[o + 1]) * levels + 0.5),
               int(clamp01(pixels[o + 2]) * levels + 0.5))
        bins[key] = bins.get(key, 0.0) + a
    return {(k[0] / levels, k[1] / levels, k[2] / levels): w for k, w in bins.items()}


def weighted_kmeans(colors, weights, k, iterations=12, seed=0):
    """Deterministic weighted k-means in Lab space (k-means++ style seeding)."""
    if not colors:
        return []
    k = max(1, min(k, len(colors)))
    labs = [rgb_to_lab(c) for c in colors]
    rng = random.Random(f"btm-kmeans:{seed}")

    def d2(a, b):
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2

    # seed: heaviest color, then farthest-weighted choices
    first = max(range(len(colors)), key=lambda i: weights[i])
    centers = [labs[first]]
    while len(centers) < k:
        dists = [weights[i] * min(d2(labs[i], c) for c in centers) for i in range(len(labs))]
        total = sum(dists)
        if total <= 0:
            break
        r = rng.uniform(0, total)
        acc = 0.0
        pick = len(dists) - 1
        for i, dv in enumerate(dists):
            acc += dv
            if acc >= r:
                pick = i
                break
        centers.append(labs[pick])
    assign = [0] * len(labs)
    for _ in range(iterations):
        changed = False
        for i, p in enumerate(labs):
            best = min(range(len(centers)), key=lambda c: d2(p, centers[c]))
            if best != assign[i]:
                assign[i] = best
                changed = True
        sums = [[0.0, 0.0, 0.0, 0.0] for _ in centers]  # weighted rgb sums + weight
        for i, c in enumerate(assign):
            w = weights[i]
            s = sums[c]
            s[0] += colors[i][0] * w
            s[1] += colors[i][1] * w
            s[2] += colors[i][2] * w
            s[3] += w
        new_centers = []
        for ci, s in enumerate(sums):
            if s[3] > 0:
                new_centers.append(rgb_to_lab((s[0] / s[3], s[1] / s[3], s[2] / s[3])))
            else:
                new_centers.append(centers[ci])
        centers = new_centers
        if not changed:
            break
    out = {}
    for i, c in enumerate(assign):
        s = out.setdefault(c, [0.0, 0.0, 0.0, 0.0])
        w = weights[i]
        s[0] += colors[i][0] * w
        s[1] += colors[i][1] * w
        s[2] += colors[i][2] * w
        s[3] += w
    total = sum(v[3] for v in out.values()) or 1.0
    result = [(quantize8((v[0] / v[3], v[1] / v[3], v[2] / v[3])), v[3] / total) for v in out.values() if v[3] > 0]
    result.sort(key=lambda cw: -cw[1])
    return result


def extract_palette(pixels, count=6, channels=4, seed=0):
    """[(rgb, share)] dominant colors of an image, most common first."""
    bins = bin_pixels(pixels, channels)
    if not bins:
        return []
    colors = list(bins.keys())
    weights = [bins[c] for c in colors]
    clusters = weighted_kmeans(colors, weights, count, seed=seed)
    # merge near-duplicates so the palette shows distinct colors; the merged
    # color is the weighted average of the clusters it absorbs
    merged = []
    for rgb, w in clusters:
        for i, (mrgb, mw) in enumerate(merged):
            if delta_e(rgb, mrgb) < MERGE_DELTA_E:
                t = w / (mw + w)
                merged[i] = (quantize8(mix(mrgb, rgb, t)), mw + w)
                break
        else:
            merged.append((rgb, w))
    merged.sort(key=lambda cw: -cw[1])
    return merged


MERGE_DELTA_E = 12.0


def classify_image_colors(colors):
    """Roles for extracted colors: indices of dominant, secondary, accent, dark, light."""
    if not colors:
        return {}
    idx = list(range(len(colors)))
    rgb = [c[0] for c in colors]
    lum = [relative_luminance(c) for c in rgb]
    vivid = [chroma(c) * (0.35 + colors[i][1]) ** 0.3 for i, c in enumerate(rgb)]
    roles = {"dominant": 0, "secondary": 1 if len(colors) > 1 else 0}
    roles["accent"] = max(idx, key=lambda i: vivid[i])
    roles["dark"] = min(idx, key=lambda i: lum[i])
    roles["light"] = max(idx, key=lambda i: lum[i])
    return roles


def tokens_from_image(colors, mode="AUTO", intensity=1.0, accent_index=-1, harmony="COMPLEMENTARY"):
    """Theme tokens from extracted image colors.

    mode: AUTO (dark if the image is mostly dark), DARK or LIGHT.
    intensity scales the saturation of accents (0..2).
    accent_index: index into colors, or -1 for the most vivid color.
    """
    if not colors:
        raise ValueError("no colors extracted")
    roles = classify_image_colors(colors)
    rgbs = [c[0] for c in colors]
    if mode == "AUTO":
        avg = sum(relative_luminance(c) * w for c, w in colors) / (sum(w for _c, w in colors) or 1.0)
        dark = avg < 0.45
    else:
        dark = mode == "DARK"
    acc_i = accent_index if 0 <= accent_index < len(rgbs) else roles["accent"]
    accent = scale_saturation(rgbs[acc_i], intensity)
    if chroma(accent) < 0.08:  # grayscale image: keep a quiet accent
        accent = with_lightness(accent, 0.75 if dark else 0.35)
    dom = rgbs[roles["dominant"]]
    h, _l, s = to_hls(dom)
    background = from_hls(h, 0.13 if dark else 0.88, min(0.30, s * 0.6 * max(0.3, intensity)))
    # selection: the most vivid color whose hue differs from the accent
    selection = None
    others = sorted((i for i in range(len(rgbs)) if i != acc_i),
                    key=lambda i: -chroma(rgbs[i]))
    for i in others:
        if chroma(rgbs[i]) > 0.12 and hue_distance(rgbs[i], accent) > 35:
            selection = scale_saturation(rgbs[i], intensity)
            selection = with_lightness(selection, 0.45 if dark else 0.55)
            break
    tokens = derive_tokens(background, accent, harmony, selection=selection)
    return tokens


# ---------------------------------------------------------------------------
# Tiny raster canvas (preview icons, package preview.png)
# ---------------------------------------------------------------------------

class Canvas:
    """RGBA float canvas, rows stored top to bottom."""

    def __init__(self, width, height, color=(0.0, 0.0, 0.0, 1.0)):
        self.w = int(width)
        self.h = int(height)
        c = tuple(color) + ((1.0,) if len(color) == 3 else ())
        self.px = [list(c) for _ in range(self.w * self.h)]

    def rect(self, x0, y0, x1, y1, color):
        """Fill [x0, x1) x [y0, y1) with alpha blending; coordinates are clipped."""
        if color is None:
            return
        a = color[3] if len(color) > 3 else 1.0
        if a <= 0.0:
            return
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        y0, y1 = max(0, int(y0)), min(self.h, int(y1))
        r, g, b = color[0], color[1], color[2]
        for y in range(y0, y1):
            row = y * self.w
            for x in range(x0, x1):
                p = self.px[row + x]
                if a >= 1.0:
                    p[0], p[1], p[2] = r, g, b
                else:
                    p[0] = r * a + p[0] * (1 - a)
                    p[1] = g * a + p[1] * (1 - a)
                    p[2] = b * a + p[2] * (1 - a)

    def frame(self, x0, y0, x1, y1, color, width=1):
        self.rect(x0, y0, x1, y0 + width, color)
        self.rect(x0, y1 - width, x1, y1, color)
        self.rect(x0, y0, x0 + width, y1, color)
        self.rect(x1 - width, y0, x1, y1, color)

    def box(self, x0, y0, x1, y1, fill, outline=None):
        self.rect(x0, y0, x1, y1, fill)
        if outline is not None:
            self.frame(x0, y0, x1, y1, outline)

    def vgradient(self, x0, y0, x1, y1, top, bottom):
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        span = max(1, int(y1) - int(y0) - 1)
        for y in range(max(0, int(y0)), min(self.h, int(y1))):
            t = (y - int(y0)) / span
            self.rect(x0, y, x1, y + 1, tuple(top[i] + (bottom[i] - top[i]) * t for i in range(3)) + (1.0,))

    def blender_pixels(self):
        """Flat float list, bottom row first (Blender image / preview order)."""
        out = []
        for y in range(self.h - 1, -1, -1):
            row = y * self.w
            for x in range(self.w):
                p = self.px[row + x]
                out.extend((p[0], p[1], p[2], 1.0))
        return out

    def rgba8_rows(self):
        """Rows of RGBA bytes, top row first (PNG order)."""
        rows = []
        for y in range(self.h):
            row = bytearray()
            base = y * self.w
            for x in range(self.w):
                p = self.px[base + x]
                row.extend((int(round(clamp01(p[0]) * 255)), int(round(clamp01(p[1]) * 255)),
                            int(round(clamp01(p[2]) * 255)), 255))
            rows.append(bytes(row))
        return rows

# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Design Studio for Blender Theme Maker, plus the infrastructure shared by the
Smart Designer (btm_smart.py) and Theme Manager (btm_manager.py) pages.

Design Studio pages
-------------------
* Palette   - palette manager: 10 color tokens, harmony rules, saved palettes,
              favorite colors and an editable palette -> theme property mapping
* Preview   - Preview Studio: representative interface components drawn in the
              colors of any theme (current, saved, generated, image based...)
* Compare   - side-by-side theme comparison with a smart diff
* History   - undo/redo timeline, Before/After and named snapshots

Important separation: the real Blender theme is only ever changed through
the core live-preview engine (apply_values / run_theme_change). Previews here
are generated images of sample components and never touch the theme.
"""

import datetime
import os
import shutil
import time

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    IntVectorProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import Operator, PropertyGroup, UIList

try:
    from bpy_extras.io_utils import ExportHelper, ImportHelper
except Exception:  # pragma: no cover
    ExportHelper = ImportHelper = object

from . import blender_theme_maker as core
from . import btm_color as cl

icon = core.icon
ThemeMakerError = core.ThemeMakerError
report_error = core.report_error

PALETTE_FORMAT = "blender_theme_maker_palette"
PALETTE_SCHEMA = 1
SNAPSHOT_NAME_MAX = 48


def sstate(context=None):
    wm = (context or bpy.context).window_manager
    return getattr(wm, "btm_studio", None) if wm else None


def cstate(context=None):
    return core.get_state(context or bpy.context)


# ---------------------------------------------------------------------------
# Values helpers (raw theme values <-> display colors)
# ---------------------------------------------------------------------------

def display_rgba(values, path, fallback=(0.5, 0.5, 0.5, 1.0)):
    """Display (sRGB) RGBA of a color path in a values dict, or fallback."""
    d = core.DISCOVERY.by_path.get(path)
    v = values.get(path) if values else None
    if d is None or v is None or d.kind != "COLOR":
        return tuple(fallback) + ((1.0,) if len(fallback) == 3 else ())
    disp = core.value_to_display(v, d)
    return tuple(disp) + ((1.0,) if len(disp) == 3 else ())


def raw_color(path, rgb, alpha=None, like=None):
    """Raw property value for a display RGB, keeping alpha of `like` if given."""
    d = core.DISCOVERY.by_path[path]
    a = 1.0
    if alpha is not None:
        a = alpha
    elif like is not None and len(like) > 3:
        a = core.value_to_display(like, d)[3]
    return tuple(round(x, 5) for x in core.display_to_value(tuple(rgb[:3]) + (a,), d)[:d.size])


def hexa(rgba, alpha=False):
    return cl.rgb_to_hex(rgba[:3], rgba[3] if alpha and len(rgba) > 3 else None)


def first_path(paths):
    for p in paths:
        d = core.DISCOVERY.by_path.get(p)
        if d is not None and d.kind == "COLOR":
            return p
    return None


# ---------------------------------------------------------------------------
# Generated images (preview icons)
# ---------------------------------------------------------------------------

MAX_GENERATED_ICONS = 700


def canvas_icon(key, draw, size=64):
    """Icon id for a generated image. `draw(canvas)` is only called on a cache miss."""
    if bpy.app.background:
        return 0
    hit = core._ICON_CACHE.get(key)
    if hit:
        return hit
    try:
        if len(core._ICON_CACHE) > MAX_GENERATED_ICONS:
            core.release_color_icons()   # cheap to rebuild; keeps memory bounded
        if core._PREVIEWS is None:
            core._PREVIEWS = bpy.utils.previews.new()
        cv = cl.Canvas(size, size)
        draw(cv)
        pixels = cv.blender_pixels()
        prev = core._PREVIEWS.new(key)
        prev.icon_size = (size, size)
        prev.icon_pixels_float = pixels
        prev.image_size = (size, size)
        prev.image_pixels_float = pixels
        core._ICON_CACHE[key] = prev.icon_id
        return prev.icon_id
    except Exception:
        core.log("Could not create a preview image", exc=True)
        return 0


def image_thumbnail_icon(filepath):
    """Thumbnail of an image file through Blender's preview system."""
    if bpy.app.background or not filepath or not os.path.isfile(filepath):
        return 0
    try:
        key = f"img:{os.path.normcase(filepath)}:{int(os.path.getmtime(filepath))}"
        hit = core._ICON_CACHE.get(key)
        if hit:
            return hit
        if core._PREVIEWS is None:
            core._PREVIEWS = bpy.utils.previews.new()
        prev = core._PREVIEWS.load(key, filepath, "IMAGE")
        core._ICON_CACHE[key] = prev.icon_id
        return prev.icon_id
    except Exception:
        core.log("Could not load image thumbnail", exc=True)
        return 0


def swatch_icon(colors):
    return core.color_icon([tuple(c[:3]) + (1.0,) for c in colors]) if colors else 0


def sample_text_icon(fg_rgba, bg_rgba):
    """Small image: 'text' bars in fg drawn on bg (contrast preview)."""
    key = "txt_" + hexa(fg_rgba, True) + hexa(bg_rgba, True)

    def draw(cv):
        cv.rect(0, 0, cv.w, cv.h, bg_rgba[:3] + (1.0,))
        for i, frac in enumerate((0.8, 0.55, 0.7)):
            y = 14 + i * 14
            cv.rect(8, y, 8 + int((cv.w - 16) * frac), y + 5, fg_rgba)
    return canvas_icon(key, draw)


# ---------------------------------------------------------------------------
# Representative UI components (Preview Studio + package preview.png)
# ---------------------------------------------------------------------------
# Every drawer gets a rectangle and a color getter g(path) -> display RGBA, and
# may only use the paths it declares (they form the cache key).

UI = "user_interface."
VBG = ("view_3d.space.gradients.high_gradient", "view_3d.space.back")


def _text_bar(cv, x0, y0, x1, y1, color, frac=0.55, align="CENTER"):
    h = max(2, (y1 - y0) // 7)
    w = int((x1 - x0) * frac)
    cy = (y0 + y1) // 2
    tx = x0 + ((x1 - x0) - w) // 2 if align == "CENTER" else x0 + max(3, (x1 - x0) // 10)
    cv.rect(tx, cy - h // 2, tx + w, cy - h // 2 + h, color)


def _widget(cv, x0, y0, x1, y1, g, wcol, selected=False, frac=0.55):
    suffix = "_sel" if selected else ""
    cv.box(x0, y0, x1, y1, g(f"{UI}{wcol}.inner{suffix}"), g(f"{UI}{wcol}.outline{suffix}"))
    _text_bar(cv, x0, y0, x1, y1, g(f"{UI}{wcol}.text{suffix}"), frac)


def _wpaths(wcol, sel=False):
    s = "_sel" if sel else ""
    return [f"{UI}{wcol}.inner{s}", f"{UI}{wcol}.outline{s}", f"{UI}{wcol}.text{s}"]


def _vbg(g):
    return g(VBG[0]) if core.DISCOVERY.by_path.get(VBG[0]) else g(VBG[1])


def draw_panel(cv, x0, y0, x1, y1, g):
    cv.rect(x0, y0, x1, y1, g("properties.space.back"))
    p = max(2, (x1 - x0) // 10)
    px0, py0, px1, py1 = x0 + p, y0 + p, x1 - p, y1 - p
    cv.rect(px0, py0, px1, py1, g(UI + "panel_back"))
    hh = max(4, (py1 - py0) // 5)
    cv.rect(px0, py0, px1, py0 + hh, g(UI + "panel_header"))
    _text_bar(cv, px0, py0, px1, py0 + hh, g(UI + "panel_title"), 0.45, "LEFT")
    for i in range(3):
        yy = py0 + hh + (i + 1) * (py1 - py0 - hh) // 4
        _text_bar(cv, px0, yy - 4, px1, yy + 4, g(UI + "panel_text"), 0.6 - 0.12 * i, "LEFT")


def draw_button(cv, x0, y0, x1, y1, g, selected=False):
    cv.rect(x0, y0, x1, y1, g(UI + "panel_back"))
    m = (y1 - y0) // 3
    _widget(cv, x0 + 6, y0 + m, x1 - 6, y1 - m, g, "wcol_regular", selected)


def draw_selected_item(cv, x0, y0, x1, y1, g):
    cv.rect(x0, y0, x1, y1, g(UI + "panel_back"))
    rows = 4
    rh = (y1 - y0 - 8) // rows
    for i in range(rows):
        ry0 = y0 + 4 + i * rh
        sel = i == 1
        s = "_sel" if sel else ""
        cv.rect(x0 + 4, ry0, x1 - 4, ry0 + rh - 1, g(f"{UI}wcol_list_item.inner{s}"))
        _text_bar(cv, x0 + 4, ry0, x1 - 4, ry0 + rh, g(f"{UI}wcol_list_item.text{s}"), 0.55 - 0.08 * (i % 2), "LEFT")


def draw_dropdown(cv, x0, y0, x1, y1, g):
    cv.rect(x0, y0, x1, y1, g(UI + "panel_back"))
    m = (y1 - y0) // 3
    bx0, by0, bx1, by1 = x0 + 6, y0 + m, x1 - 6, y1 - m
    cv.box(bx0, by0, bx1, by1, g(UI + "wcol_menu.inner"), g(UI + "wcol_menu.outline"))
    _text_bar(cv, bx0, by0, bx1 - 10, by1, g(UI + "wcol_menu.text"), 0.55, "LEFT")
    ax = bx1 - 9
    cy = (by0 + by1) // 2
    item = g(UI + "wcol_menu.item")
    for i in range(4):  # small down arrow
        cv.rect(ax + i, cy - 2 + i, ax + 7 - i, cy - 1 + i, item)


def draw_menu(cv, x0, y0, x1, y1, g):
    cv.rect(x0, y0, x1, y1, _vbg(g))
    mx0, my0, mx1, my1 = x0 + 6, y0 + 4, x1 - 6, y1 - 4
    cv.box(mx0, my0, mx1, my1, g(UI + "wcol_menu_back.inner"), g(UI + "wcol_menu_back.outline"))
    rows = 5
    rh = (my1 - my0 - 4) // rows
    for i in range(rows):
        ry0 = my0 + 2 + i * rh
        if i == 2:
            cv.rect(mx0 + 2, ry0, mx1 - 2, ry0 + rh, g(UI + "wcol_menu_item.inner_sel"))
            _text_bar(cv, mx0 + 2, ry0, mx1 - 2, ry0 + rh, g(UI + "wcol_menu_item.text_sel"), 0.5, "LEFT")
        else:
            _text_bar(cv, mx0 + 2, ry0, mx1 - 2, ry0 + rh, g(UI + "wcol_menu_item.text"), 0.62 - 0.07 * i, "LEFT")


def draw_text_input(cv, x0, y0, x1, y1, g):
    cv.rect(x0, y0, x1, y1, g(UI + "panel_back"))
    m = (y1 - y0) // 3
    bx0, by0, bx1, by1 = x0 + 6, y0 + m, x1 - 6, y1 - m
    cv.box(bx0, by0, bx1, by1, g(UI + "wcol_text.inner"), g(UI + "wcol_text.outline"))
    _text_bar(cv, bx0, by0, bx1, by1, g(UI + "wcol_text.text"), 0.45, "LEFT")
    cx = bx0 + max(3, (bx1 - bx0) // 10) + int((bx1 - bx0) * 0.45) + 2
    cv.rect(cx, by0 + 3, cx + 1, by1 - 3, g(UI + "widget_text_cursor"))


def draw_sidebar(cv, x0, y0, x1, y1, g):
    cv.vgradient(x0, y0, x1, y1, _vbg(g), g("view_3d.space.gradients.gradient"))
    sx0 = x0 + int((x1 - x0) * 0.42)
    cv.rect(sx0, y0, x1, y1, g("regions.sidebars.back"))
    cv.rect(x1 - 6, y0, x1, y1, g("regions.sidebars.tab_back"))
    px0, px1 = sx0 + 3, x1 - 9
    cv.rect(px0, y0 + 4, px1, y0 + (y1 - y0) // 2, g(UI + "panel_back"))
    cv.rect(px0, y0 + 4, px1, y0 + 12, g(UI + "panel_header"))
    _text_bar(cv, px0, y0 + 4, px1, y0 + 12, g(UI + "panel_title"), 0.5, "LEFT")


def draw_editor(cv, x0, y0, x1, y1, g):
    cv.vgradient(x0, y0, x1, y1, _vbg(g), g("view_3d.space.gradients.gradient"))
    step = max(6, (x1 - x0) // 8)
    grid = g("view_3d.grid")
    for x in range(x0 + step // 2, x1, step):
        cv.rect(x, y0, x + 1, y1, grid)
    for y in range(y0 + step // 2, y1, step):
        cv.rect(x0, y, x1, y + 1, grid)
    cy = (y0 + y1) // 2 + step // 2
    cx = (x0 + x1) // 2
    cv.rect(x0, cy, x1, cy + 1, g(UI + "axis_x"))
    cv.rect(cx, y0, cx + 1, y1, g(UI + "axis_y"))
    w = (x1 - x0) // 5
    cv.frame(cx - w - 4, cy - w - 4, cx - 4, cy - 4, g("view_3d.object_selected"), 2)
    cv.frame(cx + 6, cy - w // 2 - 6, cx + 6 + w, cy + w // 2 - 6, g("view_3d.object_active"), 2)
    hh = max(5, (y1 - y0) // 8)
    cv.rect(x0, y0, x1, y0 + hh, g("view_3d.space.header"))
    _text_bar(cv, x0, y0, x1, y0 + hh, g("view_3d.space.header_text"), 0.35, "LEFT")


def draw_selection(cv, x0, y0, x1, y1, g):
    cv.vgradient(x0, y0, x1, y1, _vbg(g), g("view_3d.space.gradients.gradient"))
    m = (x1 - x0) // 5
    fx0, fy0, fx1, fy1 = x0 + m, y0 + m, x1 - m, y1 - m
    cv.rect(fx0, fy0, fx1, fy1, g("view_3d.face_select"))
    edge = g("view_3d.edge_select")
    cv.frame(fx0, fy0, fx1, fy1, edge, 2)
    cv.rect(fx0, (fy0 + fy1) // 2, fx1, (fy0 + fy1) // 2 + 1, g("view_3d.wire_edit"))
    v = g("view_3d.vertex_select")
    for vx, vy in ((fx0, fy0), (fx1, fy0), (fx0, fy1), (fx1, fy1)):
        cv.rect(vx - 2, vy - 2, vx + 3, vy + 3, v)


COMPONENTS = (
    ("PANEL", "Panel", draw_panel,
     ["properties.space.back", UI + "panel_back", UI + "panel_header", UI + "panel_title", UI + "panel_text"]),
    ("BUTTON", "Button", draw_button, [UI + "panel_back"] + _wpaths("wcol_regular")),
    ("ACTIVE_BUTTON", "Active Button", lambda cv, a, b, c, d, g: draw_button(cv, a, b, c, d, g, True),
     [UI + "panel_back"] + _wpaths("wcol_regular", True)),
    ("SELECTED_ITEM", "Selected Item", draw_selected_item,
     [UI + "panel_back", UI + "wcol_list_item.inner", UI + "wcol_list_item.text", UI + "wcol_list_item.inner_sel",
      UI + "wcol_list_item.text_sel"]),
    ("DROPDOWN", "Dropdown", draw_dropdown, [UI + "panel_back"] + _wpaths("wcol_menu") + [UI + "wcol_menu.item"]),
    ("MENU", "Menu", draw_menu,
     list(VBG) + [UI + "wcol_menu_back.inner", UI + "wcol_menu_back.outline", UI + "wcol_menu_item.inner_sel",
                  UI + "wcol_menu_item.text_sel", UI + "wcol_menu_item.text"]),
    ("TEXT_INPUT", "Text Input", draw_text_input,
     [UI + "panel_back"] + _wpaths("wcol_text") + [UI + "widget_text_cursor"]),
    ("SIDEBAR", "Sidebar", draw_sidebar,
     list(VBG) + ["view_3d.space.gradients.gradient", "regions.sidebars.back", "regions.sidebars.tab_back",
                  UI + "panel_back", UI + "panel_header", UI + "panel_title"]),
    ("EDITOR", "Editor", draw_editor,
     list(VBG) + ["view_3d.space.gradients.gradient", "view_3d.grid", UI + "axis_x", UI + "axis_y",
                  "view_3d.object_selected", "view_3d.object_active", "view_3d.space.header",
                  "view_3d.space.header_text"]),
    ("SELECTION", "Selection", draw_selection,
     list(VBG) + ["view_3d.space.gradients.gradient", "view_3d.face_select", "view_3d.edge_select",
                  "view_3d.wire_edit", "view_3d.vertex_select"]),
)
COMPONENT_IDS = tuple(c[0] for c in COMPONENTS)


def make_getter(values):
    def g(path, fallback=(0.5, 0.5, 0.5, 1.0)):
        return display_rgba(values, path, fallback)
    return g


def component_icon(comp, values):
    ident, _label, drawer, paths = comp
    g = make_getter(values)
    key = "cmp_" + ident + "".join(hexa(g(p), True) for p in paths)

    def draw(cv):
        drawer(cv, 0, 0, cv.w, cv.h, g)
    return canvas_icon(key, draw)


def component_codes(comp, values):
    """[(label, hex)] of the colors a component uses (existing paths only)."""
    out = []
    for p in comp[3]:
        d = core.DISCOVERY.by_path.get(p)
        if d is None or p not in values:
            continue
        out.append((d.label if d.struct_path.count(".") < 1 else f"{d.struct_path.split('.')[-1]} {d.label}",
                    hexa(display_rgba(values, p), d.size == 4)))
    return out


def render_preview_canvas(values, tokens=None, width=320, height=180):
    """Composite preview (package preview.png): editor, panel, widgets, palette."""
    g = make_getter(values)
    cv = cl.Canvas(width, height, (0.1, 0.1, 0.1, 1.0))
    split = int(width * 0.62)
    band = height - 22
    draw_editor(cv, 0, 0, split, band, g)
    draw_panel(cv, split, 0, width, band // 2, g)
    draw_button(cv, split, band // 2, width, band // 2 + band // 4, g)
    draw_button(cv, split, band // 2 + band // 4, width, band, g, True)
    colors = [tokens[k] for k in cl.TOKEN_IDS] if tokens else [
        display_rgba(values, p)[:3] for _l, paths in core.SWATCH_PATHS for p in paths[:1]]
    n = len(colors)
    for i, c in enumerate(colors):
        cv.rect(i * width // n, band, (i + 1) * width // n, height, tuple(c[:3]) + (1.0,))
    return cv


# ---------------------------------------------------------------------------
# Theme sources (current theme, presets, snapshots, generated candidates)
# ---------------------------------------------------------------------------
# A source id names a set of theme values:
#   CURRENT, SESSION, PALETTE, GENERATED, IMAGE, P:<preset id>, S:<snapshot file>

CANDIDATES = {}          # "GENERATED" / "IMAGE" -> {"tokens", "values", "name", ...}
_VALUES_CACHE = {}       # source id -> (key, values)


def snapshots_dir():
    return os.path.join(core.get_data_dir(), "snapshots")


def palettes_dir():
    return os.path.join(core.get_data_dir(), "palettes")


def source_label(src):
    if src == "CURRENT":
        return "Current Theme (live)"
    if src == "SESSION":
        return "Session Start"
    if src == "PALETTE":
        return "Working Palette"
    if src == "GENERATED":
        return "Generated Theme"
    if src == "IMAGE":
        return "Image Theme"
    if src.startswith("P:"):
        info = core.LIBRARY.get(src[2:])
        return info.name if info else "(missing theme)"
    if src.startswith("S:"):
        return "Snapshot: " + snapshot_label(src[2:])
    return src


def source_values(src):
    """Values dict for a source, or raise ThemeMakerError with a readable reason."""
    if src == "CURRENT":
        key = core.TRACKER.version
        hit = _VALUES_CACHE.get(src)
        if hit and hit[0] == key:
            return hit[1]
        values = core.capture_snapshot()
        _VALUES_CACHE[src] = (key, values)
        return values
    if src == "SESSION":
        return core.SNAPSHOTS.original
    if src == "PALETTE":
        st = sstate()
        if st is None:
            raise ThemeMakerError("Theme Maker is not ready.")
        tokens = working_tokens(st)
        key = tuple(sorted(cl.tokens_to_hex(tokens).items()))
        hit = _VALUES_CACHE.get(src)
        if hit and hit[0] == key:
            return hit[1]
        values = theme_from_tokens(tokens)
        _VALUES_CACHE[src] = (key, values)
        return values
    if src in ("GENERATED", "IMAGE"):
        cand = CANDIDATES.get(src)
        if not cand:
            raise ThemeMakerError(f"No {'generated' if src == 'GENERATED' else 'image'} theme yet.")
        return cand["values"]
    if src.startswith("P:"):
        info = core.LIBRARY.get(src[2:])
        if info is None:
            raise ThemeMakerError("This theme no longer exists.")
        key = (info.modified, info.filepath)
        hit = _VALUES_CACHE.get(src)
        if hit and hit[0] == key:
            return hit[1]
        values, _notes = core.LIBRARY.theme_values(info)
        _VALUES_CACHE[src] = (key, values)
        return values
    if src.startswith("S:"):
        path = snapshot_path(src[2:])
        key = os.path.getmtime(path) if os.path.isfile(path) else None
        hit = _VALUES_CACHE.get(src)
        if hit and hit[0] == key:
            return hit[1]
        values = core.load_theme_file(path).values
        _VALUES_CACHE[src] = (key, values)
        return values
    raise ThemeMakerError("Unknown theme source.")


def source_tokens(src):
    if src in ("GENERATED", "IMAGE") and src in CANDIDATES:
        return CANDIDATES[src]["tokens"]
    if src == "PALETTE":
        st = sstate()
        return working_tokens(st) if st else None
    return None


_SOURCE_ITEMS = {}


def source_items(include_candidates=True, include_snapshots=True, key="default"):
    items = [("CURRENT", "Current Theme (live)", "The theme Blender shows right now", icon("RADIOBUT_ON"), 0),
             ("SESSION", "Session Start", "The theme when this Blender session started", icon("TIME"), 1)]
    n = 2
    if include_candidates:
        for ident, label, desc, ic in (
                ("PALETTE", "Working Palette", "Full theme generated from the Design Studio palette", "COLOR"),
                ("GENERATED", "Generated Theme", "Latest Smart Generator result", "SHADERFX"),
                ("IMAGE", "Image Theme", "Latest Image to Theme result", "IMAGE_DATA")):
            items.append((ident, label, desc, icon(ic), n))
            n += 1
    items.append(None)
    for info in core.LIBRARY.presets:
        items.append((f"P:{info.id}", info.name, f"Theme preset '{info.name}'",
                      icon("PRESET") if info.builtin else icon("USER"), n))
        n += 1
    if include_snapshots:
        snaps = list_snapshots()
        if snaps:
            items.append(None)
        for fname, label, _created in snaps:
            items.append((f"S:{fname}", f"Snapshot: {label}", "Saved theme snapshot", icon("CAMERA_DATA"), n))
            n += 1
    _SOURCE_ITEMS[key] = items  # keep a reference: Blender requires it
    return items


def _preview_source_items(self, context):
    return source_items(key="preview")


def _compare_source_items(self, context):
    return source_items(key="compare")


def _access_source_items(self, context):
    items = [("CURRENT", "Current Theme (live)", "The theme Blender shows right now", icon("RADIOBUT_ON"), 0),
             ("PALETTE", "Working Palette", "Full theme generated from the Design Studio palette", icon("COLOR"), 1),
             ("GENERATED", "Generated Theme", "Latest Smart Generator result", icon("SHADERFX"), 2),
             ("IMAGE", "Image Theme", "Latest Image to Theme result", icon("IMAGE_DATA"), 3)]
    _SOURCE_ITEMS["access"] = items
    return items


def invalidate_caches():
    _VALUES_CACHE.clear()
    _COMPARE_CACHE.clear()
    from . import btm_smart
    btm_smart.invalidate()


def apply_values_as_change(label, values):
    """Apply values to the real theme as one undo step; returns (applied, skipped)."""
    if core.SNAPSHOTS.comparing:
        raise ThemeMakerError("Finish the Before/After comparison first.")
    result = core.run_theme_change(label, lambda: core.apply_values(values))
    return result


# ---------------------------------------------------------------------------
# Palette tokens, mapping and the working palette
# ---------------------------------------------------------------------------

_WIDGETS = ("wcol_regular", "wcol_tool", "wcol_toggle", "wcol_option", "wcol_menu", "wcol_text", "wcol_num",
            "wcol_numslider", "wcol_radio", "wcol_pulldown", "wcol_list_item", "wcol_menu_item", "wcol_box")

DEFAULT_TOKEN_MAPPING = {
    "primary": ["view_3d.object_active", "outliner.active_object", "view_3d.vertex_select",
                "view_3d.edge_select"],
    "secondary": ["view_3d.object_selected", "outliner.selected_object"],
    "accent": [UI + "widget_text_cursor", "view_3d.edge_mode_select", "regions.channels.text_selected"],
    "background": ["view_3d.space.gradients.high_gradient", "view_3d.space.back", "properties.space.back",
                   "image_editor.space.back"],
    "surface": [UI + "panel_back", UI + "panel_header", UI + "wcol_menu_back.inner"],
    "text": [f"{UI}{w}.text" for w in ("wcol_regular", "wcol_tool", "wcol_toggle", "wcol_option", "wcol_menu",
                                       "wcol_text", "wcol_num", "wcol_numslider", "wcol_pulldown")]
    + [UI + "panel_title", UI + "panel_text", "view_3d.space.text", "properties.space.text",
       "outliner.space.text", "text_editor.space.text"],
    "selection": [f"{UI}{w}.inner_sel" for w in ("wcol_regular", "wcol_tool", "wcol_toggle", "wcol_option",
                                                 "wcol_menu_item", "wcol_list_item", "wcol_menu_back",
                                                 "wcol_radio")] + ["outliner.active"],
    "grid": ["view_3d.grid", "view_3d.grid_major", "node_editor.grid", "image_editor.grid",
             "sequence_editor.grid", "graph_editor.grid", "dopesheet_editor.grid"],
    "highlight": ["view_3d.space.text_hi", "properties.space.text_hi", "outliner.space.text_hi",
                  "node_editor.space.text_hi", "text_editor.space.text_hi"],
    "border": [UI + "editor_border"] + [f"{UI}{w}.outline" for w in ("wcol_regular", "wcol_tool", "wcol_toggle",
                                                                    "wcol_option", "wcol_text", "wcol_menu",
                                                                    "wcol_box", "wcol_num")],
}


def valid_color_paths(paths):
    out = []
    for p in paths:
        d = core.DISCOVERY.by_path.get(p)
        if d is not None and d.kind == "COLOR" and p not in out:
            out.append(p)
    return out


def token_paths(token):
    """Real theme color paths a token is applied to (only paths this Blender has)."""
    custom = core.STATE["token_mapping"].get(token)
    return valid_color_paths(custom if custom is not None else DEFAULT_TOKEN_MAPPING.get(token, []))


def mapping_is_custom(token):
    return token in core.STATE["token_mapping"]


def apply_tokens_to_values(values, tokens, current=None):
    """New values dict where every mapped path gets its token color (alpha kept)."""
    out = dict(values)
    for tok in cl.TOKEN_IDS:
        if tok not in tokens:
            continue
        for p in token_paths(tok):
            like = out.get(p, (current or {}).get(p))
            out[p] = raw_color(p, tokens[tok], like=like)
    return out


def theme_from_tokens(tokens):
    """A complete theme: Blender's factory theme mapped onto the palette, then
    every token written to its mapped properties."""
    palette = cl.tokens_to_theme_palette(tokens)
    values = core.generate_theme_from_palette(core.validate_palette(palette), core.factory_reference())
    return ensure_grid_visible(apply_tokens_to_values(values, tokens))


GRID_MIN_CONTRAST = 1.32   # matches the Contrast page's grid guideline (1.3:1)


def ensure_grid_visible(values):
    """The viewport grid is semi-transparent, so its *effective* contrast is lower than its
    color's. Darken/lighten the grid color (alpha kept) until the blended grid stays visible."""
    path = "view_3d.grid"
    bg_path = first_path(VBG)
    if path not in values or bg_path is None or bg_path not in values or path not in core.DISCOVERY.by_path:
        return values
    rgba = display_rgba(values, path)
    bg = display_rgba(values, bg_path)[:3]
    alpha = rgba[3] if len(rgba) > 3 else 1.0
    target = 1.35
    rgb = tuple(rgba[:3])
    while cl.contrast_ratio(cl.composite(tuple(rgb) + (alpha,), bg), bg) < GRID_MIN_CONTRAST and target < 6.0:
        rgb, _ok = cl.fix_contrast(rgb, bg, target)
        target += 0.15
    out = dict(values)
    out[path] = raw_color(path, rgb, alpha=alpha)
    return out


def builtin_tokens(key):
    pal = core.BUILTIN_PALETTES[key]
    h = cl.hex_to_rgb
    t = cl.derive_tokens(h(pal["bg"]), h(pal["accent"]), "COMPLEMENTARY", text=h(pal["text"]),
                         selection=h(pal["select"]))
    t.update(primary=h(pal["accent"]), selection=h(pal["select"]), text=h(pal["text"]), background=h(pal["bg"]),
             surface=h(pal["panel"]), grid=h(pal["grid"]), border=h(pal["void"]))
    return {k: cl.quantize8(v) for k, v in t.items()}


DEFAULT_TOKENS = builtin_tokens("midnight_graphite")


def working_tokens(st):
    return {k: cl.quantize8(tuple(getattr(st, "tok_" + k))[:3]) for k in cl.TOKEN_IDS}


def working_tokens_rgba(st):
    return {k: tuple(getattr(st, "tok_" + k)) for k in cl.TOKEN_IDS}


_LOADED_TOKENS = {}   # token -> rgba when the palette was loaded (Reset Color)
_SUPPRESS_TOKEN_UPDATE = [False]


def set_working_tokens(st, tokens, remember=True):
    _SUPPRESS_TOKEN_UPDATE[0] = True
    try:
        for k in cl.TOKEN_IDS:
            if k in tokens:
                c = tuple(tokens[k])
                rgba = c[:3] + ((c[3],) if len(c) > 3 else (1.0,))
                setattr(st, "tok_" + k, rgba)
                if remember:
                    _LOADED_TOKENS[k] = rgba
    finally:
        _SUPPRESS_TOKEN_UPDATE[0] = False
    _VALUES_CACHE.pop("PALETTE", None)


def tokens_from_theme(values):
    """Read the current color of each token's first mapped property."""
    out = {}
    for k in cl.TOKEN_IDS:
        p = first_path(token_paths(k))
        out[k] = display_rgba(values, p)[:3] if p else DEFAULT_TOKENS[k]
    return out


def _on_token_edit(self, context):
    if _SUPPRESS_TOKEN_UPDATE[0]:
        return
    _VALUES_CACHE.pop("PALETTE", None)
    if self.live_palette and not core.SNAPSHOTS.comparing:
        # Live mapping: write the mapped colors straight into the theme. The
        # change tracker groups a whole color-picker drag into one undo step.
        values = apply_tokens_to_values({}, {k: v[:3] for k, v in working_tokens_rgba(self).items()},
                                        current=core.capture_snapshot())
        core.apply_values(values)
        core.schedule_tracker_check()


def _token_prop(ident, label, desc):
    return FloatVectorProperty(name=label, description=f"{desc} (palette color - not the theme itself)",
                               subtype="COLOR_GAMMA", size=4, min=0.0, max=1.0,
                               default=tuple(DEFAULT_TOKENS[ident]) + (1.0,), update=_on_token_edit)


def _token_items(self, context):
    return _TOKEN_ITEMS


_TOKEN_ITEMS = tuple((k, label, desc, icon("COLOR"), i) for i, (k, label, desc) in enumerate(cl.TOKENS))


def active_token_rgba(st):
    return tuple(getattr(st, "tok_" + st.active_token))


def _token_hex_get(self):
    return hexa(active_token_rgba(self), True)


_TOKEN_MESSAGE = {"text": "", "error": False}


def _token_hex_set(self, text):
    try:
        rgba = cl.hex_to_rgba(text)
        has_alpha = len(text.strip().lstrip("#")) in (4, 8)
    except ValueError as ex:
        _TOKEN_MESSAGE.update(text=f"{ex}. Use #RRGGBB or #RRGGBBAA.", error=True)
        return
    cur = active_token_rgba(self)
    if not has_alpha:
        rgba = rgba[:3] + (cur[3],)
    setattr(self, "tok_" + self.active_token, rgba)
    _TOKEN_MESSAGE.update(text=f"Set {self.active_token} to {hexa(rgba, has_alpha)}", error=False)


def _token_rgba_get(self):
    return tuple(int(round(c * 255)) for c in active_token_rgba(self))


def _token_rgba_set(self, values):
    setattr(self, "tok_" + self.active_token, tuple(max(0, min(255, int(v))) / 255.0 for v in values))


# Saved palettes ----------------------------------------------------------------

class PaletteInfo:
    __slots__ = ("id", "name", "builtin", "filepath", "tokens", "harmony", "modified")


class PaletteLibrary:
    def __init__(self):
        self.items = []
        self.by_id = {}
        self.errors = []

    def scan(self):
        self.items, self.by_id, self.errors = [], {}, []
        for key in core.BUILTIN_ORDER:
            if key in core.BUILTIN_PALETTES:
                p = PaletteInfo()
                p.id = f"builtin:{key}"
                p.name = core.BUILTIN_PALETTES[key]["name"]
                p.builtin = True
                p.filepath = ""
                p.tokens = builtin_tokens(key)
                p.harmony = "COMPLEMENTARY"
                p.modified = ""
                self._add(p)
        pdir = palettes_dir()
        if os.path.isdir(pdir):
            for fname in sorted(os.listdir(pdir), key=str.lower):
                if fname.lower().endswith(".json"):
                    self._load(os.path.join(pdir, fname))
        return self.items

    def _add(self, p):
        if p.id not in self.by_id:
            self.items.append(p)
            self.by_id[p.id] = p

    def _load(self, path):
        try:
            name, tokens, harmony, modified = read_palette_file(path)
        except ThemeMakerError as ex:
            self.errors.append((os.path.basename(path), str(ex)))
            return None
        p = PaletteInfo()
        p.id = "user:" + os.path.splitext(os.path.basename(path))[0]
        p.name = name
        p.builtin = False
        p.filepath = path
        p.tokens = tokens
        p.harmony = harmony
        p.modified = modified
        self._add(p)
        return p

    def find_by_name(self, name):
        for p in self.items:
            if p.name.lower() == name.lower():
                return p
        return None

    def unique_name(self, name):
        base = core.clean_text(name, core.MAX_NAME_LEN - 5, "My Palette")
        cand, n = base, 2
        while self.find_by_name(cand):
            cand = f"{base} ({n})"
            n += 1
        return cand

    def unique_path(self, name):
        slug = core.slugify(name)
        cand, n = os.path.join(palettes_dir(), slug + ".json"), 2
        while os.path.exists(cand):
            cand = os.path.join(palettes_dir(), f"{slug}_{n}.json")
            n += 1
        return cand


PALETTES = PaletteLibrary()


def palette_document(name, tokens_rgba, harmony):
    return {
        "format": PALETTE_FORMAT,
        "schema_version": PALETTE_SCHEMA,
        "name": core.clean_text(name, core.MAX_NAME_LEN, "Untitled Palette"),
        "harmony": harmony if harmony in cl.HARMONY_IDS else "COMPLEMENTARY",
        "modified": core.now_iso(),
        "addon_version": ".".join(str(v) for v in core.ADDON_VERSION),
        "color_encoding": "sRGB hex (display referred), #RRGGBB or #RRGGBBAA",
        "colors": {k: hexa(tuple(tokens_rgba[k]) + ((1.0,) if len(tokens_rgba[k]) == 3 else ()), True)
                   for k in cl.TOKEN_IDS},
    }


def read_palette_file(path):
    data = core.read_json_file(path)
    if not isinstance(data, dict) or data.get("format") != PALETTE_FORMAT:
        raise ThemeMakerError("This is not a Blender Theme Maker palette file.")
    colors = data.get("colors")
    if not isinstance(colors, dict):
        raise ThemeMakerError("The palette has no colors.")
    tokens = {}
    for k in cl.TOKEN_IDS:
        try:
            tokens[k] = cl.hex_to_rgba(colors.get(k))
        except ValueError:
            raise ThemeMakerError(f"The palette color '{k}' is missing or invalid.")
    harmony = data.get("harmony") if data.get("harmony") in cl.HARMONY_IDS else "COMPLEMENTARY"
    return (core.clean_text(data.get("name"), core.MAX_NAME_LEN, "Imported Palette"), tokens, harmony,
            core.clean_text(data.get("modified"), 40))


def _palette_fav_get(self):
    return self.palette_id in core.STATE["favorite_palettes"]


def _palette_fav_set(self, value):
    favs = [p for p in core.STATE["favorite_palettes"] if p != self.palette_id]
    if value:
        favs.append(self.palette_id)
    core.STATE["favorite_palettes"] = favs
    core.STATE.save_later()


class BTM_PaletteItem(PropertyGroup):
    palette_id: StringProperty()
    is_builtin: BoolProperty()
    is_favorite: BoolProperty(name="Favorite", description="Mark this palette as a favorite",
                              get=_palette_fav_get, set=_palette_fav_set)


class BTM_SnapshotItem(PropertyGroup):
    filename: StringProperty()
    created: StringProperty()


class BTM_ColorItem(PropertyGroup):
    color: FloatVectorProperty(name="Color", subtype="COLOR_GAMMA", size=3, min=0.0, max=1.0,
                               description="Extracted color (you can change it)")
    share: FloatProperty()
    role: StringProperty()


def refresh_palettes(st=None, select_id=None):
    st = st or sstate()
    PALETTES.scan()
    if st is None:
        return
    st.palettes.clear()
    index = 0
    favs = set(core.STATE["favorite_palettes"])
    ordered = sorted(PALETTES.items, key=lambda p: (0 if p.id in favs else 1, 0 if p.builtin else 1))
    for i, p in enumerate(ordered):
        it = st.palettes.add()
        it.name = p.name
        it.palette_id = p.id
        it.is_builtin = p.builtin
        if p.id == select_id:
            index = i
    st.palettes_index = index


def selected_palette(st):
    if st and 0 <= st.palettes_index < len(st.palettes):
        return PALETTES.by_id.get(st.palettes[st.palettes_index].palette_id)
    return None


# Snapshots --------------------------------------------------------------------

def list_snapshots():
    """[(filename, label, created iso)] newest first."""
    sdir = snapshots_dir()
    out = []
    if not os.path.isdir(sdir):
        return out
    try:
        files = [f for f in os.listdir(sdir) if f.lower().endswith(".json")]
    except OSError:
        return out
    for f in files:
        path = os.path.join(sdir, f)
        label = os.path.splitext(f)[0]
        created = ""
        try:
            with open(path, "r", encoding="utf-8") as fh:
                head = fh.read(4096)
            # cheap metadata read: the name and created fields come first
            import re
            m = re.search(r'"name":\s*"([^"]{0,80})"', head)
            c = re.search(r'"created":\s*"([^"]{0,40})"', head)
            label = m.group(1) if m else label
            created = c.group(1) if c else ""
        except OSError:
            continue
        out.append((f, label, created))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def snapshot_path(fname):
    return os.path.join(snapshots_dir(), os.path.basename(fname))


def snapshot_label(fname):
    for f, label, _c in list_snapshots():
        if f == fname:
            return label
    return os.path.splitext(fname)[0]


def create_snapshot(name, values=None):
    values = values if values is not None else core.capture_snapshot()
    name = core.clean_text(name, SNAPSHOT_NAME_MAX, "Snapshot")
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(snapshots_dir(), f"{stamp}_{core.slugify(name)}.json")
    n = 2
    while os.path.exists(path):
        path = os.path.join(snapshots_dir(), f"{stamp}_{core.slugify(name)}_{n}.json")
        n += 1
    doc = core.build_theme_document(values, name, "Theme snapshot created with Blender Theme Maker")
    doc["snapshot"] = True
    core.write_json_atomic(path, doc)
    core.HISTORY.mark(f"Snapshot created: {name}")
    return os.path.basename(path)


def refresh_snapshots(st=None, select=None):
    st = st or sstate()
    if st is None:
        return
    st.snapshots.clear()
    index = 0
    for i, (fname, label, created) in enumerate(list_snapshots()):
        it = st.snapshots.add()
        it.name = label
        it.filename = fname
        it.created = created
        if fname == select:
            index = i
    st.snapshots_index = index


def selected_snapshot(st):
    if st and 0 <= st.snapshots_index < len(st.snapshots):
        return st.snapshots[st.snapshots_index]
    return None


# ---------------------------------------------------------------------------
# Comparison engine
# ---------------------------------------------------------------------------

_COMPARE_CACHE = {}


def compare_sources(a, b):
    """Smart diff between two sources (cached).

    Returns dict(total, same, different=[(path, va, vb, delta_e or None)],
    by_section={section: count}).
    """
    va = source_values(a)
    vb = source_values(b)
    key = (a, b, id(va), id(vb), len(va), len(vb), core.TRACKER.version if "CURRENT" in (a, b) else 0)
    hit = _COMPARE_CACHE.get("last")
    if hit and hit[0] == key:
        return hit[1]
    diffs = []
    same = 0
    by_section = {}
    for path, x in va.items():
        y = vb.get(path)
        d = core.DISCOVERY.by_path.get(path)
        if y is None or d is None:
            continue
        if core.values_equal(x, y, d):
            same += 1
            continue
        de = None
        if d.kind == "COLOR":
            de = cl.delta_e(core.value_to_display(x, d)[:3], core.value_to_display(y, d)[:3])
            if de < 0.5 and abs((x[3] if len(x) > 3 else 1) - (y[3] if len(y) > 3 else 1)) < 0.01:
                same += 1
                continue
        diffs.append((path, x, y, de))
        by_section[d.section] = by_section.get(d.section, 0) + 1
    diffs.sort(key=lambda t: (-(t[3] or 0.0), t[0]))
    result = {"total": same + len(diffs), "same": same, "different": diffs, "by_section": by_section}
    _COMPARE_CACHE["last"] = (key, result)
    return result


_COMPARE_SECTION_ITEMS = []


def _compare_section_items(self, context):
    global _COMPARE_SECTION_ITEMS
    items = [("ALL", "All Categories", "Differences in every theme area", icon("WORLD"), 0)]
    for i, s in enumerate(core.DISCOVERY.sections):
        items.append((s, core.section_label(s), "", core.section_icon(s), i + 1))
    _COMPARE_SECTION_ITEMS = items
    return _COMPARE_SECTION_ITEMS


COMPARE_PAGE_SIZE = 10


# ---------------------------------------------------------------------------
# Studio state (one per window manager)
# ---------------------------------------------------------------------------

def _on_preview_change(self, context):
    core.redraw_all()


class BTM_StudioState(PropertyGroup):
    # --- palette -----------------------------------------------------------
    tok_primary: _token_prop("primary", "Primary", cl.TOKENS[0][2])
    tok_secondary: _token_prop("secondary", "Secondary", cl.TOKENS[1][2])
    tok_accent: _token_prop("accent", "Accent", cl.TOKENS[2][2])
    tok_background: _token_prop("background", "Background", cl.TOKENS[3][2])
    tok_surface: _token_prop("surface", "Surface", cl.TOKENS[4][2])
    tok_text: _token_prop("text", "Text", cl.TOKENS[5][2])
    tok_selection: _token_prop("selection", "Selection", cl.TOKENS[6][2])
    tok_grid: _token_prop("grid", "Grid", cl.TOKENS[7][2])
    tok_highlight: _token_prop("highlight", "Highlight", cl.TOKENS[8][2])
    tok_border: _token_prop("border", "Border", cl.TOKENS[9][2])
    active_token: EnumProperty(name="Palette Color", description="Palette color to edit and map",
                               items=_TOKEN_ITEMS, default="primary")
    token_hex: StringProperty(name="HEX", description="Color code, e.g. #E8A33D or #E8A33DFF",
                              get=_token_hex_get, set=_token_hex_set)
    token_rgba: IntVectorProperty(name="RGBA", size=4, min=0, max=255, description="Red, green, blue, alpha (0-255)",
                                  get=_token_rgba_get, set=_token_rgba_set)
    harmony: EnumProperty(name="Harmony", description="Color harmony rule",
                          items=tuple((r[0], r[1], r[2], i) for i, r in enumerate(cl.HARMONY_RULES)),
                          default="COMPLEMENTARY")
    palette_name: StringProperty(name="Palette", default="Midnight Graphite")
    palettes: CollectionProperty(type=BTM_PaletteItem)
    palettes_index: IntProperty(name="Palette")
    live_palette: BoolProperty(
        name="Live Mapping",
        description="Apply palette edits to the mapped theme colors immediately (undoable). "
                    "Off: the theme only changes when you click Apply",
        default=False)
    show_mapping: BoolProperty(name="Show Mapping", default=True)
    # --- preview -------------------------------------------------------------
    preview_source: EnumProperty(name="Preview Theme", description="Theme whose colors the samples use",
                                 items=_preview_source_items, update=_on_preview_change)
    preview_scale: FloatProperty(name="Preview Scale", min=1.5, max=8.0, default=3.5, step=50)
    show_codes: BoolProperty(name="Show Color Codes", default=False)
    show_labels: BoolProperty(name="Show Component Labels", default=True)
    # --- compare -------------------------------------------------------------
    compare_a: EnumProperty(name="Theme A", items=_compare_source_items)
    compare_b: EnumProperty(name="Theme B", items=_compare_source_items)
    compare_section: EnumProperty(name="Category", items=_compare_section_items)
    compare_search: StringProperty(name="Search", options={"TEXTEDIT_UPDATE"})
    compare_colors_only: BoolProperty(name="Colors Only", default=True)
    compare_page: IntProperty(min=0)
    compare_previews: BoolProperty(name="Side-by-Side Preview", default=True)
    # --- history / snapshots ----------------------------------------------------
    snapshots: CollectionProperty(type=BTM_SnapshotItem)
    snapshots_index: IntProperty(name="Snapshot")
    timeline_limit: IntProperty(name="Show", min=5, max=200, default=8,
                                description="How many timeline entries to show")
    # --- smart designer / manager (see btm_smart.py / btm_manager.py) ---------
    image_path: StringProperty(name="Image", subtype="FILE_PATH")
    image_colors: CollectionProperty(type=BTM_ColorItem)
    image_count: IntProperty(name="Palette Count", min=3, max=12, default=6,
                             description="How many dominant colors to extract")
    image_intensity: FloatProperty(name="Color Intensity", min=0.0, max=2.0, default=1.0,
                                   description="Saturation of the accent colors taken from the image")
    image_mode: EnumProperty(name="Dark / Light", items=(
        ("AUTO", "Auto", "Dark theme for dark images, light theme for bright images"),
        ("DARK", "Dark", "Always create a dark theme"),
        ("LIGHT", "Light", "Always create a light theme")), default="DARK")
    image_target: EnumProperty(name="Use Color As", items=(
        ("background", "Background", "Click a color to use it as the background"),
        ("primary", "Accent", "Click a color to use it as the accent (primary) color"),
        ("selection", "Selection", "Click a color to use it as the selection color"),
        ("text", "Text", "Click a color to use it as the text color")), default="primary")
    gen_style: EnumProperty(name="Theme Style",
                            items=tuple((k, v["label"], f"{v['label']} style", i) for i, (k, v) in
                                        enumerate(cl.STYLES.items())),
                            default="PROFESSIONAL_DARK", update=lambda s, c: _gen_style_update(s, c))
    gen_tone: EnumProperty(name="Tone", items=tuple((t[0], t[1], t[2], i) for i, t in enumerate(cl.TONES)),
                           default="AUTO", description="Make a dark or a light theme")
    gen_base: FloatVectorProperty(name="Base Color", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                                  default=cl.style_defaults("PROFESSIONAL_DARK")[0],
                                  description="Background base color")
    gen_accent: FloatVectorProperty(name="Accent Color", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                                    default=cl.style_defaults("PROFESSIONAL_DARK")[1])
    gen_brightness: FloatProperty(name="Brightness", min=-1.0, max=1.0, default=0.0)
    gen_contrast: FloatProperty(name="Contrast", min=0.5, max=2.0, default=1.0)
    gen_saturation: FloatProperty(name="Saturation", min=0.0, max=2.0, default=1.0)
    gen_harmony: EnumProperty(name="Color Harmony",
                              items=tuple((r[0], r[1], r[2], i) for i, r in enumerate(cl.HARMONY_RULES)),
                              default="COMPLEMENTARY")
    gen_complexity: EnumProperty(name="Palette Complexity",
                                 items=tuple((c[0], c[1], c[2], i) for i, c in enumerate(cl.COMPLEXITY)),
                                 default="BALANCED")
    gen_seed: IntProperty(name="Random Seed", min=0, max=999999, default=1,
                          description="Same options and seed always generate the same theme")
    gen_token: EnumProperty(name="Category", items=_TOKEN_ITEMS, default="accent",
                            description="Palette color changed by 'Randomize Selected Category'")
    access_source: EnumProperty(name="Analyze", items=_access_source_items)
    access_show_ignored: BoolProperty(name="Show Ignored", default=False)
    pkg_source: EnumProperty(name="Package", items=(
        ("SELECTED", "Selected Theme", "The theme selected in the Library"),
        ("CURRENT", "Current Colors", "The colors Blender shows right now")), default="SELECTED")
    pkg_version: StringProperty(name="Version", default="1.0", maxlen=16)
    pkg_description: StringProperty(name="Description", maxlen=core.MAX_DESCRIPTION_LEN,
                                    description="Leave empty to use the theme's description")
    pkg_apply_after: BoolProperty(name="Apply After Import", default=False)
    category_index: IntProperty(name="Category")


def _gen_style_update(self, context):
    base, accent, harmony = cl.style_defaults(self.gen_style)
    self.gen_base = base
    self.gen_accent = accent
    self.gen_harmony = harmony


# ---------------------------------------------------------------------------
# Operators - palette
# ---------------------------------------------------------------------------

def _st(op, context):
    st = sstate(context)
    if st is None:
        raise ThemeMakerError("Theme Maker is still starting. Try again in a moment.")
    return st


class BTM_OT_palette_load(Operator):
    """Load the selected palette into the working palette (the theme is not changed)"""
    bl_idname = "btm.palette_load"
    bl_label = "Load Palette"
    bl_options = {"REGISTER"}

    palette_id: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        st = sstate(context)
        p = PALETTES.by_id.get(self.palette_id) if self.palette_id else selected_palette(st)
        if st is None or p is None:
            return report_error(self, "Select a palette first.")
        set_working_tokens(st, p.tokens)
        st.palette_name = p.name
        st.harmony = p.harmony
        self.report({"INFO"}, f"Loaded palette '{p.name}'")
        return {"FINISHED"}


class BTM_OT_palette_from_theme(Operator):
    """Fill the working palette with the current theme colors (first mapped property of each color)"""
    bl_idname = "btm.palette_from_theme"
    bl_label = "Palette From Current Theme"
    bl_options = {"REGISTER"}

    def execute(self, context):
        st = sstate(context)
        if st is None:
            return {"CANCELLED"}
        core.TRACKER.commit_external()
        set_working_tokens(st, tokens_from_theme(core.capture_snapshot()))
        info = core.LIBRARY.get(core.STATE["active_preset"])
        st.palette_name = f"{info.name} Palette" if info else "Current Theme Palette"
        self.report({"INFO"}, "Palette taken from the current theme")
        return {"FINISHED"}


class BTM_OT_palette_save_as(Operator):
    """Save the working palette as a new palette you can reuse in any project"""
    bl_idname = "btm.palette_save_as"
    bl_label = "Save Palette As"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", maxlen=core.MAX_NAME_LEN)

    def invoke(self, context, event):
        st = sstate(context)
        self.name = PALETTES.unique_name((st.palette_name if st else "") or "My Palette")
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        st = sstate(context)
        name = core.clean_text(self.name, core.MAX_NAME_LEN)
        if st is None or not name:
            return report_error(self, "Please enter a palette name.")
        if PALETTES.find_by_name(name):
            return report_error(self, f"A palette named '{name}' already exists.")
        path = PALETTES.unique_path(name)
        try:
            core.write_json_atomic(path, palette_document(name, working_tokens_rgba(st), st.harmony))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        st.palette_name = name
        refresh_palettes(st, "user:" + os.path.splitext(os.path.basename(path))[0])
        self.report({"INFO"}, f"Saved palette '{name}'")
        return {"FINISHED"}


class BTM_OT_palette_save(Operator):
    """Save the working palette into the selected palette (built-in palettes ask for a new name)"""
    bl_idname = "btm.palette_save"
    bl_label = "Save Palette"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        p = selected_palette(sstate(context))
        if p is None or p.builtin:
            bpy.ops.btm.palette_save_as("INVOKE_DEFAULT")
            return {"CANCELLED"}
        return self.execute(context)

    def execute(self, context):
        st = sstate(context)
        p = selected_palette(st)
        if p is None or p.builtin:
            return report_error(self, "Built-in palettes are read-only. Use Save As.")
        try:
            core.write_json_atomic(p.filepath, palette_document(p.name, working_tokens_rgba(st), st.harmony))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        st.palette_name = p.name
        refresh_palettes(st, p.id)
        self.report({"INFO"}, f"Saved palette '{p.name}'")
        return {"FINISHED"}


class BTM_OT_palette_rename(Operator):
    """Rename the selected palette"""
    bl_idname = "btm.palette_rename"
    bl_label = "Rename Palette"
    bl_options = {"REGISTER"}

    name: StringProperty(name="New Name", maxlen=core.MAX_NAME_LEN)

    @classmethod
    def poll(cls, context):
        p = selected_palette(sstate(context))
        return p is not None and not p.builtin

    def invoke(self, context, event):
        self.name = selected_palette(sstate(context)).name
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        st = sstate(context)
        p = selected_palette(st)
        name = core.clean_text(self.name, core.MAX_NAME_LEN)
        if p is None or p.builtin or not name:
            return report_error(self, "Select one of your palettes and enter a name.")
        other = PALETTES.find_by_name(name)
        if other and other.id != p.id:
            return report_error(self, f"A palette named '{name}' already exists.")
        try:
            data = core.read_json_file(p.filepath)
            data["name"] = name
            data["modified"] = core.now_iso()
            new_path = PALETTES.unique_path(name)
            core.write_json_atomic(new_path, data)
            if os.path.normcase(new_path) != os.path.normcase(p.filepath):
                os.remove(p.filepath)
        except (ThemeMakerError, OSError) as ex:
            return report_error(self, f"Rename failed: {ex}")
        new_id = "user:" + os.path.splitext(os.path.basename(new_path))[0]
        core.STATE["favorite_palettes"] = [new_id if x == p.id else x for x in core.STATE["favorite_palettes"]]
        core.STATE.save_later()
        if st.palette_name == p.name:
            st.palette_name = name
        refresh_palettes(st, new_id)
        self.report({"INFO"}, f"Renamed palette to '{name}'")
        return {"FINISHED"}


class BTM_OT_palette_duplicate(Operator):
    """Make an editable copy of the selected palette"""
    bl_idname = "btm.palette_duplicate"
    bl_label = "Duplicate Palette"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return selected_palette(sstate(context)) is not None

    def execute(self, context):
        st = sstate(context)
        p = selected_palette(st)
        name = PALETTES.unique_name(f"{p.name} Copy")
        path = PALETTES.unique_path(name)
        tokens = {k: tuple(v) + ((1.0,) if len(v) == 3 else ()) for k, v in p.tokens.items()}
        try:
            core.write_json_atomic(path, palette_document(name, tokens, p.harmony))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        refresh_palettes(st, "user:" + os.path.splitext(os.path.basename(path))[0])
        self.report({"INFO"}, f"Created palette '{name}'")
        return {"FINISHED"}


class BTM_OT_palette_delete(Operator):
    """Delete the selected palette (moved to the Theme Maker trash folder)"""
    bl_idname = "btm.palette_delete"
    bl_label = "Delete Palette"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        p = selected_palette(sstate(context))
        return p is not None and not p.builtin

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        st = sstate(context)
        p = selected_palette(st)
        if p is None or p.builtin:
            return report_error(self, "Built-in palettes can't be deleted.")
        if not move_to_trash(p.filepath):
            return report_error(self, "The palette file could not be deleted.")
        core.STATE["favorite_palettes"] = [x for x in core.STATE["favorite_palettes"] if x != p.id]
        core.STATE.save_later()
        refresh_palettes(st)
        self.report({"INFO"}, f"Deleted palette '{p.name}' (a copy is kept in the trash folder)")
        return {"FINISHED"}


def move_to_trash(path):
    trash = os.path.join(core.get_data_dir(), "trash")
    try:
        os.makedirs(trash, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.move(path, os.path.join(trash, f"{stamp}_{os.path.basename(path)}"))
        return True
    except OSError:
        return False


class BTM_OT_palette_export(Operator, ExportHelper):
    """Export the working palette as a .json file to use in other projects or share"""
    bl_idname = "btm.palette_export"
    bl_label = "Export Palette"
    bl_options = {"REGISTER"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        st = sstate(context)
        self.filepath = core.slugify((st.palette_name if st else "") or "palette") + "_palette.json"
        return super().invoke(context, event)

    def execute(self, context):
        st = sstate(context)
        path = bpy.path.ensure_ext(self.filepath, ".json")
        try:
            core.write_json_atomic(path, palette_document(st.palette_name or "Palette", working_tokens_rgba(st),
                                                          st.harmony))
        except ThemeMakerError as ex:
            return report_error(self, f"Export failed: {ex}")
        self.report({"INFO"}, f"Exported palette to {path}")
        return {"FINISHED"}


class BTM_OT_palette_import(Operator, ImportHelper):
    """Import a palette .json file into your palettes"""
    bl_idname = "btm.palette_import"
    bl_label = "Import Palette"
    bl_options = {"REGISTER"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        st = sstate(context)
        try:
            name, tokens, harmony, _m = read_palette_file(self.filepath)
            name = PALETTES.unique_name(name)
            path = PALETTES.unique_path(name)
            core.write_json_atomic(path, palette_document(name, tokens, harmony))
        except ThemeMakerError as ex:
            return report_error(self, f"Import failed: {ex}")
        new_id = "user:" + os.path.splitext(os.path.basename(path))[0]
        refresh_palettes(st, new_id)
        set_working_tokens(st, tokens)
        st.palette_name = name
        st.harmony = harmony
        self.report({"INFO"}, f"Imported palette '{name}'")
        return {"FINISHED"}


class BTM_OT_harmony_apply(Operator):
    """Suggest the other palette colors from the Primary color using the harmony rule"""
    bl_idname = "btm.harmony_apply"
    bl_label = "Apply Harmony"
    bl_options = {"REGISTER"}

    def execute(self, context):
        st = sstate(context)
        tokens = working_tokens(st)
        hc = cl.harmony_colors(tokens["primary"], st.harmony)
        new = dict(tokens)
        new["secondary"] = cl.fix_contrast(hc[1], tokens["background"], cl.WCAG_UI)[0]
        new["accent"] = cl.fix_contrast(hc[2], tokens["background"], cl.WCAG_UI)[0]
        new["selection"] = cl.quantize8(cl.with_lightness(hc[3], 0.45 if cl.is_dark(tokens) else 0.6))
        set_working_tokens(st, {k: cl.quantize8(v) for k, v in new.items()}, remember=False)
        _on_token_edit(st, context)
        self.report({"INFO"}, f"{dict((r[0], r[1]) for r in cl.HARMONY_RULES)[st.harmony]} harmony applied "
                              "to Secondary, Accent and Selection")
        return {"FINISHED"}


class BTM_OT_token_copy_hex(Operator):
    """Copy the palette color code to the clipboard"""
    bl_idname = "btm.token_copy_hex"
    bl_label = "Copy HEX"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        st = sstate(context)
        context.window_manager.clipboard = st.token_hex
        self.report({"INFO"}, f"Copied {st.token_hex}")
        return {"FINISHED"}


class BTM_OT_token_paste_hex(Operator):
    """Paste a color code from the clipboard into the palette color"""
    bl_idname = "btm.token_paste_hex"
    bl_label = "Paste HEX"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        st = sstate(context)
        text = (context.window_manager.clipboard or "").strip()[:20]
        try:
            cl.hex_to_rgba(text)
        except ValueError as ex:
            return report_error(self, f"Clipboard: {ex}")
        st.token_hex = text
        return {"FINISHED"}


class BTM_OT_token_reset(Operator):
    """Reset this palette color to its value when the palette was loaded"""
    bl_idname = "btm.token_reset"
    bl_label = "Reset Color"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        st = sstate(context)
        tok = st.active_token
        rgba = _LOADED_TOKENS.get(tok, tuple(DEFAULT_TOKENS[tok]) + (1.0,))
        setattr(st, "tok_" + tok, rgba)
        return {"FINISHED"}


class BTM_OT_favorite_color(Operator):
    """Add the palette color to (or remove it from) your favorite colors"""
    bl_idname = "btm.favorite_color"
    bl_label = "Favorite Color"
    bl_options = {"REGISTER", "INTERNAL"}

    hex: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        st = sstate(context)
        code = (self.hex or hexa(active_token_rgba(st))).upper()
        favs = core.STATE["favorite_colors"]
        if code in favs:
            favs.remove(code)
            self.report({"INFO"}, f"Removed {code} from favorite colors")
        else:
            favs.insert(0, code)
            del favs[24:]
            self.report({"INFO"}, f"Added {code} to favorite colors")
        core.STATE.save_later()
        return {"FINISHED"}


class BTM_OT_use_favorite_color(Operator):
    """Use this favorite color for the selected palette color"""
    bl_idname = "btm.use_favorite_color"
    bl_label = "Use Favorite Color"
    bl_options = {"REGISTER", "INTERNAL"}

    hex: StringProperty()

    def execute(self, context):
        st = sstate(context)
        try:
            rgb = cl.hex_to_rgb(self.hex)
        except ValueError as ex:
            return report_error(self, str(ex))
        cur = active_token_rgba(st)
        setattr(st, "tok_" + st.active_token, tuple(rgb) + (cur[3],))
        return {"FINISHED"}


class BTM_OT_select_token(Operator):
    """Select this palette color to edit it and see where it is applied"""
    bl_idname = "btm.select_token"
    bl_label = "Select Palette Color"
    bl_options = {"REGISTER", "INTERNAL"}

    token: StringProperty()

    def execute(self, context):
        st = sstate(context)
        if self.token in cl.TOKEN_IDS:
            st.active_token = self.token
        return {"FINISHED"}


_ALL_COLOR_ITEMS = []


def _all_color_items(self, context):
    global _ALL_COLOR_ITEMS
    core.ensure_discovery()
    items = []
    for i, d in enumerate(x for x in core.DISCOVERY.descs if x.kind == "COLOR"):
        items.append((d.path, f"{core.section_label(d.section)} › {d.group_label} › {d.label}", d.path, i))
    _ALL_COLOR_ITEMS = items
    return _ALL_COLOR_ITEMS


class BTM_OT_mapping_add(Operator):
    """Apply the selected palette color to another theme property (search all theme colors)"""
    bl_idname = "btm.mapping_add"
    bl_label = "Add Theme Property"
    bl_options = {"REGISTER", "INTERNAL"}
    bl_property = "path"

    path: EnumProperty(name="Theme Color", items=_all_color_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        st = sstate(context)
        d = core.DISCOVERY.by_path.get(self.path)
        if d is None or d.kind != "COLOR":
            return report_error(self, "That theme color is not available.")
        tok = st.active_token
        paths = token_paths(tok)
        if self.path not in paths:
            paths.append(self.path)
        core.STATE["token_mapping"][tok] = paths
        core.STATE.save_later()
        _VALUES_CACHE.pop("PALETTE", None)
        self.report({"INFO"}, f"{tok.title()} now also applies to {d.label}")
        return {"FINISHED"}


class BTM_OT_mapping_remove(Operator):
    """Stop applying the palette color to this theme property"""
    bl_idname = "btm.mapping_remove"
    bl_label = "Remove From Mapping"
    bl_options = {"REGISTER", "INTERNAL"}

    token: StringProperty()
    path: StringProperty()

    def execute(self, context):
        paths = [p for p in token_paths(self.token) if p != self.path]
        core.STATE["token_mapping"][self.token] = paths
        core.STATE.save_later()
        _VALUES_CACHE.pop("PALETTE", None)
        return {"FINISHED"}


class BTM_OT_mapping_reset(Operator):
    """Restore the default theme properties for this palette color"""
    bl_idname = "btm.mapping_reset"
    bl_label = "Reset Mapping"
    bl_options = {"REGISTER", "INTERNAL"}

    token: StringProperty()

    def execute(self, context):
        core.STATE["token_mapping"].pop(self.token, None)
        core.STATE.save_later()
        _VALUES_CACHE.pop("PALETTE", None)
        return {"FINISHED"}


class BTM_OT_palette_apply(Operator):
    """Apply the palette to the real Blender theme (one undo step)"""
    bl_idname = "btm.palette_apply"
    bl_label = "Apply Palette"
    bl_options = {"REGISTER"}

    mode: EnumProperty(items=(
        ("MAPPED", "Mapped Colors Only", "Only the theme properties listed in the palette mapping change"),
        ("FULL", "Full Theme", "Generate a complete theme from the palette (all editors), then apply the mapping"),
    ), default="MAPPED")

    def execute(self, context):
        st = sstate(context)
        tokens = working_tokens(st)
        try:
            if self.mode == "FULL":
                values = theme_from_tokens(tokens)
            else:
                values = apply_tokens_to_values({}, tokens, current=core.capture_snapshot())
            applied, skipped = apply_values_as_change(f"Palette applied: {st.palette_name or 'palette'}", values)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        msg = f"Palette applied ({applied} theme values)"
        if skipped:
            self.report({"WARNING"}, msg + ". " + core.describe_skipped(skipped))
        else:
            self.report({"INFO"}, msg + ". Undo restores the previous colors.")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Operators - preview / compare / history / snapshots
# ---------------------------------------------------------------------------

class BTM_OT_preview_refresh(Operator):
    """Re-read the theme colors and redraw the preview"""
    bl_idname = "btm.preview_refresh"
    bl_label = "Refresh Preview"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        invalidate_caches()
        core.redraw_all()
        return {"FINISHED"}


class BTM_OT_preview_reset(Operator):
    """Reset the preview options (theme, scale, labels, color codes)"""
    bl_idname = "btm.preview_reset"
    bl_label = "Reset Preview"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        st = sstate(context)
        st.preview_source = "CURRENT"
        st.preview_scale = 3.5
        st.show_codes = False
        st.show_labels = True
        return {"FINISHED"}


class BTM_OT_open_preview(Operator):
    """Show this theme in the Preview Studio (the real theme is not changed)"""
    bl_idname = "btm.open_preview"
    bl_label = "Preview Theme"
    bl_options = {"REGISTER", "INTERNAL"}

    source: StringProperty()

    def execute(self, context):
        st = sstate(context)
        try:
            source_values(self.source)
            st.preview_source = self.source
        except (ThemeMakerError, TypeError) as ex:
            return report_error(self, str(ex))
        core.goto_page(cstate(context), "DESIGN", "PREVIEW")
        return {"FINISHED"}


def apply_source(op, src):
    """Apply any theme source to the real theme (undoable)."""
    if src == "CURRENT":
        op.report({"INFO"}, "This theme is already shown.")
        return {"CANCELLED"}
    if src.startswith("P:"):
        return bpy.ops.btm.apply_preset(preset_id=src[2:])
    try:
        values = source_values(src)
        applied, skipped = apply_values_as_change(f"Apply {source_label(src)}", values)
    except ThemeMakerError as ex:
        return report_error(op, str(ex))
    msg = f"Applied {source_label(src)} ({applied} values). Undo restores the previous colors."
    op.report({"WARNING"} if skipped else {"INFO"}, msg + (" " + core.describe_skipped(skipped) if skipped else ""))
    return {"FINISHED"}


class BTM_OT_apply_source(Operator):
    """Apply this theme to Blender's interface (Undo restores the previous colors)"""
    bl_idname = "btm.apply_source"
    bl_label = "Apply Theme"
    bl_options = {"REGISTER"}

    source: StringProperty()

    def execute(self, context):
        return apply_source(self, self.source)


class BTM_OT_compare_swap(Operator):
    """Swap Theme A and Theme B"""
    bl_idname = "btm.compare_swap"
    bl_label = "Swap A / B"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        st = sstate(context)
        a, b = st.compare_a, st.compare_b
        st.compare_a, st.compare_b = b, a
        st.compare_page = 0
        return {"FINISHED"}


class BTM_OT_compare_page(Operator):
    """Show more differences"""
    bl_idname = "btm.compare_page"
    bl_label = "Change Page"
    bl_options = {"REGISTER", "INTERNAL"}

    delta: IntProperty()

    def execute(self, context):
        st = sstate(context)
        st.compare_page = max(0, st.compare_page + self.delta)
        return {"FINISHED"}


class BTM_OT_compare_section(Operator):
    """Only show the differences of this category"""
    bl_idname = "btm.compare_section"
    bl_label = "Filter Category"
    bl_options = {"REGISTER", "INTERNAL"}

    section: StringProperty()

    def execute(self, context):
        st = sstate(context)
        st.compare_section = self.section
        st.compare_page = 0
        return {"FINISHED"}


class BTM_OT_compare_with(Operator):
    """Compare this theme with another"""
    bl_idname = "btm.compare_with"
    bl_label = "Compare"
    bl_options = {"REGISTER", "INTERNAL"}

    a: StringProperty()
    b: StringProperty(default="CURRENT")

    def execute(self, context):
        st = sstate(context)
        try:
            st.compare_a = self.a
            st.compare_b = self.b
        except TypeError:
            return report_error(self, "That theme is not available for comparison.")
        st.compare_page = 0
        core.goto_page(cstate(context), "DESIGN", "COMPARE")
        return {"FINISHED"}


class BTM_OT_history_goto(Operator):
    """Restore the theme to the state right after this step (later steps can be redone)"""
    bl_idname = "btm.history_goto"
    bl_label = "Restore This State"
    bl_options = {"REGISTER"}

    index: IntProperty()

    def execute(self, context):
        if core.SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        core.TRACKER.commit_external()
        if not 0 <= self.index < len(core.HISTORY.undo_stack):
            return report_error(self, "This history step no longer exists.")
        n = core.HISTORY.goto(self.index)
        core.TRACKER.reset_baseline()
        self.report({"INFO"}, f"Went back {n} step(s). Redo moves forward again.")
        return {"FINISHED"}


class BTM_OT_history_clear(Operator):
    """Clear the undo/redo history (the current colors are kept)"""
    bl_idname = "btm.history_clear"
    bl_label = "Clear History"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        core.TRACKER.commit_external()
        core.HISTORY.clear()
        self.report({"INFO"}, "History cleared")
        return {"FINISHED"}


_EXPANDED_HISTORY = set()


class BTM_OT_history_details(Operator):
    """Show or hide the changed values of this step"""
    bl_idname = "btm.history_details"
    bl_label = "Details"
    bl_options = {"REGISTER", "INTERNAL"}

    key: StringProperty()

    def execute(self, context):
        if self.key in _EXPANDED_HISTORY:
            _EXPANDED_HISTORY.discard(self.key)
        else:
            _EXPANDED_HISTORY.add(self.key)
        return {"FINISHED"}


class BTM_OT_snapshot_create(Operator):
    """Save the current theme as a named snapshot (kept on disk)"""
    bl_idname = "btm.snapshot_create"
    bl_label = "Create Snapshot"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", maxlen=SNAPSHOT_NAME_MAX)

    def invoke(self, context, event):
        self.name = f"Snapshot {datetime.datetime.now().strftime('%H:%M')}"
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        if core.SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        core.TRACKER.commit_external()
        try:
            fname = create_snapshot(self.name)
        except ThemeMakerError as ex:
            return report_error(self, f"Snapshot failed: {ex}")
        refresh_snapshots(sstate(context), fname)
        self.report({"INFO"}, f"Snapshot '{self.name}' created")
        return {"FINISHED"}


class BTM_OT_snapshot_restore(Operator):
    """Restore the theme from the selected snapshot (one undo step)"""
    bl_idname = "btm.snapshot_restore"
    bl_label = "Restore Snapshot"
    bl_options = {"REGISTER"}

    filename: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        st = sstate(context)
        snap = self.filename or (selected_snapshot(st).filename if selected_snapshot(st) else "")
        if not snap:
            return report_error(self, "Select a snapshot first.")
        try:
            pt = core.load_theme_file(snapshot_path(snap))
            applied, skipped = apply_values_as_change(f"Restore snapshot '{pt.name}'", pt.values)
        except ThemeMakerError as ex:
            return report_error(self, f"Snapshot could not be restored: {ex}")
        self.report({"INFO"}, f"Restored snapshot '{pt.name}' ({applied} values). Undo brings back your colors.")
        return {"FINISHED"}


class BTM_OT_snapshot_delete(Operator):
    """Delete the selected snapshot (moved to the Theme Maker trash folder)"""
    bl_idname = "btm.snapshot_delete"
    bl_label = "Delete Snapshot"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return selected_snapshot(sstate(context)) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        st = sstate(context)
        snap = selected_snapshot(st)
        if snap is None:
            return {"CANCELLED"}
        name = snap.name
        if not move_to_trash(snapshot_path(snap.filename)):
            return report_error(self, "The snapshot could not be deleted.")
        for key in ("compare_a", "compare_b", "preview_source"):
            if getattr(st, key) == f"S:{snap.filename}":
                setattr(st, key, "CURRENT")
        refresh_snapshots(st)
        self.report({"INFO"}, f"Deleted snapshot '{name}'")
        return {"FINISHED"}


class BTM_UL_palettes(UIList):
    def draw_item(self, context, layout, data, item, icon_value, active_data, active_propname, index):
        row = layout.row(align=True)
        row.label(text=item.name, icon=icon("COLOR") if item.is_builtin else icon("USER"))
        p = PALETTES.by_id.get(item.palette_id)
        if p is not None:
            ic = swatch_icon([p.tokens[k] for k in ("background", "surface", "primary", "selection", "text")])
            if ic:
                row.label(text="", icon_value=ic)
        row.prop(item, "is_favorite", text="", emboss=False,
                 icon=icon("SOLO_ON") if item.is_favorite else icon("SOLO_OFF"))

    def draw_filter(self, context, layout):
        layout.prop(self, "filter_name", text="", icon=icon("VIEWZOOM"))


class BTM_UL_snapshots(UIList):
    def draw_item(self, context, layout, data, item, icon_value, active_data, active_propname, index):
        row = layout.row(align=True)
        row.label(text=item.name, icon=icon("CAMERA_DATA"))
        sub = row.row()
        sub.alignment = "RIGHT"
        sub.enabled = False
        stamp = item.created.replace("T", " ")
        sub.label(text=stamp[5:16] if core.region_is_narrow(context) else stamp[:16])

    def draw_filter(self, context, layout):
        layout.prop(self, "filter_name", text="", icon=icon("VIEWZOOM"))


# ---------------------------------------------------------------------------
# Drawing - Design Studio
# ---------------------------------------------------------------------------

def hint(layout, text, ic="INFO"):
    """Secondary information: one greyed line."""
    core.subtle(layout, text, ic)


def color_chip(layout, rgba, text=""):
    ic = swatch_icon([rgba])
    if ic:
        layout.label(text=text, icon_value=ic)
    else:
        layout.label(text=text)


def draw_palette_page(layout, context, st):
    tok = st.active_token
    tlabel = dict((t[0], t[1]) for t in cl.TOKENS)[tok]

    # 1. The palette: ten colors, click one to edit it --------------------------------
    box = layout.box()
    head = box.row(align=True)
    head.label(text=st.palette_name or "Untitled Palette", icon=icon("COLOR"))
    live = head.row(align=True)
    live.alignment = "RIGHT"
    live.prop(st, "live_palette", text="Live", toggle=True,
              icon=icon("RADIOBUT_ON" if st.live_palette else "RADIOBUT_OFF"))
    grid = box.grid_flow(row_major=True, columns=5, even_columns=True, align=True)
    for t, label, _d in cl.TOKENS:
        col = grid.column(align=True)
        col.prop(st, "tok_" + t, text="")
        sel = tok == t
        col.operator("btm.select_token", text=label[:10], emboss=sel, depress=sel).token = t

    # 2. Selected color ----------------------------------------------------------------
    ed = box.column(align=True)
    ed.separator()
    row = ed.row(align=True)
    row.label(text=f"{core.tr('Selected')}: {core.tr(tlabel)}", icon=icon("EYEDROPPER"))
    fav = hexa(active_token_rgba(st)).upper() in core.STATE["favorite_colors"]
    tools = row.row(align=True)
    tools.alignment = "RIGHT"
    tools.operator("btm.favorite_color", text="", icon=icon("SOLO_ON") if fav else icon("SOLO_OFF"), emboss=False)
    tools.operator("btm.token_reset", text="", icon=icon("LOOP_BACK"), emboss=False)
    if core.region_is_narrow(context):
        big = ed.row(align=True)
        big.scale_y = 1.5
        big.prop(st, "tok_" + tok, text="")
        vals = ed.column(align=True)
    else:
        split = ed.split(factor=0.3, align=True)
        big = split.row(align=True)
        big.scale_y = 2.0
        big.prop(st, "tok_" + tok, text="")
        vals = split.column(align=True)
    row = vals.row(align=True)
    row.prop(st, "token_hex", text="HEX")
    row.operator("btm.token_copy_hex", text="", icon=icon("COPYDOWN"))
    row.operator("btm.token_paste_hex", text="", icon=icon("PASTEDOWN"))
    row = vals.row(align=True)
    for i, ch in enumerate("RGBA"):
        row.prop(st, "token_rgba", index=i, text=ch)
    if _TOKEN_MESSAGE["text"]:
        msg = ed.row()
        msg.alert = _TOKEN_MESSAGE["error"]
        msg.label(text=_TOKEN_MESSAGE["text"], icon=icon("ERROR") if _TOKEN_MESSAGE["error"] else icon("CHECKMARK"))
    favs = core.STATE["favorite_colors"]
    if favs:
        row = ed.row(align=True)
        row.label(text="", icon=icon("SOLO_ON"))
        for code in favs[:12]:
            try:
                rgb = cl.hex_to_rgb(code)
            except ValueError:
                continue
            ic = swatch_icon([rgb])
            op = row.operator("btm.use_favorite_color", text="", icon_value=ic) if ic else \
                row.operator("btm.use_favorite_color", text=code[1:4])
            op.hex = code

    # 3. Use the palette ---------------------------------------------------------------
    grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.scale_y = 1.2
    grid.operator("btm.palette_apply", text="Apply to Theme", icon=icon("CHECKMARK")).mode = "MAPPED"
    grid.operator("btm.palette_apply", text="Generate Full Theme", icon=icon("SHADERFX")).mode = "FULL"
    grid.operator("btm.open_preview", text="Preview", icon=icon("HIDE_OFF")).source = "PALETTE"
    grid.operator("btm.palette_from_theme", text="Read From Theme", icon=icon("IMPORT"))

    # 4. Optional tools ----------------------------------------------------------------
    _h, body = core.fold(layout, "pal_harmony", "Color Harmony", "SHADERFX", False)
    if body is not None:
        row = body.row(align=True)
        row.prop(st, "harmony", text="")
        hc = cl.harmony_colors(working_tokens(st)["primary"], st.harmony)
        ic = swatch_icon(hc)
        if ic:
            row.label(text="", icon_value=ic)
        row.operator("btm.harmony_apply", text="Apply", icon=icon("CHECKMARK"))
        hint(body, "From Primary; fills Secondary, Accent and Selection:  " + "  ".join(hexa(c) for c in hc))

    paths = token_paths(tok)
    _h, body = core.fold(layout, "pal_mapping", f"{core.tr('Where It Is Used')}: {core.tr(tlabel)} ({len(paths)})", "LINKED", False)
    if body is not None:
        values = source_values("CURRENT")
        col = body.column(align=True)
        if not paths:
            hint(col, "Not used: this color is not applied to the theme.")
        for p in paths:
            d = core.DISCOVERY.by_path[p]
            row = col.row(align=True)
            ic = swatch_icon([display_rgba(values, p)])
            if ic:
                row.label(text="", icon_value=ic)
            row.operator("btm.inspect", text=f"{core.tr(core.section_label(d.section))} › {d.label}", emboss=False).path = p
            op = row.operator("btm.mapping_remove", text="", icon=icon("X"), emboss=False)
            op.token = tok
            op.path = p
        row = body.row(align=True)
        row.operator("btm.mapping_add", text="Add Theme Color...", icon=icon("ADD"))
        sub = row.row(align=True)
        sub.enabled = mapping_is_custom(tok)
        sub.operator("btm.mapping_reset", text="Default", icon=icon("LOOP_BACK")).token = tok

    _h, body = core.fold(layout, "pal_library", f"{core.tr('Saved Palettes')} ({len(st.palettes)})", "ASSET_MANAGER", True)
    if body is not None:
        row = body.row()
        row.template_list("BTM_UL_palettes", "btm_palettes", st, "palettes", st, "palettes_index",
                          rows=4, maxrows=6)
        side = row.column(align=True)
        side.operator("btm.palette_save_as", text="", icon=icon("ADD"))
        side.operator("btm.palette_duplicate", text="", icon=icon("DUPLICATE"))
        side.operator("btm.palette_rename", text="", icon=icon("GREASEPENCIL"))
        side.operator("btm.palette_delete", text="", icon=icon("TRASH"))
        grid = body.grid_flow(row_major=True, columns=4, even_columns=True, align=True)
        grid.operator("btm.palette_load", text="Load", icon=icon("CHECKMARK"))
        grid.operator("btm.palette_save", text="Save", icon=icon("FILE_TICK"))
        grid.operator("btm.palette_import", text="Import", icon=icon("IMPORT"))
        grid.operator("btm.palette_export", text="Export", icon=icon("EXPORT"))


def draw_preview_page(layout, context, st):
    row = layout.row(align=True)
    row.scale_y = 1.15
    row.prop(st, "preview_source", text="")
    row.operator("btm.preview_refresh", text="", icon=icon("FILE_REFRESH"))
    row.operator("btm.preview_reset", text="", icon=icon("LOOP_BACK"))
    _h, opts = core.fold(layout, "pv_options", "Display Options", "PREFERENCES", False)
    if opts is not None:
        row = opts.row(align=True)
        row.prop(st, "preview_scale", text="Size")
        row.prop(st, "show_labels", text="Labels", toggle=True)
        row.prop(st, "show_codes", text="HEX Codes", toggle=True)
    src = st.preview_source
    try:
        values = source_values(src)
    except ThemeMakerError as ex:
        hint(layout, str(ex))
        return
    if bpy.app.background:
        return
    cols = 2 if st.preview_scale > 4.5 else 3
    flow = layout.grid_flow(row_major=True, columns=cols, even_columns=True, align=False)
    for comp in COMPONENTS:
        cbox = flow.box()
        col = cbox.column(align=True)
        if st.show_labels:
            col.label(text=comp[1])
        ic = component_icon(comp, values)
        if ic:
            col.template_icon(icon_value=ic, scale=st.preview_scale)
        if st.show_codes:
            codes = col.column(align=True)
            codes.scale_y = 0.7
            for lbl, code in component_codes(comp, values)[:6]:
                codes.label(text=f"{code}  {lbl[:18]}")
    tokens = source_tokens(src)
    colors = [tokens[k] for k in cl.TOKEN_IDS] if tokens else [
        display_rgba(values, first_path(paths) or "")[:3] for _l, paths in core.SWATCH_PATHS]
    names = [t[1] for t in cl.TOKENS] if tokens else [l for l, _p in core.SWATCH_PATHS]
    pbox = layout.box()
    flow = pbox.grid_flow(row_major=True, columns=5 if tokens else 6, even_columns=True, align=True)
    for c, n in zip(colors, names):
        col = flow.column(align=True)
        ic = swatch_icon([c])
        if ic:
            col.template_icon(icon_value=ic, scale=1.5)
        if st.show_labels:
            col.label(text=n[:10])
        if st.show_codes:
            col.label(text=hexa(c))
    hint(layout, "Sample images in the theme's colors - the real interface is not changed.")
    if src != "CURRENT":
        row = layout.row(align=True)
        row.scale_y = 1.25
        row.operator("btm.apply_source", text=f"Apply {source_label(src)[:28]}", icon=icon("CHECKMARK")).source = src


def draw_compare_page(layout, context, st):
    # One source per row: side by side they truncate in the N-panel.
    row = layout.row(align=True)
    col = row.column(align=True)
    col.prop(st, "compare_a", text="A")
    col.prop(st, "compare_b", text="B")
    swap = row.column(align=True)
    swap.scale_y = 2.0
    swap.operator("btm.compare_swap", text="", icon=icon("ARROW_LEFTRIGHT"))
    try:
        va = source_values(st.compare_a)
        vb = source_values(st.compare_b)
        res = compare_sources(st.compare_a, st.compare_b)
    except ThemeMakerError as ex:
        hint(layout, str(ex), "ERROR")
        return
    row = layout.row(align=True)
    row.scale_y = 1.2
    row.operator("btm.apply_source", text="Apply A", icon=icon("CHECKMARK")).source = st.compare_a
    row.operator("btm.apply_source", text="Apply B", icon=icon("CHECKMARK")).source = st.compare_b

    _h, body = core.fold(layout, "cmp_preview", "Side-by-Side Preview", "HIDE_OFF", True)
    if body is not None and not bpy.app.background:
        split = body.split(factor=0.5)
        for side, vals, src in ((split.column(align=True), va, st.compare_a),
                                (split.column(align=True), vb, st.compare_b)):
            side.label(text=source_label(src)[:30])
            for ident in ("EDITOR", "PANEL"):
                comp = COMPONENTS[COMPONENT_IDS.index(ident)]
                ic = component_icon(comp, vals)
                if ic:
                    side.template_icon(icon_value=ic, scale=3.0)
            colors = [display_rgba(vals, first_path(paths) or "")[:3] for _l, paths in core.SWATCH_PATHS]
            ic = swatch_icon(colors)
            if ic:
                side.template_icon(icon_value=ic, scale=1.4)

    diffs = res["different"]
    n_colors = sum(1 for d in diffs if d[3] is not None)
    _h, body = core.fold(layout, "cmp_diffs", f"{core.tr('Differences')} ({len(diffs)}, {n_colors} {core.tr('Colors').lower()})", "ZOOM_ALL", True)
    if body is None:
        return
    row = body.row(align=True)
    row.prop(st, "compare_search", text="", icon=icon("VIEWZOOM"))
    row.prop(st, "compare_colors_only", text="", icon=icon("COLOR"))
    if res["by_section"]:
        flow = body.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
        all_op = flow.operator("btm.compare_section", text=f"{core.tr('All')} ({len(diffs)})",
                               depress=st.compare_section == "ALL")
        all_op.section = "ALL"
        for sec, n in sorted(res["by_section"].items(), key=lambda kv: -kv[1])[:8]:
            op = flow.operator("btm.compare_section", text=f"{core.tr(core.section_label(sec))[:16]} ({n})",
                               depress=st.compare_section == sec)
            op.section = sec
    tokens = [t for t in st.compare_search.lower().split() if t]
    shown = []
    for path, x, y, de in diffs:
        d = core.DISCOVERY.by_path.get(path)
        if d is None:
            continue
        if st.compare_colors_only and de is None:
            continue
        if st.compare_section != "ALL" and d.section != st.compare_section:
            continue
        if tokens and not all(t in d.search_text for t in tokens):
            continue
        shown.append((d, x, y, de))
    if not shown:
        hint(body, "No differences with these filters." if diffs else "The two themes are identical.", "CHECKMARK")
        return
    pages = max(1, (len(shown) + COMPARE_PAGE_SIZE - 1) // COMPARE_PAGE_SIZE)
    page = min(st.compare_page, pages - 1)
    col = body.column(align=True)
    for d, x, y, de in shown[page * COMPARE_PAGE_SIZE:(page + 1) * COMPARE_PAGE_SIZE]:
        row = col.row(align=True)
        split = row.split(factor=0.46, align=True)
        split.operator("btm.inspect", text=f"{d.label[:24]} · {core.section_label(d.section)[:12]}",
                       emboss=False, icon=icon("EYEDROPPER") if d.kind == "COLOR" else icon("DOT")).path = d.path
        right = split.row(align=True)
        if de is not None:
            ca = core.value_to_display(x, d)
            cb = core.value_to_display(y, d)
            color_chip(right, ca, hexa(ca, d.size == 4)[:9])
            color_chip(right, cb, hexa(cb, d.size == 4)[:9])
            right.label(text=f"ΔE {de:.0f}")
        else:
            right.label(text=str(x)[:10])
            right.label(text=str(y)[:10])
    if pages > 1:
        row = body.row(align=True)
        row.alignment = "CENTER"
        sub = row.row(align=True)
        sub.enabled = page > 0
        sub.operator("btm.compare_page", text="", icon=icon("TRIA_LEFT")).delta = -1
        row.label(text=f"{page + 1} / {pages}")
        sub = row.row(align=True)
        sub.enabled = page < pages - 1
        sub.operator("btm.compare_page", text="", icon=icon("TRIA_RIGHT")).delta = 1
    hint(body, "ΔE = color difference: 1 barely visible, 10+ clearly different. Click a row to edit.")


def _change_rows(layout, entry, limit=10):
    col = layout.column(align=True)
    col.scale_y = 0.85
    items = list(entry.changes.items())
    for path, (old, new) in items[:limit]:
        d = core.DISCOVERY.by_path.get(path)
        if d is None:
            continue
        row = col.row(align=True)
        if d.kind == "COLOR":
            a = core.value_to_display(old, d)
            b = core.value_to_display(new, d)
            row.label(text=d.label[:26])
            color_chip(row, a, hexa(a, d.size == 4))
            row.label(text="→", icon=icon("BLANK1"))
            color_chip(row, b, hexa(b, d.size == 4))
        else:
            row.label(text=f"{d.label[:26]}: {old} → {new}")
    if len(items) > limit:
        col.label(text=f"... and {len(items) - limit} more")


def draw_history_page(layout, context, st):
    H = core.HISTORY
    row = layout.row(align=True)
    row.scale_y = 1.25
    undo_label = f"Undo: {H.undo_stack[-1].label}" if H.undo_stack else "Undo"
    redo_label = f"Redo: {H.redo_stack[-1].label}" if H.redo_stack else "Redo"
    sub = row.row(align=True)
    sub.enabled = bool(H.undo_stack) and not core.SNAPSHOTS.comparing
    sub.operator("btm.undo", text=undo_label[:32], icon=icon("LOOP_BACK"))
    sub = row.row(align=True)
    sub.enabled = bool(H.redo_stack) and not core.SNAPSHOTS.comparing
    sub.operator("btm.redo", text=redo_label[:32], icon=icon("LOOP_FORWARDS"))
    row = layout.row()
    if core.SNAPSHOTS.comparing:
        row.alert = True
        row.operator("btm.compare", text="Showing BEFORE - Back to My Edits", icon=icon("HIDE_ON"))
    else:
        row.operator("btm.compare", text="Show Before (session start)", icon=icon("HIDE_OFF"))

    items = H.timeline()
    header, body = core.fold(layout, "hist_timeline", f"{core.tr('Timeline')} ({len(H.undo_stack)})", "TIME", True)
    header.operator("btm.history_clear", text="", icon=icon("TRASH"), emboss=False)
    if body is not None:
        tl = body.column(align=True)
        if not items:
            hint(tl, "No theme changes in this session yet.")
        top = len(H.undo_stack) - 1
        for t, kind, index, item in items[:st.timeline_limit]:
            stamp = time.strftime("%H:%M", time.localtime(t))
            row = tl.row(align=True)
            if kind == "MARK":
                sub = row.row()
                sub.enabled = False
                sub.label(text=f"{stamp}  {item.label}", icon=icon("BOOKMARKS"))
                continue
            key = f"{item.time:.6f}"
            expanded = key in _EXPANDED_HISTORY
            row.operator("btm.history_details", text="", emboss=False,
                         icon=icon("DOWNARROW_HLT") if expanded else icon("RIGHTARROW")).key = key
            row.label(text=f"{stamp}  {item.label}  ({len(item.changes)})",
                      icon=icon("RADIOBUT_ON") if index == top else icon("DOT"))
            sub = row.row(align=True)
            sub.enabled = index < top and not core.SNAPSHOTS.comparing
            sub.operator("btm.history_goto", text="", icon=icon("RECOVER_LAST")).index = index
            if expanded:
                _change_rows(tl.box(), item)
        if len(items) > st.timeline_limit or st.timeline_limit > 8:
            row = body.row(align=True)
            row.prop(st, "timeline_limit")
            prefs = core.addon_prefs()
            if prefs:
                row.prop(prefs, "history_size", text="Max")

    header, body = core.fold(layout, "hist_snapshots", f"{core.tr('Snapshots')} ({len(st.snapshots)})", "CAMERA_DATA", True)
    if body is not None:
        row = body.row()
        row.template_list("BTM_UL_snapshots", "btm_snapshots", st, "snapshots", st, "snapshots_index",
                          rows=3, maxrows=5)
        side = row.column(align=True)
        side.operator("btm.snapshot_create", text="", icon=icon("ADD"))
        side.operator("btm.snapshot_delete", text="", icon=icon("TRASH"))
        snap = selected_snapshot(st)
        grid = body.grid_flow(row_major=True, columns=3, even_columns=True, align=True)
        grid.operator("btm.snapshot_create", text="Create", icon=icon("ADD"))
        sub = grid.row(align=True)
        sub.enabled = snap is not None
        sub.operator("btm.snapshot_restore", text="Restore", icon=icon("RECOVER_LAST"))
        sub = grid.row(align=True)
        sub.enabled = snap is not None
        if snap is not None:
            op = sub.operator("btm.compare_with", text="Compare", icon=icon("ARROW_LEFTRIGHT"))
            op.a = f"S:{snap.filename}"
            op.b = "CURRENT"
        else:
            sub.label(text="Compare", icon=icon("ARROW_LEFTRIGHT"))
        if len(st.snapshots) >= 2:
            op = body.operator("btm.compare_with", text="Compare Two Newest", icon=icon("ARROW_LEFTRIGHT"))
            op.a = f"S:{st.snapshots[1].filename}"
            op.b = f"S:{st.snapshots[0].filename}"
        hint(body, "Snapshots are saved to disk and kept after Blender restarts.")


# ---------------------------------------------------------------------------
# Page dispatcher and registration
# ---------------------------------------------------------------------------

def draw_page(layout, context, state, area, page, location):
    st = sstate(context)
    if st is None:
        layout.label(text="Theme Maker is still starting...", icon=icon("TIME"))
        return
    from . import btm_manager, btm_smart
    if area == "DESIGN":
        {"PALETTE": draw_palette_page, "PREVIEW": draw_preview_page, "COMPARE": draw_compare_page,
         "HISTORY": draw_history_page}[page](layout, context, st)
    elif area == "SMART":
        btm_smart.draw_page(layout, context, st, page)
    else:
        btm_manager.draw_page(layout, context, state, st, page, location)


CLASSES = (
    BTM_PaletteItem,
    BTM_SnapshotItem,
    BTM_ColorItem,
    BTM_StudioState,
    BTM_OT_palette_load,
    BTM_OT_palette_from_theme,
    BTM_OT_palette_save_as,
    BTM_OT_palette_save,
    BTM_OT_palette_rename,
    BTM_OT_palette_duplicate,
    BTM_OT_palette_delete,
    BTM_OT_palette_export,
    BTM_OT_palette_import,
    BTM_OT_harmony_apply,
    BTM_OT_token_copy_hex,
    BTM_OT_token_paste_hex,
    BTM_OT_token_reset,
    BTM_OT_favorite_color,
    BTM_OT_use_favorite_color,
    BTM_OT_select_token,
    BTM_OT_mapping_add,
    BTM_OT_mapping_remove,
    BTM_OT_mapping_reset,
    BTM_OT_palette_apply,
    BTM_OT_preview_refresh,
    BTM_OT_preview_reset,
    BTM_OT_open_preview,
    BTM_OT_apply_source,
    BTM_OT_compare_swap,
    BTM_OT_compare_page,
    BTM_OT_compare_section,
    BTM_OT_compare_with,
    BTM_OT_history_goto,
    BTM_OT_history_clear,
    BTM_OT_history_details,
    BTM_OT_snapshot_create,
    BTM_OT_snapshot_restore,
    BTM_OT_snapshot_delete,
    BTM_UL_palettes,
    BTM_UL_snapshots,
)


def on_deferred_init():
    """Called by the core after (re)loading: fill lists that live in the window manager."""
    st = sstate()
    if st is None:
        return
    refresh_palettes(st)
    refresh_snapshots(st)
    if not _LOADED_TOKENS:
        for k in cl.TOKEN_IDS:
            _LOADED_TOKENS[k] = tuple(getattr(st, "tok_" + k))


def register():
    from . import btm_manager, btm_smart
    for cls in CLASSES:
        core._safe_register_class(cls)
    bpy.types.WindowManager.btm_studio = PointerProperty(type=BTM_StudioState)
    btm_smart.register()
    btm_manager.register()


def unregister():
    from . import btm_manager, btm_smart
    btm_manager.unregister()
    btm_smart.unregister()
    if hasattr(bpy.types.WindowManager, "btm_studio"):
        del bpy.types.WindowManager.btm_studio
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    CANDIDATES.clear()
    _VALUES_CACHE.clear()
    _COMPARE_CACHE.clear()
    _LOADED_TOKENS.clear()

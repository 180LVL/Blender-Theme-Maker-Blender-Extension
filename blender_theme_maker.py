# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""
Blender Theme Maker
===================

A theme designer for Blender with real live preview: every edit is written to
the active theme in ``bpy.context.preferences.themes`` so the actual Blender
interface updates immediately.

Not an official Blender / Blender Foundation product.

The Design Studio / Smart Designer / Theme Manager pages live in
btm_studio.py; color science in btm_color.py; theme packages in
btm_package.py.

Sections of this file
---------------------
 1. Add-on metadata
 2. Imports
 3. Constants
 4. Theme API compatibility
 5. Theme property discovery (RNA introspection)
 6. Color conversion utilities
 7. Snapshot / apply engine
 8. Theme serializer (JSON)
 9. Built-in palettes & theme generator
10. Theme preset manager
11. Persistent add-on state (favorites, recents)
12. History (undo / redo) and change tracker
13. Property groups
14. Operators
15. UI drawing helpers
16. Panels (sidebar + F7 popup) and UI list
17. Add-on preferences
18. Keymap registration
19. Registration / unregistration
"""

# ---------------------------------------------------------------------------
# 1. Add-on metadata (used by legacy add-on installs; extensions use the
#    blender_manifest.toml next to this file)
# ---------------------------------------------------------------------------

bl_info = {
    "name": "Blender Theme Maker",
    "author": "180LVL",
    "version": (2, 2, 0),
    "blender": (4, 5, 0),
    "location": "3D Viewport > Sidebar > Theme Maker, or press F7 in the 3D Viewport",
    "description": "Design, live-preview, save and share Blender themes",
    "category": "Interface",
}

# ---------------------------------------------------------------------------
# 2. Imports (standard library + bpy only)
# ---------------------------------------------------------------------------

import colorsys
import datetime
import itertools
import json
import os
import re
import shutil
import time
import traceback

import bpy
import bpy.utils.previews
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatVectorProperty,
    IntProperty,
    IntVectorProperty,
    PointerProperty,
    StringProperty,
)
from bpy.types import AddonPreferences, Menu, Operator, Panel, PropertyGroup, UIList

try:
    from bpy_extras.io_utils import ExportHelper, ImportHelper
except Exception:  # pragma: no cover - bpy_extras always ships with Blender
    ExportHelper = ImportHelper = object

# Pure Python helper modules shipped next to this file.
try:
    from . import btm_color as colorlib
except ImportError:  # imported as a top level module (tools/build_presets.py)
    try:
        import btm_color as colorlib
    except ImportError:  # single-file install: the 2.x modules are not present
        colorlib = None
try:
    from . import btm_xml as xmllib
except ImportError:
    try:
        import btm_xml as xmllib
    except ImportError:
        xmllib = None
try:
    from . import btm_i18n as i18nlib
except ImportError:
    try:
        import btm_i18n as i18nlib
    except ImportError:
        i18nlib = None

# ---------------------------------------------------------------------------
# 3. Constants
# ---------------------------------------------------------------------------

ADDON_ID = __package__ or __name__
ADDON_VERSION = (2, 2, 0)
ADDON_NAME = "Blender Theme Maker"


def tr(text):
    """Translate a UI text built at runtime (f-strings are not picked up by
    Blender's automatic label translation). English stays English."""
    try:
        return bpy.app.translations.pgettext_iface(text)
    except Exception:
        return text


def register_translations():
    if i18nlib is None:
        return
    try:
        bpy.app.translations.unregister(ADDON_ID)
    except Exception:
        pass
    try:
        bpy.app.translations.register(ADDON_ID, i18nlib.translations_dict())
    except Exception:
        log("Translations could not be registered", exc=True)


def unregister_translations():
    try:
        bpy.app.translations.unregister(ADDON_ID)
    except Exception:
        pass
FILE_FORMAT_ID = "blender_theme_maker"
SCHEMA_VERSION = 1

MIN_TESTED_VERSION = (4, 5, 0)
PRIMARY_VERSIONS = ((5, 2), (5, 3))

MAX_THEME_FILE_BYTES = 8 * 1024 * 1024
MAX_NAME_LEN = 64
MAX_DESCRIPTION_LEN = 500
MAX_DISCOVERY_DEPTH = 6
MAX_SEARCH_RESULTS = 80
RECENT_PROPS_MAX = 16
RECENT_PRESETS_MAX = 6

COLOR_TOLERANCE = 1.0 / 400.0   # theme colors are stored as 8 bit internally
FLOAT_TOLERANCE = 1e-4

ROOT_SKIP = {"name", "filepath", "theme_area"}

HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$")
PATH_TOKEN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\[(\d{1,4})\])?$")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")

BUILTIN_ORDER = (
    "midnight_graphite",
    "ocean_studio",
    "cyberpunk_neon",
    "arctic_blue",
    "ember_red",
    "monochrome",
    "forest_green",
    "solarized_studio",
)

# Friendly names / icons for the top level theme structures. Anything the
# running Blender exposes that is not listed here still appears, using the
# RNA name Blender itself provides.
SECTION_INFO = {
    "user_interface": ("User Interface", "WINDOW", "Widgets, panels, menus, tabs, borders, icons"),
    "regions": ("Regions & Sidebars", "MENU_PANEL", "Sidebars, channels, scrubbing area, asset shelf"),
    "common": ("Animation & Curves (shared)", "ANIM", "Curve handles and animation colors shared by editors"),
    "view_3d": ("3D Viewport", "VIEW3D", "Background, grid, selection, mesh edit, bones, overlays"),
    "properties": ("Properties Editor", "PROPERTIES", ""),
    "outliner": ("Outliner", "OUTLINER", ""),
    "node_editor": ("Node Editors (Shader, Geometry Nodes, Compositor)", "NODETREE",
                    "One theme area is shared by all node editors"),
    "image_editor": ("Image & UV Editor", "IMAGE", "The UV Editor uses the Image Editor theme"),
    "dopesheet_editor": ("Dope Sheet & Timeline", "ACTION", "The Timeline uses the Dope Sheet theme"),
    "graph_editor": ("Graph Editor", "GRAPH", ""),
    "nla_editor": ("Nonlinear Animation", "NLA", ""),
    "sequence_editor": ("Video Sequencer", "SEQUENCE", ""),
    "text_editor": ("Text Editor", "TEXT", ""),
    "console": ("Python Console", "CONSOLE", ""),
    "info": ("Info Editor", "INFO", ""),
    "file_browser": ("File Browser", "FILEBROWSER", ""),
    "clip_editor": ("Movie Clip Editor", "TRACKER", ""),
    "spreadsheet": ("Spreadsheet", "SPREADSHEET", ""),
    "preferences": ("Preferences Window", "PREFERENCES", ""),
    "topbar": ("Top Bar", "TOPBAR", ""),
    "statusbar": ("Status Bar", "STATUSBAR", ""),
    "bone_color_sets": ("Bone Color Sets", "GROUP_BONE", ""),
    "collection_color": ("Collection Colors", "OUTLINER_COLLECTION", ""),
    "strip_color": ("Strip Colors", "SEQUENCE", ""),
}

SECTION_HEADINGS = (
    ("Interface", ("user_interface", "regions", "topbar", "statusbar", "preferences", "common")),
    ("3D", ("view_3d",)),
    ("Editors", None),  # everything not listed elsewhere
    ("Color Sets", ("bone_color_sets", "collection_color", "strip_color")),
)

QUICK_SECTIONS = (
    ("FAVORITES", "Favorite Colors", "SOLO_ON", "Colors you starred"),
    ("RECENT", "Recently Changed", "TIME", "The last colors you changed"),
    ("FREQUENT", "Frequently Used", "SORTTIME", "Colors you change most often"),
)

STRUCT_LABELS = {
    "space": "Editor, Header & Text",
    "gradients": "Background",
    "panelcolors": "Panels",
    "space_list": "Lists & Channels",
    "wcol_state": "Widget State Colors (animated, keyed, driven)",
    "curves": "Curve Handles",
    "anim": "Animation",
    "asset_shelf": "Asset Shelf",
    "channels": "Channel Region",
    "scrubbing": "Scrubbing / Time Markers",
    "sidebars": "Sidebars",
}

# Curated grouping of directly owned properties (identifier regex based).
CURATED_GROUPS = {
    "view_3d": (
        ("Grid & Clipping", "GRID", r"^(grid|grid_major|clipping_border_3d)$"),
        ("Objects & Selection", "OBJECT_DATA",
         r"^(object_\w+|wire|camera|camera_path|camera_passepartout|empty|light|speaker|transform|"
         r"outline_width|view_overlay|bundle_solid|object_origin_size)$"),
        ("Mesh Editing (vertex, edge, face)", "EDITMODE_HLT",
         r"^(vertex\w*|edge\w*|face\w*|facedot_size|editmesh_active|bevel|seam|sharp|crease|freestyle\w*|"
         r"extra_\w+|normal|vertex_normal|split_normal|skin_root|wire_edit|vertex_unreferenced)$"),
        ("Armature & Bones", "BONE_DATA", r"^bone_\w+$"),
        ("Curves & Surfaces", "CURVE_DATA", r"^(nurb_\w+|handle_\w+|act_spline|last_sel_point|lastsel_point)$"),
        ("Grease Pencil", "GREASEPENCIL", r"^(gp_\w+|text_grease_pencil)$"),
        ("Motion Paths", "ANIM", r"^(before_current_frame|after_current_frame)$"),
    ),
    "user_interface": (
        ("Panels", "MENU_PANEL", r"^panel_\w+$"),
        ("Editor Borders & Outlines", "SELECT_SET", r"^editor_\w+$"),
        ("Axes & Gizmos", "EMPTY_AXIS", r"^(axis_\w|gizmo_\w+)$"),
        ("Menus & Shadows", "COLLAPSEMENU", r"^menu_\w+$"),
        ("Widget Details", "BUTS", r"^widget_\w+$"),
        ("Icons", "IMAGE_DATA", r"^icon_\w+$"),
        ("Transparency Checker", "TEXTURE", r"^transparent_\w+$"),
    ),
}

# Extra groups shown in a section that point to properties owned by another
# section (for example the X/Y/Z axis colors live in user_interface but the
# user expects them under 3D Viewport). Only paths that exist are shown.
CROSS_GROUPS = {
    "view_3d": (
        ("Axes & Gizmos (shared with User Interface)", "EMPTY_AXIS",
         r"^user_interface\.(axis_[xyz]|gizmo_\w+)$"),
    ),
}

# Key colors used for palette previews (first existing path wins).
SWATCH_PATHS = (
    ("Background", ("view_3d.space.gradients.high_gradient", "view_3d.space.back")),
    ("Panel", ("user_interface.panel_back", "view_3d.space.panelcolors.back", "properties.space.back")),
    ("Widget", ("user_interface.wcol_regular.inner",)),
    ("Text", ("user_interface.wcol_regular.text", "view_3d.space.text")),
    ("Accent", ("view_3d.object_active",)),
    ("Selection", ("user_interface.wcol_regular.inner_sel", "user_interface.wcol_menu_item.inner_sel")),
)


# ---------------------------------------------------------------------------
# Logging / errors
# ---------------------------------------------------------------------------

class ThemeMakerError(Exception):
    """An error whose message is safe and helpful to show to the user."""


def addon_prefs():
    try:
        addon = bpy.context.preferences.addons.get(ADDON_ID)
        return addon.preferences if addon else None
    except Exception:
        return None


def developer_mode():
    prefs = addon_prefs()
    return bool(prefs and getattr(prefs, "developer_mode", False))


def log(message, exc=False):
    """Console log; full tracebacks only in developer mode."""
    if exc and developer_mode():
        print(f"[{ADDON_NAME}] {message}\n{traceback.format_exc()}")
    elif developer_mode() or exc:
        print(f"[{ADDON_NAME}] {message}")


# ---------------------------------------------------------------------------
# 4. Theme API compatibility
# ---------------------------------------------------------------------------

def blender_version():
    return tuple(bpy.app.version[:3])


def blender_version_string():
    return ".".join(str(v) for v in bpy.app.version[:3])


def version_status():
    """Return (level, message) describing support for the running Blender."""
    ver = blender_version()
    if ver < MIN_TESTED_VERSION:
        return "WARNING", (f"Blender {blender_version_string()} is older than 4.5 LTS and is not supported. "
                           "Some features may not work.")
    if ver[:2] in PRIMARY_VERSIONS or ver[:2] == (4, 5):
        return "OK", f"Blender {blender_version_string()} (supported)"
    return "INFO", f"Blender {blender_version_string()} - theme properties are discovered at runtime"


def get_theme():
    """The active theme, or None if Blender exposes none."""
    try:
        themes = bpy.context.preferences.themes
        if len(themes):
            return themes[0]
    except Exception:
        log("Could not access preferences.themes", exc=True)
    return None


def redraw_all():
    """Tag every area of every window for redraw so theme edits show at once."""
    try:
        wm = bpy.context.window_manager
        if wm is None:
            return
        for window in wm.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                area.tag_redraw()
    except Exception:
        log("Redraw failed", exc=True)


_ICON_NAMES = None


def icon(name):
    """Return the icon if this Blender version has it, otherwise 'NONE'."""
    global _ICON_NAMES
    if _ICON_NAMES is None:
        try:
            _ICON_NAMES = set(bpy.types.UILayout.bl_rna.functions["prop"].parameters["icon"].enum_items.keys())
        except Exception:
            _ICON_NAMES = set()
    return name if name in _ICON_NAMES else "NONE"


# ---------------------------------------------------------------------------
# 5. Theme property discovery (RNA introspection)
# ---------------------------------------------------------------------------

class PropDesc:
    """Safe, Python-only description of one editable theme property.

    Never stores a reference to Blender data, only the property path, so it
    can't dangle when the preferences are reloaded.
    """

    __slots__ = (
        "path", "struct_path", "identifier", "label", "description", "kind", "size",
        "subtype", "is_linear", "section", "group_key", "group_label", "group_icon",
        "hard_min", "hard_max", "enum_items", "search_text", "order",
    )

    @property
    def is_color(self):
        return self.kind == "COLOR"


def join_path(base, name):
    return f"{base}.{name}" if base else name


def section_of(path):
    first = path.split(".", 1)[0]
    m = PATH_TOKEN_RE.match(first)
    return m.group(1) if m else first


def section_label(section):
    info = SECTION_INFO.get(section)
    if info:
        return info[0]
    return section.replace("_", " ").title()


def section_icon(section):
    info = SECTION_INFO.get(section)
    return icon(info[1]) if info else icon("COLOR")


def humanize_struct_path(struct_path, rna_labels):
    """Human group label for a nested structure path."""
    parts = struct_path.split(".")
    if len(parts) == 1:
        m = PATH_TOKEN_RE.match(parts[0])
        if m and m.group(3) is not None:
            return f"{section_label(m.group(1)).rstrip('s')} {int(m.group(3)) + 1}"
        return "General"
    # The deepest structure name is what users recognise ("Background",
    # "Regular Widget Colors"); parent names only add noise.
    tok = parts[-1]
    m = PATH_TOKEN_RE.match(tok)
    name = m.group(1) if m else tok
    label = STRUCT_LABELS.get(name) or rna_labels.get(struct_path) or name.replace("_", " ").title()
    if m and m.group(3) is not None and not label.endswith(str(int(m.group(3)) + 1)):
        label = f"{label} {int(m.group(3)) + 1}"
    return label


class ThemeDiscovery:
    """Walks the theme RNA tree once and caches property descriptors."""

    def __init__(self):
        self.descs = []
        self.by_path = {}
        self.sections = []          # ordered section identifiers
        self.groups = {}            # section -> ordered [(key, label, icon, [desc...])]
        self.struct_types = set()   # RNA type identifiers (for msgbus)
        self.ready = False
        self.error = ""

    def build(self):
        self.__init__()
        theme = get_theme()
        if theme is None:
            self.error = "No active theme found in Blender preferences."
            return False
        rna_labels = {}
        visited = set()
        try:
            self.struct_types.add(theme.bl_rna.identifier)
            self._walk(theme, "", 0, visited, rna_labels)
        except Exception:
            log("Theme discovery failed", exc=True)
            self.error = "Theme properties could not be read from this Blender version."
            return False
        for order, d in enumerate(self.descs):
            d.order = order
        self._build_groups(rna_labels)
        self.ready = True
        log(f"Discovered {len(self.descs)} theme properties in {len(self.sections)} sections")
        return True

    def _walk(self, struct, struct_path, depth, visited, rna_labels):
        if depth > MAX_DISCOVERY_DEPTH:
            return
        try:
            props = struct.bl_rna.properties
        except Exception:
            return
        for prop in props:
            ident = prop.identifier
            if ident == "rna_type" or (depth == 0 and ident in ROOT_SKIP):
                continue
            ptype = prop.type
            if ptype == "POINTER":
                try:
                    child = getattr(struct, ident)
                except Exception:
                    continue
                if child is None or not hasattr(child, "bl_rna"):
                    continue
                key = (child.bl_rna.identifier, child.as_pointer())
                if key in visited:      # protects against reference cycles
                    continue
                visited.add(key)
                child_path = join_path(struct_path, ident)
                rna_labels[child_path] = prop.name
                self.struct_types.add(child.bl_rna.identifier)
                self._walk(child, child_path, depth + 1, visited, rna_labels)
            elif ptype == "COLLECTION":
                try:
                    coll = getattr(struct, ident)
                except Exception:
                    continue
                for index, item in enumerate(coll):
                    if not hasattr(item, "bl_rna"):
                        continue
                    key = (item.bl_rna.identifier, item.as_pointer())
                    if key in visited:
                        continue
                    visited.add(key)
                    child_path = f"{join_path(struct_path, ident)}[{index}]"
                    rna_labels[child_path] = f"{prop.name} {index + 1}"
                    self.struct_types.add(item.bl_rna.identifier)
                    self._walk(item, child_path, depth + 1, visited, rna_labels)
            else:
                if prop.is_readonly or not struct_path:
                    continue
                desc = self._make_desc(prop, struct_path)
                if desc is not None:
                    self.descs.append(desc)
                    self.by_path[desc.path] = desc

    @staticmethod
    def _make_desc(prop, struct_path):
        ptype = prop.type
        size = getattr(prop, "array_length", 0) or 0
        subtype = getattr(prop, "subtype", "NONE")
        kind = None
        if ptype == "FLOAT" and size in (3, 4) and subtype in ("COLOR", "COLOR_GAMMA"):
            kind = "COLOR"
        elif size:
            return None  # other arrays are not theme appearance values
        elif ptype == "FLOAT":
            kind = "FLOAT"
        elif ptype == "INT":
            kind = "INT"
        elif ptype == "BOOLEAN":
            kind = "BOOL"
        elif ptype == "ENUM" and not getattr(prop, "is_enum_flag", False):
            kind = "ENUM"
        if kind is None:
            return None
        d = PropDesc()
        d.identifier = prop.identifier
        d.struct_path = struct_path
        d.path = join_path(struct_path, prop.identifier)
        d.label = prop.name or prop.identifier.replace("_", " ").title()
        d.description = prop.description or ""
        d.kind = kind
        d.size = size
        d.subtype = subtype
        d.is_linear = (kind == "COLOR" and subtype == "COLOR")
        d.section = section_of(d.path)
        d.hard_min = getattr(prop, "hard_min", None)
        d.hard_max = getattr(prop, "hard_max", None)
        d.enum_items = tuple(e.identifier for e in prop.enum_items) if kind == "ENUM" else ()
        d.group_key = d.group_label = d.group_icon = ""
        d.search_text = ""
        d.order = 0
        return d

    def _build_groups(self, rna_labels):
        sections = []
        for d in self.descs:
            if d.section not in sections:
                sections.append(d.section)
        self.sections = sections
        compiled = {s: [(lbl, ic, re.compile(rx)) for lbl, ic, rx in rules] for s, rules in CURATED_GROUPS.items()}
        groups = {s: {} for s in sections}
        for d in self.descs:
            key, label, ic = d.struct_path, None, "DOT"
            if d.struct_path == d.section and d.section in compiled:
                for lbl, gic, rx in compiled[d.section]:
                    if rx.match(d.identifier):
                        key, label, ic = f"{d.section}:{lbl}", lbl, gic
                        break
                else:
                    key, label, ic = f"{d.section}:other", "Other", "DOT"
            if label is None:
                label = humanize_struct_path(d.struct_path, rna_labels)
                if label == "General":
                    label = "General"
            d.group_key, d.group_label, d.group_icon = key, label, ic
            sec_lbl = section_label(d.section)
            d.search_text = " ".join((
                d.label, d.identifier, d.identifier.replace("_", " "), d.path, sec_lbl, label, d.description,
            )).lower()
            groups[d.section].setdefault(key, (label, ic, []))[2].append(d)

        self.groups = {}
        for s in sections:
            ordered = []
            # curated groups first, in their declared order
            for lbl, gic, _rx in CURATED_GROUPS.get(s, ()):
                key = f"{s}:{lbl}"
                if key in groups[s]:
                    lab, ic, items = groups[s].pop(key)
                    ordered.append((key, lab, ic, items))
            for cross_label, cross_icon, rx in CROSS_GROUPS.get(s, ()):
                crx = re.compile(rx)
                items = [d for d in self.descs if crx.match(d.path)]
                if items:
                    ordered.append((f"{s}:x:{cross_label}", cross_label, cross_icon, items))
            for key, (lab, ic, items) in groups[s].items():
                ordered.append((key, lab, ic, items))
            self.groups[s] = ordered

    def search(self, text, kinds=None, limit=MAX_SEARCH_RESULTS):
        tokens = [t for t in text.lower().split() if t]
        if not tokens:
            return [], 0
        results = []
        total = 0
        for d in self.descs:
            if kinds and d.kind not in kinds:
                continue
            if all(t in d.search_text for t in tokens):
                total += 1
                if len(results) < limit:
                    results.append(d)
        return results, total


DISCOVERY = ThemeDiscovery()


def ensure_discovery():
    if not DISCOVERY.ready:
        DISCOVERY.build()
    return DISCOVERY.ready


def resolve_struct(theme, struct_path, cache=None):
    """Resolve 'view_3d.space.gradients' / 'bone_color_sets[2]' from the theme.

    Paths are validated token by token; only plain RNA identifiers and
    integer indices are accepted (no eval, no attribute magic).
    """
    if not struct_path:
        return theme
    if cache is not None:
        hit = cache.get(struct_path)
        if hit is not None:
            return hit
    obj = theme
    for tok in struct_path.split("."):
        m = PATH_TOKEN_RE.match(tok)
        if not m or m.group(1).startswith("_"):
            return None
        try:
            obj = getattr(obj, m.group(1))
            if m.group(3) is not None:
                obj = obj[int(m.group(3))]
        except Exception:
            return None
        if obj is None:
            return None
    if cache is not None:
        cache[struct_path] = obj
    return obj


# ---------------------------------------------------------------------------
# 6. Color conversion utilities
# ---------------------------------------------------------------------------

def clamp01(x):
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c):
    c = max(0.0, c)
    return c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055


def value_to_display(value, desc):
    """Property value -> display-referred sRGB tuple (what HEX codes mean).

    Theme colors use the COLOR_GAMMA subtype, i.e. they already *are* sRGB.
    Linear COLOR properties (if a future version adds any) are converted.
    """
    rgba = [float(x) for x in value]
    if desc is not None and desc.is_linear:
        for i in range(3):
            rgba[i] = linear_to_srgb(rgba[i])
    return tuple(clamp01(x) for x in rgba)


def display_to_value(display, desc):
    rgba = [clamp01(float(x)) for x in display]
    if desc is not None and desc.is_linear:
        for i in range(3):
            rgba[i] = srgb_to_linear(rgba[i])
    return tuple(rgba)


def parse_hex(text):
    """Parse '#RGB', '#RGBA', '#RRGGBB' or '#RRGGBBAA'.

    Returns (rgba tuple in display sRGB 0..1, has_alpha). Raises
    ThemeMakerError with a readable message.
    """
    if not isinstance(text, str):
        raise ThemeMakerError("Color code must be text, for example #1E2430.")
    s = text.strip()
    m = HEX_RE.match(s)
    if not m:
        raise ThemeMakerError(f"'{s[:20]}' is not a valid color code. Use #RRGGBB or #RRGGBBAA, e.g. #1E2430.")
    h = m.group(1)
    if len(h) in (3, 4):
        h = "".join(ch * 2 for ch in h)
    vals = [int(h[i:i + 2], 16) / 255.0 for i in range(0, len(h), 2)]
    has_alpha = len(vals) == 4
    if not has_alpha:
        vals.append(1.0)
    return tuple(vals), has_alpha


def to_hex(display_rgba, include_alpha=False):
    comps = list(display_rgba[:4 if include_alpha else 3])
    if include_alpha and len(comps) < 4:
        comps.append(1.0)
    return "#" + "".join(f"{int(round(clamp01(c) * 255)):02X}" for c in comps)


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def hex_rgb(text):
    return parse_hex(text)[0][:3]


# ---------------------------------------------------------------------------
# 7. Snapshot / apply engine
# ---------------------------------------------------------------------------

def normalize_value(value, desc):
    if desc.kind == "COLOR":
        return tuple(round(float(x), 5) for x in value)
    if desc.kind == "FLOAT":
        return round(float(value), 6)
    if desc.kind == "INT":
        return int(value)
    if desc.kind == "BOOL":
        return bool(value)
    return str(value)


def values_equal(a, b, desc=None):
    if a is None or b is None:
        return a is b
    if isinstance(a, tuple) and isinstance(b, tuple):
        if len(a) != len(b):
            return False
        return all(abs(x - y) <= COLOR_TOLERANCE for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        try:
            return abs(float(a) - float(b)) <= FLOAT_TOLERANCE
        except (TypeError, ValueError):
            return False
    return a == b


def read_value(desc, theme=None, cache=None):
    theme = theme or get_theme()
    if theme is None:
        return None
    struct = resolve_struct(theme, desc.struct_path, cache)
    if struct is None:
        return None
    try:
        return normalize_value(getattr(struct, desc.identifier), desc)
    except Exception:
        return None


def capture_snapshot():
    """Current values of every discovered theme property: {path: value}."""
    if not ensure_discovery():
        return {}
    theme = get_theme()
    if theme is None:
        return {}
    cache = {}
    out = {}
    for d in DISCOVERY.descs:
        struct = resolve_struct(theme, d.struct_path, cache)
        if struct is None:
            continue
        try:
            out[d.path] = normalize_value(getattr(struct, d.identifier), d)
        except Exception:
            continue
    return out


def diff_snapshots(before, after):
    """{path: (old, new)} for every value that differs."""
    changes = {}
    for path, new in after.items():
        old = before.get(path)
        if old is None:
            continue
        desc = DISCOVERY.by_path.get(path)
        if not values_equal(old, new, desc):
            changes[path] = (old, new)
    return changes


def coerce_value(value, desc):
    """Validate/convert a value for assignment to the property. Raises ValueError."""
    if desc.kind == "COLOR":
        if not isinstance(value, (list, tuple)) or len(value) not in (3, 4):
            raise ValueError("color must have 3 or 4 components")
        comps = [clamp01(float(x)) for x in value]
        if len(comps) < desc.size:
            comps.append(1.0)
        return tuple(comps[:desc.size])
    if desc.kind == "FLOAT":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("expected a number")
        v = float(value)
        if desc.hard_min is not None:
            v = max(desc.hard_min, min(desc.hard_max, v))
        return v
    if desc.kind == "INT":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("expected a whole number")
        v = int(round(value))
        if desc.hard_min is not None:
            v = max(int(desc.hard_min), min(int(desc.hard_max), v))
        return v
    if desc.kind == "BOOL":
        if not isinstance(value, bool):
            raise ValueError("expected true/false")
        return value
    if desc.kind == "ENUM":
        if not isinstance(value, str) or value not in desc.enum_items:
            raise ValueError("unknown option")
        return value
    raise ValueError("unsupported property type")


def apply_values(values, redraw=True):
    """Write {path: value} into the real active theme (this IS the live preview).

    Returns (applied_count, skipped) where skipped is [(path, reason)].
    """
    if not ensure_discovery():
        return 0, [(p, "theme not available") for p in values]
    theme = get_theme()
    if theme is None:
        return 0, [(p, "theme not available") for p in values]
    cache = {}
    applied = 0
    skipped = []
    for path, value in values.items():
        desc = DISCOVERY.by_path.get(path)
        if desc is None:
            skipped.append((path, "not available in this Blender version"))
            continue
        struct = resolve_struct(theme, desc.struct_path, cache)
        if struct is None:
            skipped.append((path, "theme area not found"))
            continue
        try:
            setattr(struct, desc.identifier, coerce_value(value, desc))
            applied += 1
        except Exception as ex:
            skipped.append((path, str(ex) or ex.__class__.__name__))
    if redraw:
        redraw_all()
    return applied, skipped


def describe_skipped(skipped, limit=8):
    """Console listing of skipped entries; returns a short summary string."""
    if not skipped:
        return ""
    print(f"[{ADDON_NAME}] {len(skipped)} theme value(s) were skipped:")
    for path, reason in skipped[:200]:
        print(f"    {path}: {reason}")
    return f"{len(skipped)} value(s) not supported by Blender {blender_version_string()} were skipped (see System Console)"


# ---------------------------------------------------------------------------
# 8. Theme serializer (JSON)
# ---------------------------------------------------------------------------

def now_iso():
    return datetime.datetime.now().replace(microsecond=0).isoformat()


def clean_text(value, max_len, fallback=""):
    if not isinstance(value, str):
        return fallback
    value = CONTROL_CHARS_RE.sub(" ", value).strip()
    return value[:max_len] if value else fallback


def build_theme_document(values, name, description="", author="", created=None, palette=None,
                         category=None, tags=None):
    """Create the JSON-serializable document for a theme."""
    colors = {}
    settings = {}
    for path, value in values.items():
        desc = DISCOVERY.by_path.get(path)
        if desc is None:
            continue
        if desc.kind == "COLOR":
            colors[path] = to_hex(value_to_display(value, desc), include_alpha=(desc.size == 4))
        else:
            settings[path] = value
    doc = {
        "format": FILE_FORMAT_ID,
        "schema_version": SCHEMA_VERSION,
        "name": clean_text(name, MAX_NAME_LEN, "Untitled Theme"),
        "description": clean_text(description, MAX_DESCRIPTION_LEN),
        "author": clean_text(author, MAX_NAME_LEN),
        "created": created or now_iso(),
        "modified": now_iso(),
        "blender_version": blender_version_string(),
        "addon_version": ".".join(str(v) for v in ADDON_VERSION),
        "color_encoding": "sRGB hex (display referred), #RRGGBB or #RRGGBBAA",
        "colors": dict(sorted(colors.items())),
        "settings": dict(sorted(settings.items())),
    }
    if category:
        doc["category"] = clean_text(category, MAX_NAME_LEN)
    if tags:
        doc["tags"] = clean_tags(tags)
    if palette:
        doc["generator"] = {"type": "palette", "palette": palette}
    return doc


def clean_tags(tags):
    """List of up to 12 short, unique tags."""
    if isinstance(tags, str):
        tags = tags.split(",")
    out = []
    for t in tags if isinstance(tags, (list, tuple)) else ():
        t = clean_text(t, 24)
        if t and t.lower() not in (x.lower() for x in out):
            out.append(t)
    return out[:12]


class ParsedTheme:
    __slots__ = ("name", "description", "author", "created", "modified", "blender_version",
                 "values", "unknown", "invalid", "warnings", "palette", "raw", "category", "tags")


def read_json_file(filepath):
    """Read and size-check a JSON file. Raises ThemeMakerError."""
    if not filepath or not os.path.isfile(filepath):
        raise ThemeMakerError("File not found.")
    try:
        size = os.path.getsize(filepath)
    except OSError:
        raise ThemeMakerError("The file could not be read.")
    if size > MAX_THEME_FILE_BYTES:
        raise ThemeMakerError("This file is too large to be a theme (limit 8 MB).")
    try:
        with open(filepath, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except UnicodeDecodeError:
        raise ThemeMakerError("This file is not a text (UTF-8) theme file.")
    except json.JSONDecodeError as ex:
        raise ThemeMakerError(f"This is not a valid JSON file (line {ex.lineno}).")
    except PermissionError:
        raise ThemeMakerError("Permission denied while reading the file.")
    except OSError:
        raise ThemeMakerError("The file could not be read.")


def parse_theme_document(data):
    """Validate a theme document. Unknown/unsupported entries are reported, not fatal."""
    if not isinstance(data, dict):
        raise ThemeMakerError("This JSON file is not a Blender Theme Maker theme.")
    fmt = data.get("format")
    if fmt not in (FILE_FORMAT_ID, None) or not isinstance(data.get("colors", {}), dict):
        raise ThemeMakerError("This JSON file is not a Blender Theme Maker theme.")
    if fmt is None and "colors" not in data:
        raise ThemeMakerError("This JSON file is not a Blender Theme Maker theme.")
    ensure_discovery()
    pt = ParsedTheme()
    pt.raw = data
    pt.warnings = []
    schema = data.get("schema_version", 1)
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        raise ThemeMakerError("The theme file has an invalid schema version.")
    if schema > SCHEMA_VERSION:
        pt.warnings.append("This theme was made with a newer version of Theme Maker; some values may be ignored.")
    pt.name = clean_text(data.get("name"), MAX_NAME_LEN, "Imported Theme")
    pt.description = clean_text(data.get("description"), MAX_DESCRIPTION_LEN)
    pt.author = clean_text(data.get("author"), MAX_NAME_LEN)
    pt.created = clean_text(data.get("created"), 40)
    pt.modified = clean_text(data.get("modified"), 40)
    pt.blender_version = clean_text(data.get("blender_version"), 20)
    pt.category = clean_text(data.get("category"), MAX_NAME_LEN)
    pt.tags = clean_tags(data.get("tags") or [])
    pt.values = {}
    pt.unknown = []
    pt.invalid = []
    colors = data.get("colors") or {}
    settings = data.get("settings") or {}
    if not isinstance(settings, dict):
        settings = {}
        pt.warnings.append("The 'settings' block is invalid and was ignored.")
    for path, hex_value in colors.items():
        if not isinstance(path, str) or len(path) > 200:
            pt.invalid.append((str(path)[:60], "invalid property path"))
            continue
        desc = DISCOVERY.by_path.get(path)
        if desc is None or desc.kind != "COLOR":
            pt.unknown.append(path)
            continue
        try:
            rgba, has_alpha = parse_hex(hex_value)
        except ThemeMakerError as ex:
            pt.invalid.append((path, str(ex)))
            continue
        pt.values[path] = display_to_value(rgba[:desc.size], desc)
    for path, value in settings.items():
        if not isinstance(path, str) or len(path) > 200:
            continue
        desc = DISCOVERY.by_path.get(path)
        if desc is None or desc.kind == "COLOR":
            pt.unknown.append(path)
            continue
        try:
            pt.values[path] = coerce_value(value, desc)
        except ValueError as ex:
            pt.invalid.append((path, str(ex)))
    pt.palette = None
    gen = data.get("generator")
    if isinstance(gen, dict) and isinstance(gen.get("palette"), dict):
        pal = validate_palette(gen["palette"])
        if pal:
            pt.palette = pal
    if not pt.values and not pt.palette:
        raise ThemeMakerError("The theme file contains no values that this Blender version supports.")
    return pt


def load_theme_file(filepath):
    return parse_theme_document(read_json_file(filepath))


def load_theme_xml(filepath):
    """A Blender XML theme (the format of Blender's own theme presets) as a ParsedTheme.

    The XML is flattened to property paths and then goes through the same validation as
    a JSON theme: only properties this Blender version really has are used.
    """
    if xmllib is None:
        raise ThemeMakerError("XML import needs the complete add-on package (ZIP install).")
    try:
        raw, skipped = xmllib.read_theme_xml_file(filepath)
    except xmllib.XmlThemeError as ex:
        raise ThemeMakerError(str(ex))
    ensure_discovery()
    colors, settings, unknown, invalid = {}, {}, [], list(skipped)
    for path, value in raw.items():
        desc = DISCOVERY.by_path.get(path)
        if desc is None:
            unknown.append(path)
            continue
        if desc.kind == "COLOR":
            if not isinstance(value, str):
                invalid.append((path, "expected a color"))
                continue
            try:
                rgba, _a = parse_hex(value)
            except ThemeMakerError as ex:
                invalid.append((path, str(ex)))
                continue
            # Blender writes the stored (raw) values; convert to display colors for the document.
            disp = value_to_display(tuple(rgba[:desc.size]), desc)
            colors[path] = to_hex(disp, include_alpha=desc.size == 4)
        else:
            settings[path] = value
    # Blender resets to its default theme before applying an XML theme, so values the file
    # doesn't contain are Blender's defaults - not leftovers of whatever theme was active.
    try:
        base = dict(factory_reference())
    except ThemeMakerError:
        base = {}
    name = xmllib.theme_name_from_filename(filepath)
    description = "Imported from a Blender XML theme."
    if colors or settings:
        doc = {
            "format": FILE_FORMAT_ID, "schema_version": SCHEMA_VERSION, "name": name,
            "description": description, "colors": colors, "settings": settings,
        }
        pt = parse_theme_document(doc)
        base.update(pt.values)
        pt.values = base
    elif base:
        pt = parse_theme_document(build_theme_document(base, name, description))
    else:
        raise ThemeMakerError("The XML theme contains no values that this Blender version supports.")
    pt.unknown = unknown + pt.unknown
    pt.invalid = invalid + pt.invalid
    return pt


def _rna_xml_module():
    """Blender's own XML preset writer (renamed to _rna_xml in Blender 5.x)."""
    for name in ("_rna_xml", "rna_xml"):
        try:
            return __import__(name)
        except ImportError:
            continue
    return None


THEME_XML_MAP = (("preferences.themes[0]", "Theme"), ("preferences.ui_styles[0]", "ThemeStyle"))


def export_theme_xml(context, filepath):
    """Write the current theme with Blender's own writer, so Blender's Themes menu reads it."""
    mod = _rna_xml_module()
    if mod is None:
        raise ThemeMakerError("Blender's XML writer is not available in this Blender version.")
    tmp = filepath + ".tmp"
    try:
        os.makedirs(os.path.dirname(os.path.abspath(filepath)), exist_ok=True)
        mod.xml_file_write(context, tmp, THEME_XML_MAP)
        os.replace(tmp, filepath)
    except PermissionError:
        raise ThemeMakerError("Permission denied: cannot write to this folder.")
    except OSError as ex:
        raise ThemeMakerError(f"Could not write the file ({ex.strerror or 'disk error'}).")
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def write_json_atomic(filepath, data):
    """Write JSON via a temp file + rename so a crash never leaves half a file."""
    directory = os.path.dirname(filepath)
    try:
        os.makedirs(directory, exist_ok=True)
        tmp = filepath + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, filepath)
    except PermissionError:
        raise ThemeMakerError(f"Permission denied: cannot write to '{directory}'.")
    except OSError as ex:
        raise ThemeMakerError(f"Could not write the file ({ex.strerror or 'disk error'}).")


# ---------------------------------------------------------------------------
# 9. Built-in palettes & theme generator
# ---------------------------------------------------------------------------
#
# A palette is a handful of colors. The generator maps Blender's factory theme
# onto it: neutral grays follow the palette's dark->light ramp, the default
# orange selection family becomes the accent and the default blue highlight
# family becomes the selection color. Semantic colors (axis, keyframes, node
# categories, errors) are kept, so the themes stay readable everywhere.

PALETTE_KEYS = ("void", "bg", "panel", "widget", "widget_hi", "text", "accent", "select",
                "viewport_top", "viewport_bottom", "grid")

BUILTIN_PALETTES = {
    "midnight_graphite": {
        "name": "Midnight Graphite",
        "description": "Deep neutral graphite with warm amber selection. Calm and low-glare for long sessions.",
        "void": "#111215", "bg": "#1B1C20", "panel": "#25272C", "widget": "#33363C", "widget_hi": "#4B4F58",
        "text": "#E4E6EB", "accent": "#E8A33D", "select": "#5B8DEF",
        "viewport_top": "#2B2D33", "viewport_bottom": "#18191C", "grid": "#3A3D45",
    },
    "ocean_studio": {
        "name": "Ocean Studio",
        "description": "Deep sea blues with a teal accent. Cool, focused and easy on the eyes.",
        "void": "#0A141D", "bg": "#0F1E2A", "panel": "#152A39", "widget": "#1D394C", "widget_hi": "#2B5068",
        "text": "#DCEBF5", "accent": "#2EC4B6", "select": "#3A86FF",
        "viewport_top": "#1A3346", "viewport_bottom": "#0D1B25", "grid": "#2A4458",
    },
    "cyberpunk_neon": {
        "name": "Cyberpunk Neon",
        "description": "Ink-purple base with hot pink and electric cyan highlights.",
        "void": "#0C0613", "bg": "#140A1F", "panel": "#1D112F", "widget": "#2A1A42", "widget_hi": "#3E2862",
        "text": "#F2E9FF", "accent": "#FF2E97", "select": "#00D9F5",
        "viewport_top": "#231438", "viewport_bottom": "#0E0717", "grid": "#3A2459",
    },
    "arctic_blue": {
        "name": "Arctic Blue",
        "description": "Cold slate blues with icy highlights. Crisp contrast without harsh white.",
        "void": "#131921", "bg": "#1A222D", "panel": "#222C39", "widget": "#2D3A4A", "widget_hi": "#405368",
        "text": "#E8F1FA", "accent": "#8FD3FF", "select": "#4C9BE8",
        "viewport_top": "#2B3747", "viewport_bottom": "#171E27", "grid": "#3A4A5E",
    },
    "ember_red": {
        "name": "Ember Red",
        "description": "Charcoal with a red-brown glow and fiery orange-red selection.",
        "void": "#150D0C", "bg": "#1E1412", "panel": "#291B19", "widget": "#382422", "widget_hi": "#503331",
        "text": "#F5E6E3", "accent": "#FF5A36", "select": "#D9822B",
        "viewport_top": "#2F1F1D", "viewport_bottom": "#170F0E", "grid": "#4A2E2B",
    },
    "monochrome": {
        "name": "Minimal Monochrome",
        "description": "Pure neutral grays. No color distractions - only the work stands out.",
        "void": "#101010", "bg": "#1A1A1A", "panel": "#242424", "widget": "#303030", "widget_hi": "#4A4A4A",
        "text": "#EDEDED", "accent": "#D6D6D6", "select": "#7A7A7A",
        "viewport_top": "#2C2C2C", "viewport_bottom": "#191919", "grid": "#3D3D3D",
    },
    "forest_green": {
        "name": "Forest Green",
        "description": "Mossy dark greens with a fresh lime accent. Natural and relaxing.",
        "void": "#0E140F", "bg": "#151D16", "panel": "#1D281F", "widget": "#283629", "widget_hi": "#3B4E3D",
        "text": "#E3EFE3", "accent": "#A3D33C", "select": "#3FA874",
        "viewport_top": "#243226", "viewport_bottom": "#121913", "grid": "#344636",
    },
    "solarized_studio": {
        "name": "Solarized Studio",
        "description": "Inspired by the Solarized dark palette: blue-teal base, cream text, yellow and blue accents.",
        "void": "#00212B", "bg": "#002B36", "panel": "#073642", "widget": "#0D4452", "widget_hi": "#2A5C68",
        "text": "#EEE8D5", "accent": "#B58900", "select": "#268BD2",
        "viewport_top": "#0A3F4C", "viewport_bottom": "#00232C", "grid": "#1E4E5A",
    },
}


def validate_palette(pal):
    """Return a clean palette dict (hex strings) or None if invalid."""
    if not isinstance(pal, dict):
        return None
    out = {}
    for key in PALETTE_KEYS:
        try:
            out[key] = to_hex(parse_hex(pal.get(key))[0])
        except ThemeMakerError:
            return None
    for key in ("name", "description"):
        if isinstance(pal.get(key), str):
            out[key] = clean_text(pal[key], MAX_DESCRIPTION_LEN)
    return out


def palette_from_base(base_hex, accent_hex, select_hex, text_hex):
    """Derive a full palette from 4 user picked colors (New Theme dialog)."""
    base = hex_rgb(base_hex)
    h, l, s = colorsys.rgb_to_hls(*base)

    def tone(dl, sat_scale=1.0):
        return to_hex(colorsys.hls_to_rgb(h, clamp01(l + dl), clamp01(s * sat_scale)))

    if _luminance(base) > 0.18:
        # Light base: panels and widgets step towards darker shades, outlines stay dark.
        text = hex_rgb(text_hex)
        return {
            "void": to_hex(mix(text, base, 0.30)), "bg": to_hex(base), "panel": tone(-0.04), "widget": tone(-0.10),
            "widget_hi": tone(-0.19, 0.9), "text": to_hex(text),
            "accent": to_hex(hex_rgb(accent_hex)), "select": to_hex(hex_rgb(select_hex)),
            "viewport_top": tone(-0.03), "viewport_bottom": tone(-0.10), "grid": tone(-0.14),
        }
    return {
        "void": tone(-l * 0.35), "bg": to_hex(base), "panel": tone(0.04), "widget": tone(0.10),
        "widget_hi": tone(0.19, 0.9), "text": to_hex(hex_rgb(text_hex)),
        "accent": to_hex(hex_rgb(accent_hex)), "select": to_hex(hex_rgb(select_hex)),
        "viewport_top": tone(0.07), "viewport_bottom": tone(-l * 0.15), "grid": tone(0.13),
    }


def _ramp(lightness, stops):
    if lightness <= stops[0][0]:
        return stops[0][1]
    for (l0, c0), (l1, c1) in zip(stops, stops[1:]):
        if lightness <= l1:
            t = (lightness - l0) / max(1e-6, (l1 - l0))
            return mix(c0, c1, t)
    return stops[-1][1]


def _family_color(src_hls, target_rgb, ref_lightness):
    h, l, s = src_hls
    th, tl, ts = colorsys.rgb_to_hls(*target_rgb)
    nl = clamp01(tl + (l - ref_lightness) * 0.9)
    nl = min(0.95, max(0.06, nl))
    ns = ts if s > 0.4 else ts * (s / 0.4)
    return colorsys.hls_to_rgb(th, nl, ns)


def _luminance(rgb):
    def ch(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(clamp01(c)) for c in rgb[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(a, b):
    la, lb = _luminance(a), _luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def palette_is_light(pal):
    """True when the palette's background is light (dark text on light panels)."""
    return _luminance(pal["bg"]) > 0.18


def generate_theme_from_palette(palette, reference):
    """Map a reference theme snapshot (normally Blender's factory theme) onto a palette.

    Works for dark and light palettes: colors are mapped by role (background, panel,
    widget, text ...) using the reference color's lightness, not copied by lightness.
    """
    pal = {k: hex_rgb(palette[k]) for k in PALETTE_KEYS}
    light = palette_is_light(pal)
    # "Brighter than text" in the dark factory theme means "stronger than text".
    text_bright = mix(pal["text"], (0.0, 0.0, 0.0), 0.5) if light else mix(pal["text"], (1.0, 1.0, 1.0), 0.6)
    stops = (
        (0.00, pal["void"]), (0.10, pal["bg"]), (0.20, pal["panel"]), (0.32, pal["widget"]),
        (0.50, pal["widget_hi"]), (0.85, pal["text"]), (1.00, text_bright),
    )
    out = {}
    for path, value in reference.items():
        desc = DISCOVERY.by_path.get(path)
        if desc is None:
            continue
        if desc.kind != "COLOR":
            out[path] = value
            continue
        disp = value_to_display(value, desc)
        rgb = disp[:3]
        h, l, s = colorsys.rgb_to_hls(*rgb)
        chroma = max(rgb) - min(rgb)
        hue_deg = h * 360.0
        if chroma < 0.14:
            new_rgb = _ramp(l, stops)
        elif 15.0 <= hue_deg <= 50.0:
            new_rgb = _family_color((h, l, s), pal["accent"], 0.58)
        elif 195.0 <= hue_deg <= 240.0:
            new_rgb = _family_color((h, l, s), pal["select"], 0.50)
        else:
            new_rgb = rgb
        new = tuple(new_rgb) + tuple(disp[3:])
        out[path] = tuple(round(x, 5) for x in display_to_value(new, desc))

    def put(path, rgb):
        desc = DISCOVERY.by_path.get(path)
        if desc is None or path not in out:
            return
        disp = value_to_display(out[path], desc)
        out[path] = tuple(round(x, 5) for x in display_to_value(tuple(rgb) + tuple(disp[3:]), desc))

    put("view_3d.space.gradients.high_gradient", pal["viewport_top"])
    put("view_3d.space.gradients.gradient", pal["viewport_bottom"])
    put("view_3d.space.back", pal["viewport_top"])
    put("view_3d.grid", pal["grid"])
    put("view_3d.grid_major", mix(pal["grid"], pal["text"], 0.12))
    put("view_3d.object_active", pal["accent"])
    put("user_interface.editor_outline_active", pal["accent"])

    # Text drawn on a selected / highlighted widget: pick the most readable of the palette
    # text, white and near-black against that widget's selected background.
    choices = (pal["text"], (1.0, 1.0, 1.0), (0.08, 0.08, 0.08))
    for path in list(out):
        if not path.startswith("user_interface.wcol_") or not path.endswith(".text_sel"):
            continue
        inner = path[:-len("text_sel")] + "inner_sel"
        d_in = DISCOVERY.by_path.get(inner)
        if d_in is None or inner not in out:
            continue
        bg = value_to_display(out[inner], d_in)[:3]
        put(path, max(choices, key=lambda c: _contrast(c, bg)))
    return out


_FACTORY_REFERENCE = None


def factory_reference():
    """Blender's factory theme values for the running version.

    Obtained once per Blender version: the current theme is snapshotted,
    Blender's own 'Reset to Default Theme' operator runs, the defaults are
    read, and the user's theme is written back immediately. The result is
    cached on disk so this happens at most once per version.
    """
    global _FACTORY_REFERENCE
    if _FACTORY_REFERENCE is not None:
        return _FACTORY_REFERENCE
    cache_file = os.path.join(get_data_dir(), "cache", f"factory_theme_{bpy.app.version[0]}_{bpy.app.version[1]}.json")
    try:
        if os.path.isfile(cache_file):
            pt = load_theme_file(cache_file)
            if len(pt.values) >= len(DISCOVERY.descs) * 0.9:
                _FACTORY_REFERENCE = pt.values
                return _FACTORY_REFERENCE
    except ThemeMakerError:
        pass
    theme = get_theme()
    if theme is None:
        raise ThemeMakerError("No active theme found.")
    prefs = bpy.context.preferences
    current = capture_snapshot()
    theme_name = theme.name
    was_dirty = getattr(prefs, "is_dirty", None)
    try:
        bpy.ops.preferences.reset_default_theme()
        reference = capture_snapshot()
    except Exception:
        log("Could not read factory theme", exc=True)
        raise ThemeMakerError("Blender's default theme values could not be read.")
    finally:
        apply_values(current)
        try:
            theme.name = theme_name
            if was_dirty is not None:
                prefs.is_dirty = was_dirty
        except Exception:
            pass
    _FACTORY_REFERENCE = reference
    try:
        write_json_atomic(cache_file, build_theme_document(reference, "Blender Factory Theme",
                                                           "Cached reference, generated automatically"))
    except ThemeMakerError:
        pass
    return reference


# ---------------------------------------------------------------------------
# 10. Theme preset manager
# ---------------------------------------------------------------------------

def get_data_dir():
    """Writable per-user folder (never inside the add-on install folder)."""
    path = None
    if "." in ADDON_ID and hasattr(bpy.utils, "extension_path_user"):
        try:
            path = bpy.utils.extension_path_user(ADDON_ID, create=True)
        except Exception:
            path = None
    if not path:
        path = bpy.utils.user_resource("CONFIG", path="blender_theme_maker", create=True)
    return path


def user_themes_dir():
    return os.path.join(get_data_dir(), "themes")


def backups_dir():
    return os.path.join(get_data_dir(), "backups")


def builtin_presets_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "presets")


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    return slug[:48] or "theme"


class PresetInfo:
    __slots__ = ("id", "name", "description", "author", "created", "modified", "blender_version",
                 "builtin", "filepath", "swatches", "palette", "embedded", "file_category", "file_tags")


class PresetLibrary:
    def __init__(self):
        self.presets = []
        self.by_id = {}
        self.errors = []

    def scan(self):
        self.presets = []
        self.by_id = {}
        self.errors = []
        ensure_discovery()
        found_builtin = set()
        bdir = builtin_presets_dir()
        if os.path.isdir(bdir):
            files = sorted(f for f in os.listdir(bdir) if f.lower().endswith(".json"))
            files.sort(key=lambda f: (BUILTIN_ORDER.index(f[:-5]) if f[:-5] in BUILTIN_ORDER else 99, f))
            for fname in files:
                info = self._load_info(os.path.join(bdir, fname), builtin=True)
                if info:
                    found_builtin.add(fname[:-5])
        # Single-file installs have no presets folder: fall back to the
        # palettes embedded in this file so the collection is always there.
        for key in BUILTIN_ORDER:
            if key not in found_builtin and key in BUILTIN_PALETTES:
                pal = BUILTIN_PALETTES[key]
                info = PresetInfo()
                info.id = f"builtin:{key}"
                info.name = pal["name"]
                info.description = pal["description"]
                info.author = ADDON_NAME
                info.created = info.modified = ""
                info.blender_version = ""
                info.builtin = True
                info.filepath = ""
                info.palette = validate_palette(pal)
                info.embedded = True
                info.file_category = BUILTIN_CATEGORIES.get(key, "")
                info.file_tags = []
                info.swatches = self._palette_swatches(info.palette)
                self._add(info)
        udir = user_themes_dir()
        if os.path.isdir(udir):
            for fname in sorted(os.listdir(udir), key=str.lower):
                if fname.lower().endswith(".json"):
                    self._load_info(os.path.join(udir, fname), builtin=False)
        return self.presets

    def _add(self, info):
        if info.id in self.by_id:
            return
        self.presets.append(info)
        self.by_id[info.id] = info

    @staticmethod
    def _palette_swatches(pal):
        g = lambda k: parse_hex(pal[k])[0]
        return {"Background": g("viewport_top"), "Panel": g("panel"), "Widget": g("widget"),
                "Text": g("text"), "Accent": g("accent"), "Selection": g("select")}

    def _load_info(self, filepath, builtin):
        stem = os.path.splitext(os.path.basename(filepath))[0]
        try:
            data = read_json_file(filepath)
            pt = parse_theme_document(data)
        except ThemeMakerError as ex:
            self.errors.append((os.path.basename(filepath), str(ex)))
            log(f"Skipping preset {filepath}: {ex}")
            return None
        info = PresetInfo()
        info.id = f"{'builtin' if builtin else 'user'}:{stem}"
        info.name = pt.name
        info.description = pt.description
        info.author = pt.author
        info.created = pt.created
        info.modified = pt.modified
        info.blender_version = pt.blender_version
        info.builtin = builtin
        info.filepath = filepath
        info.palette = pt.palette
        info.embedded = False
        info.file_category = pt.category or (BUILTIN_CATEGORIES.get(stem, "") if builtin else "")
        info.file_tags = pt.tags
        sw = {}
        raw_colors = data.get("colors", {})
        for label, paths in SWATCH_PATHS:
            for p in paths:
                hv = raw_colors.get(p)
                if isinstance(hv, str):
                    try:
                        sw[label] = parse_hex(hv)[0]
                        break
                    except ThemeMakerError:
                        pass
        if len(sw) < 3 and pt.palette:
            sw = self._palette_swatches(pt.palette)
        info.swatches = sw
        self._add(info)
        return info

    def get(self, preset_id):
        return self.by_id.get(preset_id)

    def find_by_name(self, name, user_only=True):
        for p in self.presets:
            if p.name.lower() == name.lower() and (not user_only or not p.builtin):
                return p
        return None

    def unique_name(self, name):
        base = clean_text(name, MAX_NAME_LEN - 5, "My Theme")
        candidate, n = base, 2
        while self.find_by_name(candidate, user_only=False):
            candidate = f"{base} ({n})"
            n += 1
        return candidate

    def unique_user_path(self, name):
        udir = user_themes_dir()
        slug = slugify(name)
        candidate, n = os.path.join(udir, slug + ".json"), 2
        while os.path.exists(candidate):
            candidate = os.path.join(udir, f"{slug}_{n}.json")
            n += 1
        return candidate

    def theme_values(self, info):
        """Values to apply for a preset -> (values, notes)."""
        notes = []
        if info.embedded:
            return generate_theme_from_palette(info.palette, factory_reference()), notes
        pt = load_theme_file(info.filepath)
        values = dict(pt.values)
        same_version = pt.blender_version.split(".")[:2] == blender_version_string().split(".")[:2]
        if pt.palette and info.builtin and not same_version:
            # Built-in themes are re-generated for the running Blender version
            # so that every theme area of this version is covered.
            try:
                values = generate_theme_from_palette(pt.palette, factory_reference())
                notes.append(f"Adapted for Blender {blender_version_string()}")
                return values, notes
            except ThemeMakerError:
                pass
        if pt.unknown:
            notes.append(describe_skipped([(p, "not available in this Blender version") for p in pt.unknown]))
        if pt.invalid:
            notes.append(describe_skipped(pt.invalid))
        notes.extend(pt.warnings)
        return values, notes

    def save_user_theme(self, values, name, description="", author="", filepath=None, created=None, palette=None,
                        category=None, tags=None):
        doc = build_theme_document(values, name, description, author, created=created, palette=palette,
                                   category=category, tags=tags)
        filepath = filepath or self.unique_user_path(name)
        write_json_atomic(filepath, doc)
        stem = os.path.splitext(os.path.basename(filepath))[0]
        return f"user:{stem}", filepath


LIBRARY = PresetLibrary()


# ---------------------------------------------------------------------------
# 11. Persistent add-on state (favorites, recents, active theme)
# ---------------------------------------------------------------------------

class AddonState:
    DEFAULTS = {
        "active_preset": "",
        "recent_presets": [],
        "favorite_presets": [],
        "favorite_props": [],
        "recent_props": [],
        "prop_counts": {},
        "favorite_colors": [],     # HEX codes
        "favorite_palettes": [],   # palette ids
        "theme_meta": {},          # preset id -> {"category": str, "tags": [str]}
        "categories": [],          # ordered category names (defaults added on load)
        "token_mapping": {},       # palette token -> [theme property paths] (user overrides)
        "ignored_checks": [],      # accessibility checks the user chose to ignore
    }

    def __init__(self):
        self.data = {k: (list(v) if isinstance(v, list) else dict(v) if isinstance(v, dict) else v)
                     for k, v in self.DEFAULTS.items()}
        self._dirty = False

    @property
    def path(self):
        return os.path.join(get_data_dir(), "state.json")

    def load(self):
        try:
            if os.path.isfile(self.path) and os.path.getsize(self.path) < 2 * 1024 * 1024:
                with open(self.path, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                if isinstance(raw, dict):
                    for key, default in self.DEFAULTS.items():
                        val = raw.get(key)
                        if isinstance(val, type(default)):
                            self.data[key] = val
        except Exception:
            log("state.json is unreadable; starting with defaults", exc=True)
        # sanitize
        for key in ("recent_presets", "favorite_presets", "favorite_props", "recent_props"):
            self.data[key] = [str(x)[:200] for x in self.data[key] if isinstance(x, str)][:200]
        self.data["prop_counts"] = {str(k)[:200]: int(v) for k, v in self.data["prop_counts"].items()
                                    if isinstance(v, int)}
        if not isinstance(self.data["active_preset"], str):
            self.data["active_preset"] = ""
        for key in ("favorite_colors", "favorite_palettes", "ignored_checks"):
            self.data[key] = [str(x)[:200] for x in self.data[key] if isinstance(x, str)][:200]
        meta = {}
        for pid, m in self.data["theme_meta"].items():
            if isinstance(pid, str) and isinstance(m, dict):
                entry = {"category": clean_text(m.get("category"), MAX_NAME_LEN)}
                if isinstance(m.get("tags"), list):   # present only once the user set tags
                    entry["tags"] = clean_tags(m["tags"])
                meta[pid[:200]] = entry
        self.data["theme_meta"] = meta
        cats = []
        for c in self.data["categories"]:
            c = clean_text(c, MAX_NAME_LEN) if isinstance(c, str) else ""
            if c and c.lower() not in (x.lower() for x in cats):
                cats.append(c)
        if not cats:
            cats = list(DEFAULT_CATEGORIES)
        if FALLBACK_CATEGORY not in cats:
            cats.append(FALLBACK_CATEGORY)
        self.data["categories"] = cats[:60]
        mapping = {}
        for tok, paths in self.data["token_mapping"].items():
            known = colorlib.TOKEN_IDS if colorlib is not None else ()
            if (tok in known or (colorlib is None and isinstance(tok, str))) and isinstance(paths, list):
                mapping[tok] = [p for p in paths if isinstance(p, str) and len(p) <= 200][:64]
        self.data["token_mapping"] = mapping

    def save(self):
        try:
            write_json_atomic(self.path, self.data)
            self._dirty = False
        except ThemeMakerError as ex:
            log(f"Could not save add-on state: {ex}")

    def save_later(self):
        """Debounced save - avoids a disk write for every color drag."""
        self._dirty = True
        if not bpy.app.timers.is_registered(_state_save_timer):
            bpy.app.timers.register(_state_save_timer, first_interval=3.0)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        self.data[key] = value

    def note_props_changed(self, paths):
        recent = [p for p in self.data["recent_props"] if p not in paths]
        self.data["recent_props"] = (list(paths)[:RECENT_PROPS_MAX] + recent)[:RECENT_PROPS_MAX]
        counts = self.data["prop_counts"]
        for p in paths:
            counts[p] = counts.get(p, 0) + 1
        if len(counts) > 400:
            for k, _v in sorted(counts.items(), key=lambda kv: kv[1])[:len(counts) - 400]:
                counts.pop(k, None)
        self.save_later()

    def note_preset_used(self, preset_id):
        rec = [p for p in self.data["recent_presets"] if p != preset_id]
        self.data["recent_presets"] = [preset_id] + rec[:RECENT_PRESETS_MAX - 1]
        self.data["active_preset"] = preset_id
        self.save_later()


STATE = AddonState()


# Theme categories and tags --------------------------------------------------

DEFAULT_CATEGORIES = ("Professional", "Dark", "Light", "Gaming", "Minimal", "Creative", "Cinematic", "Custom")
FALLBACK_CATEGORY = "Custom"
BUILTIN_CATEGORIES = {
    "midnight_graphite": "Professional",
    "ocean_studio": "Dark",
    "cyberpunk_neon": "Gaming",
    "arctic_blue": "Professional",
    "ember_red": "Cinematic",
    "monochrome": "Minimal",
    "forest_green": "Creative",
    "solarized_studio": "Professional",
}


def theme_category(info):
    """Category of a preset: user choice > file > built-in default > Custom."""
    if info is None:
        return FALLBACK_CATEGORY
    meta = STATE["theme_meta"].get(info.id)
    cat = (meta or {}).get("category") or getattr(info, "file_category", "") or FALLBACK_CATEGORY
    for c in STATE["categories"]:
        if c.lower() == cat.lower():
            return c
    # a category that no longer exists (deleted) - the theme itself is kept
    return FALLBACK_CATEGORY


def theme_tags(info):
    if info is None:
        return []
    meta = STATE["theme_meta"].get(info.id)
    if meta is not None and "tags" in meta:
        return list(meta["tags"])
    return list(getattr(info, "file_tags", []) or [])


def register_imported_meta(preset_id, category, tags):
    """Remember category/tags of an imported theme; unknown categories are added."""
    if category and category.lower() not in (c.lower() for c in STATE["categories"]):
        STATE["categories"].append(category)
    set_theme_meta(preset_id, category=category or FALLBACK_CATEGORY, tags=tags or [])


def set_theme_meta(preset_id, category=None, tags=None):
    meta = STATE["theme_meta"].setdefault(preset_id, {"category": ""})
    if category is not None:
        meta["category"] = clean_text(category, MAX_NAME_LEN)
    if tags is not None:
        meta["tags"] = clean_tags(tags)
    STATE.save_later()


def move_theme_meta(old_id, new_id):
    meta = STATE["theme_meta"].pop(old_id, None)
    if meta is not None and new_id:
        STATE["theme_meta"][new_id] = meta
    STATE.save_later()


def _state_save_timer():
    if STATE._dirty:
        STATE.save()
    return None


# ---------------------------------------------------------------------------
# 12. History (undo / redo), session snapshots and change tracker
# ---------------------------------------------------------------------------

class SessionSnapshots:
    """Reference states used by Restore / Compare / status indicators."""

    def __init__(self):
        self.original = {}     # theme when this Blender session started
        self.last_saved = {}   # theme as last saved to Blender preferences
        self.compare_after = None  # values hidden while Before/After shows 'before'
        self.preset_values = {}    # values of the active preset as saved on disk
        self.preset_values_id = ""

    @property
    def comparing(self):
        return self.compare_after is not None


SNAPSHOTS = SessionSnapshots()


_HISTORY_SEQ = itertools.count()


class HistoryEntry:
    __slots__ = ("label", "changes", "time", "seq")

    def __init__(self, label, changes):
        self.label = label
        self.changes = changes     # {path: (old value, new value)} - real theme values
        self.time = time.time()
        self.seq = next(_HISTORY_SEQ)  # creation order (clock ticks can tie on Windows)


class HistoryMarker:
    """A timeline event that changed no theme value (e.g. 'Theme Saved')."""
    __slots__ = ("label", "time", "seq")

    def __init__(self, label):
        self.label = label
        self.time = time.time()
        self.seq = next(_HISTORY_SEQ)


class History:
    """Real undo/redo for theme edits, built from value diffs."""

    MAX_MARKERS = 60

    def __init__(self):
        self.undo_stack = []
        self.redo_stack = []
        self.markers = []

    def mark(self, label):
        self.markers.append(HistoryMarker(label))
        del self.markers[:-self.MAX_MARKERS]

    def timeline(self):
        """Undo entries and markers, newest first: [(time, kind, index_or_None, item)]."""
        items = [(e.time, "CHANGE", i, e) for i, e in enumerate(self.undo_stack)]
        oldest = self.undo_stack[0].time if self.undo_stack else 0.0
        items += [(m.time, "MARK", None, m) for m in self.markers if m.time >= oldest or not self.undo_stack]
        items.sort(key=lambda it: (it[0], it[3].seq), reverse=True)
        return items

    def goto(self, index):
        """Undo everything after undo_stack[index] (that entry stays applied)."""
        count = 0
        while len(self.undo_stack) > index + 1:
            self.undo()
            count += 1
        return count

    def limit(self):
        prefs = addon_prefs()
        return int(getattr(prefs, "history_size", 100)) if prefs else 100

    def push(self, label, changes):
        if not changes:
            return
        self.undo_stack.append(HistoryEntry(label, changes))
        del self.undo_stack[:-self.limit()]
        self.redo_stack.clear()

    def undo(self):
        if not self.undo_stack:
            return None
        entry = self.undo_stack.pop()
        apply_values({p: old for p, (old, _new) in entry.changes.items()})
        self.redo_stack.append(entry)
        return entry

    def redo(self):
        if not self.redo_stack:
            return None
        entry = self.redo_stack.pop()
        apply_values({p: new for p, (_old, new) in entry.changes.items()})
        self.undo_stack.append(entry)
        return entry

    def clear(self):
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.markers.clear()


HISTORY = History()


class ChangeTracker:
    """Detects edits made with Blender's native color pickers.

    Edits through the add-on's widgets write straight into the theme (that is
    the live preview). To give those edits undo history and 'recently changed'
    entries, the tracker compares the theme against a baseline:
      * msgbus notifications on theme structs schedule a one-shot check,
      * panel drawing triggers a throttled check,
    and a change is committed once values are stable (so one color-picker
    drag becomes one undo step). No permanent timers are used.
    """

    POLL_INTERVAL = 0.5
    SETTLE_DELAY = 0.6

    def __init__(self):
        self.baseline = {}
        self.pending = None
        self.last_poll = 0.0
        self.version = 0  # increments whenever the theme changes
        self._status_cache = (None, None)

    def reset_baseline(self, snapshot=None):
        self.baseline = snapshot if snapshot is not None else capture_snapshot()
        self.pending = None
        self.version += 1

    def commit_external(self):
        """Commit edits made outside add-on operators. Returns changes."""
        if SNAPSHOTS.comparing or not self.baseline:
            return {}
        current = capture_snapshot()
        changes = diff_snapshots(self.baseline, current)
        if changes:
            if len(changes) == 1:
                path = next(iter(changes))
                desc = DISCOVERY.by_path.get(path)
                label = f"Edit {desc.label if desc else path}"
            else:
                label = f"Edit {len(changes)} values"
            HISTORY.push(label, changes)
            STATE.note_props_changed(list(changes.keys()))
            self.version += 1
        self.baseline = current
        self.pending = None
        return changes

    def poll(self, force=False):
        now = time.time()
        if not force and now - self.last_poll < self.POLL_INTERVAL:
            return
        self.last_poll = now
        if SNAPSHOTS.comparing or not self.baseline:
            return
        current = capture_snapshot()
        if not diff_snapshots(self.baseline, current):
            self.pending = None
            return
        if self.pending is not None and not diff_snapshots(self.pending, current):
            self.commit_external()
        else:
            self.pending = current
            schedule_tracker_check()

    def status(self):
        """(prefs_unsaved, preset_modified) - cached per theme version."""
        key = (self.version, SNAPSHOTS.preset_values_id)
        if self._status_cache[0] == key:
            return self._status_cache[1]
        current = self.baseline or capture_snapshot()
        prefs_unsaved = bool(diff_snapshots(SNAPSHOTS.last_saved, current)) if SNAPSHOTS.last_saved else False
        preset_modified = False
        if SNAPSHOTS.preset_values:
            sub = {p: current[p] for p in SNAPSHOTS.preset_values if p in current}
            preset_modified = bool(diff_snapshots(SNAPSHOTS.preset_values, sub))
        result = (prefs_unsaved, preset_modified)
        self._status_cache = (key, result)
        return result


TRACKER = ChangeTracker()


def _tracker_timer():
    try:
        TRACKER.poll(force=True)
        redraw_all()
    except Exception:
        log("Change tracker failed", exc=True)
    return None


def schedule_tracker_check():
    if not bpy.app.timers.is_registered(_tracker_timer):
        bpy.app.timers.register(_tracker_timer, first_interval=ChangeTracker.SETTLE_DELAY)


_MSGBUS_OWNER = object()


def _on_theme_msgbus(*_args):
    schedule_tracker_check()


def subscribe_msgbus():
    try:
        bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    except Exception:
        pass
    for type_name in DISCOVERY.struct_types:
        rna_type = getattr(bpy.types, type_name, None)
        if rna_type is None:
            continue
        try:
            bpy.msgbus.subscribe_rna(key=rna_type, owner=_MSGBUS_OWNER, args=(), notify=_on_theme_msgbus)
        except Exception:
            log(f"msgbus subscription failed for {type_name}", exc=True)


def run_theme_change(label, func):
    """Run func() that edits the theme and record it as one undo step.

    Returns func's result. Any edits made earlier with native widgets are
    committed first so they get their own undo entry.
    """
    TRACKER.commit_external()
    before = TRACKER.baseline or capture_snapshot()
    result = func()
    after = capture_snapshot()
    changes = diff_snapshots(before, after)
    HISTORY.push(label, changes)
    if changes:
        STATE.note_props_changed(list(changes.keys())[:RECENT_PROPS_MAX])
    TRACKER.reset_baseline(after)
    redraw_all()
    return result


def set_active_preset(preset_id, values=None):
    """Remember the active preset and its saved values (for 'modified' status)."""
    STATE["active_preset"] = preset_id or ""
    SNAPSHOTS.preset_values = dict(values) if values else {}
    SNAPSHOTS.preset_values_id = f"{preset_id}:{time.time()}"
    if preset_id:
        STATE.note_preset_used(preset_id)
    else:
        STATE.save_later()


def load_active_preset_values():
    """On startup: load saved values of the active preset for status display."""
    info = LIBRARY.get(STATE["active_preset"])
    if info is None:
        SNAPSHOTS.preset_values = {}
        return
    try:
        if info.embedded:
            SNAPSHOTS.preset_values = {}
        else:
            SNAPSHOTS.preset_values = dict(load_theme_file(info.filepath).values)
    except ThemeMakerError:
        SNAPSHOTS.preset_values = {}
    SNAPSHOTS.preset_values_id = f"{info.id}:{time.time()}"


def write_backup(label="backup"):
    snapshot = capture_snapshot()
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(backups_dir(), f"{slugify(label)}_{stamp}.json")
    theme = get_theme()
    name = theme.name if theme else "Theme"
    write_json_atomic(path, build_theme_document(
        snapshot, f"Backup {stamp}", f"Backup of theme '{name}' created by {ADDON_NAME}"))
    return path


FIRST_BACKUP_NAME = "original_theme_before_theme_maker.json"


def ensure_first_run_backup():
    """Keep a permanent copy of the theme as it was before the add-on was ever used."""
    path = os.path.join(backups_dir(), FIRST_BACKUP_NAME)
    if os.path.isfile(path):
        return
    try:
        write_json_atomic(path, build_theme_document(
            SNAPSHOTS.original or capture_snapshot(), "Original Theme (first run)",
            "Your theme as it was the first time Blender Theme Maker was enabled."))
    except ThemeMakerError as ex:
        log(f"First-run backup failed: {ex}")


# ---------------------------------------------------------------------------
# 13. Property groups
# ---------------------------------------------------------------------------

_SWATCH_CACHE = {}  # preset_id -> list of rgba
_PREVIEWS = None
_ICON_CACHE = {}


def color_icon(colors):
    """Icon id of a generated icon showing the given colors as vertical bands.

    Returns 0 when previews are unavailable (background mode).
    """
    global _PREVIEWS
    if bpy.app.background or not colors:
        return 0
    key = "btm_" + "_".join(to_hex(c) for c in colors)
    hit = _ICON_CACHE.get(key)
    if hit:
        return hit
    try:
        if _PREVIEWS is None:
            _PREVIEWS = bpy.utils.previews.new()
        size = 32
        n = len(colors)
        row = []
        for x in range(size):
            c = colors[min(n - 1, x * n // size)]
            row.extend((float(c[0]), float(c[1]), float(c[2]), 1.0))
        pixels = row * size
        prev = _PREVIEWS.new(key)
        prev.icon_size = (size, size)
        prev.icon_pixels_float = pixels
        prev.image_size = (size, size)
        prev.image_pixels_float = pixels
        _ICON_CACHE[key] = prev.icon_id
        return prev.icon_id
    except Exception:
        log("Could not create color preview icon", exc=True)
        return 0


def release_color_icons():
    global _PREVIEWS
    if _PREVIEWS is not None:
        try:
            bpy.utils.previews.remove(_PREVIEWS)
        except Exception:
            pass
    _PREVIEWS = None
    _ICON_CACHE.clear()


def _favorite_get(self):
    return self.preset_id in STATE["favorite_presets"]


def _favorite_set(self, value):
    favs = [p for p in STATE["favorite_presets"] if p != self.preset_id]
    if value:
        favs.append(self.preset_id)
    STATE["favorite_presets"] = favs
    STATE.save_later()


class BTM_PresetItem(PropertyGroup):
    preset_id: StringProperty()
    is_builtin: BoolProperty()
    description: StringProperty()
    category: StringProperty()
    created: StringProperty()
    modified: StringProperty()
    is_favorite: BoolProperty(name="Favorite", description="Mark this theme as a favorite",
                              get=_favorite_get, set=_favorite_set)



# Previews of themes in the list are drawn as generated color icons: exact
# colors and nothing clickable. Key colors of the *active* theme are drawn
# from the real theme properties instead, so they are editable (live).
SWATCH_SHORT = ("BG", "Panel", "Widget", "Text", "Accent", "Select")

_SUPPRESS_INDEX_UPDATE = False


def refresh_preset_list(state=None, select_id=None):
    """Rescan preset files and rebuild the UI list."""
    global _SUPPRESS_INDEX_UPDATE
    LIBRARY.scan()
    _SWATCH_CACHE.clear()
    for info in LIBRARY.presets:
        _SWATCH_CACHE[info.id] = [tuple(info.swatches.get(lbl, (0, 0, 0, 1))) for lbl, _p in SWATCH_PATHS]
    if state is None:
        wm = bpy.context.window_manager
        state = getattr(wm, "btm", None) if wm else None
    if state is None:
        return
    select_id = select_id or STATE["active_preset"]
    _SUPPRESS_INDEX_UPDATE = True
    try:
        state.presets.clear()
        index = -1
        for i, info in enumerate(LIBRARY.presets):
            item = state.presets.add()
            item.name = info.name
            item.preset_id = info.id
            item.is_builtin = info.builtin
            item.description = info.description
            item.category = theme_category(info)
            item.created = info.created or ""
            item.modified = info.modified or info.created or ""
            if info.id == select_id:
                index = i
        state.presets_index = max(index, 0) if state.presets else 0
    finally:
        _SUPPRESS_INDEX_UPDATE = False


def select_preset_in_list(state, preset_id):
    """Highlight a preset in the UI list without triggering apply-on-click."""
    global _SUPPRESS_INDEX_UPDATE
    if state is None:
        return
    for i, item in enumerate(state.presets):
        if item.preset_id == preset_id:
            if state.presets_index != i:
                _SUPPRESS_INDEX_UPDATE = True
                try:
                    state.presets_index = i
                finally:
                    _SUPPRESS_INDEX_UPDATE = False
            return


def _on_preset_index(self, context):
    if _SUPPRESS_INDEX_UPDATE:
        return
    prefs = addon_prefs()
    if prefs is not None and not prefs.apply_on_click:
        return
    if 0 <= self.presets_index < len(self.presets):
        item = self.presets[self.presets_index]
        # Always apply, even if it is the remembered active theme: the
        # interface may show other colors (e.g. preferences were not saved).
        try:
            bpy.ops.btm.apply_preset("INVOKE_DEFAULT", preset_id=item.preset_id)
        except Exception:
            log("Apply on click failed", exc=True)


_SECTION_ITEMS = []


def _section_items(self, context):
    global _SECTION_ITEMS
    ensure_discovery()
    items = []
    n = 0
    used = set()
    # Separators (None) instead of headings: headings without explicit
    # numbers could collide with item values.
    for heading, members in SECTION_HEADINGS:
        if members is None:
            continue
        for s in members:
            used.add(s)
    for heading, members in SECTION_HEADINGS:
        sec_list = [s for s in DISCOVERY.sections if (s in members if members else s not in used)]
        if not sec_list:
            continue
        if items:
            items.append(None)
        for s in sec_list:
            info = SECTION_INFO.get(s)
            desc = info[2] if info and info[2] else section_label(s)
            items.append((s, section_label(s), desc, section_icon(s), n))
            n += 1
    items.append(None)
    for ident, label, ic, desc in QUICK_SECTIONS:
        items.append((ident, label, desc, icon(ic), n))
        n += 1
    _SECTION_ITEMS = items  # keep a reference: Blender requires it
    return _SECTION_ITEMS


def inspected_desc(state):
    if not state.inspect_path:
        return None
    return DISCOVERY.by_path.get(state.inspect_path)


_INSPECTOR_MESSAGE = {"text": "", "error": False}


def _hex_get(self):
    desc = inspected_desc(self)
    if desc is None or desc.kind != "COLOR":
        return ""
    value = read_value(desc)
    if value is None:
        return ""
    return to_hex(value_to_display(value, desc), include_alpha=(desc.size == 4))


def _hex_set(self, text):
    desc = inspected_desc(self)
    if desc is None or desc.kind != "COLOR":
        return
    try:
        rgba, has_alpha = parse_hex(text)
    except ThemeMakerError as ex:
        _INSPECTOR_MESSAGE.update(text=str(ex), error=True)
        return
    current = read_value(desc) or (0, 0, 0, 1)
    if desc.size == 4 and not has_alpha:
        rgba = rgba[:3] + (value_to_display(current, desc)[3],)
    value = display_to_value(rgba[:desc.size], desc)
    run_theme_change(f"Set {desc.label} to {to_hex(rgba, has_alpha)}", lambda: apply_values({desc.path: value}))
    _INSPECTOR_MESSAGE.update(text=f"Applied {to_hex(rgba, desc.size == 4 and has_alpha)}", error=False)


def _rgba_get(self):
    desc = inspected_desc(self)
    if desc is None or desc.kind != "COLOR":
        return (0, 0, 0, 255)
    value = read_value(desc)
    if value is None:
        return (0, 0, 0, 255)
    disp = list(value_to_display(value, desc))
    if len(disp) < 4:
        disp.append(1.0)
    return tuple(int(round(c * 255)) for c in disp[:4])


def _rgba_set(self, values):
    desc = inspected_desc(self)
    if desc is None or desc.kind != "COLOR":
        return
    disp = tuple(max(0, min(255, int(v))) / 255.0 for v in values)
    value = display_to_value(disp[:desc.size], desc)
    # Slider drags produce many calls; the tracker turns them into one undo step.
    apply_values({desc.path: value})
    schedule_tracker_check()


# Main navigation: three work areas, each with its own pages.
AREAS = (
    ("DESIGN", "Design Studio", "Palettes, color editing, preview, theme comparison and history", "BRUSHES_ALL"),
    ("SMART", "Smart Designer", "Image to theme, theme generator, contrast checker and suggestions", "SHADERFX"),
    ("MANAGER", "Theme Manager", "Theme collection, quick switching, packages, categories and restore",
     "ASSET_MANAGER"),
)
AREA_PAGES = {
    "DESIGN": (
        ("PALETTE", "Palette", "Color palettes, harmony rules and palette-to-theme mapping", "COLOR"),
        ("EDITOR", "Colors", "Edit every color and value of the active theme (live)", "PROPERTIES"),
        ("INSPECTOR", "Advanced", "HEX / RGBA editing of a single theme color", "EYEDROPPER"),
        ("PREVIEW", "Preview", "Preview Studio: sample interface components in any theme's colors", "HIDE_OFF"),
        ("COMPARE", "Compare", "Compare two themes side by side", "ARROW_LEFTRIGHT"),
        ("HISTORY", "History", "Undo/redo timeline, Before/After and snapshots", "TIME"),
    ),
    "SMART": (
        ("IMAGE", "Image", "Create a theme from the colors of an image", "IMAGE_DATA"),
        ("GENERATOR", "Generator", "Generate harmonious themes from a style", "SHADERFX"),
        ("ACCESS", "Contrast", "Accessibility checker (WCAG contrast)", "ZOOM_ALL"),
        ("SUGGEST", "Suggestions", "Color suggestions that match your current theme", "OUTLINER_OB_LIGHT"),
    ),
    "MANAGER": (
        ("LIBRARY", "Library", "Browse, apply, organise, import and export themes", "PRESET"),
        ("SWITCH", "Quick Switch", "Switch between favorite and recent themes", "FILE_REFRESH"),
        ("PACKAGES", "Packages", "Share themes as .zip packages", "PACKAGE"),
        ("CATEGORIES", "Categories", "Organise themes into categories and tags", "OUTLINER_COLLECTION"),
        ("RESTORE", "Restore", "Restore, backups and saving Blender preferences", "RECOVER_LAST"),
    ),
}


def _enum_items(rows):
    return tuple((ident, name, desc, icon(ic), i) for i, (ident, name, desc, ic) in enumerate(rows))


_CATEGORY_FILTER_ITEMS = []


def _category_filter_items(self, context):
    global _CATEGORY_FILTER_ITEMS
    items = [("ALL", "All Categories", "Show themes of every category", icon("ASSET_MANAGER"), 0)]
    for i, cat in enumerate(STATE["categories"]):
        items.append((f"C{i}", cat, f"Only '{cat}' themes", icon("OUTLINER_COLLECTION"), i + 1))
    _CATEGORY_FILTER_ITEMS = items
    return _CATEGORY_FILTER_ITEMS


def category_from_filter(ident):
    if ident.startswith("C") and ident[1:].isdigit():
        i = int(ident[1:])
        if 0 <= i < len(STATE["categories"]):
            return STATE["categories"][i]
    return None


def _lib_tags_get(self):
    info = _selected_info(self)
    return ", ".join(theme_tags(info)) if info else ""


def _lib_tags_set(self, text):
    info = _selected_info(self)
    if info is not None:
        set_theme_meta(info.id, tags=text)


def _selected_info(state):
    if 0 <= state.presets_index < len(state.presets):
        return LIBRARY.get(state.presets[state.presets_index].preset_id)
    return None


def goto_page(state, area, page):
    """Navigate the Theme Maker panel (used by buttons that jump to a page)."""
    state.area = area
    setattr(state, f"{area.lower()}_page", page)
    _sync_nav(state)


# One enum with every page ("AREA:PAGE") drives the F7 navigation list. A property change
# makes Blender rebuild an open popup; an operator button does not reliably do that.
NAV_ITEMS = tuple(
    (f"{area}:{ident}", name, desc, icon(ic), i)
    for i, (area, ident, name, desc, ic) in enumerate(
        (area, ident, name, desc, ic) for area, _n, _d, _i in AREAS for ident, name, desc, ic in AREA_PAGES[area]))
_NAV_GUARD = [False]


def _sync_nav(state, _context=None):
    """Keep nav_page in step when area / page are changed elsewhere (sidebar tabs, jumps)."""
    if _NAV_GUARD[0]:
        return
    try:
        key = f"{state.area}:{getattr(state, state.area.lower() + '_page')}"
        if state.nav_page != key:
            _NAV_GUARD[0] = True
            state.nav_page = key
    except Exception:
        pass
    finally:
        _NAV_GUARD[0] = False


def _nav_update(state, _context):
    if _NAV_GUARD[0]:
        return
    _NAV_GUARD[0] = True
    try:
        area, page = state.nav_page.split(":", 1)
        if state.area != area:
            state.area = area
        if getattr(state, f"{area.lower()}_page") != page:
            setattr(state, f"{area.lower()}_page", page)
    except Exception:
        pass
    finally:
        _NAV_GUARD[0] = False


class BTM_State(PropertyGroup):
    area: EnumProperty(name="Area", items=_enum_items(AREAS), default="MANAGER", update=_sync_nav)
    design_page: EnumProperty(name="Design Studio Page", items=_enum_items(AREA_PAGES["DESIGN"]),
                              default="PALETTE", update=_sync_nav)
    smart_page: EnumProperty(name="Smart Designer Page", items=_enum_items(AREA_PAGES["SMART"]), default="IMAGE",
                             update=_sync_nav)
    manager_page: EnumProperty(name="Theme Manager Page", items=_enum_items(AREA_PAGES["MANAGER"]),
                               default="LIBRARY", update=_sync_nav)
    nav_page: EnumProperty(name="Page", items=NAV_ITEMS, default="MANAGER:LIBRARY", update=_nav_update)
    lib_category: EnumProperty(name="Category", description="Show only themes of this category",
                               items=_category_filter_items)
    lib_view: EnumProperty(
        name="Show",
        items=(
            ("ALL", "All Themes", "Every theme", icon("PRESET"), 0),
            ("FAVORITES", "Favorites", "Only favorite themes", icon("SOLO_ON"), 1),
            ("RECENT_USED", "Recently Used", "Themes you applied recently", icon("TIME"), 2),
            ("RECENT_CREATED", "Recently Created", "The 10 most recently created themes", icon("FILE_NEW"), 3),
        ),
        default="ALL",
    )
    lib_sort: EnumProperty(
        name="Sort",
        items=(
            ("FAVORITES", "Favorites First", "Favorites, then built-in, then your themes", icon("SOLO_ON"), 0),
            ("NAME", "Name", "Alphabetical", icon("SORTALPHA"), 1),
            ("DATE", "Date Modified", "Most recently changed first", icon("SORTTIME"), 2),
            ("CATEGORY", "Category", "Grouped by category", icon("OUTLINER_COLLECTION"), 3),
        ),
        default="FAVORITES",
    )
    lib_layout: EnumProperty(
        name="Layout",
        items=(("LIST", "List", "Compact list", icon("LONGDISPLAY"), 0),
               ("CARDS", "Cards", "Theme cards with palette previews", icon("IMGDISPLAY"), 1)),
        default="LIST",
    )
    lib_search: StringProperty(name="Search Themes", description="Filter themes by name, category, tag or author",
                               options={"TEXTEDIT_UPDATE"})
    lib_card_page: IntProperty(name="Page", min=0, default=0)
    lib_tags: StringProperty(name="Tags", description="Comma separated tags for the selected theme, e.g. 'dark, warm'",
                             get=_lib_tags_get, set=_lib_tags_set)
    presets: CollectionProperty(type=BTM_PresetItem)
    presets_index: IntProperty(name="Theme", update=_on_preset_index)
    section: EnumProperty(name="Category", description="Theme area to edit", items=_section_items)
    search: StringProperty(name="Search", description="Search theme colors by name, e.g. 'grid', 'selected', 'header'",
                           options={"TEXTEDIT_UPDATE"})
    filter_kind: EnumProperty(
        name="Show",
        items=(
            ("ALL", "All", "Colors and appearance values"),
            ("COLOR", "Colors", "Only colors"),
            ("VALUES", "Sizes & Values", "Line widths, sizes, roundness and other non-color values"),
        ),
        default="ALL",
    )
    only_modified: BoolProperty(name="Changed Only",
                                description="Only show values changed since this Blender session started")
    inspect_path: StringProperty(name="Inspected Property")
    hex_value: StringProperty(name="HEX", description="Color code, e.g. #1E2430 or #1E2430FF (with alpha)",
                              get=_hex_get, set=_hex_set)
    rgba_255: IntVectorProperty(name="RGBA", description="Red, green, blue and alpha (0-255)",
                                size=4, min=0, max=255, get=_rgba_get, set=_rgba_set)


# ---------------------------------------------------------------------------
# 14. Operators
# ---------------------------------------------------------------------------

def get_state(context):
    wm = context.window_manager
    return getattr(wm, "btm", None) if wm else None


def report_error(op, message):
    op.report({"ERROR"}, message)
    return {"CANCELLED"}


class BTM_OT_open(Operator):
    """Open Blender Theme Maker (F7)"""
    bl_idname = "btm.open"
    bl_label = "Open Theme Maker"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            TRACKER.commit_external()
            bpy.ops.wm.call_panel(name=BTM_PT_popup.bl_idname, keep_open=True)
        except Exception:
            log("Could not open the Theme Maker popup", exc=True)
            return report_error(self, "Theme Maker could not open here. Use the 'Theme Maker' tab in the "
                                      "3D Viewport sidebar (N).")
        return {"FINISHED"}


class BTM_OT_apply_preset(Operator):
    """Apply this theme to Blender's interface"""
    bl_idname = "btm.apply_preset"
    bl_label = "Apply Theme"
    bl_options = {"REGISTER"}

    preset_id: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        state = get_state(context)
        preset_id = self.preset_id
        if not preset_id and state and 0 <= state.presets_index < len(state.presets):
            preset_id = state.presets[state.presets_index].preset_id
        info = LIBRARY.get(preset_id)
        if info is None:
            refresh_preset_list(state)
            info = LIBRARY.get(preset_id)
        if info is None:
            return report_error(self, "Theme not found. It may have been deleted.")
        try:
            values, notes = LIBRARY.theme_values(info)
        except ThemeMakerError as ex:
            return report_error(self, f"Could not load '{info.name}': {ex}")
        applied, skipped = run_theme_change(f"Apply theme '{info.name}'", lambda: apply_values(values))
        set_active_preset(info.id, values)
        TRACKER.version += 1
        select_preset_in_list(state, info.id)
        msg = f"Applied '{info.name}' ({applied} values)"
        extra = [n for n in notes if n]
        if skipped:
            extra.append(describe_skipped(skipped))
        if extra:
            self.report({"WARNING"}, msg + ". " + "; ".join(extra))
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class BTM_OT_new_theme(Operator):
    """Create a new theme from the current colors or from a few base colors"""
    bl_idname = "btm.new_theme"
    bl_label = "New Theme"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", default="My Theme", maxlen=MAX_NAME_LEN)
    description: StringProperty(name="Description", maxlen=MAX_DESCRIPTION_LEN)
    author: StringProperty(name="Author", maxlen=MAX_NAME_LEN)
    source: EnumProperty(
        name="Start From",
        items=(
            ("CURRENT", "Current Colors", "Start from the colors you see right now"),
            ("PALETTE", "Base Colors", "Generate a complete theme from four colors"),
        ),
        default="CURRENT",
    )
    base: FloatVectorProperty(name="Background", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                              default=(0.11, 0.12, 0.14))
    accent: FloatVectorProperty(name="Accent", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                                default=(0.91, 0.64, 0.24))
    select: FloatVectorProperty(name="Selection", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                                default=(0.36, 0.55, 0.94))
    text: FloatVectorProperty(name="Text", subtype="COLOR_GAMMA", size=3, min=0, max=1,
                              default=(0.9, 0.91, 0.93))

    def invoke(self, context, event):
        prefs = addon_prefs()
        if prefs and not self.author:
            self.author = prefs.default_author
        self.name = LIBRARY.unique_name("My Theme")
        return context.window_manager.invoke_props_dialog(self, width=380)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "name")
        layout.prop(self, "description")
        layout.prop(self, "author")
        layout.separator()
        layout.prop(self, "source", expand=True)
        if self.source == "PALETTE":
            col = layout.column(align=True)
            col.prop(self, "base")
            col.prop(self, "accent")
            col.prop(self, "select")
            col.prop(self, "text")
            layout.label(text="All other colors are derived automatically.", icon=icon("INFO"))

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        name = clean_text(self.name, MAX_NAME_LEN)
        if not name:
            return report_error(self, "Please enter a theme name.")
        if LIBRARY.find_by_name(name, user_only=False):
            name = LIBRARY.unique_name(name)
        palette = None
        try:
            if self.source == "PALETTE":
                palette = palette_from_base(to_hex(self.base), to_hex(self.accent), to_hex(self.select),
                                            to_hex(self.text))
                values = generate_theme_from_palette(palette, factory_reference())
                run_theme_change(f"New theme '{name}'", lambda: apply_values(values))
            values = capture_snapshot()
            preset_id, _path = LIBRARY.save_user_theme(values, name, self.description, self.author,
                                                       palette=palette)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        set_active_preset(preset_id, values)
        refresh_preset_list(get_state(context), preset_id)
        self.report({"INFO"}, f"Created theme '{name}'")
        return {"FINISHED"}


def _selected_preset(context):
    state = get_state(context)
    if state and 0 <= state.presets_index < len(state.presets):
        return LIBRARY.get(state.presets[state.presets_index].preset_id)
    return None


class BTM_OT_rename_theme(Operator):
    """Rename the selected custom theme"""
    bl_idname = "btm.rename_theme"
    bl_label = "Rename Theme"
    bl_options = {"REGISTER"}

    name: StringProperty(name="New Name", maxlen=MAX_NAME_LEN)

    @classmethod
    def poll(cls, context):
        info = _selected_preset(context)
        if info is None or info.builtin:
            cls.poll_message_set("Built-in themes can't be renamed. Duplicate it first.") if info else None
            return False
        return True

    def invoke(self, context, event):
        info = _selected_preset(context)
        self.name = info.name if info else ""
        return context.window_manager.invoke_props_dialog(self, width=320)

    def execute(self, context):
        info = _selected_preset(context)
        if info is None or info.builtin:
            return report_error(self, "Select one of your own themes to rename.")
        name = clean_text(self.name, MAX_NAME_LEN)
        if not name:
            return report_error(self, "Please enter a name.")
        other = LIBRARY.find_by_name(name, user_only=False)
        if other and other.id != info.id:
            return report_error(self, f"A theme named '{name}' already exists.")
        try:
            data = read_json_file(info.filepath)
            data["name"] = name
            data["modified"] = now_iso()
            new_path = LIBRARY.unique_user_path(name)
            write_json_atomic(new_path, data)
            if os.path.normcase(new_path) != os.path.normcase(info.filepath):
                os.remove(info.filepath)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        except OSError:
            return report_error(self, "The old theme file could not be removed.")
        new_id = "user:" + os.path.splitext(os.path.basename(new_path))[0]
        if STATE["active_preset"] == info.id:
            STATE["active_preset"] = new_id
        STATE["favorite_presets"] = [new_id if p == info.id else p for p in STATE["favorite_presets"]]
        STATE["recent_presets"] = [new_id if p == info.id else p for p in STATE["recent_presets"]]
        move_theme_meta(info.id, new_id)
        STATE.save_later()
        refresh_preset_list(get_state(context), new_id)
        self.report({"INFO"}, f"Renamed to '{name}'")
        return {"FINISHED"}


class BTM_OT_duplicate_theme(Operator):
    """Make an editable copy of the selected theme"""
    bl_idname = "btm.duplicate_theme"
    bl_label = "Duplicate Theme"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _selected_preset(context) is not None

    def execute(self, context):
        info = _selected_preset(context)
        if info is None:
            return report_error(self, "Select a theme first.")
        try:
            values, _notes = LIBRARY.theme_values(info)
            name = LIBRARY.unique_name(f"{info.name} Copy")
            prefs = addon_prefs()
            author = (prefs.default_author if prefs else "") or info.author
            new_id, _p = LIBRARY.save_user_theme(values, name, info.description, author, palette=info.palette,
                                                 category=theme_category(info), tags=theme_tags(info))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        set_theme_meta(new_id, category=theme_category(info), tags=theme_tags(info))
        refresh_preset_list(get_state(context), new_id)
        self.report({"INFO"}, f"Created '{name}'")
        return {"FINISHED"}


class BTM_OT_delete_theme(Operator):
    """Delete the selected custom theme (moved to the Theme Maker trash folder)"""
    bl_idname = "btm.delete_theme"
    bl_label = "Delete Theme"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        info = _selected_preset(context)
        return info is not None and not info.builtin

    def invoke(self, context, event):
        info = _selected_preset(context)
        wm = context.window_manager
        try:  # title/message arguments exist in Blender 4.1+
            return wm.invoke_confirm(self, event, title="Delete Theme",
                                     message=f"Delete '{info.name}'? A copy is kept in the trash folder.",
                                     confirm_text="Delete", icon="WARNING")
        except TypeError:
            return wm.invoke_confirm(self, event)

    def execute(self, context):
        info = _selected_preset(context)
        if info is None or info.builtin:
            return report_error(self, "Built-in themes can't be deleted.")
        trash = os.path.join(get_data_dir(), "trash")
        try:
            os.makedirs(trash, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            shutil.move(info.filepath, os.path.join(trash, f"{stamp}_{os.path.basename(info.filepath)}"))
        except OSError:
            return report_error(self, "The theme file could not be deleted (permission denied?).")
        if STATE["active_preset"] == info.id:
            set_active_preset("")
        STATE["favorite_presets"] = [p for p in STATE["favorite_presets"] if p != info.id]
        STATE["recent_presets"] = [p for p in STATE["recent_presets"] if p != info.id]
        move_theme_meta(info.id, None)
        STATE.save_later()
        refresh_preset_list(get_state(context))
        self.report({"INFO"}, f"Deleted '{info.name}' (a copy is kept in the trash folder)")
        return {"FINISHED"}


class BTM_OT_save_theme(Operator):
    """Save the current colors into the active theme preset"""
    bl_idname = "btm.save_theme"
    bl_label = "Save Theme"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        info = LIBRARY.get(STATE["active_preset"])
        if info is None or info.builtin:
            # Built-in themes are read-only: ask for a new name instead.
            bpy.ops.btm.save_theme_as("INVOKE_DEFAULT")
            return {"CANCELLED"}
        return self.execute(context)

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        info = LIBRARY.get(STATE["active_preset"])
        if info is None or info.builtin:
            return report_error(self, "Built-in themes are read-only. Use 'Save As' to keep your changes.")
        TRACKER.commit_external()
        values = capture_snapshot()
        try:
            LIBRARY.save_user_theme(values, info.name, info.description, info.author, filepath=info.filepath,
                                    created=info.created or None, palette=info.palette,
                                    category=theme_category(info), tags=theme_tags(info))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        HISTORY.mark(f"Theme saved: {info.name}")
        set_active_preset(info.id, values)
        refresh_preset_list(get_state(context), info.id)
        self.report({"INFO"}, f"Saved theme '{info.name}'")
        return {"FINISHED"}


class BTM_OT_save_theme_as(Operator):
    """Save the current colors as a new theme preset"""
    bl_idname = "btm.save_theme_as"
    bl_label = "Save Theme As"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", maxlen=MAX_NAME_LEN)
    description: StringProperty(name="Description", maxlen=MAX_DESCRIPTION_LEN)
    author: StringProperty(name="Author", maxlen=MAX_NAME_LEN)

    def invoke(self, context, event):
        info = LIBRARY.get(STATE["active_preset"])
        base = f"{info.name} Custom" if info else "My Theme"
        self.name = LIBRARY.unique_name(base)
        self.description = info.description if info else ""
        prefs = addon_prefs()
        self.author = prefs.default_author if prefs else ""
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "name")
        layout.prop(self, "description")
        layout.prop(self, "author")

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        name = clean_text(self.name, MAX_NAME_LEN)
        if not name:
            return report_error(self, "Please enter a theme name.")
        existing = LIBRARY.find_by_name(name, user_only=False)
        if existing:
            return report_error(self, f"A theme named '{name}' already exists. Choose another name.")
        TRACKER.commit_external()
        values = capture_snapshot()
        try:
            new_id, _p = LIBRARY.save_user_theme(values, name, self.description, self.author)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        HISTORY.mark(f"Theme saved as: {name}")
        set_active_preset(new_id, values)
        refresh_preset_list(get_state(context), new_id)
        self.report({"INFO"}, f"Saved new theme '{name}'")
        return {"FINISHED"}


class BTM_OT_import_theme(Operator, ImportHelper):
    """Import a theme: Theme Maker .json or a Blender .xml theme"""
    bl_idname = "btm.import_theme"
    bl_label = "Import Theme"
    bl_options = {"REGISTER"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json;*.xml", options={"HIDDEN"})
    apply_after: BoolProperty(name="Apply After Import", default=True)

    def execute(self, context):
        try:
            if self.filepath.lower().endswith(".xml"):
                pt = load_theme_xml(self.filepath)
            else:
                data = read_json_file(self.filepath)
                pt = parse_theme_document(data)
        except ThemeMakerError as ex:
            return report_error(self, f"Import failed: {ex}")
        name = LIBRARY.unique_name(pt.name)
        try:
            values = pt.values
            new_id, _p = LIBRARY.save_user_theme(values, name, pt.description, pt.author,
                                                 created=pt.created or None, palette=pt.palette,
                                                 category=pt.category, tags=pt.tags)
        except ThemeMakerError as ex:
            return report_error(self, f"Import failed: {ex}")
        register_imported_meta(new_id, pt.category, pt.tags)
        refresh_preset_list(get_state(context), new_id)
        notes = []
        if pt.unknown:
            notes.append(describe_skipped([(p, "not available in this Blender version") for p in pt.unknown]))
        if pt.invalid:
            notes.append(describe_skipped(pt.invalid))
        notes.extend(pt.warnings)
        if self.apply_after and not SNAPSHOTS.comparing:
            run_theme_change(f"Import theme '{name}'", lambda: apply_values(values))
            set_active_preset(new_id, values)
        msg = f"Imported '{name}' ({len(values)} values)"
        if notes:
            self.report({"WARNING"}, msg + ". " + "; ".join(notes))
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class BTM_OT_export_theme(Operator, ExportHelper):
    """Export the current theme as a JSON file you can share"""
    bl_idname = "btm.export_theme"
    bl_label = "Export Theme"
    bl_options = {"REGISTER"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def invoke(self, context, event):
        info = LIBRARY.get(STATE["active_preset"])
        self.filepath = slugify(info.name if info else "my_theme") + ".json"
        return super().invoke(context, event)

    def execute(self, context):
        TRACKER.commit_external()
        info = LIBRARY.get(STATE["active_preset"])
        prefs = addon_prefs()
        name = info.name if info else "Exported Theme"
        author = (info.author if info else "") or (prefs.default_author if prefs else "")
        doc = build_theme_document(capture_snapshot(), name, info.description if info else "", author,
                                   created=(info.created if info else None) or None,
                                   category=theme_category(info) if info else None,
                                   tags=theme_tags(info) if info else None)
        path = bpy.path.ensure_ext(self.filepath, ".json")
        try:
            write_json_atomic(path, doc)
        except ThemeMakerError as ex:
            return report_error(self, f"Export failed: {ex}")
        self.report({"INFO"}, f"Exported '{name}' to {path}")
        return {"FINISHED"}


class BTM_OT_export_theme_xml(Operator, ExportHelper):
    """Export the current theme in Blender's own XML format (opens in Preferences > Themes)"""
    bl_idname = "btm.export_theme_xml"
    bl_label = "Export Blender XML"
    bl_options = {"REGISTER"}

    filename_ext = ".xml"
    filter_glob: StringProperty(default="*.xml", options={"HIDDEN"})

    def invoke(self, context, event):
        info = LIBRARY.get(STATE["active_preset"])
        self.filepath = slugify(info.name if info else "my_theme") + ".xml"
        return super().invoke(context, event)

    def execute(self, context):
        TRACKER.commit_external()
        path = bpy.path.ensure_ext(self.filepath, ".xml")
        try:
            export_theme_xml(context, path)
        except ThemeMakerError as ex:
            return report_error(self, f"Export failed: {ex}")
        self.report({"INFO"}, f"Exported Blender XML theme to {path}")
        return {"FINISHED"}


class BTM_MT_export(Menu):
    bl_idname = "BTM_MT_export"
    bl_label = "Export Theme"

    def draw(self, context):
        layout = self.layout
        layout.operator("btm.export_theme", text="Theme Maker JSON (.json)", icon=icon("FILE_TEXT"))
        if _rna_xml_module() is not None:
            layout.operator("btm.export_theme_xml", text="Blender XML Theme (.xml)", icon=icon("FILE_SCRIPT"))


class BTM_OT_restore_theme(Operator):
    """Discard unsaved edits and re-apply the active theme as saved"""
    bl_idname = "btm.restore_theme"
    bl_label = "Restore Theme"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return LIBRARY.get(STATE["active_preset"]) is not None and not SNAPSHOTS.comparing

    def execute(self, context):
        return bpy.ops.btm.apply_preset(preset_id=STATE["active_preset"])


class BTM_OT_toggle_favorite_theme(Operator):
    """Add or remove this theme from your favorites"""
    bl_idname = "btm.toggle_favorite_theme"
    bl_label = "Favorite Theme"
    bl_options = {"REGISTER", "INTERNAL"}

    preset_id: StringProperty()

    def execute(self, context):
        favs = STATE["favorite_presets"]
        if self.preset_id in favs:
            favs.remove(self.preset_id)
        elif self.preset_id:
            favs.append(self.preset_id)
        STATE.save_later()
        redraw_all()
        return {"FINISHED"}


class BTM_OT_toggle_favorite_prop(Operator):
    """Star this color so it appears under Quick Access > Favorite Colors"""
    bl_idname = "btm.toggle_favorite_prop"
    bl_label = "Favorite Color"
    bl_options = {"REGISTER", "INTERNAL"}

    path: StringProperty()

    def execute(self, context):
        favs = STATE["favorite_props"]
        if self.path in favs:
            favs.remove(self.path)
        elif self.path in DISCOVERY.by_path:
            favs.append(self.path)
        STATE.save_later()
        redraw_all()
        return {"FINISHED"}


class BTM_OT_inspect(Operator):
    """Open this color in the Advanced page (HEX, RGBA, alpha, reset options)"""
    bl_idname = "btm.inspect"
    bl_label = "Inspect Color"
    bl_options = {"REGISTER", "INTERNAL"}

    path: StringProperty()

    def execute(self, context):
        state = get_state(context)
        if state is None or self.path not in DISCOVERY.by_path:
            return {"CANCELLED"}
        state.inspect_path = self.path
        goto_page(state, "DESIGN", "INSPECTOR")
        _INSPECTOR_MESSAGE.update(text="", error=False)
        return {"FINISHED"}


RESET_TARGETS = (
    ("SESSION", "Session Start", "Value when this Blender session started"),
    ("SAVED", "Last Saved", "Value last saved to Blender preferences"),
    ("PRESET", "Active Theme", "Value saved in the active theme preset"),
    ("FACTORY", "Blender Default", "Blender's factory default value"),
)


def reference_values(target):
    if target == "SESSION":
        return SNAPSHOTS.original
    if target == "SAVED":
        return SNAPSHOTS.last_saved
    if target == "PRESET":
        return SNAPSHOTS.preset_values
    if target == "FACTORY":
        return factory_reference()
    return {}


class BTM_OT_reset_prop(Operator):
    """Reset this value"""
    bl_idname = "btm.reset_prop"
    bl_label = "Reset Value"
    bl_options = {"REGISTER", "INTERNAL"}

    path: StringProperty()
    target: EnumProperty(items=RESET_TARGETS, default="SESSION")

    @classmethod
    def description(cls, context, properties):
        for ident, name, desc in RESET_TARGETS:
            if ident == properties.target:
                return f"Reset to {name.lower()}: {desc.lower()}"
        return "Reset this value"

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        try:
            ref = reference_values(self.target)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        if self.path not in ref:
            return report_error(self, "No stored value for this property.")
        desc = DISCOVERY.by_path.get(self.path)
        run_theme_change(f"Reset {desc.label if desc else self.path}",
                         lambda: apply_values({self.path: ref[self.path]}))
        return {"FINISHED"}


class BTM_OT_reset_group(Operator):
    """Reset every value in this group or category to its value at session start"""
    bl_idname = "btm.reset_group"
    bl_label = "Reset Section"
    bl_options = {"REGISTER", "INTERNAL"}

    section: StringProperty()
    group_key: StringProperty()

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        paths = []
        for key, label, _ic, items in DISCOVERY.groups.get(self.section, ()):
            if self.group_key and key != self.group_key:
                continue
            paths.extend(d.path for d in items)
        values = {p: SNAPSHOTS.original[p] for p in paths if p in SNAPSHOTS.original}
        if not values:
            return report_error(self, "Nothing to reset.")
        name = section_label(self.section)
        run_theme_change(f"Reset {name}", lambda: apply_values(values))
        self.report({"INFO"}, f"Reset {name} to session start values")
        return {"FINISHED"}


class BTM_OT_restore_original(Operator):
    """Restore the theme exactly as it was when this Blender session started"""
    bl_idname = "btm.restore_original"
    bl_label = "Restore Original Theme"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not SNAPSHOTS.original:
            return report_error(self, "No original theme snapshot is available.")
        if SNAPSHOTS.comparing:
            SNAPSHOTS.compare_after = None
        run_theme_change("Restore original theme", lambda: apply_values(SNAPSHOTS.original))
        self.report({"INFO"}, "Restored the theme from the start of this session")
        return {"FINISHED"}


class BTM_OT_restore_last_saved(Operator):
    """Restore the theme as it was last saved to Blender preferences"""
    bl_idname = "btm.restore_last_saved"
    bl_label = "Restore Last Saved Theme"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        if not SNAPSHOTS.last_saved:
            return report_error(self, "No saved theme snapshot is available.")
        if SNAPSHOTS.comparing:
            SNAPSHOTS.compare_after = None
        run_theme_change("Restore last saved theme", lambda: apply_values(SNAPSHOTS.last_saved))
        self.report({"INFO"}, "Restored the last saved theme")
        return {"FINISHED"}


class BTM_OT_compare(Operator):
    """Toggle between your edited theme (After) and the theme at session start (Before)"""
    bl_idname = "btm.compare"
    bl_label = "Before / After"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if not SNAPSHOTS.comparing:
            TRACKER.commit_external()
            after = capture_snapshot()
            if not diff_snapshots(SNAPSHOTS.original, after):
                self.report({"INFO"}, "No changes yet - Before and After are identical")
                return {"CANCELLED"}
            SNAPSHOTS.compare_after = after
            apply_values(SNAPSHOTS.original)
            self.report({"INFO"}, "Showing BEFORE (session start). Click again to return to your edits.")
        else:
            after = SNAPSHOTS.compare_after
            SNAPSHOTS.compare_after = None
            apply_values(after)
            TRACKER.reset_baseline(after)
            self.report({"INFO"}, "Showing AFTER (your edits)")
        TRACKER.version += 1
        return {"FINISHED"}


class BTM_OT_undo(Operator):
    """Undo the last theme change"""
    bl_idname = "btm.undo"
    bl_label = "Undo Theme Change"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return not SNAPSHOTS.comparing

    def execute(self, context):
        TRACKER.commit_external()
        entry = HISTORY.undo()
        if entry is None:
            return report_error(self, "Nothing to undo.")
        TRACKER.reset_baseline()
        self.report({"INFO"}, f"Undone: {entry.label}")
        return {"FINISHED"}


class BTM_OT_redo(Operator):
    """Redo the last undone theme change"""
    bl_idname = "btm.redo"
    bl_label = "Redo Theme Change"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return bool(HISTORY.redo_stack) and not SNAPSHOTS.comparing

    def execute(self, context):
        entry = HISTORY.redo()
        if entry is None:
            return report_error(self, "Nothing to redo.")
        TRACKER.reset_baseline()
        self.report({"INFO"}, f"Redone: {entry.label}")
        return {"FINISHED"}


class BTM_OT_backup(Operator):
    """Write a backup copy of the current theme to the backups folder"""
    bl_idname = "btm.backup"
    bl_label = "Backup Current Theme"
    bl_options = {"REGISTER"}

    def execute(self, context):
        TRACKER.commit_external()
        try:
            path = write_backup("backup")
        except ThemeMakerError as ex:
            return report_error(self, f"Backup failed: {ex}")
        self.report({"INFO"}, f"Backup saved: {os.path.basename(path)}")
        return {"FINISHED"}


_BACKUP_ITEMS = []


def _backup_items(self, context):
    global _BACKUP_ITEMS
    items = []
    bdir = backups_dir()
    try:
        files = [f for f in os.listdir(bdir) if f.lower().endswith(".json")] if os.path.isdir(bdir) else []
    except OSError:
        files = []
    files.sort(key=lambda f: os.path.getmtime(os.path.join(bdir, f)), reverse=True)
    for i, fname in enumerate(files[:50]):
        stamp = datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(bdir, fname)))
        label = "Original theme (first run)" if fname == FIRST_BACKUP_NAME else stamp.strftime("%Y-%m-%d %H:%M:%S")
        items.append((fname, label, fname, i))
    if not items:
        items.append(("NONE", "No backups yet", "", 0))
    _BACKUP_ITEMS = items
    return _BACKUP_ITEMS


class BTM_OT_restore_backup(Operator):
    """Restore the theme from a backup file"""
    bl_idname = "btm.restore_backup"
    bl_label = "Restore From Backup"
    bl_options = {"REGISTER"}

    backup: EnumProperty(name="Backup", items=_backup_items)

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        self.layout.prop(self, "backup")
        self.layout.label(text="The current theme can be brought back with Undo.", icon=icon("INFO"))

    def execute(self, context):
        if self.backup in ("", "NONE"):
            return report_error(self, "There are no backups yet.")
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first.")
        path = os.path.join(backups_dir(), os.path.basename(self.backup))
        try:
            pt = load_theme_file(path)
        except ThemeMakerError as ex:
            return report_error(self, f"Backup could not be read: {ex}")
        applied, skipped = run_theme_change("Restore backup", lambda: apply_values(pt.values))
        msg = f"Restored backup ({applied} values)"
        if skipped or pt.unknown:
            self.report({"WARNING"}, msg + ". " + describe_skipped(
                skipped + [(p, "not available") for p in pt.unknown]))
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class BTM_OT_open_folder(Operator):
    """Open the folder in your system file browser"""
    bl_idname = "btm.open_folder"
    bl_label = "Open Folder"
    bl_options = {"REGISTER", "INTERNAL"}

    kind: EnumProperty(items=(("THEMES", "Themes", ""), ("BACKUPS", "Backups", ""), ("DATA", "Data", "")))

    def execute(self, context):
        path = {"THEMES": user_themes_dir, "BACKUPS": backups_dir, "DATA": get_data_dir}[self.kind]()
        try:
            os.makedirs(path, exist_ok=True)
            bpy.ops.wm.path_open(filepath=path)
        except Exception:
            return report_error(self, f"Could not open {path}")
        return {"FINISHED"}


class BTM_OT_save_preferences(Operator):
    """Save Blender's preferences (including the theme) to disk so they persist after restart"""
    bl_idname = "btm.save_preferences"
    bl_label = "Save Preferences"
    bl_options = {"REGISTER"}

    def execute(self, context):
        if SNAPSHOTS.comparing:
            return report_error(self, "Finish the Before/After comparison first, so the right theme is saved.")
        TRACKER.commit_external()
        try:
            result = bpy.ops.wm.save_userpref()
        except Exception as ex:
            log("save_userpref failed", exc=True)
            return report_error(self, f"Preferences could not be saved: {ex}")
        if "FINISHED" not in result:
            return report_error(self, "Blender did not save the preferences.")
        SNAPSHOTS.last_saved = capture_snapshot()
        TRACKER.version += 1
        self.report({"INFO"}, "Blender preferences saved")
        return {"FINISHED"}


class BTM_OT_nav(Operator):
    """Open this page"""
    bl_idname = "btm.nav"
    bl_label = "Open Page"
    bl_options = {"REGISTER", "INTERNAL"}

    area: StringProperty()
    page: StringProperty()

    @classmethod
    def description(cls, context, properties):
        for ident, name, desc, _ic in AREA_PAGES.get(properties.area, ()):
            if ident == properties.page:
                return f"{name}: {desc}"
        return "Open this page"

    def execute(self, context):
        state = get_state(context)
        if state is not None and self.area in AREA_PAGES:
            try:
                goto_page(state, self.area, self.page)
            except TypeError:
                return {"CANCELLED"}
        return {"FINISHED"}


class BTM_OT_toggle_group(Operator):
    """Expand or collapse this group"""
    bl_idname = "btm.toggle_group"
    bl_label = "Toggle Group"
    bl_options = {"REGISTER", "INTERNAL"}

    key: StringProperty()

    def execute(self, context):
        if self.key in _EXPANDED:
            _EXPANDED.discard(self.key)
        else:
            _EXPANDED.add(self.key)
        _COLLAPSED_DEFAULTS.add(self.key)
        return {"FINISHED"}


class BTM_OT_copy_hex(Operator):
    """Copy this color code to the clipboard"""
    bl_idname = "btm.copy_hex"
    bl_label = "Copy HEX"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        state = get_state(context)
        value = state.hex_value if state else ""
        if not value:
            return {"CANCELLED"}
        context.window_manager.clipboard = value
        self.report({"INFO"}, f"Copied {value}")
        return {"FINISHED"}


class BTM_OT_paste_hex(Operator):
    """Paste a color code from the clipboard into this color"""
    bl_idname = "btm.paste_hex"
    bl_label = "Paste HEX"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        state = get_state(context)
        text = (context.window_manager.clipboard or "").strip()[:20]
        try:
            parse_hex(text)
        except ThemeMakerError as ex:
            return report_error(self, f"Clipboard: {ex}")
        state.hex_value = text
        return {"FINISHED"}


class BTM_OT_open_settings(Operator):
    """Open Theme Maker settings (shortcut, behavior) in Preferences"""
    bl_idname = "btm.open_settings"
    bl_label = "Theme Maker Settings"
    bl_options = {"REGISTER"}

    def execute(self, context):
        try:
            bpy.ops.preferences.addon_show(module=ADDON_ID)
        except Exception:
            return report_error(self, "Open Edit > Preferences > Add-ons > Blender Theme Maker.")
        return {"FINISHED"}


class BTM_OT_rescan(Operator):
    """Rescan theme properties and preset files"""
    bl_idname = "btm.rescan"
    bl_label = "Rescan Themes"
    bl_options = {"REGISTER"}

    def execute(self, context):
        DISCOVERY.build()
        subscribe_msgbus()
        refresh_preset_list(get_state(context))
        msg = f"Found {len(DISCOVERY.descs)} theme values and {len(LIBRARY.presets)} themes"
        if LIBRARY.errors:
            self.report({"WARNING"}, msg + f"; {len(LIBRARY.errors)} file(s) could not be read")
        else:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class BTM_OT_clear_search(Operator):
    """Clear the search"""
    bl_idname = "btm.clear_search"
    bl_label = "Clear Search"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        state = get_state(context)
        if state:
            state.search = ""
        return {"FINISHED"}


class BTM_OT_restore_shortcut(Operator):
    """Re-create the F7 shortcut if it was removed"""
    bl_idname = "btm.restore_shortcut"
    bl_label = "Restore F7 Shortcut"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        unregister_keymaps()
        register_keymaps()
        self.report({"INFO"}, "Shortcut restored")
        return {"FINISHED"}


_SET_CATEGORY_ITEMS = []


def _set_category_items(self, context):
    global _SET_CATEGORY_ITEMS
    _SET_CATEGORY_ITEMS = [(f"C{i}", c, f"Move the theme to '{c}'", icon("OUTLINER_COLLECTION"), i)
                           for i, c in enumerate(STATE["categories"])]
    return _SET_CATEGORY_ITEMS


class BTM_OT_set_theme_category(Operator):
    """Move the selected theme to another category (the theme itself is not changed)"""
    bl_idname = "btm.set_theme_category"
    bl_label = "Set Theme Category"
    bl_options = {"REGISTER", "INTERNAL"}

    category: EnumProperty(name="Category", items=_set_category_items)
    preset_id: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        state = get_state(context)
        info = LIBRARY.get(self.preset_id) if self.preset_id else (_selected_info(state) if state else None)
        cat = category_from_filter(self.category)
        if info is None or cat is None:
            return report_error(self, "Select a theme and a category.")
        set_theme_meta(info.id, category=cat)
        refresh_preset_list(state, info.id)
        self.report({"INFO"}, f"'{info.name}' moved to {cat}")
        return {"FINISHED"}


class BTM_OT_edit_theme(Operator):
    """Apply this theme (if needed) and open it in the Design Studio color editor"""
    bl_idname = "btm.edit_theme"
    bl_label = "Edit Theme"
    bl_options = {"REGISTER"}

    preset_id: StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        state = get_state(context)
        if self.preset_id and self.preset_id != STATE["active_preset"]:
            result = bpy.ops.btm.apply_preset(preset_id=self.preset_id)
            if "FINISHED" not in result:
                return {"CANCELLED"}
        if state:
            goto_page(state, "DESIGN", "EDITOR")
        return {"FINISHED"}


class BTM_OT_select_theme(Operator):
    """Select this theme to see its details (does not apply it)"""
    bl_idname = "btm.select_theme"
    bl_label = "Select Theme"
    bl_options = {"REGISTER", "INTERNAL"}

    preset_id: StringProperty()

    def execute(self, context):
        select_preset_in_list(get_state(context), self.preset_id)
        return {"FINISHED"}


class BTM_OT_card_page(Operator):
    """Show the previous / next page of theme cards"""
    bl_idname = "btm.card_page"
    bl_label = "Change Page"
    bl_options = {"REGISTER", "INTERNAL"}

    delta: IntProperty()

    def execute(self, context):
        state = get_state(context)
        if state:
            state.lib_card_page = max(0, state.lib_card_page + self.delta)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# 15. UI drawing helpers
# ---------------------------------------------------------------------------

_EXPANDED = set()
_COLLAPSED_DEFAULTS = set()   # groups the user has toggled at least once


def is_expanded(key, default):
    if key in _COLLAPSED_DEFAULTS:
        return key in _EXPANDED
    return default


NAV_FACTOR = 0.23        # width of the navigation column in the F7 popup
ADDON_NAME_SHORT = "Theme Maker"
CORE_PAGES = {("DESIGN", "EDITOR"), ("DESIGN", "INSPECTOR"), ("MANAGER", "LIBRARY"), ("MANAGER", "RESTORE")}


def region_is_narrow(context):
    """For page code that doesn't know where it is drawn: True in a narrow sidebar."""
    region = getattr(context, "region", None)
    return region is not None and region.type == "UI" and is_narrow(context, "sidebar")


def is_narrow(context, location):
    """True for a narrow sidebar, where labels must be shortened."""
    if location != "sidebar":
        return False
    region = getattr(context, "region", None)
    try:
        scale = context.preferences.system.ui_scale or 1.0
    except Exception:
        scale = 1.0
    return region is not None and region.width / scale < 330


def fold(layout, key, title, ic="NONE", default_open=True):
    """Collapsible section with a native header bar. Returns (header_row, body_or_None).

    Uses Blender's layout panels (4.1+); open/closed state is kept per region by Blender.
    Falls back to an arrow button on older versions.
    """
    panel = getattr(layout, "panel", None)
    if panel is not None:
        try:
            header, body = panel(f"btm_fold_{key}", default_closed=not default_open)
            header.label(text=title, icon=icon(ic))
            return header, body
        except Exception:
            pass
    box = layout.box()
    expanded = is_expanded(key, default_open)
    header = box.row(align=True)
    left = header.row(align=True)
    left.alignment = "LEFT"
    left.operator("btm.toggle_group", text=title, emboss=False,
                  icon=icon("DOWNARROW_HLT") if expanded else icon("RIGHTARROW")).key = key
    return header, (box.column() if expanded else None)


def subtle(layout, text, ic="NONE"):
    """One line of secondary (greyed) text."""
    row = layout.row()
    row.enabled = False
    row.scale_y = 0.8
    row.label(text=text, icon=icon(ic))


def page_info(area, page_id):
    for ident, name, desc, ic in AREA_PAGES.get(area, ()):
        if ident == page_id:
            return name, desc, ic
    return page_id.title(), "", "NONE"


def draw_nav(layout, state):
    """Vertical navigation: every page with its name, grouped by area."""
    col = layout.column(align=True)
    for ai, (area, area_name, _d, aic) in enumerate(AREAS):
        if ai:
            col.separator(factor=1.2)
        head = col.row()
        head.enabled = False
        head.label(text=area_name.upper(), icon=icon(aic))
        current = getattr(state, f"{area.lower()}_page")
        for ident, name, desc, ic in AREA_PAGES[area]:
            active = state.area == area and current == ident
            if studio is None and (area, ident) not in CORE_PAGES:
                continue
            # Left-aligned like a sidebar menu; the active page is a highlighted pill.
            item = col.row(align=True)
            item.alignment = "LEFT"
            if not active:
                item.emboss = "NONE"
            item.prop_enum(state, "nav_page", f"{area}:{ident}", text=name, icon=icon(ic))


def draw_header(layout, context, state, location="popup"):
    """One compact status bar: theme switcher, what needs attention, settings."""
    prefs_unsaved, preset_modified = TRACKER.status()
    info = LIBRARY.get(STATE["active_preset"])
    narrow = is_narrow(context, location)
    name = info.name if info else "Custom colors (unsaved)"
    if location == "popup":
        split = layout.split(factor=NAV_FACTOR)
        title = split.row()
        title.label(text=ADDON_NAME_SHORT, icon=icon("COLOR"))
        row = split.row(align=False)
    else:
        row = layout.row(align=False)
    sw = row.row(align=True)
    sw.scale_y = 1.15
    if studio is not None:
        sw.operator("btm.quick_switch", text=name, icon=icon("PRESET") if info else icon("FILE_BLANK"))
        sw.operator("btm.previous_theme", text="", icon=icon("LOOP_BACK"))
    else:
        sw.label(text=name, icon=icon("PRESET") if info else icon("FILE_BLANK"))
    flags = row.row(align=True)
    flags.alignment = "RIGHT"
    if preset_modified and info:
        sub = flags.row(align=True)
        sub.alert = True
        sub.label(text="" if narrow else "Modified", icon=icon("LAYER_ACTIVE"))
    if prefs_unsaved:
        sub = flags.row(align=True)
        sub.alert = True
        sub.label(text="" if narrow else "Prefs not saved", icon=icon("ERROR"))
    flags.operator("btm.open_settings", text="", icon=icon("PREFERENCES"), emboss=False)

    if SNAPSHOTS.comparing:
        warn = layout.row(align=True)
        warn.alert = True
        warn.operator("btm.compare", text="Showing BEFORE - click to return to your edits", icon=icon("HIDE_ON"))
    level, message = version_status()
    if level == "WARNING":
        warn = layout.row()
        warn.alert = True
        warn.label(text=message, icon=icon("ERROR"))


def draw_footer(layout, context):
    prefs_unsaved, _pm = TRACKER.status()
    row = layout.row(align=True)
    row.scale_y = 1.25
    row.operator("btm.save_theme", text="Save Theme", icon=icon("FILE_TICK"))
    sub = row.row(align=True)
    sub.alert = prefs_unsaved
    sub.operator("btm.save_preferences", text="Save Preferences", icon=icon("DISK_DRIVE"))


def key_color_targets():
    """[(short label, desc)] of the live theme properties behind each key color."""
    out = []
    for i, (_label, paths) in enumerate(SWATCH_PATHS):
        for p in paths:
            d = DISCOVERY.by_path.get(p)
            if d is not None and d.kind == "COLOR":
                out.append((SWATCH_SHORT[i], d))
                break
    return out


def draw_live_key_colors(layout, theme):
    """Editable swatches bound to the real theme: edits apply live."""
    cache = {}
    row = layout.row(align=True)
    for short, d in key_color_targets():
        struct = resolve_struct(theme, d.struct_path, cache)
        if struct is None:
            continue
        col = row.column(align=True)
        col.prop(struct, d.identifier, text="")
        sub = col.row(align=True)
        sub.operator("btm.inspect", text=short, emboss=False).path = d.path


def draw_swatches(layout, item):
    """Exact-color, non-interactive preview of a theme's key colors."""
    colors = _SWATCH_CACHE.get(item.preset_id) or []
    flow = layout.grid_flow(row_major=True, columns=len(colors) or 1, even_columns=True, align=True)
    for i, c in enumerate(colors):
        col = flow.column(align=True)
        ic = color_icon([c])
        if ic:
            col.template_icon(icon_value=ic, scale=1.6)
        col.label(text=SWATCH_SHORT[i])


def library_order(state):
    """Indices of state.presets that pass the library filters, in display order."""
    items = state.presets
    favs = set(STATE["favorite_presets"])
    recent = list(STATE["recent_presets"])
    want_cat = category_from_filter(state.lib_category) if state.lib_category != "ALL" else None
    tokens = [t for t in state.lib_search.lower().split() if t]
    keep = []
    for i, it in enumerate(items):
        if want_cat and it.category != want_cat:
            continue
        if state.lib_view == "FAVORITES" and it.preset_id not in favs:
            continue
        if state.lib_view == "RECENT_USED" and it.preset_id not in recent:
            continue
        if tokens:
            info = LIBRARY.get(it.preset_id)
            hay = " ".join((it.name, it.category, info.author if info else "",
                            " ".join(theme_tags(info)), it.description)).lower()
            if not all(t in hay for t in tokens):
                continue
        keep.append(i)
    if state.lib_view == "RECENT_USED":
        keep.sort(key=lambda i: recent.index(items[i].preset_id))
    elif state.lib_view == "RECENT_CREATED":
        keep = sorted((i for i in keep if items[i].created), key=lambda i: items[i].created, reverse=True)[:10]
    elif state.lib_sort == "NAME":
        keep.sort(key=lambda i: items[i].name.lower())
    elif state.lib_sort == "DATE":
        keep.sort(key=lambda i: items[i].modified or "", reverse=True)
    elif state.lib_sort == "CATEGORY":
        keep.sort(key=lambda i: (items[i].category.lower(), items[i].name.lower()))
    else:
        keep.sort(key=lambda i: (0 if items[i].preset_id in favs else 1, 0 if items[i].is_builtin else 1, i))
    return keep


class BTM_UL_presets(UIList):
    """Theme list: search, category / favorites / recent filters and sorting."""

    def draw_item(self, context, layout, data, item, icon_value, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            is_active = item.preset_id == STATE["active_preset"]
            row = layout.row(align=True)
            ic = "PRESET" if item.is_builtin else "USER"
            row.label(text=item.name, icon=icon("RADIOBUT_ON" if is_active else ic))
            if not region_is_narrow(context):
                sub = row.row(align=True)
                sub.alignment = "RIGHT"
                sub.enabled = False
                sub.label(text=item.category)
            colors = _SWATCH_CACHE.get(item.preset_id) or []
            if len(colors) >= 6:
                ic = color_icon([colors[0], colors[4], colors[5]])
                if ic:
                    row.label(text="", icon_value=ic)
            row.prop(item, "is_favorite", text="", emboss=False,
                     icon=icon("SOLO_ON") if item.is_favorite else icon("SOLO_OFF"))
        else:
            layout.alignment = "CENTER"
            layout.label(text="", icon=icon("PRESET"))

    def draw_filter(self, context, layout):
        # Filtering is done with the controls above the list.
        pass

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        order = library_order(data)
        flags = [0] * len(items)
        neworder = list(range(len(items)))
        pos = 0
        shown = set(order)
        for i in order:
            flags[i] = self.bitflag_filter_item
            neworder[i] = pos
            pos += 1
        for i in range(len(items)):
            if i not in shown:
                neworder[i] = pos
                pos += 1
        return flags, neworder


def short_date(iso):
    return iso[:10] if iso else "-"


def draw_theme_card(layout, context, state, location, sel):
    """Details of the selected theme: description, colors, apply / edit, category and tags."""
    if sel is None:
        return
    info = LIBRARY.get(STATE["active_preset"])
    sel_info = LIBRARY.get(sel.preset_id)
    header, body = fold(layout, "lib_selected", sel.name, "PRESET" if sel.is_builtin else "USER", True)
    header.operator("btm.toggle_favorite_theme", text="", emboss=False,
                    icon=icon("SOLO_ON") if sel.is_favorite else icon("SOLO_OFF")).preset_id = sel.preset_id
    if body is None:
        return
    col = body.column(align=True)
    if sel_info and sel_info.description:
        wrap_text(col, sel_info.description, context, location)
    author = sel_info.author if sel_info and sel_info.author else "-"
    kind = "Built-in, read-only" if sel.is_builtin else f"Modified {short_date(sel.modified)}"
    subtle(col, f"{sel.category}  ·  {author}  ·  {kind}")
    is_active = info is not None and sel.preset_id == info.id
    if is_active and not SNAPSHOTS.comparing:
        subtle(body, "Key colors - click a swatch to edit (live)", "COLOR")
        draw_live_key_colors(body, get_theme())
    else:
        draw_swatches(body, sel)
    row = body.row(align=True)
    row.scale_y = 1.25
    op = row.operator("btm.apply_preset", text="Re-apply" if is_active else "Apply Theme", icon=icon("CHECKMARK"))
    op.preset_id = sel.preset_id
    op = row.operator("btm.edit_theme", text="Edit Colors", icon=icon("GREASEPENCIL"))
    op.preset_id = sel.preset_id
    _h, tags = fold(body, "lib_meta", "Category & Tags", "OUTLINER_COLLECTION", False)
    if tags is not None:
        tags.operator_menu_enum("btm.set_theme_category", "category", text=f"{tr('Category')}: {tr(sel.category)}",
                                icon=icon("OUTLINER_COLLECTION"))
        tags.prop(state, "lib_tags", text="Tags", icon=icon("BOOKMARKS"))


def cards_layout(location):
    """(columns, cards per page) - smaller pages so the panel fits on screen."""
    return (3, 6) if location == "popup" else (2, 4)


def draw_theme_cards(layout, state, order, location="popup"):
    columns, per_page = cards_layout(location)
    pages = max(1, (len(order) + per_page - 1) // per_page)
    page = min(state.lib_card_page, pages - 1)
    chunk = order[page * per_page:(page + 1) * per_page]
    grid = layout.grid_flow(row_major=True, columns=columns, even_columns=True, align=False)
    for i in chunk:
        it = state.presets[i]
        card = grid.box()
        col = card.column(align=True)
        head = col.row(align=True)
        is_active = it.preset_id == STATE["active_preset"]
        head.label(text=it.name, icon=icon("RADIOBUT_ON") if is_active else icon("BLANK1"))
        head.prop(it, "is_favorite", text="", emboss=False,
                  icon=icon("SOLO_ON") if it.is_favorite else icon("SOLO_OFF"))
        colors = _SWATCH_CACHE.get(it.preset_id) or []
        ic = color_icon(colors) if colors else 0
        if ic:
            col.template_icon(icon_value=ic, scale=2.2)
        subtle(col, it.category)
        row = col.row(align=True)
        op = row.operator("btm.apply_preset", text="Apply", icon=icon("CHECKMARK"), depress=is_active)
        op.preset_id = it.preset_id
        row.operator("btm.select_theme", text="", icon=icon("INFO")).preset_id = it.preset_id
    if pages > 1:
        row = layout.row(align=True)
        row.alignment = "CENTER"
        prev = row.row(align=True)
        prev.enabled = page > 0
        prev.operator("btm.card_page", text="", icon=icon("TRIA_LEFT")).delta = -1
        row.label(text=f"{tr('Page')} {page + 1} / {pages}")
        nxt = row.row(align=True)
        nxt.enabled = page < pages - 1
        nxt.operator("btm.card_page", text="", icon=icon("TRIA_RIGHT")).delta = 1


def draw_themes_page(layout, context, state, location):
    # Search and filters
    row = layout.row(align=True)
    row.prop(state, "lib_search", text="", icon=icon("VIEWZOOM"))
    row.prop(state, "lib_layout", expand=True, icon_only=True)
    row = layout.row(align=True)
    row.prop(state, "lib_category", text="")
    row.prop(state, "lib_view", text="")
    row.prop(state, "lib_sort", text="", icon_only=True)
    order = library_order(state)
    if not order:
        subtle(layout, "No theme matches these filters.", "INFO")
    if state.lib_layout == "CARDS":
        draw_theme_cards(layout, state, order, location)
    else:
        row = layout.row()
        row.template_list("BTM_UL_presets", f"btm_presets_{location}", state, "presets", state, "presets_index",
                          rows=5, maxrows=7)
        side = row.column(align=True)
        side.operator("btm.new_theme", text="", icon=icon("ADD"))
        side.operator("btm.duplicate_theme", text="", icon=icon("DUPLICATE"))
        side.operator("btm.rename_theme", text="", icon=icon("GREASEPENCIL"))
        side.operator("btm.delete_theme", text="", icon=icon("TRASH"))

    grid = layout.grid_flow(row_major=True, columns=4 if location == "popup" else 2, even_columns=True, align=True)
    grid.operator("btm.new_theme", text="New", icon=icon("ADD"))
    grid.operator("btm.save_theme_as", text="Save As", icon=icon("DUPLICATE"))
    grid.operator("btm.import_theme", text="Import", icon=icon("IMPORT"))
    grid.menu("BTM_MT_export", text="Export", icon=icon("EXPORT"))

    sel = None
    if 0 <= state.presets_index < len(state.presets):
        sel = state.presets[state.presets_index]
    draw_theme_card(layout, context, state, location, sel)

    if LIBRARY.errors:
        err = layout.box()
        err.alert = True
        err.label(text=f"{len(LIBRARY.errors)} theme file(s) could not be read:", icon=icon("ERROR"))
        for fname, msg in LIBRARY.errors[:3]:
            err.label(text=f"{fname}: {msg}")


def wrap_text(layout, text, context, location, width_chars=None):
    """Simple word wrap for descriptions (Blender labels don't wrap)."""
    if width_chars is None:
        width = 0
        region = getattr(context, "region", None)
        if region is not None and location == "sidebar":
            width = region.width
        try:
            scale = context.preferences.system.ui_scale or 1.0
        except Exception:
            scale = 1.0
        width_chars = max(18, int(width / scale / 8.0) - 3) if width else 62
    words = text.split()
    line = ""
    col = layout.column(align=True)
    col.scale_y = 0.8
    for w in words:
        if len(line) + len(w) + 1 > width_chars:
            col.label(text=line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        col.label(text=line)


def draw_prop_row(layout, desc, theme, cache, show_section=False):
    struct = resolve_struct(theme, desc.struct_path, cache)
    if struct is None:
        return
    original = SNAPSHOTS.original.get(desc.path)
    current = read_value(desc, theme, cache)
    modified = original is not None and current is not None and not values_equal(original, current)

    row = layout.row(align=True)
    is_fav = desc.path in STATE["favorite_props"]
    row.operator("btm.toggle_favorite_prop", text="", emboss=False,
                 icon=icon("SOLO_ON") if is_fav else icon("SOLO_OFF")).path = desc.path
    split = row.split(factor=0.55, align=True)
    label = desc.label
    if show_section:
        label = f"{desc.label}  ·  {section_label(desc.section)}"
    lrow = split.row(align=True)
    lrow.label(text=label, icon=icon("LAYER_ACTIVE") if modified else icon("BLANK1"))
    right = split.row(align=True)
    try:
        if desc.kind == "COLOR":
            right.prop(struct, desc.identifier, text="")
        elif desc.kind == "BOOL":
            right.prop(struct, desc.identifier, text="On")
        else:
            right.prop(struct, desc.identifier, text="")
    except Exception:
        right.label(text="(unavailable)")
    if desc.kind == "COLOR":
        right.operator("btm.inspect", text="", icon=icon("EYEDROPPER")).path = desc.path
    reset = right.row(align=True)
    reset.enabled = modified
    op = reset.operator("btm.reset_prop", text="", icon=icon("LOOP_BACK"))
    op.path = desc.path
    op.target = "SESSION"


def _kind_filter(state):
    prefs = addon_prefs()
    show_values = prefs.show_values if prefs else True
    if state.filter_kind == "COLOR" or not show_values:
        return {"COLOR"}
    if state.filter_kind == "VALUES":
        return {"FLOAT", "INT", "BOOL", "ENUM"}
    return None


def _passes(desc, kinds, only_modified, theme, cache):
    if kinds and desc.kind not in kinds:
        return False
    if only_modified:
        orig = SNAPSHOTS.original.get(desc.path)
        cur = read_value(desc, theme, cache)
        return orig is not None and cur is not None and not values_equal(orig, cur)
    return True


def draw_editor_page(layout, context, state, location):
    theme = get_theme()
    cache = {}
    kinds = _kind_filter(state)

    row = layout.row(align=True)
    row.prop(state, "search", text="", icon=icon("VIEWZOOM"))
    if state.search:
        row.operator("btm.clear_search", text="", icon=icon("X"))
    row = layout.row(align=True)
    row.prop(state, "filter_kind", expand=True)
    row.prop(state, "only_modified", text="", icon=icon("LAYER_ACTIVE"))

    body = layout.column()
    body.enabled = not SNAPSHOTS.comparing
    if SNAPSHOTS.comparing:
        warn = layout.box()
        warn.alert = True
        warn.label(text="Editing is paused while showing BEFORE.", icon=icon("HIDE_ON"))
        warn.operator("btm.compare", text="Back to My Edits (After)", icon=icon("HIDE_OFF"))

    if state.search.strip():
        results, total = DISCOVERY.search(state.search, kinds)
        results = [d for d in results if _passes(d, None, state.only_modified, theme, cache)]
        box = body.box()
        box.label(text=f"{total} result(s) for '{state.search.strip()}'", icon=icon("VIEWZOOM"))
        if not results:
            box.label(text="No matching theme values. Try 'grid', 'header', 'selected'.", icon=icon("INFO"))
        for d in results:
            draw_prop_row(box, d, theme, cache, show_section=True)
        if total > len(results) and not state.only_modified:
            box.label(text=f"Showing the first {len(results)}. Type more words to narrow down.")
        return

    row = body.row(align=True)
    row.prop(state, "section", text="")
    section = state.section
    if section in {"FAVORITES", "RECENT", "FREQUENT"}:
        draw_quick_section(body, state, section, theme, cache, kinds)
        return
    op = row.operator("btm.reset_group", text="", icon=icon("LOOP_BACK"))
    op.section = section
    op.group_key = ""

    info = SECTION_INFO.get(section)
    if info and info[2]:
        subtle(body, info[2], "INFO")

    groups = DISCOVERY.groups.get(section, ())
    shown_any = False
    collapsed = []   # (key, title) - drawn together in one compact list so long sections fit the screen
    for gi, (key, label, gic, items) in enumerate(groups):
        visible = [d for d in items if _passes(d, kinds, state.only_modified, theme, cache)]
        if not visible:
            continue
        shown_any = True
        title = f"{tr(label)}  ({len(visible)})"
        if not is_expanded(key, gi == 0 or state.only_modified):
            collapsed.append((key, title))
            continue
        box = body.box()
        hdr = box.row(align=True)
        left = hdr.row(align=True)
        left.alignment = "LEFT"   # native look: title next to the arrow
        left.operator("btm.toggle_group", text=title, emboss=False, icon=icon("DOWNARROW_HLT")).key = key
        right = hdr.row(align=True)
        right.alignment = "RIGHT"
        op = right.operator("btm.reset_group", text="", icon=icon("LOOP_BACK"), emboss=False)
        op.section = section
        op.group_key = key
        col = box.column(align=True)
        for d in visible:
            draw_prop_row(col, d, theme, cache)
    if collapsed:
        box = body.box()
        columns = 1 if location != "popup" or region_is_narrow(context) else 2
        flow = box.grid_flow(row_major=True, columns=columns, even_columns=True, align=True)
        for key, title in collapsed:
            item = flow.row(align=True)
            item.alignment = "LEFT"
            item.operator("btm.toggle_group", text=title, emboss=False, icon=icon("RIGHTARROW")).key = key
    if not shown_any:
        body.label(text="Nothing to show with the current filter.", icon=icon("INFO"))


def draw_quick_section(layout, state, section, theme, cache, kinds):
    if section == "FAVORITES":
        paths = STATE["favorite_props"]
        empty = "Star (☆) any color to pin it here."
    elif section == "RECENT":
        paths = STATE["recent_props"]
        empty = "Colors you change will be listed here."
    else:
        counts = STATE["prop_counts"]
        paths = [p for p, _n in sorted(counts.items(), key=lambda kv: -kv[1])[:16]]
        empty = "Colors you change often will be listed here."
    descs = [DISCOVERY.by_path[p] for p in paths if p in DISCOVERY.by_path]
    descs = [d for d in descs if _passes(d, kinds, state.only_modified, theme, cache)]
    box = layout.box()
    if not descs:
        box.label(text=empty, icon=icon("INFO"))
        return
    for d in descs:
        draw_prop_row(box, d, theme, cache, show_section=True)


def draw_inspector_page(layout, context, state):
    desc = inspected_desc(state)
    if desc is None:
        box = layout.box()
        box.label(text="No color selected.", icon=icon("INFO"))
        box.label(text="Click the eyedropper icon next to any color")
        box.label(text="in the Editor page to inspect it here.")
        return
    theme = get_theme()
    struct = resolve_struct(theme, desc.struct_path)
    if struct is None:
        layout.label(text="This property is no longer available.", icon=icon("ERROR"))
        return
    box = layout.box()
    col = box.column(align=True)
    col.label(text=desc.label, icon=section_icon(desc.section))
    sub = col.row()
    sub.scale_y = 0.7
    sub.label(text=f"{tr(section_label(desc.section))} › {tr(desc.group_label)}")
    if desc.description:
        sub = col.row()
        sub.scale_y = 0.7
        sub.label(text=desc.description[:120])

    col = box.column(align=False)
    col.enabled = not SNAPSHOTS.comparing
    if desc.kind == "COLOR":
        big = col.row()
        big.scale_y = 2.2
        big.prop(struct, desc.identifier, text="")

        row = col.row(align=True)
        row.prop(state, "hex_value", text="HEX")
        row.operator("btm.copy_hex", text="", icon=icon("COPYDOWN"))
        row.operator("btm.paste_hex", text="", icon=icon("PASTEDOWN"))
        if _INSPECTOR_MESSAGE["text"]:
            msg = col.row()
            msg.alert = _INSPECTOR_MESSAGE["error"]
            msg.label(text=_INSPECTOR_MESSAGE["text"],
                      icon=icon("ERROR") if _INSPECTOR_MESSAGE["error"] else icon("CHECKMARK"))

        col.separator()
        col.label(text="RGB(A) 0-255:")
        row = col.row(align=True)
        for i, ch in enumerate("RGBA"[:desc.size]):
            row.prop(state, "rgba_255", index=i, text=ch)
        col.label(text="RGB 0-1 (Blender values):")
        row = col.row(align=True)
        for i, ch in enumerate("RGB"):
            row.prop(struct, desc.identifier, index=i, text=ch, slider=True)
        if desc.size == 4:
            row = col.row(align=True)
            row.prop(struct, desc.identifier, index=3, text="Alpha (opacity)", slider=True)
        else:
            note = col.row()
            note.scale_y = 0.7
            note.label(text="No alpha channel for this color.", icon=icon("INFO"))
    else:
        col.prop(struct, desc.identifier)

    reset = layout.box()
    reset.label(text="Reset this value to", icon=icon("LOOP_BACK"))
    grid = reset.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.enabled = not SNAPSHOTS.comparing
    for ident, name, _d in RESET_TARGETS:
        if ident == "PRESET" and desc.path not in SNAPSHOTS.preset_values:
            continue
        op = grid.operator("btm.reset_prop", text=name)
        op.path = desc.path
        op.target = ident

    path_row = layout.row()
    path_row.scale_y = 0.7
    path_row.label(text=f"theme.{desc.path}", icon=icon("RNA"))


def draw_restore_page(layout, context, state):
    # Restore
    box = layout.box()
    box.label(text="Restore", icon=icon("RECOVER_LAST"))
    col = box.column(align=True)
    col.operator("btm.restore_original", text="Restore Original Theme (session start)", icon=icon("LOOP_BACK"))
    col.operator("btm.restore_last_saved", text="Restore Last Saved Theme", icon=icon("FILE_REFRESH"))
    col.operator("btm.restore_theme", text="Restore Active Theme Preset", icon=icon("PRESET"))
    if state.section and state.section not in {"FAVORITES", "RECENT", "FREQUENT"}:
        op = col.operator("btm.reset_group", text=f"{tr('Reset Section')}: {tr(section_label(state.section))}",
                          icon=icon("X"))
        op.section = state.section
        op.group_key = ""

    # Backups
    box = layout.box()
    box.label(text="Backups", icon=icon("FILE_BACKUP"))
    row = box.row(align=True)
    row.operator("btm.backup", text="Backup Now", icon=icon("FILE_TICK"))
    row.operator("btm.restore_backup", text="Restore Backup", icon=icon("RECOVER_LAST"))
    row.operator("btm.open_folder", text="", icon=icon("FILE_FOLDER")).kind = "BACKUPS"

    # Preferences
    box = layout.box()
    box.label(text="Blender Preferences", icon=icon("PREFERENCES"))
    prefs_unsaved, _pm = TRACKER.status()
    col = box.column(align=True)
    subtle(col, "Save Preferences makes Blender start with this theme next time.")
    try:
        auto = bpy.context.preferences.use_preferences_save
    except Exception:
        auto = False
    if auto:
        col.label(text="Note: Blender's 'Auto-Save Preferences' is ON.", icon=icon("INFO"))
    row = box.row()
    row.alert = prefs_unsaved
    row.operator("btm.save_preferences", text="Save Blender Preferences", icon=icon("DISK_DRIVE"))


def draw_main(layout, context, location):
    state = get_state(context)
    if state is None:
        layout.label(text="Theme Maker is still starting...", icon=icon("TIME"))
        return
    if get_theme() is None:
        box = layout.box()
        box.alert = True
        box.label(text="No active theme found in Blender preferences.", icon=icon("ERROR"))
        return
    if not ensure_discovery():
        box = layout.box()
        box.alert = True
        box.label(text=DISCOVERY.error or "Theme properties are unavailable.", icon=icon("ERROR"))
        return
    try:
        TRACKER.poll()
        draw_header(layout, context, state, location)
        area = state.area
        page_prop = f"{area.lower()}_page"
        page_id = getattr(state, page_prop)
        name, desc, pic = page_info(area, page_id)
        if location == "popup":
            # Two columns: labelled navigation on the left, the page on the right.
            split = layout.split(factor=NAV_FACTOR)
            draw_nav(split.column(), state)
            body = split.column()
            title = body.row()
            title.scale_y = 1.1
            title.label(text=name, icon=icon(pic))
            subtle(body, desc)
        else:
            # Narrow sidebar: area tabs + a labelled page menu.
            narrow = is_narrow(context, location)
            row = layout.row(align=True)
            row.scale_y = 1.2
            row.prop(state, "area", expand=True, icon_only=narrow)
            row = layout.row(align=True)
            row.scale_y = 1.1
            row.prop(state, page_prop, text="")
            body = layout.column()
        layout = body
        page = layout.column()
        if area == "DESIGN" and page_id == "EDITOR":
            draw_editor_page(page, context, state, location)
        elif area == "DESIGN" and page_id == "INSPECTOR":
            draw_inspector_page(page, context, state)
        elif area == "MANAGER" and page_id == "LIBRARY":
            draw_themes_page(page, context, state, location)
        elif area == "MANAGER" and page_id == "RESTORE":
            draw_restore_page(page, context, state)
        elif studio is not None:
            studio.draw_page(page, context, state, area, page_id, location)
        else:
            box = page.box()
            box.label(text="This page needs the complete add-on package.", icon=icon("ERROR"))
            box.label(text="Install blender_theme_maker-2.x.zip from Get Extensions / Install from Disk.")
        layout.separator()
        draw_footer(layout, context)
    except Exception:
        log("Panel drawing failed", exc=True)
        box = layout.box()
        box.alert = True
        box.label(text="Something went wrong drawing this page.", icon=icon("ERROR"))
        box.label(text="Enable Developer Mode in the add-on settings for details.")


# ---------------------------------------------------------------------------
# 16. Panels (sidebar + F7 popup)
# ---------------------------------------------------------------------------

class BTM_PT_sidebar(Panel):
    bl_idname = "BTM_PT_sidebar"
    bl_label = "Theme Maker"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Theme Maker"

    def draw(self, context):
        draw_main(self.layout, context, "sidebar")


class BTM_PT_popup(Panel):
    """Shown by F7 via wm.call_panel; ESC closes it."""
    bl_idname = "BTM_PT_popup"
    bl_label = "Blender Theme Maker"
    bl_space_type = "VIEW_3D"
    bl_region_type = "HEADER"
    bl_ui_units_x = 38

    def draw(self, context):
        draw_main(self.layout, context, "popup")


# ---------------------------------------------------------------------------
# 17. Add-on preferences
# ---------------------------------------------------------------------------

def find_shortcut_conflicts():
    """Other active F7 (no modifier) bindings that may compete with ours."""
    conflicts = []
    try:
        kc = bpy.context.window_manager.keyconfigs.user
    except Exception:
        return conflicts
    if kc is None:
        return conflicts
    ours = _addon_kmi_signature()
    for km_name in ("3D View", "3D View Generic", "Object Mode", "Mesh", "Window", "Screen", "Frames"):
        km = kc.keymaps.get(km_name)
        if km is None:
            continue
        for kmi in km.keymap_items:
            if not kmi.active or kmi.idname == BTM_OT_open.bl_idname:
                continue
            if (kmi.type, kmi.value, kmi.shift, kmi.ctrl, kmi.alt, kmi.oskey) == ours:
                conflicts.append(f"{km_name}: {kmi.name or kmi.idname}")
    return conflicts


def _addon_kmi_signature():
    for km, kmi in _ADDON_KEYMAPS:
        try:
            return (kmi.type, kmi.value, kmi.shift, kmi.ctrl, kmi.alt, kmi.oskey)
        except Exception:
            break
    return ("F7", "PRESS", False, False, False, False)


class BTM_Preferences(AddonPreferences):
    bl_idname = ADDON_ID

    apply_on_click: BoolProperty(
        name="Apply Theme on Click",
        description="Apply a theme as soon as you select it in the theme list (Undo restores your previous colors)",
        default=True,
    )
    show_values: BoolProperty(
        name="Show Sizes & Values",
        description="Also show non-color theme values such as line widths, vertex size and roundness",
        default=True,
    )
    default_author: StringProperty(name="Default Author", description="Written into themes you create and export",
                                   maxlen=MAX_NAME_LEN)
    history_size: IntProperty(name="Undo Steps", default=100, min=10, max=500)
    developer_mode: BoolProperty(
        name="Developer Mode",
        description="Print detailed error logs (with tracebacks) to the System Console",
        default=False,
    )

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True

        box = layout.box()
        box.label(text="Keyboard Shortcut", icon=icon("KEYINGSET"))
        drew = False
        try:
            import rna_keymap_ui
            kc = context.window_manager.keyconfigs.user
            km = kc.keymaps.get("3D View") if kc else None
            if km is not None:
                for kmi in km.keymap_items:
                    if kmi.idname == BTM_OT_open.bl_idname:
                        col = box.column()
                        col.use_property_split = False
                        rna_keymap_ui.draw_kmi([], kc, km, kmi, col, 0)
                        drew = True
                        break
        except Exception:
            log("Could not draw keymap item", exc=True)
        if not drew:
            box.label(text="The shortcut was removed.", icon=icon("INFO"))
            box.operator("btm.restore_shortcut", icon=icon("LOOP_BACK"))
        else:
            hint = box.column(align=True)
            hint.scale_y = 0.8
            hint.label(text="Uncheck to disable, or click the key to choose another one.")
            hint.label(text="The shortcut works while the mouse is over a 3D Viewport.")
        conflicts = find_shortcut_conflicts()
        for c in conflicts:
            row = box.row()
            row.alert = True
            row.label(text=f"Also bound to this key - {c}", icon=icon("ERROR"))

        box = layout.box()
        box.label(text="Behavior", icon=icon("PREFERENCES"))
        box.prop(self, "apply_on_click")
        box.prop(self, "show_values")
        box.prop(self, "history_size")
        box.prop(self, "default_author")

        box = layout.box()
        box.label(text="Files", icon=icon("FILE_FOLDER"))
        col = box.column(align=True)
        col.label(text=f"Your themes: {user_themes_dir()}")
        col.label(text=f"Backups: {backups_dir()}")
        row = box.row(align=True)
        row.operator("btm.open_folder", text="Open Themes Folder").kind = "THEMES"
        row.operator("btm.open_folder", text="Open Backups Folder").kind = "BACKUPS"
        row.operator("btm.rescan", icon=icon("FILE_REFRESH"))

        box = layout.box()
        box.label(text="About", icon=icon("INFO"))
        level, message = version_status()
        row = box.row()
        row.alert = level == "WARNING"
        row.label(text=message)
        box.label(text=f"{len(DISCOVERY.descs)} editable theme values discovered.")
        box.prop(self, "developer_mode")
        box.label(text="Not an official Blender Foundation product.")


# ---------------------------------------------------------------------------
# 18. Keymap registration (keyconfigs.addon only - user keymaps untouched)
# ---------------------------------------------------------------------------

_ADDON_KEYMAPS = []


def register_keymaps():
    wm = bpy.context.window_manager
    kc = wm.keyconfigs.addon if wm else None
    if kc is None:  # background mode
        return
    km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
    kmi = km.keymap_items.new(BTM_OT_open.bl_idname, type="F7", value="PRESS")
    _ADDON_KEYMAPS.append((km, kmi))


def unregister_keymaps():
    for km, kmi in _ADDON_KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _ADDON_KEYMAPS.clear()


# ---------------------------------------------------------------------------
# 19. Registration / unregistration
# ---------------------------------------------------------------------------

CLASSES = (
    BTM_PresetItem,
    BTM_State,
    BTM_OT_open,
    BTM_OT_nav,
    BTM_OT_export_theme_xml,
    BTM_MT_export,
    BTM_OT_apply_preset,
    BTM_OT_new_theme,
    BTM_OT_rename_theme,
    BTM_OT_duplicate_theme,
    BTM_OT_delete_theme,
    BTM_OT_save_theme,
    BTM_OT_save_theme_as,
    BTM_OT_import_theme,
    BTM_OT_export_theme,
    BTM_OT_restore_theme,
    BTM_OT_toggle_favorite_theme,
    BTM_OT_toggle_favorite_prop,
    BTM_OT_inspect,
    BTM_OT_reset_prop,
    BTM_OT_reset_group,
    BTM_OT_restore_original,
    BTM_OT_restore_last_saved,
    BTM_OT_compare,
    BTM_OT_undo,
    BTM_OT_redo,
    BTM_OT_backup,
    BTM_OT_restore_backup,
    BTM_OT_open_folder,
    BTM_OT_save_preferences,
    BTM_OT_toggle_group,
    BTM_OT_copy_hex,
    BTM_OT_paste_hex,
    BTM_OT_open_settings,
    BTM_OT_rescan,
    BTM_OT_clear_search,
    BTM_OT_restore_shortcut,
    BTM_OT_set_theme_category,
    BTM_OT_edit_theme,
    BTM_OT_select_theme,
    BTM_OT_card_page,
    BTM_UL_presets,
    BTM_PT_sidebar,
    BTM_PT_popup,
    BTM_Preferences,
)


def initialize_session():
    """Snapshot the theme before anything can change it."""
    if not ensure_discovery():
        print(f"[{ADDON_NAME}] {DISCOVERY.error}")
        return
    snap = capture_snapshot()
    SNAPSHOTS.original = dict(snap)
    SNAPSHOTS.last_saved = dict(snap)
    TRACKER.reset_baseline(dict(snap))
    HISTORY.clear()
    ensure_first_run_backup()


def _deferred_init():
    """Runs once shortly after registration, when the window manager exists."""
    try:
        refresh_preset_list()
        load_active_preset_values()
        subscribe_msgbus()
        if studio is not None:
            studio.on_deferred_init()
    except Exception:
        log("Deferred initialization failed", exc=True)
    return None


@bpy.app.handlers.persistent
def _on_load_post(*_args):
    # Loading a .blend replaces the window manager (and clears msgbus).
    subscribe_msgbus()
    bpy.app.timers.register(_deferred_init, first_interval=0.1)


def _safe_register_class(cls):
    existing = getattr(bpy.types, cls.__name__, None)
    if existing is not None and getattr(existing, "is_registered", False):
        try:
            bpy.utils.unregister_class(existing)
        except Exception:
            pass
    bpy.utils.register_class(cls)


def register():
    if blender_version() < MIN_TESTED_VERSION:
        print(f"[{ADDON_NAME}] Warning: Blender {blender_version_string()} is older than the supported 4.5 LTS.")
    register_translations()
    for cls in CLASSES:
        _safe_register_class(cls)
    bpy.types.WindowManager.btm = PointerProperty(type=BTM_State)
    STATE.load()
    if studio is not None:
        studio.register()
    DISCOVERY.ready = False
    initialize_session()
    register_keymaps()
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if not bpy.app.timers.is_registered(_deferred_init):
        bpy.app.timers.register(_deferred_init, first_interval=0.1)
    if bpy.app.background:
        _deferred_init()


def unregister():
    # Never leave the user stuck on the 'Before' theme.
    if SNAPSHOTS.comparing:
        try:
            apply_values(SNAPSHOTS.compare_after, redraw=False)
        except Exception:
            pass
        SNAPSHOTS.compare_after = None
    for timer in (_deferred_init, _tracker_timer, _state_save_timer):
        try:
            if bpy.app.timers.is_registered(timer):
                bpy.app.timers.unregister(timer)
        except Exception:
            pass
    if STATE._dirty:
        STATE.save()
    try:
        bpy.msgbus.clear_by_owner(_MSGBUS_OWNER)
    except Exception:
        pass
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    unregister_keymaps()
    if studio is not None:
        try:
            studio.unregister()
        except Exception:
            log("Studio unregister failed", exc=True)
    if hasattr(bpy.types.WindowManager, "btm"):
        del bpy.types.WindowManager.btm
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    HISTORY.clear()
    release_color_icons()
    DISCOVERY.ready = False
    unregister_translations()


# Studio modules (Design Studio, Smart Designer, Theme Manager pages). They
# import this module, so they are loaded last. A single-file install has no
# studio module: the core pages keep working and the others explain why.
try:
    from . import btm_studio as studio
except ImportError:
    studio = None


if __name__ == "__main__":
    register()

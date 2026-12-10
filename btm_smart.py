# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Smart Designer pages: Image to Theme, Smart Theme Generator, Accessibility
Checker and Smart Color Suggestions.

Nothing here changes the real Blender theme until the user clicks an Apply
button; generated themes are shown in the Preview Studio first.
"""

import array
import os

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy.types import Operator

try:
    from bpy_extras.io_utils import ImportHelper
except Exception:  # pragma: no cover
    ImportHelper = object

from . import blender_theme_maker as core
from . import btm_color as cl
from . import btm_studio as studio

icon = core.icon
ThemeMakerError = core.ThemeMakerError
report_error = core.report_error
hint = studio.hint

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".tga", ".webp", ".exr", ".hdr")
MAX_IMAGE_FILE_BYTES = 256 * 1024 * 1024
ANALYSIS_SIZE = 96   # images are scaled down to at most 96 x 96 pixels before analysis


def invalidate():
    _ACCESS_CACHE.clear()
    _SUGGEST_CACHE.clear()


# ---------------------------------------------------------------------------
# Image to Theme
# ---------------------------------------------------------------------------

def read_image_pixels(filepath):
    """Display-referred sRGB RGBA pixels of an image file, scaled down.

    Uses Blender's own image loader (all formats Blender supports). The image
    datablock is removed again afterwards, so the .blend file is not changed.
    Byte images (PNG, JPG...) are already sRGB encoded; float images (EXR, HDR)
    hold scene-linear values and are converted to sRGB.
    """
    if not filepath or not os.path.isfile(filepath):
        raise ThemeMakerError("Image file not found.")
    if os.path.splitext(filepath)[1].lower() not in IMAGE_EXTENSIONS:
        raise ThemeMakerError("Unsupported file type. Use PNG, JPG, BMP, TIFF, TGA, WebP, EXR or HDR.")
    if os.path.getsize(filepath) > MAX_IMAGE_FILE_BYTES:
        raise ThemeMakerError("This image file is too large (limit 256 MB).")
    try:
        img = bpy.data.images.load(filepath, check_existing=False)
    except RuntimeError:
        raise ThemeMakerError("Blender could not read this image (unsupported or damaged file).")
    try:
        w, h = img.size[:]
        if w <= 0 or h <= 0:
            raise ThemeMakerError("The image is empty or could not be decoded.")
        scale = min(1.0, ANALYSIS_SIZE / float(max(w, h)))
        nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        if (nw, nh) != (w, h):
            img.scale(nw, nh)
        channels = img.channels
        buf = array.array("f", [0.0]) * (nw * nh * channels)
        img.pixels.foreach_get(buf)
        is_float = bool(img.is_float)
        colorspace = img.colorspace_settings.name
    finally:
        try:
            bpy.data.images.remove(img)
        except Exception:
            pass
    # Blender keeps float image buffers in scene linear whatever the file's
    # colorspace label says (EXR loads report 'sRGB' too), so only data
    # images (Non-Color) are left untouched.
    linear = is_float and colorspace not in ("Non-Color", "Raw", "Generic Data")
    out = array.array("f", [0.0]) * (nw * nh * 4)
    for i in range(nw * nh):
        o = i * channels
        if channels >= 3:
            r, g, b = buf[o], buf[o + 1], buf[o + 2]
        else:
            r = g = b = buf[o]
        a = buf[o + 3] if channels == 4 else 1.0
        if linear:
            r, g, b = cl.linear_to_srgb(r), cl.linear_to_srgb(g), cl.linear_to_srgb(b)
        out[i * 4:i * 4 + 4] = array.array("f", (cl.clamp01(r), cl.clamp01(g), cl.clamp01(b), cl.clamp01(a)))
    return out, (w, h)


ROLE_LABELS = {"dominant": "Dominant", "secondary": "Secondary", "accent": "Accent", "dark": "Dark",
               "light": "Light"}


def analyze_image(st, filepath):
    pixels, size = read_image_pixels(filepath)
    colors = cl.extract_palette(pixels, st.image_count)
    if not colors:
        raise ThemeMakerError("No colors found (the image may be fully transparent).")
    roles = cl.classify_image_colors(colors)
    st.image_colors.clear()
    for i, (rgb, share) in enumerate(colors):
        it = st.image_colors.add()
        it.color = rgb
        it.share = share
        it.role = ", ".join(ROLE_LABELS[r] for r, idx in roles.items() if idx == i)
    st.image_path = filepath
    IMAGE_STATE.update(overrides={}, accent_index=-1, size=size)
    build_image_theme(st)
    return len(colors)


IMAGE_STATE = {"overrides": {}, "accent_index": -1, "size": (0, 0)}


def image_colors(st):
    return [(tuple(it.color), it.share) for it in st.image_colors]


def build_image_theme(st):
    colors = image_colors(st)
    if not colors:
        studio.CANDIDATES.pop("IMAGE", None)
        return None
    tokens = cl.tokens_from_image(colors, st.image_mode, st.image_intensity, IMAGE_STATE["accent_index"],
                                  st.harmony)
    ov = IMAGE_STATE["overrides"]
    if ov:
        bg = ov.get("background", tokens["background"])
        primary = ov.get("primary", tokens["primary"])
        tokens = cl.derive_tokens(bg, primary, st.harmony, text=ov.get("text"),
                                  selection=ov.get("selection", tokens["selection"]))
        for k, v in ov.items():
            tokens[k] = cl.quantize8(v)
    values = studio.theme_from_tokens(tokens)
    name = os.path.splitext(os.path.basename(st.image_path))[0].replace("_", " ").title() or "Image Theme"
    studio.CANDIDATES["IMAGE"] = {"tokens": tokens, "values": values, "name": name}
    studio._VALUES_CACHE.pop("IMAGE", None)
    invalidate()
    return tokens


class BTM_OT_image_select(Operator, ImportHelper):
    """Select an image and extract its colors (the theme is not changed)"""
    bl_idname = "btm.image_select"
    bl_label = "Select Image"
    bl_options = {"REGISTER"}

    filter_glob: StringProperty(default=";".join("*" + e for e in IMAGE_EXTENSIONS), options={"HIDDEN"})

    def execute(self, context):
        st = studio.sstate(context)
        try:
            n = analyze_image(st, self.filepath)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        self.report({"INFO"}, f"Extracted {n} colors. Preview or apply the theme when you are ready.")
        return {"FINISHED"}


class BTM_OT_image_analyze(Operator):
    """Analyze the image again (e.g. after changing the palette count)"""
    bl_idname = "btm.image_analyze"
    bl_label = "Analyze Image"
    bl_options = {"REGISTER"}

    def execute(self, context):
        st = studio.sstate(context)
        if not st.image_path:
            return report_error(self, "Select an image first.")
        try:
            n = analyze_image(st, bpy.path.abspath(st.image_path))
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        self.report({"INFO"}, f"Extracted {n} colors")
        return {"FINISHED"}


class BTM_OT_image_generate(Operator):
    """Build the theme palette from the extracted (and edited) colors"""
    bl_idname = "btm.image_generate"
    bl_label = "Generate Palette"
    bl_options = {"REGISTER"}

    def execute(self, context):
        st = studio.sstate(context)
        if not len(st.image_colors):
            return report_error(self, "Select and analyze an image first.")
        try:
            build_image_theme(st)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        self.report({"INFO"}, "Palette generated from the image")
        return {"FINISHED"}


class BTM_OT_image_use_color(Operator):
    """Use this image color for the role chosen above (Background, Accent, Selection or Text)"""
    bl_idname = "btm.image_use_color"
    bl_label = "Use Color"
    bl_options = {"REGISTER", "INTERNAL"}

    index: IntProperty()

    def execute(self, context):
        st = studio.sstate(context)
        if not 0 <= self.index < len(st.image_colors):
            return {"CANCELLED"}
        rgb = tuple(st.image_colors[self.index].color)
        role = st.image_target
        if role == "primary":
            IMAGE_STATE["accent_index"] = self.index
        IMAGE_STATE["overrides"][role] = rgb
        build_image_theme(st)
        self.report({"INFO"}, f"{cl.rgb_to_hex(rgb)} used as {role}")
        return {"FINISHED"}


class BTM_OT_image_reset_choices(Operator):
    """Forget your color choices and let the analysis pick the roles again"""
    bl_idname = "btm.image_reset_choices"
    bl_label = "Reset Choices"
    bl_options = {"REGISTER", "INTERNAL"}

    def execute(self, context):
        IMAGE_STATE.update(overrides={}, accent_index=-1)
        build_image_theme(studio.sstate(context))
        return {"FINISHED"}


class BTM_OT_candidate_save(Operator):
    """Save this theme to your theme collection (it is not applied)"""
    bl_idname = "btm.candidate_save"
    bl_label = "Save Theme"
    bl_options = {"REGISTER"}

    source: StringProperty(options={"SKIP_SAVE"})
    name: StringProperty(name="Name", maxlen=core.MAX_NAME_LEN)
    description: StringProperty(name="Description", maxlen=core.MAX_DESCRIPTION_LEN)
    category: StringProperty(name="Category", maxlen=core.MAX_NAME_LEN)

    def invoke(self, context, event):
        cand = studio.CANDIDATES.get(self.source)
        if not cand:
            return report_error(self, "Nothing to save yet.")
        self.name = core.LIBRARY.unique_name(cand.get("name") or "Generated Theme")
        self.description = cand.get("description", "")
        self.category = cand.get("category", core.FALLBACK_CATEGORY)
        return context.window_manager.invoke_props_dialog(self, width=360)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "name")
        layout.prop(self, "description")
        layout.prop(self, "category")

    def execute(self, context):
        cand = studio.CANDIDATES.get(self.source)
        name = core.clean_text(self.name, core.MAX_NAME_LEN)
        if not cand or not name:
            return report_error(self, "Nothing to save, or no name entered.")
        if core.LIBRARY.find_by_name(name, user_only=False):
            return report_error(self, f"A theme named '{name}' already exists.")
        prefs = core.addon_prefs()
        try:
            palette = core.validate_palette(cl.tokens_to_theme_palette(cand["tokens"]))
            new_id, _p = core.LIBRARY.save_user_theme(cand["values"], name, self.description,
                                                      prefs.default_author if prefs else "", palette=palette,
                                                      category=self.category)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        core.register_imported_meta(new_id, core.clean_text(self.category, core.MAX_NAME_LEN), [])
        core.refresh_preset_list(core.get_state(context), core.STATE["active_preset"])
        core.HISTORY.mark(f"Theme saved: {name}")
        self.report({"INFO"}, f"Saved '{name}' to your themes (not applied)")
        return {"FINISHED"}


class BTM_OT_candidate_to_palette(Operator):
    """Open these colors in the Design Studio palette editor"""
    bl_idname = "btm.candidate_to_palette"
    bl_label = "Edit as Palette"
    bl_options = {"REGISTER", "INTERNAL"}

    source: StringProperty()

    def execute(self, context):
        tokens = studio.source_tokens(self.source) if self.source in ("GENERATED", "IMAGE") else \
            _SUGGEST_PALETTE.get("tokens")
        if not tokens:
            return report_error(self, "Nothing to edit yet.")
        st = studio.sstate(context)
        studio.set_working_tokens(st, tokens)
        cand = studio.CANDIDATES.get(self.source) or {}
        st.palette_name = cand.get("name", "Suggested Palette")
        core.goto_page(core.get_state(context), "DESIGN", "PALETTE")
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Smart Theme Generator
# ---------------------------------------------------------------------------

def run_generator(st, tokens=None, label=None):
    if tokens is None:
        tokens = cl.generate_tokens(st.gen_style, tuple(st.gen_base), tuple(st.gen_accent), st.gen_brightness,
                                    st.gen_contrast, st.gen_saturation, st.gen_harmony, st.gen_complexity,
                                    st.gen_seed, st.gen_tone)
    values = studio.theme_from_tokens(tokens)
    style = style_label(st)
    studio.CANDIDATES["GENERATED"] = {
        "tokens": tokens, "values": values, "name": label or f"{style} {st.gen_seed}",
        "description": f"Generated: {style}, {st.gen_harmony.replace('_', ' ').title()} harmony, seed {st.gen_seed}",
        "category": "Light" if cl.style_is_light(st.gen_style, st.gen_tone) else _style_category(st.gen_style),
    }
    studio._VALUES_CACHE.pop("GENERATED", None)
    invalidate()
    return tokens


def style_label(st):
    """'Ocean', or 'Ocean (Light)' when the tone overrides the style's own."""
    label = cl.STYLES[st.gen_style]["label"]
    light = cl.style_is_light(st.gen_style, st.gen_tone)
    if light != cl.style_is_light(st.gen_style):
        label += " (Light)" if light else " (Dark)"
    return label


def _style_category(style):
    return {"PROFESSIONAL_DARK": "Professional", "MINIMAL_DARK": "Minimal", "CYBERPUNK": "Gaming",
            "GAMING": "Gaming", "CINEMATIC": "Cinematic", "MONOCHROME": "Minimal",
            "CREATIVE_STUDIO": "Creative", "HIGH_CONTRAST": "Professional"}.get(style, "Dark")


ALTERNATIVES = []   # [(label, tokens)]


class BTM_OT_gen_generate(Operator):
    """Generate a theme from the options (shown in the preview, not applied)"""
    bl_idname = "btm.gen_generate"
    bl_label = "Generate Theme"
    bl_options = {"REGISTER"}

    action: EnumProperty(items=(
        ("GENERATE", "Generate Theme", "Generate from the current options and seed"),
        ("REGENERATE", "Regenerate Palette", "Next seed: a new variation of the same options"),
        ("ACCENT", "Randomize Accent", "Pick a new accent color allowed by the style"),
        ("BACKGROUND", "Randomize Background", "Pick a new background color allowed by the style"),
        ("CATEGORY", "Randomize Selected Category", "Pick a new harmonious color for the chosen palette color"),
    ), default="GENERATE")

    @classmethod
    def description(cls, context, properties):
        for ident, _n, desc in (("GENERATE", "", "Generate a theme from the options and seed (preview only)"),
                                ("REGENERATE", "", "Next seed: a new variation of the same options"),
                                ("ACCENT", "", "Pick a new accent color allowed by the style"),
                                ("BACKGROUND", "", "Pick a new background color allowed by the style"),
                                ("CATEGORY", "", "Pick a new harmonious color for the chosen palette color")):
            if ident == properties.action:
                return desc
        return ""

    def execute(self, context):
        st = studio.sstate(context)
        tokens = None
        if self.action == "REGENERATE":
            st.gen_seed += 1
        elif self.action == "ACCENT":
            st.gen_seed += 1
            st.gen_accent = cl.random_style_color(st.gen_style, st.gen_seed, "accent")
        elif self.action == "BACKGROUND":
            st.gen_seed += 1
            st.gen_base = cl.random_style_color(st.gen_style, st.gen_seed, "bg")
        elif self.action == "CATEGORY":
            cur = studio.CANDIDATES.get("GENERATED")
            if not cur:
                run_generator(st)
                cur = studio.CANDIDATES["GENERATED"]
            st.gen_seed += 1
            tokens = cl.randomize_token(cur["tokens"], st.gen_token, st.gen_seed, st.gen_harmony)
        run_generator(st, tokens)
        self.report({"INFO"}, "Theme generated - shown in the preview below (not applied yet)")
        return {"FINISHED"}


class BTM_OT_gen_alternatives(Operator):
    """Generate three alternative versions of the current options"""
    bl_idname = "btm.gen_alternatives"
    bl_label = "Generate Alternatives"
    bl_options = {"REGISTER"}

    def execute(self, context):
        st = studio.sstate(context)
        ALTERNATIVES.clear()
        rules = [r for r in cl.HARMONY_IDS if r != st.gen_harmony]
        for i in range(3):
            seed = st.gen_seed + 101 * (i + 1)
            rule = rules[(st.gen_seed + i) % len(rules)]
            accent = cl.random_style_color(st.gen_style, seed, "accent") if i == 2 else tuple(st.gen_accent)
            tokens = cl.generate_tokens(st.gen_style, tuple(st.gen_base), accent, st.gen_brightness,
                                        st.gen_contrast, st.gen_saturation, rule, st.gen_complexity, seed,
                                        st.gen_tone)
            ALTERNATIVES.append((f"{rule.replace('_', ' ').title()} · seed {seed}", tokens, rule, seed))
        self.report({"INFO"}, "Three alternatives generated")
        return {"FINISHED"}


class BTM_OT_gen_use_alternative(Operator):
    """Use this alternative as the generated theme"""
    bl_idname = "btm.gen_use_alternative"
    bl_label = "Use Alternative"
    bl_options = {"REGISTER", "INTERNAL"}

    index: IntProperty()

    def execute(self, context):
        if not 0 <= self.index < len(ALTERNATIVES):
            return {"CANCELLED"}
        st = studio.sstate(context)
        _label, tokens, rule, seed = ALTERNATIVES[self.index]
        st.gen_harmony = rule
        st.gen_seed = seed
        run_generator(st, tokens)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Accessibility checker
# ---------------------------------------------------------------------------
# Each check compares two exact theme properties whose roles are known (no
# guessing). Targets: WCAG 2.x 4.5:1 for normal text, 3:1 for large text and
# user-interface components. Two checks (panel separation and grid) are not
# WCAG requirements: they use design guideline targets and say so.

TEXT, UICOMP, GUIDE = "TEXT", "UI", "GUIDE"
CHECKS = (
    ("text_properties", "Text / Background (Properties)", "Text", "properties.space.text",
     ("properties.space.back",), TEXT),
    ("text_outliner", "Text / Background (Outliner)", "Text", "outliner.space.text", ("outliner.space.back",), TEXT),
    ("text_text_editor", "Text / Background (Text Editor)", "Text", "text_editor.space.text",
     ("text_editor.space.back",), TEXT),
    ("panel_text", "Panel Text / Panel", "Text", "user_interface.panel_text", ("user_interface.panel_back",), TEXT),
    ("button_text", "Button Text / Button", "Buttons", "user_interface.wcol_regular.text",
     ("user_interface.wcol_regular.inner",), TEXT),
    ("tool_text", "Tool Button Text / Button", "Buttons", "user_interface.wcol_tool.text",
     ("user_interface.wcol_tool.inner",), TEXT),
    ("selected_text", "Selected Button Text / Selection", "Buttons", "user_interface.wcol_regular.text_sel",
     ("user_interface.wcol_regular.inner_sel",), TEXT),
    ("menu_text", "Menu Text / Menu", "Buttons", "user_interface.wcol_menu_item.text",
     ("user_interface.wcol_menu_back.inner",), TEXT),
    ("list_selected", "Selected List Item Text", "Buttons", "user_interface.wcol_list_item.text_sel",
     ("user_interface.wcol_list_item.inner_sel",), TEXT),
    ("viewport_text", "Viewport Text / Editor Background", "Editors", "view_3d.space.text", studio.VBG, TEXT),
    ("selection_visibility", "Selection Visibility (selected object)", "Viewport", "view_3d.object_selected",
     studio.VBG, UICOMP),
    ("highlight_visibility", "Highlight Visibility (active object)", "Viewport", "view_3d.object_active",
     studio.VBG, UICOMP),
    ("grid_visibility", "Grid Visibility", "Viewport", "view_3d.grid", studio.VBG, GUIDE, 1.3, 1.1),
    ("panel_background", "Panel / Background Separation", "Panels", "user_interface.panel_back",
     ("properties.space.back",), GUIDE, 1.15, 1.05),
)
TARGETS = {TEXT: (cl.WCAG_TEXT, cl.WCAG_LARGE_TEXT), UICOMP: (cl.WCAG_UI, 2.0)}
TARGET_NOTES = {TEXT: "WCAG 4.5:1 (3:1 large text)", UICOMP: "WCAG 3:1 UI component",
                GUIDE: "design guideline, not WCAG"}


def check_targets(check):
    if check[5] == GUIDE:
        return check[6], check[7]
    return TARGETS[check[5]]


def _fix_alpha_aware(fg_rgba, bg_rgb, target):
    """Like cl.fix_contrast but evaluates the alpha-blended result; keeps alpha."""
    a = fg_rgba[3] if len(fg_rgba) > 3 else 1.0
    if a >= 0.999:
        rgb, ok = cl.fix_contrast(fg_rgba[:3], bg_rgb, target)
        return tuple(rgb) + (a,), ok
    h, l, s = cl.to_hls(fg_rgba[:3])
    best = None
    for k in range(1, 101):
        for sign in (1, -1):
            cand = cl.quantize8(cl.from_hls(h, l + sign * k / 100.0, s))
            if cl.contrast_ratio(cl.composite(cand + (a,), bg_rgb), bg_rgb) >= target:
                best = cand
                break
        if best:
            break
    if best is None:
        return tuple(fg_rgba[:3]) + (a,), False
    return tuple(best) + (a,), True


_ACCESS_CACHE = {}


def run_checks(source):
    """[(check, fg_rgba, bg_rgb, ratio, status, target, suggestion_rgba or None, fg_path)]."""
    try:
        values = studio.source_values(source)
    except ThemeMakerError:
        return None
    key = (source, id(values), core.TRACKER.version if source == "CURRENT" else 0)
    hit = _ACCESS_CACHE.get("last")
    if hit and hit[0] == key:
        return hit[1]
    results = []
    for check in CHECKS:
        fg_path = check[3] if core.DISCOVERY.by_path.get(check[3]) else None
        bg_path = studio.first_path(check[4])
        if fg_path is None or bg_path is None or fg_path not in values or bg_path not in values:
            continue
        fg = studio.display_rgba(values, fg_path)
        bg_rgba = studio.display_rgba(values, bg_path)
        bg = cl.composite(bg_rgba, (0.0, 0.0, 0.0)) if bg_rgba[3] < 0.999 else bg_rgba[:3]
        eff = cl.composite(fg, bg)
        ratio = cl.contrast_ratio(eff, bg)
        good, warn = check_targets(check)
        status = cl.classify_contrast(ratio, good, warn)
        suggestion = None
        if status != "GOOD":
            sug, ok = _fix_alpha_aware(fg, bg, good)
            suggestion = sug if ok else None
        results.append((check, fg, bg, ratio, status, good, suggestion, fg_path))
    _ACCESS_CACHE["last"] = (key, results)
    return results


_ACCESS_EXPANDED = set()


class BTM_OT_access_fix(Operator):
    """Smart Fix: apply the suggested color (one undo step for the real theme)"""
    bl_idname = "btm.access_fix"
    bl_label = "Apply Suggested Color"
    bl_options = {"REGISTER"}

    check_id: StringProperty()
    action: EnumProperty(items=(("APPLY", "Apply", ""), ("IGNORE", "Ignore", ""), ("PREVIEW", "Preview", ""),
                                ("UNIGNORE", "Show Again", "")), default="APPLY")

    @classmethod
    def description(cls, context, properties):
        return {"APPLY": "Apply the suggested color (Undo restores the previous color)",
                "IGNORE": "Hide this check (it can be shown again with 'Show Ignored')",
                "PREVIEW": "Show the current and suggested colors side by side",
                "UNIGNORE": "Show this check again"}.get(properties.action, "")

    def execute(self, context):
        st = studio.sstate(context)
        if self.action == "IGNORE":
            if self.check_id not in core.STATE["ignored_checks"]:
                core.STATE["ignored_checks"].append(self.check_id)
            core.STATE.save_later()
            return {"FINISHED"}
        if self.action == "UNIGNORE":
            core.STATE["ignored_checks"] = [c for c in core.STATE["ignored_checks"] if c != self.check_id]
            core.STATE.save_later()
            return {"FINISHED"}
        if self.action == "PREVIEW":
            if self.check_id in _ACCESS_EXPANDED:
                _ACCESS_EXPANDED.discard(self.check_id)
            else:
                _ACCESS_EXPANDED.add(self.check_id)
            return {"FINISHED"}
        results = run_checks(st.access_source) or []
        for check, fg, bg, ratio, status, target, sug, fg_path in results:
            if check[0] != self.check_id:
                continue
            if sug is None:
                return report_error(self, "No suggestion for this check.")
            value = studio.raw_color(fg_path, sug[:3], alpha=sug[3])
            src = st.access_source
            if src == "CURRENT":
                try:
                    studio.apply_values_as_change(f"Contrast fix: {check[1]}", {fg_path: value})
                except ThemeMakerError as ex:
                    return report_error(self, str(ex))
            else:
                cand_key = src if src in ("GENERATED", "IMAGE") else None
                if cand_key and cand_key in studio.CANDIDATES:
                    studio.CANDIDATES[cand_key]["values"] = dict(studio.CANDIDATES[cand_key]["values"],
                                                                 **{fg_path: value})
                    studio._VALUES_CACHE.pop(cand_key, None)
                else:
                    return report_error(self, "Apply fixes to the Working Palette by editing its colors.")
            invalidate()
            self.report({"INFO"}, f"{check[1]}: {studio.hexa(fg)} → {studio.hexa(sug)}")
            return {"FINISHED"}
        return report_error(self, "This check is no longer available.")


# ---------------------------------------------------------------------------
# Smart color suggestions (from the current theme)
# ---------------------------------------------------------------------------

_SUGGEST_CACHE = {}
_SUGGEST_PALETTE = {}


def _sug(ident, label, path, current, suggested, bg, target, note):
    return {"id": ident, "label": label, "path": path, "current": current, "suggested": suggested, "bg": bg,
            "before": cl.contrast_ratio(cl.composite(current, bg), bg),
            "after": cl.contrast_ratio(cl.composite(suggested, bg), bg) if suggested else None,
            "target": target, "note": note}


def build_suggestions(harmony):
    values = studio.source_values("CURRENT")
    key = (core.TRACKER.version, harmony)
    hit = _SUGGEST_CACHE.get("last")
    if hit and hit[0] == key:
        return hit[1]
    out = []
    bgp = studio.first_path(studio.VBG)
    have = lambda p: p in values and core.DISCOVERY.by_path.get(p) is not None  # noqa: E731
    if bgp is None:
        return out
    bg = studio.display_rgba(values, bgp)[:3]

    # Better grid color
    if have("view_3d.grid"):
        cur = studio.display_rgba(values, "view_3d.grid")
        sug, ok = _fix_alpha_aware(cur, bg, 1.3)
        out.append(_sug("grid", "Better Grid Color", "view_3d.grid", cur, sug if ok else None, bg, 1.3,
                        "Grid lines a little more visible on the viewport background (guideline 1.3:1)"))
    # Better accent color (active object)
    if have("view_3d.object_active"):
        cur = studio.display_rgba(values, "view_3d.object_active")
        base = cur[:3]
        if cl.chroma(base) < 0.15 or cl.hue_distance(base, bg) < 25 and cl.chroma(bg) > 0.06:
            base = cl.from_hls(cl.to_hls(bg)[0] + 0.5, 0.6, 0.75)   # complement of the background hue
        sug_rgb, _ok = cl.fix_contrast(base, bg, cl.WCAG_UI)
        out.append(_sug("accent", "Better Accent Color", "view_3d.object_active", cur,
                        tuple(cl.quantize8(sug_rgb)) + (cur[3],), bg, cl.WCAG_UI,
                        "Active object stands out from the background (WCAG 3:1)"))
    # Better selection color (selected objects): related to, but distinct from, the accent
    if have("view_3d.object_selected") and have("view_3d.object_active"):
        cur = studio.display_rgba(values, "view_3d.object_selected")
        acc = studio.display_rgba(values, "view_3d.object_active")[:3]
        hc = cl.harmony_colors(acc, harmony)
        cand = cl.shift_lightness(cl.mix(acc, hc[1], 0.15), -0.10) if harmony != "MONOCHROMATIC" else hc[1]
        if cl.delta_e(cand, acc) < 12:
            cand = cl.rotate_hue(cand, -18)
        sug_rgb, _ok = cl.fix_contrast(cand, bg, cl.WCAG_UI)
        out.append(_sug("selection", "Better Selection Color", "view_3d.object_selected", cur,
                        tuple(cl.quantize8(sug_rgb)) + (cur[3],), bg, cl.WCAG_UI,
                        "Selected objects: visible (3:1) and distinct from the active object"))
    # Better text contrast
    tp, bp = "user_interface.wcol_regular.text", "user_interface.wcol_regular.inner"
    if have(tp) and have(bp):
        cur = studio.display_rgba(values, tp)
        btn = studio.display_rgba(values, bp)[:3]
        sug, ok = _fix_alpha_aware(cur, btn, cl.WCAG_TEXT)
        out.append(_sug("text", "Better Text Contrast", tp, cur, sug if ok else None, btn, cl.WCAG_TEXT,
                        "Button text on buttons (WCAG 4.5:1)"))
    # Harmonious palette from the current background and accent
    acc = studio.display_rgba(values, "view_3d.object_active")[:3] if have("view_3d.object_active") else (1, .6, .2)
    tokens = cl.derive_tokens(bg, acc, harmony)
    _SUGGEST_PALETTE.update(tokens=tokens, harmony=harmony)
    _SUGGEST_CACHE["last"] = (key, out)
    return out


class BTM_OT_apply_suggestion(Operator):
    """Apply this suggestion to the real theme (one undo step)"""
    bl_idname = "btm.apply_suggestion"
    bl_label = "Apply Suggestion"
    bl_options = {"REGISTER"}

    suggestion: StringProperty()

    def execute(self, context):
        st = studio.sstate(context)
        for s in build_suggestions(st.harmony):
            if s["id"] != self.suggestion:
                continue
            if not s["suggested"]:
                return report_error(self, "No suggestion available.")
            value = studio.raw_color(s["path"], s["suggested"][:3], alpha=s["suggested"][3])
            try:
                studio.apply_values_as_change(f"Suggestion: {s['label']}", {s["path"]: value})
            except ThemeMakerError as ex:
                return report_error(self, str(ex))
            invalidate()
            self.report({"INFO"}, f"{s['label']}: {studio.hexa(s['current'])} → {studio.hexa(s['suggested'])}")
            return {"FINISHED"}
        return report_error(self, "This suggestion is no longer available.")


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def draw_candidate_actions(layout, source):
    cand = studio.CANDIDATES.get(source)
    if not cand:
        return
    _h, box = core.fold(layout, f"cand_{source}", f"{core.tr('Result')}: {core.tr(cand['name'])}", "CHECKMARK", True)
    if box is None:
        return
    tokens = cand["tokens"]
    flow = box.grid_flow(row_major=True, columns=5, even_columns=True, align=True)
    for k, label, _d in cl.TOKENS:
        col = flow.column(align=True)
        ic = studio.swatch_icon([tokens[k]])
        if ic:
            col.template_icon(icon_value=ic, scale=1.4)
        col.label(text=label[:10])
    grid = box.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
    grid.scale_y = 1.2
    grid.operator("btm.open_preview", text="Preview", icon=icon("HIDE_OFF")).source = source
    grid.operator("btm.apply_source", text="Apply Theme", icon=icon("CHECKMARK")).source = source
    grid.operator("btm.candidate_save", text="Save as Theme", icon=icon("FILE_TICK")).source = source
    grid.operator("btm.candidate_to_palette", text="Edit as Palette", icon=icon("COLOR")).source = source
    hint(box, "Nothing changes until you click Apply Theme. Undo restores your colors.")


def step(layout, number, text, ic="NONE"):
    """Numbered step title, so a workflow reads top to bottom."""
    row = layout.row()
    row.label(text=f"{number}.  {core.tr(text)}", icon=icon(ic))


def draw_image_page(layout, context, st):
    step(layout, 1, "Choose an image", "IMAGE_DATA")
    box = layout.box()
    row = box.row(align=True)
    row.scale_y = 1.2
    row.operator("btm.image_select", text="Select Image..." if not st.image_path else "Change Image...",
                 icon=icon("FILEBROWSER"))
    sub = row.row(align=True)
    sub.enabled = bool(st.image_path)
    sub.operator("btm.image_analyze", text="Analyze", icon=icon("ZOOM_ALL"))
    if st.image_path:
        path = bpy.path.abspath(st.image_path)
        ic = studio.image_thumbnail_icon(path)
        r = box.row()
        if ic:
            r.template_icon(icon_value=ic, scale=4.0)
        col = r.column(align=True)
        col.label(text=os.path.basename(path)[:40])
        w, h = IMAGE_STATE["size"]
        if w:
            hint(col, f"{w} x {h} px, analyzed at {ANALYSIS_SIZE} px")
    else:
        hint(box, "PNG, JPG, BMP, TIFF, TGA, WebP, EXR, HDR")
    _h, opts = core.fold(box, "img_settings", "Analysis Settings", "PREFERENCES", False)
    if opts is not None:
        col = opts.column(align=True)
        col.prop(st, "image_count")
        col.prop(st, "image_intensity", slider=True)
        col.row(align=True).prop(st, "image_mode", expand=True)

    if len(st.image_colors):
        step(layout, 2, "Pick colors", "COLOR")
        cbox = layout.box()
        row = cbox.row(align=True)
        row.label(text="Use a color as:")
        row.prop(st, "image_target", text="")
        row.operator("btm.image_reset_choices", text="", icon=icon("LOOP_BACK"))
        col = cbox.column(align=True)
        for i, it in enumerate(st.image_colors):
            row = col.row(align=True)
            split = row.split(factor=0.22, align=True)
            split.prop(it, "color", text="")
            right = split.row(align=True)
            right.label(text=f"{cl.rgb_to_hex(it.color)}   {it.share * 100:.0f}%   {it.role}")
            right.operator("btm.image_use_color", text="Use", icon=icon("EYEDROPPER")).index = i
        row = cbox.row(align=True)
        row.scale_y = 1.2
        row.operator("btm.image_generate", text="Generate Theme Colors", icon=icon("SHADERFX"))
        if studio.CANDIDATES.get("IMAGE"):
            step(layout, 3, "Preview and apply", "CHECKMARK")
    draw_candidate_actions(layout, "IMAGE")


def draw_generator_page(layout, context, st):
    box = layout.box()
    box.prop(st, "gen_style", text="Style")
    box.row(align=True).prop(st, "gen_tone", expand=True)
    row = box.row(align=True)
    row.prop(st, "gen_seed")
    row.operator("btm.gen_generate", text="", icon=icon("FILE_REFRESH")).action = "REGENERATE"
    row = box.row(align=True)
    row.scale_y = 1.35
    row.operator("btm.gen_generate", text="Generate Theme", icon=icon("SHADERFX")).action = "GENERATE"
    hint(box, "Same settings and seed always give the same theme.")

    _h, body = core.fold(layout, "gen_tune", "Fine-Tune", "OPTIONS", False)
    if body is not None:
        col = body.column(align=True)
        row = col.row(align=True)
        row.prop(st, "gen_base", text="Base")
        row.prop(st, "gen_accent", text="Accent")
        col.separator()
        col.prop(st, "gen_brightness", slider=True)
        col.prop(st, "gen_contrast", slider=True)
        col.prop(st, "gen_saturation", slider=True)
        col.separator()
        col.prop(st, "gen_harmony")
        col.prop(st, "gen_complexity")

    _h, body = core.fold(layout, "gen_vary", "Variations", "DUPLICATE", False)
    if body is not None:
        grid = body.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        grid.operator("btm.gen_generate", text="New Accent", icon=icon("COLOR")).action = "ACCENT"
        grid.operator("btm.gen_generate", text="New Background", icon=icon("WORLD")).action = "BACKGROUND"
        row = body.row(align=True)
        row.prop(st, "gen_token", text="")
        row.operator("btm.gen_generate", text="Randomize This Color", icon=icon("SHADERFX")).action = "CATEGORY"
        body.operator("btm.gen_alternatives", text="Show Alternatives", icon=icon("DUPLICATE"))
        for i, (label, tokens, _r, _s) in enumerate(ALTERNATIVES):
            row = body.row(align=True)
            ic = studio.swatch_icon([tokens[k] for k in ("background", "surface", "primary", "secondary",
                                                          "selection", "text")])
            if ic:
                row.label(text="", icon_value=ic)
            row.label(text=label)
            row.operator("btm.gen_use_alternative", text="Use").index = i
    draw_candidate_actions(layout, "GENERATED")


STATUS_ICON = {"GOOD": "CHECKMARK", "WARNING": "ERROR", "POOR": "CANCEL"}


def _draw_check(layout, st, r, ignored):
    check, fg, bg, ratio, status, target, sug, fg_path = r
    is_ignored = check[0] in ignored
    col = layout.column(align=True)
    row = col.row(align=True)
    split = row.split(factor=0.62, align=True)
    sub = split.row(align=True)
    sub.alert = status == "POOR" and not is_ignored
    sub.label(text=check[1], icon=icon(STATUS_ICON[status]))
    right = split.row(align=True)
    right.label(text=f"{ratio:.1f} : 1   (min {target:g}{', guide' if check[5] == GUIDE else ''})")
    right.operator("btm.inspect", text="", icon=icon("EYEDROPPER"), emboss=False).path = fg_path
    if is_ignored:
        op = col.operator("btm.access_fix", text="Show Again", icon=icon("HIDE_OFF"))
        op.check_id = check[0]
        op.action = "UNIGNORE"
        return
    if status == "GOOD":
        return
    row = col.row(align=True)
    if sug is not None:
        studio.color_chip(row, fg, studio.hexa(fg))
        row.label(text="", icon=icon("FORWARD"))
        studio.color_chip(row, sug, studio.hexa(sug))
    else:
        row.label(text="No color with this hue reaches the target.")
    for action, label, ic in (("PREVIEW", "", "HIDE_OFF"), ("APPLY", "Fix", "CHECKMARK"), ("IGNORE", "", "X")):
        sub = row.row(align=True)
        sub.enabled = action != "APPLY" or (sug is not None and st.access_source != "PALETTE")
        op = sub.operator("btm.access_fix", text=label, icon=icon(ic))
        op.check_id = check[0]
        op.action = action
    if check[0] in _ACCESS_EXPANDED and sug is not None and not bpy.app.background:
        prow = col.row(align=True)
        a = prow.column(align=True)
        a.label(text=f"Now {ratio:.1f}:1")
        ic = studio.sample_text_icon(fg, tuple(bg) + (1.0,))
        if ic:
            a.template_icon(icon_value=ic, scale=2.6)
        b = prow.column(align=True)
        new_ratio = cl.contrast_ratio(cl.composite(sug, bg), bg)
        b.label(text=f"Fixed {new_ratio:.1f}:1")
        ic = studio.sample_text_icon(sug, tuple(bg) + (1.0,))
        if ic:
            b.template_icon(icon_value=ic, scale=2.6)
    col.separator()


def draw_access_page(layout, context, st):
    row = layout.row(align=True)
    row.prop(st, "access_source", text="")
    row.prop(st, "access_show_ignored", text="", icon=icon("HIDE_OFF"))
    results = run_checks(st.access_source)
    if results is None:
        hint(layout, "Nothing to analyze yet for this source.")
        return
    ignored = set(core.STATE["ignored_checks"])
    counts = {"GOOD": 0, "WARNING": 0, "POOR": 0}
    for r in results:
        counts[r[4]] += 1
    box = layout.box()
    row = box.row(align=True)
    for k, label in (("GOOD", "Good"), ("WARNING", "Warning"), ("POOR", "Poor")):
        sub = row.row(align=True)
        sub.alert = k == "POOR" and counts[k] > 0
        sub.label(text=f"{counts[k]} {core.tr(label)}", icon=icon(STATUS_ICON[k]))
    hint(box, "WCAG: text 4.5:1, large text and UI 3:1. A guide, not a guarantee.")

    problems = [r for r in results if r[4] != "GOOD" and (st.access_show_ignored or r[0][0] not in ignored)]
    passed = [r for r in results if r[4] == "GOOD"]
    _h, body = core.fold(layout, "acc_problems", f"{core.tr('Needs Attention')} ({len(problems)})", "ERROR", True)
    if body is not None:
        if not problems:
            hint(body, "Everything passes.", "CHECKMARK")
        for r in problems:
            _draw_check(body, st, r, ignored)
    _h, body = core.fold(layout, "acc_passed", f"{core.tr('Passed')} ({len(passed)})", "CHECKMARK", False)
    if body is not None:
        for r in passed:
            _draw_check(body, st, r, ignored)


def draw_suggest_page(layout, context, st):
    row = layout.row(align=True)
    row.label(text="Harmony for the palette suggestion:")
    row.prop(st, "harmony", text="")
    hint(layout, "Computed from your current theme. Nothing is applied until you click it.")
    for s in build_suggestions(st.harmony):
        sbox = layout.box()
        same = s["suggested"] is not None and studio.hexa(s["current"]) == studio.hexa(s["suggested"])
        good = s["suggested"] is None or same or (s["before"] >= s["target"] and s["id"] in ("grid", "text"))
        head = sbox.row(align=True)
        head.label(text=s["label"], icon=icon("CHECKMARK") if good else icon("OUTLINER_OB_LIGHT"))
        head.operator("btm.inspect", text="", icon=icon("EYEDROPPER"), emboss=False).path = s["path"]
        hint(sbox, s["note"], "BLANK1")
        row = sbox.row(align=True)
        studio.color_chip(row, s["current"], f"{studio.hexa(s['current'])}  {s['before']:.1f}:1")
        if s["suggested"] is None:
            row.label(text="No better color found")
            continue
        if good:
            row.label(text="Already good", icon=icon("CHECKMARK"))
            continue
        row.label(text="", icon=icon("FORWARD"))
        studio.color_chip(row, s["suggested"], f"{studio.hexa(s['suggested'])}  {s['after']:.1f}:1")
        row.operator("btm.apply_suggestion", text="Apply", icon=icon("CHECKMARK")).suggestion = s["id"]
    tokens = _SUGGEST_PALETTE.get("tokens")
    if tokens:
        pbox = layout.box()
        pbox.label(text="Harmonious Palette", icon=icon("COLOR"))
        ic = studio.swatch_icon([tokens[k] for k in cl.TOKEN_IDS])
        if ic:
            pbox.template_icon(icon_value=ic, scale=1.6)
        pbox.operator("btm.candidate_to_palette", text="Open in Palette", icon=icon("COLOR")).source = "SUGGEST"


def draw_page(layout, context, st, page):
    {"IMAGE": draw_image_page, "GENERATOR": draw_generator_page, "ACCESS": draw_access_page,
     "SUGGEST": draw_suggest_page}[page](layout, context, st)


CLASSES = (
    BTM_OT_image_select,
    BTM_OT_image_analyze,
    BTM_OT_image_generate,
    BTM_OT_image_use_color,
    BTM_OT_image_reset_choices,
    BTM_OT_candidate_save,
    BTM_OT_candidate_to_palette,
    BTM_OT_gen_generate,
    BTM_OT_gen_alternatives,
    BTM_OT_gen_use_alternative,
    BTM_OT_access_fix,
    BTM_OT_apply_suggestion,
)


def register():
    for cls in CLASSES:
        core._safe_register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    ALTERNATIVES.clear()
    invalidate()

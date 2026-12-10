# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Theme Manager pages: Quick Switch, Packages (.zip export / safe import) and
Categories. The Library and Restore pages are drawn by the core module.
"""

import os

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty
from bpy.types import Operator, UIList

try:
    from bpy_extras.io_utils import ExportHelper, ImportHelper
except Exception:  # pragma: no cover
    ExportHelper = ImportHelper = object

from . import blender_theme_maker as core
from . import btm_color as cl
from . import btm_package as pkg
from . import btm_studio as studio

icon = core.icon
ThemeMakerError = core.ThemeMakerError
report_error = core.report_error
hint = studio.hint
STATE = core.STATE


# ---------------------------------------------------------------------------
# Quick Switcher
# ---------------------------------------------------------------------------

def has_unsaved_changes():
    """True if the active preset was modified, or custom colors were never saved."""
    _prefs_unsaved, preset_modified = core.TRACKER.status()
    if preset_modified:
        return True
    if not core.LIBRARY.get(STATE["active_preset"]):
        return bool(core.HISTORY.undo_stack)
    return False


def quick_apply(op, preset_id):
    """Validate, apply, redraw and record a theme; keeps unsaved work as a snapshot."""
    info = core.LIBRARY.get(preset_id)
    if info is None:
        return report_error(op, "Theme not found. It may have been deleted.")
    if core.SNAPSHOTS.comparing:
        return report_error(op, "Finish the Before/After comparison first.")
    # 1-2. validate the file and its properties before touching anything
    try:
        core.LIBRARY.theme_values(info)
    except ThemeMakerError as ex:
        return report_error(op, f"'{info.name}' can't be applied: {ex}")
    kept = ""
    if has_unsaved_changes() and preset_id != STATE["active_preset"]:
        cur = core.LIBRARY.get(STATE["active_preset"])
        label = f"Unsaved {cur.name if cur else 'colors'} (before switching)"
        try:
            core.TRACKER.commit_external()
            studio.create_snapshot(label)
            studio.refresh_snapshots()
            kept = f" Your unsaved changes were kept as snapshot '{label}'."
        except ThemeMakerError as ex:
            kept = f" Warning: unsaved changes could not be kept ({ex}); use Undo to get them back."
    # 3-5. apply (live), redraw, remember as active theme
    result = bpy.ops.btm.apply_preset(preset_id=preset_id)
    if "FINISHED" in result and kept:
        op.report({"WARNING"}, f"Switched to '{info.name}'.{kept}")
    return result


_SWITCH_ITEMS = []


def _switch_items(self, context):
    global _SWITCH_ITEMS
    favs = set(STATE["favorite_presets"])
    ordered = sorted(core.LIBRARY.presets, key=lambda p: (0 if p.id in favs else 1, p.name.lower()))
    _SWITCH_ITEMS = [(p.id, p.name, f"{core.theme_category(p)} theme", icon("SOLO_ON") if p.id in favs
                      else icon("PRESET") if p.builtin else icon("USER"), i) for i, p in enumerate(ordered)]
    return _SWITCH_ITEMS or [("NONE", "No themes", "", 0)]


class BTM_OT_quick_switch(Operator):
    """Quick Switcher: search your themes and apply one with a click"""
    bl_idname = "btm.quick_switch"
    bl_label = "Switch Theme"
    bl_options = {"REGISTER"}
    bl_property = "preset"

    preset: EnumProperty(name="Theme", items=_switch_items)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        if self.preset in ("", "NONE"):
            return {"CANCELLED"}
        return quick_apply(self, self.preset)


class BTM_OT_quick_apply(Operator):
    """Apply this theme (unsaved changes are kept as a snapshot first)"""
    bl_idname = "btm.quick_apply"
    bl_label = "Apply Theme"
    bl_options = {"REGISTER"}

    preset_id: StringProperty()

    def execute(self, context):
        return quick_apply(self, self.preset_id)


class BTM_OT_previous_theme(Operator):
    """Go back to the theme you used before the current one"""
    bl_idname = "btm.previous_theme"
    bl_label = "Previous Theme"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return previous_theme_id() is not None

    def execute(self, context):
        pid = previous_theme_id()
        if pid is None:
            return report_error(self, "There is no previous theme yet.")
        return quick_apply(self, pid)


def previous_theme_id():
    for pid in STATE["recent_presets"]:
        if pid != STATE["active_preset"] and core.LIBRARY.get(pid):
            return pid
    return None


# ---------------------------------------------------------------------------
# Theme packages
# ---------------------------------------------------------------------------

LAST_IMPORT = {"lines": []}


def package_metadata(name, author, description, version, category, tags, created, values):
    n_colors = sum(1 for p in values if core.DISCOVERY.by_path.get(p) and core.DISCOVERY.by_path[p].kind == "COLOR")
    sections = sorted({core.section_of(p) for p in values})
    return {
        "name": name,
        "author": author,
        "description": description,
        "version": version,
        "category": category,
        "tags": tags,
        "created": created or core.now_iso(),
        "exported": core.now_iso(),
        "blender_version": core.blender_version_string(),
        "blender_compatibility": {"made_with": core.blender_version_string(),
                                  "minimum": ".".join(str(v) for v in core.MIN_TESTED_VERSION),
                                  "note": "Values a Blender version does not have are skipped on import."},
        "theme_schema_version": core.SCHEMA_VERSION,
        "addon_version": ".".join(str(v) for v in core.ADDON_VERSION),
        "supported_properties": {"colors": n_colors, "settings": len(values) - n_colors, "sections": sections},
    }


def package_source(st, context):
    """(values, name, description, author, category, tags, created) for the export."""
    state = core.get_state(context)
    prefs = core.addon_prefs()
    default_author = prefs.default_author if prefs else ""
    if st.pkg_source == "SELECTED":
        info = core._selected_info(state) if state else None
        if info is None:
            raise ThemeMakerError("Select a theme in the Library first.")
        values, _notes = core.LIBRARY.theme_values(info)
        return (values, info.name, info.description, info.author or default_author, core.theme_category(info),
                core.theme_tags(info), info.created)
    core.TRACKER.commit_external()
    info = core.LIBRARY.get(STATE["active_preset"])
    return (core.capture_snapshot(), info.name if info else "My Theme", info.description if info else "",
            (info.author if info else "") or default_author,
            core.theme_category(info) if info else core.FALLBACK_CATEGORY,
            core.theme_tags(info) if info else [], info.created if info else None)


class BTM_OT_package_export(Operator, ExportHelper):
    """Export a theme as a shareable .zip package (theme.json, metadata.json, preview.png, README.txt)"""
    bl_idname = "btm.package_export"
    bl_label = "Export Theme Package"
    bl_options = {"REGISTER"}

    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={"HIDDEN"})

    def invoke(self, context, event):
        st = studio.sstate(context)
        try:
            _v, name, *_rest = package_source(st, context)
        except ThemeMakerError as ex:
            return report_error(self, str(ex))
        self.filepath = pkg.package_folder_name(name) + ".zip"
        return super().invoke(context, event)

    def execute(self, context):
        st = studio.sstate(context)
        try:
            values, name, desc, author, category, tags, created = package_source(st, context)
            desc = st.pkg_description.strip() or desc
            doc = core.build_theme_document(values, name, desc, author, created=created, category=category,
                                            tags=tags)
            meta = package_metadata(name, author, desc, core.clean_text(st.pkg_version, 16, "1.0"), category, tags,
                                    created, values)
            canvas = studio.render_preview_canvas(values)
            png = pkg.encode_png(canvas.w, canvas.h, canvas.rgba8_rows())
            path = bpy.path.ensure_ext(self.filepath, ".zip")
            pkg.write_package(path, doc, meta, png)
        except ThemeMakerError as ex:
            return report_error(self, f"Export failed: {ex}")
        except OSError as ex:
            return report_error(self, f"Export failed: {ex.strerror or 'disk error'}")
        self.report({"INFO"}, f"Exported package '{name}' to {path}")
        return {"FINISHED"}


def import_package(filepath, apply_after=False):
    """Validate and import a package. Returns (preset_id, values, report lines)."""
    try:
        size = os.path.getsize(filepath)
    except OSError:
        raise ThemeMakerError("File not found.")
    try:
        theme_doc, meta, _preview, notes = pkg.read_package(filepath, size)
    except pkg.PackageError as ex:
        raise ThemeMakerError(str(ex))
    if isinstance(meta, dict) and meta.get("format") not in (None, pkg.PACKAGE_FORMAT):
        raise ThemeMakerError("metadata.json does not belong to a Blender Theme Maker package.")
    pt = core.parse_theme_document(theme_doc)   # schema + property validation (no eval)
    lines = []
    made_with = core.clean_text((meta.get("blender_compatibility") or {}).get("made_with")
                                if isinstance(meta.get("blender_compatibility"), dict) else meta.get("blender_version"),
                                20) or pt.blender_version
    if made_with:
        lines.append(f"Made with Blender {made_with}; you run {core.blender_version_string()}")
    total = len(pt.values) + len(pt.unknown) + len(pt.invalid)
    lines.append(f"{len(pt.values)} of {total} values are supported by this Blender version")
    if pt.unknown:
        lines.append(f"{len(pt.unknown)} unsupported value(s) skipped")
        core.describe_skipped([(p, "not available in this Blender version") for p in pt.unknown])
    if pt.invalid:
        lines.append(f"{len(pt.invalid)} invalid value(s) skipped")
        core.describe_skipped(pt.invalid)
    missing = [d.path for d in core.DISCOVERY.descs if d.path not in pt.values]
    if missing:
        lines.append(f"{len(missing)} value(s) of this Blender version are not in the package (kept as they are)")
    lines.extend(pt.warnings)
    lines.extend(notes)
    name = core.LIBRARY.unique_name(core.clean_text(meta.get("name"), core.MAX_NAME_LEN) or pt.name)
    if name != (core.clean_text(meta.get("name"), core.MAX_NAME_LEN) or pt.name):
        lines.append(f"Saved as '{name}' (a theme with that name already exists - nothing was overwritten)")
    category = core.clean_text(meta.get("category"), core.MAX_NAME_LEN) or pt.category
    tags = core.clean_tags(meta.get("tags") or pt.tags or [])
    desc = core.clean_text(meta.get("description"), core.MAX_DESCRIPTION_LEN) or pt.description
    author = core.clean_text(meta.get("author"), core.MAX_NAME_LEN) or pt.author
    new_id, _p = core.LIBRARY.save_user_theme(pt.values, name, desc, author, created=pt.created or None,
                                              palette=pt.palette, category=category, tags=tags)
    core.register_imported_meta(new_id, category, tags)
    return new_id, pt.values, name, lines


class BTM_OT_package_import(Operator, ImportHelper):
    """Import a theme package (.zip). Files are validated; nothing inside is ever executed"""
    bl_idname = "btm.package_import"
    bl_label = "Import Theme Package"
    bl_options = {"REGISTER"}

    filename_ext = ".zip"
    filter_glob: StringProperty(default="*.zip", options={"HIDDEN"})
    apply_after: BoolProperty(name="Apply After Import", default=False)

    def invoke(self, context, event):
        st = studio.sstate(context)
        self.apply_after = st.pkg_apply_after if st else False
        return super().invoke(context, event)

    def execute(self, context):
        try:
            new_id, values, name, lines = import_package(self.filepath)
        except ThemeMakerError as ex:
            LAST_IMPORT["lines"] = [f"Rejected: {ex}"]
            return report_error(self, f"Import failed: {ex}")
        LAST_IMPORT["lines"] = [f"Imported '{name}'"] + lines
        core.refresh_preset_list(core.get_state(context), new_id)
        if self.apply_after and not core.SNAPSHOTS.comparing:
            core.run_theme_change(f"Import package '{name}'", lambda: core.apply_values(values))
            core.set_active_preset(new_id, values)
        self.report({"INFO"}, f"Imported package '{name}'" + (" and applied it" if self.apply_after else ""))
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

def category_counts():
    counts = {c: 0 for c in STATE["categories"]}
    for info in core.LIBRARY.presets:
        c = core.theme_category(info)
        counts[c] = counts.get(c, 0) + 1
    return counts


def selected_category(st):
    cats = STATE["categories"]
    if st and 0 <= st.category_index < len(cats):
        return cats[st.category_index]
    return None


class BTM_OT_category_new(Operator):
    """Create a new theme category"""
    bl_idname = "btm.category_new"
    bl_label = "New Category"
    bl_options = {"REGISTER"}

    name: StringProperty(name="Name", maxlen=core.MAX_NAME_LEN, default="My Category")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        name = core.clean_text(self.name, core.MAX_NAME_LEN)
        if not name:
            return report_error(self, "Please enter a name.")
        if name.lower() in (c.lower() for c in STATE["categories"]):
            return report_error(self, f"The category '{name}' already exists.")
        STATE["categories"].append(name)
        STATE.save_later()
        st = studio.sstate(context)
        st.category_index = len(STATE["categories"]) - 1
        self.report({"INFO"}, f"Created category '{name}'")
        return {"FINISHED"}


class BTM_OT_category_rename(Operator):
    """Rename the selected category (its themes move with it)"""
    bl_idname = "btm.category_rename"
    bl_label = "Rename Category"
    bl_options = {"REGISTER"}

    name: StringProperty(name="New Name", maxlen=core.MAX_NAME_LEN)

    @classmethod
    def poll(cls, context):
        c = selected_category(studio.sstate(context))
        return c is not None and c != core.FALLBACK_CATEGORY

    def invoke(self, context, event):
        self.name = selected_category(studio.sstate(context)) or ""
        return context.window_manager.invoke_props_dialog(self, width=300)

    def execute(self, context):
        st = studio.sstate(context)
        old = selected_category(st)
        new = core.clean_text(self.name, core.MAX_NAME_LEN)
        if old is None or old == core.FALLBACK_CATEGORY or not new:
            return report_error(self, "Select a category (not 'Custom') and enter a name.")
        if new.lower() != old.lower() and new.lower() in (c.lower() for c in STATE["categories"]):
            return report_error(self, f"The category '{new}' already exists.")
        members = [info for info in core.LIBRARY.presets if core.theme_category(info) == old]
        STATE["categories"] = [new if c == old else c for c in STATE["categories"]]
        for info in members:
            core.set_theme_meta(info.id, category=new)
        STATE.save_later()
        core.refresh_preset_list(core.get_state(context), core.STATE["active_preset"])
        self.report({"INFO"}, f"Renamed '{old}' to '{new}' ({len(members)} theme(s))")
        return {"FINISHED"}


class BTM_OT_category_delete(Operator):
    """Delete the selected category. Its themes are kept and move to 'Custom'"""
    bl_idname = "btm.category_delete"
    bl_label = "Delete Category"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        c = selected_category(studio.sstate(context))
        return c is not None and c != core.FALLBACK_CATEGORY

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        st = studio.sstate(context)
        cat = selected_category(st)
        if cat is None or cat == core.FALLBACK_CATEGORY:
            return report_error(self, "'Custom' is the fallback category and can't be deleted.")
        members = [info for info in core.LIBRARY.presets if core.theme_category(info) == cat]
        STATE["categories"] = [c for c in STATE["categories"] if c != cat]
        for info in members:
            core.set_theme_meta(info.id, category=core.FALLBACK_CATEGORY)
        STATE.save_later()
        st.category_index = max(0, st.category_index - 1)
        state = core.get_state(context)
        if state is not None:
            state.lib_category = "ALL"
        core.refresh_preset_list(state, core.STATE["active_preset"])
        self.report({"INFO"}, f"Deleted category '{cat}'. {len(members)} theme(s) moved to Custom (not deleted).")
        return {"FINISHED"}


class BTM_OT_category_show(Operator):
    """Show this category in the Library"""
    bl_idname = "btm.category_show"
    bl_label = "Show in Library"
    bl_options = {"REGISTER", "INTERNAL"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        state = core.get_state(context)
        if 0 <= self.index < len(STATE["categories"]):
            state.lib_category = f"C{self.index}"
        state.lib_view = "ALL"
        core.goto_page(state, "MANAGER", "LIBRARY")
        return {"FINISHED"}


class BTM_OT_category_select(Operator):
    """Select this category"""
    bl_idname = "btm.category_select"
    bl_label = "Select Category"
    bl_options = {"REGISTER", "INTERNAL"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        studio.sstate(context).category_index = self.index
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------

def _theme_button(layout, info):
    active = info.id == STATE["active_preset"]
    op = layout.operator("btm.quick_apply", text=info.name[:26],
                         icon=icon("RADIOBUT_ON") if active else icon("PRESET") if info.builtin else icon("USER"),
                         depress=active)
    op.preset_id = info.id


def draw_switch_page(layout, context, state, st):
    info = core.LIBRARY.get(STATE["active_preset"])
    box = layout.box()
    if has_unsaved_changes():
        warn = box.row()
        warn.alert = True
        warn.label(text="Unsaved changes - switching keeps them as a snapshot.", icon=icon("ERROR"))
        row = box.row(align=True)
        row.operator("btm.save_theme", text="Save Theme", icon=icon("FILE_TICK"))
        row.operator("btm.snapshot_create", text="Snapshot", icon=icon("CAMERA_DATA"))
    row = box.row(align=True)
    row.scale_y = 1.4
    row.operator("btm.quick_switch", text="Search Themes...", icon=icon("VIEWZOOM"))
    prev = previous_theme_id()
    sub = row.row(align=True)
    sub.enabled = prev is not None
    p = core.LIBRARY.get(prev) if prev else None
    sub.operator("btm.previous_theme", text=f"{core.tr('Previous Theme')}: {p.name[:16]}" if p else "Previous Theme",
                 icon=icon("LOOP_BACK"))

    favs = [core.LIBRARY.get(pid) for pid in STATE["favorite_presets"]]
    favs = [f for f in favs if f is not None]
    fbox = layout.box()
    fbox.label(text="Favorite Themes", icon=icon("SOLO_ON"))
    if favs:
        flow = fbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for f in favs[:12]:
            _theme_button(flow, f)
    else:
        hint(fbox, "Star themes in the Library to pin them here.")
    recent = [core.LIBRARY.get(pid) for pid in STATE["recent_presets"]]
    recent = [r for r in recent if r is not None]
    rbox = layout.box()
    rbox.label(text="Recently Used", icon=icon("TIME"))
    if recent:
        flow = rbox.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for r in recent:
            _theme_button(flow, r)
    else:
        hint(rbox, "Themes you apply will be listed here.")


def draw_packages_page(layout, context, state, st):
    box = layout.box()
    box.label(text="Export Theme Package (.zip)", icon=icon("EXPORT"))
    box.row(align=True).prop(st, "pkg_source", expand=True)
    try:
        _v, name, desc, author, category, tags, _c = package_source(st, context)
        col = box.column(align=True)
        col.scale_y = 0.8
        col.label(text=f"{core.tr('Theme')}: {name}", icon=icon("PRESET"))
        col.label(text=f"{core.tr('Category')}: {core.tr(category)}   {core.tr('Author')}: {author or '-'}", icon=icon("BLANK1"))
        if tags:
            col.label(text="Tags: " + ", ".join(tags), icon=icon("BLANK1"))
    except ThemeMakerError as ex:
        box.label(text=str(ex), icon=icon("INFO"))
    col = box.column(align=True)
    col.prop(st, "pkg_version")
    col.prop(st, "pkg_description")
    row = box.row()
    row.scale_y = 1.3
    row.operator("btm.package_export", text="Export Package...", icon=icon("PACKAGE"))
    hint(box, "Contains theme.json, metadata.json, preview.png and README.txt.")

    box = layout.box()
    box.label(text="Import Theme Package", icon=icon("IMPORT"))
    box.prop(st, "pkg_apply_after")
    row = box.row()
    row.scale_y = 1.3
    row.operator("btm.package_import", text="Import Package...", icon=icon("PACKAGE"))
    hint(box, "Checked: size, file paths, JSON, schema and every property. Nothing is executed.")
    if LAST_IMPORT["lines"]:
        _h, rbox = core.fold(layout, "pkg_last", "Last Import Report", "INFO", False)
        if rbox is None:
            return
        col = rbox.column(align=True)
        col.scale_y = 0.8
        for line in LAST_IMPORT["lines"][:10]:
            col.label(text=line[:80])


def draw_categories_page(layout, context, state, st):
    counts = category_counts()
    box = layout.box()
    head = box.row(align=True)
    head.label(text=f"{core.tr('Categories')} ({len(STATE['categories'])})", icon=icon("OUTLINER_COLLECTION"))
    head.operator("btm.category_new", text="", icon=icon("ADD"))
    head.operator("btm.category_rename", text="", icon=icon("GREASEPENCIL"))
    head.operator("btm.category_delete", text="", icon=icon("TRASH"))
    col = box.column(align=True)
    for i, cat in enumerate(STATE["categories"]):
        row = col.row(align=True)
        sel = i == st.category_index
        row.operator("btm.category_select", text=cat, depress=sel,
                     icon=icon("OUTLINER_COLLECTION")).index = i
        row.label(text=str(counts.get(cat, 0)))
        row.operator("btm.category_show", text="", icon=icon("VIEWZOOM")).index = i
    hint(box, "Deleting a category never deletes its themes: they move to 'Custom'.")

    sel = core._selected_info(state) if state else None
    tbox = layout.box()
    tbox.label(text="Selected Theme", icon=icon("PRESET"))
    if sel is None:
        hint(tbox, "Select a theme in the Library.")
        return
    tbox.label(text=sel.name, icon=icon("PRESET") if sel.builtin else icon("USER"))
    tbox.operator_menu_enum("btm.set_theme_category", "category", text=f"{core.tr('Category')}: {core.tr(core.theme_category(sel))}",
                            icon=icon("OUTLINER_COLLECTION"))
    tbox.prop(state, "lib_tags", text="Tags", icon=icon("BOOKMARKS"))
    hint(tbox, "Tags are comma separated and searchable in the Library.")


def draw_page(layout, context, state, st, page, location):
    {"SWITCH": draw_switch_page, "PACKAGES": draw_packages_page,
     "CATEGORIES": draw_categories_page}[page](layout, context, state, st)


CLASSES = (
    BTM_OT_quick_switch,
    BTM_OT_quick_apply,
    BTM_OT_previous_theme,
    BTM_OT_package_export,
    BTM_OT_package_import,
    BTM_OT_category_new,
    BTM_OT_category_rename,
    BTM_OT_category_delete,
    BTM_OT_category_show,
    BTM_OT_category_select,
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
    LAST_IMPORT["lines"] = []

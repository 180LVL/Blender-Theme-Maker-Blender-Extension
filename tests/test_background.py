"""Background-mode test suite for Blender Theme Maker.

Run against an installed extension inside an ISOLATED Blender profile, e.g.

    set BLENDER_USER_RESOURCES=<empty throwaway folder>
    blender -b --factory-startup --command extension install-file -r user_default -e dist/blender_theme_maker-1.0.0.zip
    blender -b --python tests/test_background.py

Exits with code 1 if any check fails.
"""

import json
import os
import sys
import tempfile
import traceback

import addon_utils
import bpy

MODULE = "bl_ext.user_default.blender_theme_maker"


def require_isolated_profile():
    """Refuse to run against the real user profile (tests enable add-ons)."""
    root = os.environ.get("BLENDER_USER_RESOURCES", "")
    cfg = os.path.normcase(os.path.abspath(bpy.utils.user_resource("CONFIG")))
    if not root or not cfg.startswith(os.path.normcase(os.path.abspath(root))):
        print("ABORT: set BLENDER_USER_RESOURCES to a throwaway folder before running tests.")
        sys.exit(2)


require_isolated_profile()
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def main():
    addon_utils.enable(MODULE, default_set=True, handle_error=None)
    btm = sys.modules[MODULE + ".blender_theme_maker"]
    check("add-on enabled", MODULE in bpy.context.preferences.addons)
    check("WindowManager.btm registered", hasattr(bpy.context.window_manager, "btm"))
    check("panels registered", hasattr(bpy.types, "BTM_PT_sidebar") and hasattr(bpy.types, "BTM_PT_popup"))
    state = bpy.context.window_manager.btm

    # --- discovery -------------------------------------------------------
    d = btm.DISCOVERY
    check("discovery ready", d.ready, d.error)
    n_colors = sum(1 for x in d.descs if x.kind == "COLOR")
    check("discovered many colors", n_colors > 300, str(n_colors))
    for path in ("view_3d.space.gradients.high_gradient", "view_3d.grid", "user_interface.axis_x",
                 "view_3d.vertex_select", "view_3d.edge_select", "view_3d.face_select",
                 "user_interface.wcol_regular.inner", "user_interface.editor_border",
                 "node_editor.space.back", "outliner.active", "properties.space.back",
                 "text_editor.space.back", "graph_editor.space.back", "dopesheet_editor.space.back",
                 "sequence_editor.space.back", "image_editor.space.back", "bone_color_sets[0].normal"):
        check(f"path exists: {path}", path in d.by_path)
    check("no readonly in descriptors", all(x.kind for x in d.descs))
    res, total = d.search("grid")
    check("search 'grid' finds grid colors", any(r.path == "view_3d.grid" for r in res), f"{total} results")
    items = [i for i in btm._section_items(None, bpy.context) if i]
    check("section enum has 3D Viewport", any(i[0] == "view_3d" for i in items))
    state.section = "view_3d"
    check("section enum settable", state.section == "view_3d")

    # --- color utils -----------------------------------------------------
    rgba, has_a = btm.parse_hex("#1E2430")
    check("parse_hex #1E2430", btm.to_hex(rgba) == "#1E2430" and not has_a)
    check("parse_hex short + alpha", btm.parse_hex("#fff8")[1] is True)
    try:
        btm.parse_hex("#12XY45")
        check("invalid hex rejected", False)
    except btm.ThemeMakerError as ex:
        check("invalid hex rejected with message", "valid color code" in str(ex), str(ex))
    lin = btm.srgb_to_linear(0.5)
    check("sRGB<->linear round trip", abs(btm.linear_to_srgb(lin) - 0.5) < 1e-6)

    # --- live preview: writes go to the real theme -----------------------
    theme = bpy.context.preferences.themes[0]
    before = tuple(theme.view_3d.space.gradients.high_gradient)
    state.inspect_path = "view_3d.space.gradients.high_gradient"
    state.hex_value = "#1E2430"
    after = tuple(theme.view_3d.space.gradients.high_gradient)
    check("HEX input changes real theme", btm.to_hex(after) == "#1E2430", f"{before} -> {after}")
    check("HEX getter reflects theme", state.hex_value == "#1E2430")
    state.hex_value = "nonsense"
    check("invalid HEX leaves theme unchanged",
          btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#1E2430")
    check("invalid HEX gives readable error", btm._INSPECTOR_MESSAGE["error"])
    state.rgba_255 = (255, 0, 0, 255)
    check("RGBA 0-255 input changes theme",
          btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#FF0000")
    btm.TRACKER.poll(force=True)
    btm.TRACKER.poll(force=True)  # stable twice -> committed

    # --- undo / redo -----------------------------------------------------
    check("history has entries", len(btm.HISTORY.undo_stack) >= 2, str(len(btm.HISTORY.undo_stack)))
    bpy.ops.btm.undo()
    check("undo reverts RGBA edit", btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#1E2430")
    bpy.ops.btm.redo()
    check("redo re-applies", btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#FF0000")

    # --- presets ---------------------------------------------------------
    btm.refresh_preset_list(state)
    builtins = [p for p in btm.LIBRARY.presets if p.builtin]
    check("8 built-in presets", len(builtins) == 8, ", ".join(p.name for p in builtins))
    check("presets in UI list", len(state.presets) >= 8)
    check("no preset load errors", not btm.LIBRARY.errors, str(btm.LIBRARY.errors))
    r = bpy.ops.btm.apply_preset(preset_id="builtin:ocean_studio")
    check("apply Ocean Studio", r == {"FINISHED"})
    check("Ocean Studio viewport color applied",
          btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#1A3346",
          btm.to_hex(theme.view_3d.space.gradients.high_gradient))
    check("active preset recorded", btm.STATE["active_preset"] == "builtin:ocean_studio")
    prefs_unsaved, preset_mod = btm.TRACKER.status()
    check("preset not modified right after apply", not preset_mod)
    for p in builtins:
        r = bpy.ops.btm.apply_preset(preset_id=p.id)
        check(f"apply {p.name}", r == {"FINISHED"})

    # palette preview swatches are read-only previews; key colors map to real theme paths
    check("preview swatches are not editable properties",
          not any(k.startswith("swatch") for k in btm.BTM_PresetItem.bl_rna.properties.keys()))
    check("preview colors known for every theme", all(len(btm._SWATCH_CACHE.get(p.id, [])) == 6 for p in builtins))
    keys = btm.key_color_targets()
    check("all 6 key colors map to live theme properties", len(keys) == 6, str([k for k, _d in keys]))
    # apply-on-click: selecting a theme in the list applies it
    target = [i for i, it in enumerate(state.presets) if it.preset_id == "builtin:forest_green"][0]
    state.presets_index = target
    check("click in theme list applies theme", btm.STATE["active_preset"] == "builtin:forest_green"
          and btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#243226")
    # editing a key color edits the real theme and is undoable
    bg_desc = dict(keys)["BG"]
    struct = btm.resolve_struct(theme, bg_desc.struct_path)
    setattr(struct, bg_desc.identifier, (0.5, 0.25, 0.0))
    btm.TRACKER.poll(force=True)
    btm.TRACKER.poll(force=True)
    check("key color edit recorded in history", btm.HISTORY.undo_stack[-1].changes.get(bg_desc.path) is not None)
    check("key color edit marks theme modified", btm.TRACKER.status()[1])
    bpy.ops.btm.undo()
    check("key color edit undone", btm.to_hex(theme.view_3d.space.gradients.high_gradient) == "#243226")

    # user theme: save as / save / rename / duplicate / delete
    bpy.ops.btm.apply_preset(preset_id="builtin:midnight_graphite")
    op = bpy.ops.btm.save_theme_as(name="Test Theme", description="desc", author="Tester")
    check("save as", op == {"FINISHED"})
    tid = btm.STATE["active_preset"]
    info = btm.LIBRARY.get(tid)
    check("user preset created on disk", info is not None and os.path.isfile(info.filepath))
    theme.view_3d.grid = (0.5, 0.1, 0.1, theme.view_3d.grid[3])
    btm.TRACKER.version += 1
    btm.TRACKER.commit_external()
    check("preset modified flag", btm.TRACKER.status()[1])
    check("save theme", bpy.ops.btm.save_theme() == {"FINISHED"})
    with open(btm.LIBRARY.get(tid).filepath, encoding="utf-8") as fh:
        doc = json.load(fh)
    check("saved JSON has grid edit", doc["colors"]["view_3d.grid"].upper().startswith("#801A1A"),
          doc["colors"]["view_3d.grid"])
    for key in ("schema_version", "name", "description", "author", "created", "blender_version", "colors"):
        check(f"JSON has '{key}'", key in doc)
    idx = [i for i, it in enumerate(state.presets) if it.preset_id == tid][0]
    btm._SUPPRESS_INDEX_UPDATE = True
    state.presets_index = idx
    btm._SUPPRESS_INDEX_UPDATE = False
    check("rename", bpy.ops.btm.rename_theme(name="Renamed Theme") == {"FINISHED"})
    tid = btm.STATE["active_preset"]
    check("rename updates active id", btm.LIBRARY.get(tid).name == "Renamed Theme")
    check("duplicate", bpy.ops.btm.duplicate_theme() == {"FINISHED"})
    check("duplicate exists", btm.LIBRARY.find_by_name("Renamed Theme Copy") is not None)

    # export / import round trip
    tmpdir = tempfile.mkdtemp(prefix="btm_test_")
    export_path = os.path.join(tmpdir, "shared.json")
    check("export", bpy.ops.btm.export_theme(filepath=export_path) == {"FINISHED"})
    check("export file written", os.path.isfile(export_path))
    bpy.ops.btm.apply_preset(preset_id="builtin:ember_red")
    check("import", bpy.ops.btm.import_theme(filepath=export_path, apply_after=True) == {"FINISHED"})
    check("import applied values", btm.to_hex(theme.view_3d.grid).startswith("#801A1A"),
          btm.to_hex(theme.view_3d.grid))

    # import with unknown + invalid entries is tolerated
    with open(export_path, encoding="utf-8") as fh:
        doc = json.load(fh)
    doc["colors"]["view_3d.this_does_not_exist"] = "#FFFFFF"
    doc["colors"]["view_3d.grid"] = "#ZZZZZZ"
    doc["settings"]["view_3d.vertex_size"] = "big"
    bad_path = os.path.join(tmpdir, "partly_bad.json")
    with open(bad_path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    pt = btm.load_theme_file(bad_path)
    check("unknown property reported", "view_3d.this_does_not_exist" in pt.unknown)
    check("invalid hex reported", any(p == "view_3d.grid" for p, _r in pt.invalid))
    check("invalid setting reported", any(p == "view_3d.vertex_size" for p, _r in pt.invalid))

    # broken files
    broken = os.path.join(tmpdir, "broken.json")
    with open(broken, "w", encoding="utf-8") as fh:
        fh.write("{ not json")
    try:
        btm.load_theme_file(broken)
        check("broken JSON rejected", False)
    except btm.ThemeMakerError as ex:
        check("broken JSON rejected with message", "not a valid JSON" in str(ex), str(ex))
    other = os.path.join(tmpdir, "other.json")
    with open(other, "w", encoding="utf-8") as fh:
        json.dump({"hello": 1}, fh)
    try:
        bpy.ops.btm.import_theme(filepath=other)
        check("non-theme JSON import rejected", False)
    except RuntimeError as ex:  # operator reported a user-facing error
        check("non-theme JSON import rejected with message", "not a Blender Theme Maker theme" in str(ex))
    evil = os.path.join(tmpdir, "evil.json")
    with open(evil, "w", encoding="utf-8") as fh:
        json.dump({"format": "blender_theme_maker", "schema_version": 1, "name": "x",
                   "colors": {"__class__.__init__": "#FFFFFF", "view_3d.grid": "#00FF00"}}, fh)
    pt = btm.load_theme_file(evil)
    check("malicious path ignored", "__class__.__init__" in pt.unknown and "view_3d.grid" in pt.values)

    # delete (moved to trash)
    dup = btm.LIBRARY.find_by_name("Renamed Theme Copy")
    btm.refresh_preset_list(state, dup.id)
    path = dup.filepath
    check("delete", bpy.ops.btm.delete_theme() == {"FINISHED"})
    check("deleted file gone from themes", not os.path.exists(path))

    # --- restore / compare / backup -------------------------------------
    orig_bg = btm.SNAPSHOTS.original["view_3d.space.gradients.high_gradient"]
    check("compare -> before", bpy.ops.btm.compare() == {"FINISHED"} and btm.SNAPSHOTS.comparing)
    check("before shows original",
          btm.values_equal(tuple(theme.view_3d.space.gradients.high_gradient), orig_bg))
    bpy.ops.btm.compare()
    check("compare -> after", not btm.SNAPSHOTS.comparing and btm.to_hex(theme.view_3d.grid).startswith("#801A1A"))
    check("backup", bpy.ops.btm.backup() == {"FINISHED"})
    check("first-run backup exists", os.path.isfile(os.path.join(btm.backups_dir(), btm.FIRST_BACKUP_NAME)))
    check("reset single prop", bpy.ops.btm.reset_prop(path="view_3d.grid", target="SESSION") == {"FINISHED"})
    check("reset prop restored", btm.values_equal(btm.read_value(btm.DISCOVERY.by_path["view_3d.grid"]),
                                                   btm.SNAPSHOTS.original["view_3d.grid"]))
    check("reset section", bpy.ops.btm.reset_group(section="view_3d", group_key="") == {"FINISHED"})
    check("restore original", bpy.ops.btm.restore_original() == {"FINISHED"})
    diff = btm.diff_snapshots(btm.SNAPSHOTS.original, btm.capture_snapshot())
    check("restore original == session start", not diff, f"{len(diff)} differences")

    # factory reference (reset + restore must not alter the user's theme)
    snap = btm.capture_snapshot()
    ref = btm.factory_reference()
    check("factory reference read", len(ref) > 300)
    check("factory read leaves theme untouched", not btm.diff_snapshots(snap, btm.capture_snapshot()))
    check("reset to factory", bpy.ops.btm.reset_prop(path="view_3d.grid", target="FACTORY") == {"FINISHED"})

    # new theme from base colors
    r = bpy.ops.btm.new_theme(name="Generated", source="PALETTE", base=(0.1, 0.05, 0.15))
    check("new theme from base colors", r == {"FINISHED"})

    # single-file fallback: embedded palettes when presets folder is missing
    values = btm.generate_theme_from_palette(btm.validate_palette(btm.BUILTIN_PALETTES["forest_green"]), ref)
    check("embedded palette generation", len(values) > 300)

    # --- keymap / unregister --------------------------------------------
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc is not None:
        km = kc.keymaps.get("3D View")
        has = km is not None and any(k.idname == "btm.open" and k.type == "F7" for k in km.keymap_items)
        check("F7 registered in addon keyconfig", has)
    addon_utils.disable(MODULE, default_set=True)
    check("add-on disabled", MODULE not in bpy.context.preferences.addons)
    check("WindowManager.btm removed", not hasattr(bpy.context.window_manager, "btm"))
    check("panels unregistered", not hasattr(bpy.types, "BTM_PT_sidebar"))
    if kc is not None:
        km = kc.keymaps.get("3D View")
        still = km is not None and any(k.idname == "btm.open" for k in km.keymap_items)
        check("F7 removed on disable", not still)
    addon_utils.enable(MODULE, default_set=True)
    check("re-enable works (no double registration)", MODULE in bpy.context.preferences.addons)
    if kc is not None:
        km = kc.keymaps.get("3D View")
        n = sum(1 for k in km.keymap_items if k.idname == "btm.open")
        check("exactly one F7 binding after re-enable", n == 1, str(n))
    addon_utils.disable(MODULE, default_set=True)


try:
    main()
except Exception:
    traceback.print_exc()
    results.append(("unhandled exception", False, ""))

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)

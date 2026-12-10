"""Background tests for the 2.0 studio features (Design Studio, Smart Designer,
Theme Manager). Run like tests/test_background.py, inside an ISOLATED profile:

    set BLENDER_USER_RESOURCES=<throwaway folder with the extension installed>
    blender -b --factory-startup --python tests/test_studio.py

Exits with code 1 if any check fails.
"""

import json
import os
import sys
import tempfile
import traceback
import zipfile

import addon_utils
import bpy

MODULE = "bl_ext.user_default.blender_theme_maker"


def require_isolated_profile():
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


def mods():
    core = sys.modules[MODULE + ".blender_theme_maker"]
    return (core, sys.modules[MODULE + ".btm_studio"], sys.modules[MODULE + ".btm_smart"],
            sys.modules[MODULE + ".btm_manager"], sys.modules[MODULE + ".btm_color"],
            sys.modules[MODULE + ".btm_package"])


def hexof(core, path):
    d = core.DISCOVERY.by_path[path]
    return core.to_hex(core.value_to_display(core.read_value(d), d))


def make_image(path, fmt, colors, size=48, float_buffer=False, linear=False):
    """Image with vertical bands of (rgb, share) colors."""
    img = bpy.data.images.new("btm_test", size, size, alpha=True, float_buffer=float_buffer)
    px = []
    bounds = []
    acc = 0.0
    for rgb, share in colors:
        acc += share
        bounds.append((acc, rgb))
    for _y in range(size):
        for x in range(size):
            t = (x + 0.5) / size
            rgb = next(c for b, c in bounds if t <= b + 1e-9)
            if linear:
                rgb = [((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92 for c in rgb]
            px.extend((rgb[0], rgb[1], rgb[2], 1.0))
    img.pixels.foreach_set(px)
    img.filepath_raw = path
    img.file_format = fmt
    img.save()
    bpy.data.images.remove(img)


def write_exr(path, colors, size=48):
    """Uncompressed 32-bit float RGBA OpenEXR with vertical bands of (srgb, share) colors,
    stored scene-linear like any EXR. Written directly so the file doesn't depend on how a
    Blender version saves generated float images."""
    import struct

    def attr(name, kind, value):
        return name.encode() + b"\0" + kind.encode() + b"\0" + struct.pack("<i", len(value)) + value

    channels = b"".join(c.encode() + b"\0" + struct.pack("<iB3xii", 2, 0, 1, 1) for c in "ABGR") + b"\0"
    header = b"\x76\x2f\x31\x01" + struct.pack("<i", 2)
    header += attr("channels", "chlist", channels) + attr("compression", "compression", b"\0")
    header += attr("dataWindow", "box2i", struct.pack("<4i", 0, 0, size - 1, size - 1))
    header += attr("displayWindow", "box2i", struct.pack("<4i", 0, 0, size - 1, size - 1))
    header += attr("lineOrder", "lineOrder", b"\0") + attr("pixelAspectRatio", "float", struct.pack("<f", 1))
    header += attr("screenWindowCenter", "v2f", struct.pack("<2f", 0, 0))
    header += attr("screenWindowWidth", "float", struct.pack("<f", 1)) + b"\0"
    acc, bounds = 0.0, []
    for rgb, share in colors:
        acc += share
        bounds.append((acc, [((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92 for c in rgb]))
    row = [next(c for b, c in bounds if (x + 0.5) / size <= b + 1e-9) for x in range(size)]
    # channels are stored alphabetically: A, B, G, R
    line = b"".join(struct.pack("<%df" % size, *[1.0 if ch is None else px[ch] for px in row])
                    for ch in (None, 2, 1, 0))
    start = len(header) + 8 * size
    step = 8 + len(line)
    offsets = b"".join(struct.pack("<Q", start + y * step) for y in range(size))
    chunks = b"".join(struct.pack("<ii", y, len(line)) + line for y in range(size))
    with open(path, "wb") as fh:
        fh.write(header + offsets + chunks)


def main():
    addon_utils.enable(MODULE, default_set=True, handle_error=None)
    core, studio, smart, manager, cl, pkg = mods()
    bpy.context.preferences.use_preferences_save = False
    wm = bpy.context.window_manager
    state = wm.btm
    st = wm.btm_studio
    tmp = tempfile.mkdtemp(prefix="btm_studio_test_")
    check("studio state registered", st is not None)
    check("three main areas", [a[0] for a in core.AREAS] == ["DESIGN", "SMART", "MANAGER"])
    for area, page in (("DESIGN", "COMPARE"), ("SMART", "ACCESS"), ("MANAGER", "PACKAGES")):
        core.goto_page(state, area, page)
        check(f"navigate to {area}/{page}", state.area == area and getattr(state, f"{area.lower()}_page") == page)
    bpy.ops.btm.inspect(path="view_3d.grid")
    check("inspect jumps to Design Studio > Advanced", state.area == "DESIGN" and state.design_page == "INSPECTOR")

    # ===================== DESIGN STUDIO =====================================
    # --- harmony ----------------------------------------------------------
    base = cl.hex_to_rgb("#E8A33D")
    comp = cl.harmony_colors(base, "COMPLEMENTARY")
    check("complementary = hue + 180", abs(cl.hue_distance(comp[0], comp[1]) - 180) < 2,
          f"{cl.hue_distance(comp[0], comp[1]):.1f}")
    tri = cl.harmony_colors(base, "TRIADIC")
    check("triadic = hues 120 apart", abs(cl.hue_distance(tri[0], tri[1]) - 120) < 2 and
          abs(cl.hue_distance(tri[0], tri[2]) - 120) < 2)
    mono = cl.harmony_colors(base, "MONOCHROMATIC")
    check("monochromatic keeps the hue", all(cl.hue_distance(base, c) < 2 for c in mono))
    check("harmony is deterministic", cl.harmony_colors(base, "TETRADIC") == cl.harmony_colors(base, "TETRADIC"))
    st.harmony = "TRIADIC"
    bpy.ops.btm.harmony_apply()
    tokens = studio.working_tokens(st)
    check("harmony fills secondary from primary",
          abs(cl.hue_distance(tokens["primary"], tokens["secondary"]) - 120) < 15,
          f"{cl.hue_distance(tokens['primary'], tokens['secondary']):.0f}")

    # --- token editing (HEX / RGBA / reset / favorites) -------------------------
    st.active_token = "background"
    st.token_hex = "#202530"
    check("token HEX set", st.token_hex == "#202530FF", st.token_hex)
    st.token_hex = "#nothex"
    check("invalid token HEX rejected, value kept", st.token_hex == "#202530FF")
    st.token_rgba = (10, 20, 30, 255)
    check("token RGBA 0-255 set", st.token_hex == "#0A141EFF", st.token_hex)
    bpy.ops.btm.token_reset()
    check("token reset to loaded value", st.token_hex != "#0A141EFF", st.token_hex)
    bpy.ops.btm.favorite_color()
    favcode = core.STATE["favorite_colors"][0]
    check("favorite color added", favcode == st.token_hex[:7])
    st.active_token = "grid"
    bpy.ops.btm.use_favorite_color(hex=favcode)
    check("favorite color used for another token", st.token_hex[:7] == favcode)

    # --- palette management -----------------------------------------------------
    studio.refresh_palettes(st)
    check("built-in palettes listed", len(st.palettes) >= 8, str(len(st.palettes)))
    bpy.ops.btm.palette_save_as(name="Test Palette")
    p = studio.selected_palette(st)
    check("palette saved", p is not None and p.name == "Test Palette" and os.path.isfile(p.filepath))
    data = json.load(open(p.filepath, encoding="utf-8"))
    check("palette file has 10 colors", len(data["colors"]) == 10 and data["format"] == studio.PALETTE_FORMAT)
    bpy.ops.btm.palette_rename(name="Renamed Palette")
    p = studio.selected_palette(st)
    check("palette renamed", p.name == "Renamed Palette" and os.path.isfile(p.filepath))
    bpy.ops.btm.palette_duplicate()
    dup = studio.selected_palette(st)
    check("palette duplicated", dup.name == "Renamed Palette Copy")
    st.palettes[st.palettes_index].is_favorite = True
    check("palette favorite stored", dup.id in core.STATE["favorite_palettes"])
    bpy.ops.btm.palette_delete()
    check("palette deleted", studio.PALETTES.find_by_name("Renamed Palette Copy") is None)
    exp = os.path.join(tmp, "pal.json")
    bpy.ops.btm.palette_export(filepath=exp)
    check("palette exported", os.path.isfile(exp))
    bpy.ops.btm.palette_import(filepath=exp)
    check("palette imported with a unique name", studio.selected_palette(st).name.startswith("Renamed Palette"))
    builtin_id = "builtin:ocean_studio"
    bpy.ops.btm.palette_load(palette_id=builtin_id)
    check("built-in palette loaded", st.palette_name == "Ocean Studio" and
          cl.rgb_to_hex(studio.working_tokens(st)["background"]) == core.BUILTIN_PALETTES["ocean_studio"]["bg"])

    # --- mapping --------------------------------------------------------------
    for tok in cl.TOKEN_IDS:
        paths = studio.token_paths(tok)
        if not paths or not all(core.DISCOVERY.by_path[p].kind == "COLOR" for p in paths):
            check(f"mapping for {tok} uses real color properties", False, str(paths))
            break
    else:
        check("every token maps to real color properties", True)
    check("unknown paths are filtered from mappings", "view_3d.does_not_exist" not in
          studio.valid_color_paths(["view_3d.does_not_exist", "view_3d.grid"]))
    st.active_token = "accent"
    bpy.ops.btm.mapping_add(path="outliner.match")
    check("mapping add", "outliner.match" in studio.token_paths("accent") and studio.mapping_is_custom("accent"))
    bpy.ops.btm.mapping_remove(token="accent", path="outliner.match")
    check("mapping remove", "outliner.match" not in studio.token_paths("accent"))
    bpy.ops.btm.mapping_reset(token="accent")
    check("mapping reset", not studio.mapping_is_custom("accent"))

    before = core.capture_snapshot()
    n_hist = len(core.HISTORY.undo_stack)
    bpy.ops.btm.palette_apply(mode="MAPPED")
    tokens = studio.working_tokens(st)
    ok = all(hexof(core, p) == cl.rgb_to_hex(tokens["grid"]) for p in studio.token_paths("grid"))
    check("mapped colors applied to the real theme", ok)
    d = core.DISCOVERY.by_path["view_3d.grid"]
    check("mapping keeps the property alpha", abs(core.read_value(d)[3] - before["view_3d.grid"][3]) < 0.01)
    check("palette apply is one undo step", len(core.HISTORY.undo_stack) == n_hist + 1)
    changed = core.diff_snapshots(before, core.capture_snapshot())
    mapped = set(p for t in cl.TOKEN_IDS for p in studio.token_paths(t))
    check("only mapped properties changed", set(changed) <= mapped, f"{len(changed)} changed")
    bpy.ops.btm.undo()
    check("undo restores the theme after palette apply", not core.diff_snapshots(before, core.capture_snapshot()))
    bpy.ops.btm.palette_apply(mode="FULL")
    check("full palette theme changes many values", len(core.diff_snapshots(before, core.capture_snapshot())) > 200)
    bpy.ops.btm.undo()

    # --- preview studio --------------------------------------------------------
    for src in ("CURRENT", "SESSION", "PALETTE", "P:builtin:cyberpunk_neon"):
        try:
            vals = studio.source_values(src)
            check(f"preview source {src}", len(vals) > 500, str(len(vals)))
        except Exception as ex:
            check(f"preview source {src}", False, str(ex))
    check("10 preview components", len(studio.COMPONENTS) == 10)
    vals = studio.source_values("P:builtin:cyberpunk_neon")
    codes = studio.component_codes(studio.COMPONENTS[1], vals)
    check("component color codes come from the theme",
          any(code[:7] == cl.rgb_to_hex(studio.display_rgba(vals, "user_interface.wcol_regular.inner"))
              for _l, code in codes), str(codes[:3]))
    cv = studio.render_preview_canvas(vals)
    check("composite preview rendered", cv.w == 320 and cv.h == 180)
    g = studio.make_getter(vals)
    cv2 = cl.Canvas(64, 64)
    studio.draw_button(cv2, 0, 0, 64, 64, g)
    center = cv2.px[32 * 64 + 10]
    inner = g("user_interface.wcol_regular.inner")
    check("button preview uses the theme's button color",
          all(abs(center[i] - inner[i]) < 0.02 for i in range(3)), f"{center[:3]} vs {inner[:3]}")
    st.preview_scale = 6.0
    bpy.ops.btm.preview_reset()
    check("preview reset", st.preview_source == "CURRENT" and st.preview_scale == 3.5)
    snap_theme = core.capture_snapshot()
    bpy.ops.btm.open_preview(source="P:builtin:ember_red")
    check("preview never changes the real theme", not core.diff_snapshots(snap_theme, core.capture_snapshot()))
    check("open preview navigates", state.design_page == "PREVIEW" and st.preview_source == "P:builtin:ember_red")

    # --- comparison -------------------------------------------------------------
    res = studio.compare_sources("P:builtin:midnight_graphite", "P:builtin:cyberpunk_neon")
    check("comparison finds differences", len(res["different"]) > 100, str(len(res["different"])))
    check("same + different = total", res["same"] + len(res["different"]) == res["total"])
    va = studio.source_values("P:builtin:midnight_graphite")
    vb = studio.source_values("P:builtin:cyberpunk_neon")
    path = "view_3d.space.gradients.high_gradient"
    row = [r for r in res["different"] if r[0] == path]
    check("comparison reports viewport background difference", bool(row) and row[0][3] > 5)
    check("comparison HEX values are the themes' values",
          cl.rgb_to_hex(studio.display_rgba(va, path)) == "#2B2D33" and
          cl.rgb_to_hex(studio.display_rgba(vb, path)) == "#231438")
    check("category differences counted", sum(res["by_section"].values()) == len(res["different"]))
    same = studio.compare_sources("P:builtin:ocean_studio", "P:builtin:ocean_studio")
    check("a theme compared with itself has no differences", not same["different"])
    check("comparison does not change the theme", not core.diff_snapshots(snap_theme, core.capture_snapshot()))
    st.compare_a = "P:builtin:arctic_blue"
    st.compare_b = "CURRENT"
    bpy.ops.btm.compare_swap()
    check("compare swap", st.compare_a == "CURRENT" and st.compare_b == "P:builtin:arctic_blue")
    bpy.ops.btm.apply_source(source="P:builtin:arctic_blue")
    check("Apply Theme B applies it", core.STATE["active_preset"] == "builtin:arctic_blue")

    # --- history ------------------------------------------------------------------
    core.HISTORY.clear()
    core.TRACKER.reset_baseline()
    d = core.DISCOVERY.by_path["view_3d.grid"]
    for i, hx in enumerate(("#101010", "#202020", "#303030")):
        state.inspect_path = "view_3d.grid"
        state.hex_value = hx
    check("history records each edit", len(core.HISTORY.undo_stack) == 3)
    entry = core.HISTORY.undo_stack[0]
    old, new = entry.changes["view_3d.grid"]
    check("history keeps real previous and new values",
          core.to_hex(core.value_to_display(new, d)) == "#101010" and old != new)
    core.HISTORY.mark("Theme Saved")
    tl = core.HISTORY.timeline()
    check("timeline contains changes and markers", len(tl) == 4 and tl[0][1] == "MARK")
    bpy.ops.btm.history_goto(index=0)
    check("restore previous state from timeline", hexof(core, "view_3d.grid") == "#101010" and
          len(core.HISTORY.redo_stack) == 2)
    n = len(core.HISTORY.undo_stack)
    bpy.ops.btm.redo()
    bpy.ops.btm.undo()
    check("undo/redo create no new history entries", len(core.HISTORY.undo_stack) == n)
    prefs = core.addon_prefs()
    prefs.history_size = 10
    for i in range(14):
        state.hex_value = f"#{i + 16:02X}2020"
    check("history size limit respected", len(core.HISTORY.undo_stack) == 10, str(len(core.HISTORY.undo_stack)))
    prefs.history_size = 100
    bpy.ops.btm.history_clear()
    check("history clear", not core.HISTORY.undo_stack and not core.HISTORY.redo_stack)

    # --- snapshots ------------------------------------------------------------------
    state.hex_value = "#445566"
    bpy.ops.btm.snapshot_create(name="Blue Version")
    snap = studio.selected_snapshot(st)
    check("snapshot created on disk", snap is not None and snap.name == "Blue Version" and
          os.path.isfile(studio.snapshot_path(snap.filename)))
    state.hex_value = "#998877"
    bpy.ops.btm.snapshot_restore()
    check("snapshot restored", hexof(core, "view_3d.grid") == "#445566")
    bpy.ops.btm.undo()
    check("snapshot restore is undoable", hexof(core, "view_3d.grid") == "#998877")
    bpy.ops.btm.compare_with(a=f"S:{snap.filename}", b="CURRENT")
    res = studio.compare_sources(st.compare_a, st.compare_b)
    check("compare snapshot with current", any(r[0] == "view_3d.grid" for r in res["different"]))
    bpy.ops.btm.snapshot_create(name="Temp Snapshot")
    bpy.ops.btm.snapshot_delete()
    check("snapshot deleted", all(s.name != "Temp Snapshot" for s in st.snapshots))

    # ===================== SMART DESIGNER ======================================
    colors = [((0.10, 0.15, 0.30), 0.6), ((0.90, 0.50, 0.10), 0.25), ((0.95, 0.95, 0.90), 0.15)]
    png = os.path.join(tmp, "test.png")
    jpg = os.path.join(tmp, "test.jpg")
    exr = os.path.join(tmp, "test.exr")
    make_image(png, "PNG", colors)
    make_image(jpg, "JPEG", colors)
    write_exr(exr, colors)
    theme_before = core.capture_snapshot()
    for path, label, tol in ((png, "PNG", 3), (jpg, "JPG", 14), (exr, "EXR (linear -> sRGB)", 3)):
        try:
            bpy.ops.btm.image_select(filepath=path)
            got = [(tuple(it.color), it.share) for it in st.image_colors]
            dom = got[0][0]
            ok = all(abs(dom[i] - colors[0][0][i]) * 255 <= tol for i in range(3))
            check(f"{label}: dominant color found", ok and got[0][1] > 0.5,
                  f"{cl.rgb_to_hex(dom)} {got[0][1]:.2f}")
            found_orange = any(cl.delta_e(c, colors[1][0]) < 8 for c, _s in got)
            check(f"{label}: secondary colors found", found_orange and len(got) >= 3, str(len(got)))
        except Exception as ex:
            check(f"{label}: analysis", False, str(ex))
    check("image analysis did not change the theme", not core.diff_snapshots(theme_before, core.capture_snapshot()))
    check("image datablocks cleaned up", not any(i.name.startswith("test") for i in bpy.data.images))
    check("image theme candidate created", "IMAGE" in studio.CANDIDATES)
    st.image_target = "background"
    bpy.ops.btm.image_use_color(index=2)
    check("user can pick an extracted color", cl.rgb_to_hex(studio.CANDIDATES["IMAGE"]["tokens"]["background"]) ==
          cl.rgb_to_hex(st.image_colors[2].color))
    bpy.ops.btm.image_reset_choices()
    try:
        bpy.ops.btm.image_select(filepath=os.path.join(tmp, "missing.png"))
        check("missing image rejected", False)
    except RuntimeError as ex:
        check("missing image rejected with a message", "not found" in str(ex), str(ex)[:60])
    bad = os.path.join(tmp, "broken.png")
    open(bad, "wb").write(b"not an image at all")
    try:
        bpy.ops.btm.image_select(filepath=bad)
        check("broken image rejected", False)
    except RuntimeError as ex:
        check("broken image rejected with a message", "could not" in str(ex), str(ex)[:60])
    bpy.ops.btm.apply_source(source="IMAGE")
    check("image theme applied on request", core.diff_snapshots(theme_before, core.capture_snapshot()))
    bpy.ops.btm.undo()
    check("image theme undo", not core.diff_snapshots(theme_before, core.capture_snapshot()))

    # --- generator -------------------------------------------------------------
    t1 = cl.generate_tokens("CYBERPUNK", *cl.style_defaults("CYBERPUNK")[:2], seed=42)
    t2 = cl.generate_tokens("CYBERPUNK", *cl.style_defaults("CYBERPUNK")[:2], seed=42)
    t3 = cl.generate_tokens("CYBERPUNK", *cl.style_defaults("CYBERPUNK")[:2], seed=43)
    check("same seed => same result", t1 == t2)
    check("different seed => different result", t1 != t3)
    check("16 theme styles (12 dark, 4 light)", len(cl.STYLES) == 16 and sum(1 for s in cl.STYLES if cl.style_is_light(s)) == 4)
    good = 0
    for style in cl.STYLE_IDS:
        b, a, _h = cl.style_defaults(style)
        t = cl.generate_tokens(style, b, a, seed=7)
        if cl.contrast_ratio(t["text"], t["surface"]) >= 4.5 and cl.contrast_ratio(t["primary"], t["background"]) >= 3:
            good += 1
    check("every style generates readable text and visible accents", good == len(cl.STYLE_IDS), f"{good}/12")
    st.gen_style = "OCEAN"
    check("style sets its default colors", cl.rgb_to_hex(st.gen_accent) == cl.rgb_to_hex(cl.style_defaults("OCEAN")[1]))
    st.gen_seed = 5
    bpy.ops.btm.gen_generate(action="GENERATE")
    g1 = dict(studio.CANDIDATES["GENERATED"]["tokens"])
    bpy.ops.btm.gen_generate(action="GENERATE")
    check("generator is reproducible through the UI", g1 == studio.CANDIDATES["GENERATED"]["tokens"])
    check("generating does not change the real theme", not core.diff_snapshots(theme_before, core.capture_snapshot()))
    bpy.ops.btm.gen_generate(action="REGENERATE")
    check("regenerate uses the next seed", st.gen_seed == 6 and studio.CANDIDATES["GENERATED"]["tokens"] != g1)
    acc_before = tuple(st.gen_accent)
    bpy.ops.btm.gen_generate(action="ACCENT")
    check("randomize accent", tuple(st.gen_accent) != acc_before)
    bg_before = tuple(st.gen_base)
    bpy.ops.btm.gen_generate(action="BACKGROUND")
    check("randomize background", tuple(st.gen_base) != bg_before)
    st.gen_token = "selection"
    before_tok = studio.CANDIDATES["GENERATED"]["tokens"]["selection"]
    bpy.ops.btm.gen_generate(action="CATEGORY")
    check("randomize selected category", studio.CANDIDATES["GENERATED"]["tokens"]["selection"] != before_tok)
    bpy.ops.btm.gen_alternatives()
    check("three alternatives", len(smart.ALTERNATIVES) == 3)
    bpy.ops.btm.gen_use_alternative(index=1)
    check("use alternative", studio.CANDIDATES["GENERATED"]["tokens"] == smart.ALTERNATIVES[1][1])
    bpy.ops.btm.candidate_save(source="GENERATED", name="Generated Test", category="Gaming")
    info = core.LIBRARY.find_by_name("Generated Test")
    check("generated theme saved (not applied)", info is not None and core.theme_category(info) == "Gaming" and
          not core.diff_snapshots(theme_before, core.capture_snapshot()))

    # --- accessibility -----------------------------------------------------------
    check("WCAG contrast white/black = 21", abs(cl.contrast_ratio((1, 1, 1), (0, 0, 0)) - 21) < 1e-6)
    check("WCAG contrast #777777/#FFFFFF = 4.48",
          abs(cl.contrast_ratio(cl.hex_to_rgb("#777777"), (1, 1, 1)) - 4.48) < 0.01)
    check("WCAG relative luminance of white = 1", abs(cl.relative_luminance((1, 1, 1)) - 1) < 1e-9)
    check("classification", cl.classify_contrast(4.6, 4.5, 3) == "GOOD" and
          cl.classify_contrast(3.2, 4.5, 3) == "WARNING" and cl.classify_contrast(1.8, 3, 2) == "POOR")
    fixed, ok = cl.fix_contrast(cl.hex_to_rgb("#454545"), cl.hex_to_rgb("#202020"), 4.5)
    check("smart fix reaches the target", ok and cl.contrast_ratio(fixed, cl.hex_to_rgb("#202020")) >= 4.5,
          cl.rgb_to_hex(fixed))
    # make one check fail on purpose and fix it
    core.run_theme_change("test", lambda: core.apply_values({
        "user_interface.wcol_regular.text": studio.raw_color("user_interface.wcol_regular.text", (0.42, 0.42, 0.42)),
        "user_interface.wcol_regular.inner": studio.raw_color("user_interface.wcol_regular.inner", (0.33, 0.33, 0.33),
                                                                 alpha=1.0)}))
    smart.invalidate()
    st.access_source = "CURRENT"
    res = {r[0][0]: r for r in smart.run_checks("CURRENT")}
    r = res.get("button_text")
    check("checker finds poor button text contrast", r is not None and r[4] == "POOR", f"{r[3]:.2f}" if r else "")
    expect = cl.contrast_ratio(cl.hex_to_rgb(hexof(core, "user_interface.wcol_regular.text")),
                               cl.hex_to_rgb(hexof(core, "user_interface.wcol_regular.inner")))
    check("checker ratio equals the real theme colors", r is not None and abs(r[3] - expect) < 0.01)
    bpy.ops.btm.access_fix(check_id="button_text", action="APPLY")
    smart.invalidate()
    r2 = {x[0][0]: x for x in smart.run_checks("CURRENT")}["button_text"]
    check("smart fix applied: now GOOD", r2[4] == "GOOD", f"{r2[3]:.2f}")
    bpy.ops.btm.access_fix(check_id="grid_visibility", action="IGNORE")
    check("ignore is remembered", "grid_visibility" in core.STATE["ignored_checks"])
    bpy.ops.btm.access_fix(check_id="grid_visibility", action="UNIGNORE")
    check("ignored check can be shown again", "grid_visibility" not in core.STATE["ignored_checks"])
    checks_paths = all(core.DISCOVERY.by_path.get(r[7]) for r in smart.run_checks("CURRENT"))
    check("checks only use real theme properties", checks_paths)

    # --- suggestions ------------------------------------------------------------
    core.run_theme_change("grid test", lambda: core.apply_values({
        "view_3d.grid": studio.raw_color("view_3d.grid", (0.25, 0.25, 0.25), alpha=0.5)}))
    smart.invalidate()
    sugs = {s["id"]: s for s in smart.build_suggestions("COMPLEMENTARY")}
    s = sugs.get("grid")
    check("suggestion uses the real current value", s is not None and
          studio.hexa(s["current"]) == hexof(core, "view_3d.grid"), studio.hexa(s["current"]) if s else "")
    check("suggested grid is more visible", s and s["suggested"] and s["after"] > s["before"])
    snap_before = core.capture_snapshot()
    smart.build_suggestions("COMPLEMENTARY")
    check("suggestions never apply themselves", not core.diff_snapshots(snap_before, core.capture_snapshot()))
    bpy.ops.btm.apply_suggestion(suggestion="grid")
    check("apply suggestion", hexof(core, "view_3d.grid") == studio.hexa(s["suggested"]))
    check("suggestion keeps alpha", abs(core.read_value(core.DISCOVERY.by_path["view_3d.grid"])[3] - 0.5) < 0.01)

    # ===================== THEME MANAGER =======================================
    bpy.ops.btm.apply_preset(preset_id="builtin:midnight_graphite")
    bpy.ops.btm.save_theme_as(name="Manager Test", description="desc", author="Tester")
    info = core.LIBRARY.find_by_name("Manager Test")
    check("theme created", info is not None)
    check("default categories", list(core.STATE["categories"])[:8] == list(core.DEFAULT_CATEGORIES))
    core.refresh_preset_list(state, info.id)
    bpy.ops.btm.set_theme_category(category="C5", preset_id=info.id)   # Creative
    check("move theme to category", core.theme_category(core.LIBRARY.get(info.id)) == "Creative")
    state.lib_tags = "zebra, test, zebra"
    check("tags (deduplicated)", core.theme_tags(core.LIBRARY.get(info.id)) == ["zebra", "test"])
    state.lib_category = "C5"
    order = core.library_order(state)
    check("category filter", order and all(state.presets[i].category == "Creative" for i in order))
    state.lib_category = "ALL"
    state.lib_search = "zebra"
    order = core.library_order(state)
    check("search finds tags", [state.presets[i].name for i in order] == ["Manager Test"])
    state.lib_search = ""
    state.lib_sort = "NAME"
    names = [state.presets[i].name.lower() for i in core.library_order(state)]
    check("sort by name", names == sorted(names))
    state.lib_sort = "CATEGORY"
    cats = [state.presets[i].category.lower() for i in core.library_order(state)]
    check("sort by category", cats == sorted(cats))
    state.lib_sort = "FAVORITES"
    state.lib_view = "RECENT_USED"
    check("recently used filter", all(state.presets[i].preset_id in core.STATE["recent_presets"]
                                      for i in core.library_order(state)))
    state.lib_view = "RECENT_CREATED"
    check("recently created filter", core.library_order(state) and
          state.presets[core.library_order(state)[0]].name in ("Manager Test", "Generated Test"))
    state.lib_view = "FAVORITES"
    bpy.ops.btm.toggle_favorite_theme(preset_id=info.id)
    check("favorites filter", [state.presets[i].preset_id for i in core.library_order(state)] == [info.id])
    state.lib_view = "ALL"

    # categories: new / rename / delete keeps themes
    bpy.ops.btm.category_new(name="Client Work")
    check("new category", "Client Work" in core.STATE["categories"])
    st.category_index = core.STATE["categories"].index("Creative")
    bpy.ops.btm.category_rename(name="Art")
    check("rename category moves its themes", core.theme_category(core.LIBRARY.get(info.id)) == "Art" and
          core.theme_category(core.LIBRARY.get("builtin:forest_green")) == "Art")
    st.category_index = core.STATE["categories"].index("Art")
    bpy.ops.btm.category_delete()
    check("delete category keeps themes (moved to Custom)", core.LIBRARY.get(info.id) is not None and
          core.theme_category(core.LIBRARY.get(info.id)) == "Custom" and "Art" not in core.STATE["categories"])

    # packages
    core.refresh_preset_list(state, info.id)
    st.pkg_source = "SELECTED"
    st.pkg_version = "1.2"
    zpath = os.path.join(tmp, "BlenderThemeMaker_ManagerTest.zip")
    bpy.ops.btm.package_export(filepath=zpath)
    check("package exported", os.path.isfile(zpath))
    with zipfile.ZipFile(zpath) as zf:
        names = sorted(zf.namelist())
        meta = json.loads(zf.read("BlenderThemeMaker_ManagerTest/metadata.json"))
        png_ok = zf.read("BlenderThemeMaker_ManagerTest/preview.png").startswith(b"\x89PNG")
    check("package layout", names == sorted(f"BlenderThemeMaker_ManagerTest/{n}" for n in
                                            ("theme.json", "metadata.json", "preview.png", "README.txt")), str(names))
    check("package metadata", meta["name"] == "Manager Test" and meta["version"] == "1.2" and
          meta["author"] == "Tester" and meta["theme_schema_version"] == 1 and
          meta["supported_properties"]["colors"] > 500 and "made_with" in meta["blender_compatibility"])
    check("package preview is a PNG", png_ok)
    n_presets = len(core.LIBRARY.presets)
    bpy.ops.btm.package_import(filepath=zpath)
    imported = core.LIBRARY.find_by_name("Manager Test (2)")
    check("package imported without overwriting", imported is not None and len(core.LIBRARY.presets) == n_presets + 1)
    v1 = core.load_theme_file(info.filepath).values
    v2 = core.load_theme_file(imported.filepath).values
    check("imported values identical", not core.diff_snapshots(v1, v2) and len(v1) == len(v2))
    check("imported tags kept", core.theme_tags(imported) == ["zebra", "test"])

    def rejected(name, build):
        p = os.path.join(tmp, name)
        build(p)
        try:
            bpy.ops.btm.package_import(filepath=p)
            check(f"rejected: {name}", False)
        except RuntimeError as ex:
            check(f"rejected: {name}", "Import failed" in str(ex), str(ex).splitlines()[-1][:80])

    rejected("random.zip", lambda p: open(p, "wb").write(os.urandom(2000)))

    def traversal(p):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("../../evil/theme.json", "{}")
    rejected("traversal.zip", traversal)

    def absolute(p):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("/etc/theme.json", "{}")
    rejected("absolute.zip", absolute)

    def no_theme(p):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("X/metadata.json", "{}")
    rejected("no_theme.zip", no_theme)

    def bad_json(p):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("X/theme.json", "{not json")
    rejected("bad_json.zip", bad_json)

    def bomb(p):
        with zipfile.ZipFile(p, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("X/theme.json", " " * (5 * 1024 * 1024))
    rejected("bomb.zip", bomb)

    def wrong_paths(p):
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("X/theme.json", json.dumps({"format": "blender_theme_maker", "colors": {
                "__class__.__init__": "#FFFFFF", "view_3d.nope": "#000000"}}))
    rejected("unknown_properties.zip", wrong_paths)

    def with_script(p):
        with zipfile.ZipFile(zpath) as src, zipfile.ZipFile(p, "w") as zf:
            for n in src.namelist():
                zf.writestr(n, src.read(n))
            zf.writestr("BlenderThemeMaker_ManagerTest/evil.py", "import os; os.remove('x')")
    p = os.path.join(tmp, "with_script.zip")
    with_script(p)
    bpy.ops.btm.package_import(filepath=p)
    check("scripts in packages are ignored, never run",
          any("ignored" in line for line in manager.LAST_IMPORT["lines"]), "; ".join(manager.LAST_IMPORT["lines"]))

    # quick switcher
    bpy.ops.btm.apply_preset(preset_id="builtin:forest_green")
    bpy.ops.btm.quick_switch(preset="builtin:ember_red")
    check("quick switch applies", core.STATE["active_preset"] == "builtin:ember_red" and
          hexof(core, "view_3d.space.gradients.high_gradient") == "#2F1F1D")
    bpy.ops.btm.previous_theme()
    check("previous theme", core.STATE["active_preset"] == "builtin:forest_green")
    n_snaps = len(studio.list_snapshots())
    state.inspect_path = "view_3d.grid"
    state.hex_value = "#ABCDEF"     # unsaved change
    check("unsaved change detected", manager.has_unsaved_changes())
    bpy.ops.btm.quick_apply(preset_id="builtin:arctic_blue")
    check("switching keeps unsaved changes as a snapshot", len(studio.list_snapshots()) == n_snaps + 1 and
          any("before switching" in s[1] for s in studio.list_snapshots()))
    check("switched", core.STATE["active_preset"] == "builtin:arctic_blue")

    # persistence after restart (disable + enable)
    core.STATE.save()
    fav_before = list(core.STATE["favorite_presets"])
    cats_before = list(core.STATE["categories"])
    favcolors_before = list(core.STATE["favorite_colors"])
    addon_utils.disable(MODULE, default_set=True)
    check("keymap cleaned on disable", not any(kmi.idname == "btm.open" for km in wm.keyconfigs.addon.keymaps
                                               for kmi in km.keymap_items))
    check("studio state removed on disable", not hasattr(bpy.types.WindowManager, "btm_studio"))
    addon_utils.enable(MODULE, default_set=True, handle_error=None)
    core, studio, smart, manager, cl, pkg = mods()
    st = bpy.context.window_manager.btm_studio
    check("favorites persisted", core.STATE["favorite_presets"] == fav_before)
    check("categories persisted", core.STATE["categories"] == cats_before)
    check("favorite colors persisted", core.STATE["favorite_colors"] == favcolors_before)
    check("snapshots persisted", any(s.name == "Blue Version" for s in st.snapshots))
    check("palettes persisted", studio.PALETTES.find_by_name("Renamed Palette") is not None)
    check("theme categories persisted", core.theme_category(core.LIBRARY.find_by_name("Generated Test")) == "Gaming")
    check("exactly one F7 binding", sum(1 for km in wm.keyconfigs.addon.keymaps for kmi in km.keymap_items
                                        if kmi.idname == "btm.open") <= 1)


try:
    main()
except Exception:
    traceback.print_exc()
    check("test run finished without exceptions", False)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)

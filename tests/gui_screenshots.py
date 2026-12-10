"""GUI smoke test: run Blender WITH a window (not -b), in a throwaway profile:

    set BLENDER_USER_RESOURCES=<empty folder>   (extension installed there first)
    blender --factory-startup --python tests/gui_screenshots.py -- <output_dir>

Opens the Theme Maker sidebar tab, cycles through all pages, applies a theme,
opens the F7 popup and writes screenshots, then quits. Any drawing error is
printed with the prefix 'GUI-ERROR'.
"""

import os
import sys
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
OUT = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else os.path.join(os.getcwd(), "shots")
os.makedirs(OUT, exist_ok=True)

steps = []


def view3d():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                return window, area
    return None, None


def shot(name):
    window, area = view3d()
    path = os.path.join(OUT, name + ".png")
    with bpy.context.temp_override(window=window):
        bpy.ops.screen.screenshot(filepath=path)
    print("GUI-SHOT", path)


def setup():
    addon_utils.enable(MODULE, default_set=True)
    # Safety: never write the preferences of the machine running the test.
    bpy.context.preferences.use_preferences_save = False
    btm = sys.modules[MODULE + ".blender_theme_maker"]
    btm.addon_prefs().developer_mode = True
    # Test-only: show the sidebar panel in the default 'Item' tab, on top, so
    # it is visible without clicking the tab.
    cls = bpy.types.BTM_PT_sidebar
    bpy.utils.unregister_class(cls)
    cls.bl_category = "Item"
    cls.bl_order = 0
    bpy.utils.register_class(cls)
    if hasattr(bpy.types, "VIEW3D_PT_transform"):
        bpy.utils.unregister_class(bpy.types.VIEW3D_PT_transform)
    window, area = view3d()
    area.spaces.active.show_region_ui = True
    return btm


def run():
    try:
        btm = setup()
    except Exception:
        traceback.print_exc()
        print("GUI-ERROR setup")
        bpy.ops.wm.quit_blender()
        return None
    state = bpy.context.window_manager.btm
    seq = []
    seq.append(lambda: shot("01_themes_default"))
    seq.append(lambda: bpy.ops.btm.apply_preset(preset_id="builtin:ocean_studio"))
    seq.append(lambda: shot("02_ocean_studio_applied"))
    seq.append(lambda: setattr(state, "tab", "EDITOR"))
    seq.append(lambda: setattr(state, "section", "view_3d"))
    seq.append(lambda: shot("03_editor_view3d"))
    seq.append(lambda: setattr(state, "search", "grid"))
    seq.append(lambda: shot("04_search_grid"))
    seq.append(lambda: setattr(state, "search", ""))
    seq.append(lambda: bpy.ops.btm.inspect(path="view_3d.space.gradients.high_gradient"))
    seq.append(lambda: setattr(state, "hex_value", "#2B1D3A"))
    seq.append(lambda: shot("05_inspector_hex"))
    seq.append(lambda: setattr(state, "tab", "SAFETY"))
    seq.append(lambda: shot("06_restore_page"))
    seq.append(lambda: setattr(state, "tab", "EDITOR"))
    seq.append(lambda: setattr(state, "section", "user_interface"))
    seq.append(lambda: shot("06b_editor_ui"))
    seq.append(lambda: bpy.ops.btm.apply_preset(preset_id="builtin:cyberpunk_neon"))
    seq.append(lambda: setattr(state, "tab", "THEMES"))
    seq.append(lambda: shot("07_cyberpunk"))
    seq.append(open_popup)
    seq.append(lambda: shot("08_f7_popup"))
    seq.append(lambda: bpy.ops.btm.apply_preset(preset_id="builtin:arctic_blue"))
    seq.append(lambda: shot("09_arctic"))
    seq.append(lambda: bpy.ops.btm.apply_preset(preset_id="builtin:solarized_studio"))
    seq.append(lambda: shot("10_solarized"))
    seq.append(lambda: bpy.ops.btm.restore_original())
    seq.append(lambda: shot("11_restored"))
    seq.append(lambda: bpy.ops.wm.quit_blender())
    steps.extend(seq)
    bpy.app.timers.register(tick, first_interval=1.0)
    return None


def open_popup():
    window, area = view3d()
    region = [r for r in area.regions if r.type == "WINDOW"][0]
    with bpy.context.temp_override(window=window, area=area, region=region):
        bpy.ops.btm.open()


def tick():
    if not steps:
        return None
    fn = steps.pop(0)
    try:
        fn()
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                area.tag_redraw()
    except Exception:
        traceback.print_exc()
        print("GUI-ERROR step failed")
    return 0.8


bpy.app.timers.register(run, first_interval=1.5)

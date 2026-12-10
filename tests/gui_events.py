"""Interactive GUI test using Blender's own event simulation (no OS mouse/keyboard).

    set BLENDER_USER_RESOURCES=<throwaway profile with the extension installed>
    blender --factory-startup --enable-event-simulate <file.blend> --python tests/gui_events.py -- <out_dir> [clicks.json]

With --enable-event-simulate Blender ignores real input and only processes
events sent by window.event_simulate(), so the test is reproducible and never
touches the user's mouse or keyboard.

Pass 1 (no clicks file): presses F7, screenshots the popup, presses ESC.
Pass 2 (clicks file): runs a scripted list of clicks / keys / checks.
"""

import json
import os
import sys
import traceback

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

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = args[0] if args else os.path.join(os.getcwd(), "event_shots")
SCRIPT = args[1] if len(args) > 1 else None
os.makedirs(OUT, exist_ok=True)
LOG = []
DRAWS = {"popup": 0, "sidebar": 0}
ERRORS = []
steps = []
btm = None


def log(kind, msg):
    line = f"{kind} {msg}"
    LOG.append(line)
    print("EVT", line)


def window():
    return bpy.context.window_manager.windows[0]


def view3d():
    for area in window().screen.areas:
        if area.type == "VIEW_3D":
            return area
    return None


def to_win(x, y_img):
    """Screenshot (top-left origin) -> window event coords (bottom-left origin)."""
    return int(x), int(window().height - y_img)


def ev(type_, value, **kw):
    window().event_simulate(type=type_, value=value, **kw)


MOUSE = [0, 0]  # last simulated position (window coords)


def move(x, y):
    wx, wy = to_win(x, y)
    MOUSE[:] = [wx, wy]
    ev("MOUSEMOVE", "NOTHING", x=wx, y=wy)


def click(x, y):
    move(x, y)
    wx, wy = to_win(x, y)
    ev("LEFTMOUSE", "PRESS", x=wx, y=wy)
    ev("LEFTMOUSE", "RELEASE", x=wx, y=wy)


def press_release(x, y):
    wx, wy = to_win(x, y)
    ev("LEFTMOUSE", "PRESS", x=wx, y=wy)
    ev("LEFTMOUSE", "RELEASE", x=wx, y=wy)


def key(k, **mods):
    # Key events carry their own cursor position; default (0, 0) would be the
    # status bar, so send them where the simulated mouse is.
    ev(k, "PRESS", x=MOUSE[0], y=MOUSE[1], **mods)
    ev(k, "RELEASE", x=MOUSE[0], y=MOUSE[1], **mods)


def type_text(text):
    for ch in text:
        ev("A", "PRESS", unicode=ch, x=MOUSE[0], y=MOUSE[1])
        ev("A", "RELEASE", x=MOUSE[0], y=MOUSE[1])


def shot(name):
    path = os.path.join(OUT, name + ".png")
    with bpy.context.temp_override(window=window()):
        bpy.ops.screen.screenshot(filepath=path)
    log("SHOT", path)


def theme_hex(path):
    d = btm.DISCOVERY.by_path[path]
    return btm.to_hex(btm.value_to_display(btm.read_value(d), d))


def setup():
    global btm
    addon_utils.enable(MODULE, default_set=True)
    bpy.context.preferences.use_preferences_save = False
    btm = sys.modules[MODULE + ".blender_theme_maker"]
    btm.addon_prefs().developer_mode = True
    original = btm.draw_main

    def counting_draw(layout, context, location):
        DRAWS[location] = DRAWS.get(location, 0) + 1
        try:
            st = context.window_manager.btm
            DRAWS[location + "_page"] = f"{st.area}/{getattr(st, st.area.lower() + '_page')}"
        except Exception:
            pass
        return original(layout, context, location)

    btm.draw_main = counting_draw
    # Record drawing errors (draw_main catches them and shows a message box).
    original_log = btm.log

    def recording_log(message, exc=False):
        if "failed" in message.lower():
            ERRORS.append(message + (" | " + traceback.format_exc() if exc else ""))
        return original_log(message, exc)

    btm.log = recording_log
    # show the sidebar panel without clicking its tab (test-only)
    cls = bpy.types.BTM_PT_sidebar
    bpy.utils.unregister_class(cls)
    cls.bl_category = "Item"
    bpy.utils.register_class(cls)
    if hasattr(bpy.types, "VIEW3D_PT_transform"):
        bpy.utils.unregister_class(bpy.types.VIEW3D_PT_transform)
    view3d().spaces.active.show_region_ui = True
    log("INFO", f"window {window().width}x{window().height}")


def check(name, cond, detail=""):
    log("PASS" if cond else "FAIL", name + (f" [{detail}]" if detail else ""))


def build_pass1():
    steps.append(lambda: move(400, 500))
    steps.append(lambda: shot("p1_00_start"))
    steps.append(lambda: DRAWS.__setitem__("popup", 0))
    steps.append(lambda: key("F7"))
    steps.append(lambda: None)
    steps.append(lambda: check("F7 opens Theme Maker popup", DRAWS["popup"] > 0, f"popup draws={DRAWS['popup']}"))
    steps.append(lambda: shot("p1_01_f7_popup"))
    steps.append(lambda: key("ESC"))
    steps.append(lambda: DRAWS.__setitem__("popup", 0))
    steps.append(lambda: move(420, 520))
    steps.append(lambda: None)
    steps.append(lambda: check("ESC closes popup", DRAWS["popup"] == 0, f"popup draws after ESC={DRAWS['popup']}"))
    steps.append(lambda: shot("p1_02_after_esc"))


def env():
    pkg = MODULE + "."
    return {"btm": btm, "bpy": bpy, "theme_hex": theme_hex, "DRAWS": DRAWS, "ERRORS": ERRORS, "OUT": OUT,
            "studio": sys.modules.get(pkg + "btm_studio"), "smart": sys.modules.get(pkg + "btm_smart"),
            "manager": sys.modules.get(pkg + "btm_manager"), "cl": sys.modules.get(pkg + "btm_color")}


def build_pass2(script_path):
    with open(script_path, encoding="utf-8") as fh:
        actions = json.load(fh)
    for a in actions:
        kind = a[0]
        if kind == "click":
            # hover first (UI buttons activate on hover), press on a later loop
            steps.append(lambda a=a: move(a[1], a[2]))
            steps.append(lambda a=a: press_release(a[1], a[2]))
        elif kind == "move":
            steps.append(lambda a=a: move(a[1], a[2]))
        elif kind == "key":
            steps.append(lambda a=a: key(a[1], **(a[2] if len(a) > 2 else {})))
        elif kind == "type":
            steps.append(lambda a=a: type_text(a[1]))
        elif kind == "shot":
            steps.append(lambda a=a: shot(a[1]))
        elif kind == "wait":
            for _ in range(int(a[1])):
                steps.append(lambda: None)
        elif kind == "py":   # small check expression evaluated with btm/bpy/theme_hex available
            steps.append(lambda a=a: check(a[1], eval(a[2], env()), str(eval(a[3], env())) if len(a) > 3 else ""))
        elif kind == "do":   # python action (setup only, e.g. choose a tab)
            steps.append(lambda a=a: exec(a[1], env()))


def finish():
    for e in ERRORS:
        print("EVT DRAWERROR", e)
    with open(os.path.join(OUT, "log.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(LOG))
    bpy.ops.wm.quit_blender()


def tick():
    if not steps:
        finish()
        return None
    fn = steps.pop(0)
    try:
        fn()
    except Exception:
        traceback.print_exc()
        log("FAIL", "step raised an exception: " + traceback.format_exc().splitlines()[-1])
    return 0.6


def start():
    try:
        setup()
        if SCRIPT:
            build_pass2(SCRIPT)
        else:
            build_pass1()
    except Exception:
        traceback.print_exc()
        log("FAIL", "setup failed")
    bpy.app.timers.register(tick, first_interval=1.0)
    return None


bpy.app.timers.register(start, first_interval=1.5)

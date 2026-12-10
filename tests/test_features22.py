"""Background tests for the 2.2 features: light themes, Blender XML themes and the
Turkish interface translation. Run inside an ISOLATED profile:

    set BLENDER_USER_RESOURCES=<throwaway folder with the extension installed>
    blender -b --factory-startup --python tests/test_features22.py

Exits with code 1 if any check fails.
"""

import os
import sys
import tempfile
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
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail else ""))


def mod(name):
    return sys.modules[f"{MODULE}.{name}"]


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def light_tests(core, studio, smart, cl):
    light_styles = [s for s in cl.STYLE_IDS if cl.style_is_light(s)]
    check("light styles exist", len(light_styles) >= 4, ", ".join(light_styles))
    check("dark style stays dark on AUTO", not cl.style_is_light("PROFESSIONAL_DARK"))
    check("tone LIGHT makes any style light", cl.style_is_light("CYBERPUNK", "LIGHT"))
    check("tone DARK makes a light style dark", not cl.style_is_light("PAPER", "DARK"))
    failures = []
    for style in cl.STYLE_IDS:
        for tone in ("AUTO", "LIGHT", "DARK"):
            base, accent, _h = cl.style_defaults(style)
            tokens = cl.generate_tokens(style, base, accent, tone=tone, seed=5)
            light = cl.relative_luminance(tokens["background"]) > 0.18
            if light != cl.style_is_light(style, tone):
                failures.append(f"{style}/{tone}: tone")
                continue
            values = studio.theme_from_tokens(tokens)
            studio.CANDIDATES["GENERATED"] = {"tokens": tokens, "values": values, "name": style,
                                              "description": "", "category": "Light"}
            studio._VALUES_CACHE.pop("GENERATED", None)
            smart._ACCESS_CACHE.clear()
            bad = [r[0][1] for r in smart.run_checks("GENERATED") if r[4] == "POOR"]
            if bad:
                failures.append(f"{style}/{tone}: {bad}")
    check("every style x tone passes the contrast checks", not failures, "; ".join(failures[:4]))
    tokens = cl.generate_tokens("PAPER", *cl.style_defaults("PAPER")[:2], seed=1)
    check("light theme has dark text",
          cl.relative_luminance(tokens["text"]) < cl.relative_luminance(tokens["background"]))
    check("generation is deterministic",
          cl.generate_tokens("PAPER", *cl.style_defaults("PAPER")[:2], seed=1) == tokens)


def xml_tests(core, xmllib, tmp):
    # export -> import round trip
    bpy.ops.btm.quick_apply(preset_id="builtin:ocean_studio")
    xml_path = os.path.join(tmp, "Round Trip.xml")
    core.export_theme_xml(bpy.context, xml_path)
    check("XML export wrote a file", os.path.getsize(xml_path) > 1000)
    with open(xml_path, encoding="utf-8") as fh:
        text = fh.read()
    check("XML export uses Blender's format", text.lstrip().startswith("<bpy>") and "<Theme" in text)
    before = core.capture_snapshot()
    pt = core.load_theme_xml(xml_path)
    check("XML import name from filename", pt.name == "Round Trip", pt.name)
    diffs = [p for p, v in pt.values.items() if p in before and not core.values_equal(before[p], v)]
    check("XML round trip keeps every value", not diffs, ", ".join(diffs[:5]))
    check("XML round trip has no unknown values", not pt.unknown, ", ".join(pt.unknown[:5]))

    # Blender's own presets
    presets = []
    for folder in bpy.utils.preset_paths("interface_theme"):
        presets += [os.path.join(folder, f) for f in os.listdir(folder) if f.lower().endswith(".xml")]
    check("Blender ships XML theme presets", presets, str(len(presets)))
    errors = []
    for path in presets:
        try:
            p = core.load_theme_xml(path)
            if len(p.values) < 100:
                errors.append(f"{os.path.basename(path)}: {len(p.values)} values")
        except Exception as ex:
            errors.append(f"{os.path.basename(path)}: {ex}")
    check("every Blender preset imports", not errors, "; ".join(errors[:3]))

    # empty theme = factory theme
    empty = os.path.join(tmp, "empty.xml")
    write(empty, "<bpy>\n  <Theme>\n  </Theme>\n</bpy>\n")
    pt = core.load_theme_xml(empty)
    factory = core.factory_reference()
    check("empty XML theme gives the factory theme",
          pt.values and all(core.values_equal(factory[p], v) for p, v in pt.values.items() if p in factory))

    # import through the operator (applies, one undo step)
    res = bpy.ops.btm.import_theme(filepath=xml_path)
    check("import operator accepts XML", res == {"FINISHED"}, str(res))

    # malicious / broken files are rejected without crashing
    cases = {
        "doctype.xml": '<?xml version="1.0"?><!DOCTYPE bpy [<!ENTITY x "y">]><bpy><Theme/></bpy>',
        "entity.xml": '<bpy><!ENTITY a "b"><Theme/></bpy>',
        "notbpy.xml": "<html><Theme/></html>",
        "notheme.xml": "<bpy><Other/></bpy>",
        "broken.xml": "<bpy><Theme>",
        "deep.xml": "<bpy><Theme>" + "<a>" * 40 + "</a>" * 40 + "</Theme></bpy>",
        "binary.xml": "\x00\x01\x02 not xml",
    }
    for name, content in cases.items():
        path = os.path.join(tmp, name)
        write(path, content)
        try:
            core.load_theme_xml(path)
            ok = False
        except core.ThemeMakerError:
            ok = True
        except Exception as ex:  # any other exception is a bug
            ok = False
            print("   unexpected", type(ex).__name__, ex)
        check(f"rejects {name}", ok)
    big = os.path.join(tmp, "big.xml")
    with open(big, "wb") as fh:
        fh.write(b"<bpy><Theme>" + b" " * (xmllib.MAX_XML_BYTES + 10) + b"</Theme></bpy>")
    try:
        core.load_theme_xml(big)
        ok = False
    except core.ThemeMakerError:
        ok = True
    check("rejects oversized XML", ok)

    # value injection is not possible: odd attribute values are skipped
    weird = os.path.join(tmp, "weird.xml")
    write(weird, '<bpy><Theme><view_3d><ThemeView3D grid="__import__(\'os\')" wire="#ff0000">'
                 "</ThemeView3D></view_3d></Theme></bpy>")
    pt = core.load_theme_xml(weird)
    check("invalid attribute value skipped, valid one kept",
          "view_3d.wire" in pt.values and any("view_3d.grid" in str(i) for i in pt.invalid))


def i18n_tests(core):
    i18n = mod("btm_i18n")
    tables = i18n.translations_dict()
    check("Turkish table registered", "tr_TR" in tables and len(tables["tr_TR"]) > 900,
          str(len(tables.get("tr_TR", {}))))
    view = bpy.context.preferences.view
    old = (view.language, view.use_translate_interface, view.use_translate_tooltips)
    try:
        view.language = "en_US"
        check("English by default", core.tr("Design Studio") == "Design Studio")
        try:
            view.language = "tr_TR"
        except TypeError:
            check("Turkish language available in this Blender", False)
            return
        view.use_translate_interface = True
        view.use_translate_tooltips = True
        check("Turkish when Blender is Turkish", core.tr("Design Studio") == "Tasarım Stüdyosu",
              core.tr("Design Studio"))
        check("operator label translated",
              bpy.app.translations.pgettext_iface("Export Blender XML", "Operator") != "Export Blender XML")
        view.use_translate_interface = False
        check("translation off keeps English", core.tr("Design Studio") == "Design Studio")
    finally:
        view.language, view.use_translate_interface, view.use_translate_tooltips = old
    addon_utils.disable(MODULE, default_set=True)
    view.language = "tr_TR"
    view.use_translate_interface = True
    check("translations removed on disable",
          bpy.app.translations.pgettext_iface("Design Studio") == "Design Studio")
    view.language, view.use_translate_interface, view.use_translate_tooltips = old
    addon_utils.enable(MODULE, default_set=True, handle_error=None)


def main():
    addon_utils.enable(MODULE, default_set=True, handle_error=None)
    bpy.context.preferences.use_preferences_save = False
    core, studio, smart, cl = (mod("blender_theme_maker"), mod("btm_studio"), mod("btm_smart"), mod("btm_color"))
    xmllib = mod("btm_xml")
    core.ensure_discovery()
    tmp = tempfile.mkdtemp(prefix="btm_v22_test_")
    check("export menu registered", hasattr(bpy.types, "BTM_MT_export"))
    check("XML writer available", core._rna_xml_module() is not None)
    light_tests(core, studio, smart, cl)
    xml_tests(core, xmllib, tmp)
    i18n_tests(core)


try:
    main()
except Exception:
    traceback.print_exc()
    check("test run finished without exceptions", False)

failed = [r for r in results if not r[1]]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)

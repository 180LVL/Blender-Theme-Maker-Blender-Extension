"""Regenerate the built-in preset JSON files from the palettes in the add-on.

Run with Blender in background mode, factory settings (so the reference is
Blender's real default theme):

    blender -b --factory-startup --python tools/build_presets.py

The files are written to ../presets/.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import bpy  # noqa: E402
import blender_theme_maker as btm  # noqa: E402

btm.DISCOVERY.build()
reference = btm.capture_snapshot()  # --factory-startup => factory theme
out_dir = os.path.join(ROOT, "presets")
os.makedirs(out_dir, exist_ok=True)

for key in btm.BUILTIN_ORDER:
    pal = btm.BUILTIN_PALETTES[key]
    clean = btm.validate_palette(pal)
    values = btm.generate_theme_from_palette(clean, reference)
    doc = btm.build_theme_document(values, pal["name"], pal["description"], btm.ADDON_NAME,
                                   created="2026-12-05T00:00:00", palette=clean)
    path = os.path.join(out_dir, key + ".json")
    btm.write_json_atomic(path, doc)
    print(f"wrote {path}: {len(doc['colors'])} colors, {len(doc['settings'])} settings")

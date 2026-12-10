# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Package entry point for Blender's extension system.

The core add-on lives in ``blender_theme_maker.py``; the studio pages in
``btm_studio.py`` and pure Python helpers in ``btm_color.py`` and
``btm_package.py`` / ``btm_xml.py`` (translations in ``btm_i18n.py``). This file forwards register()/unregister() and supports
reloading (F3 > Reload Scripts).
"""

if "blender_theme_maker" in locals():
    import importlib
    btm_color = importlib.reload(btm_color)  # noqa: F821
    btm_package = importlib.reload(btm_package)  # noqa: F821
    btm_xml = importlib.reload(btm_xml)  # noqa: F821
    btm_i18n = importlib.reload(btm_i18n)  # noqa: F821
    blender_theme_maker = importlib.reload(blender_theme_maker)  # noqa: F821
    btm_studio = importlib.reload(btm_studio)  # noqa: F821
    btm_smart = importlib.reload(btm_smart)  # noqa: F821
    btm_manager = importlib.reload(btm_manager)  # noqa: F821
else:
    from . import btm_color, btm_package, btm_xml, btm_i18n
    from . import blender_theme_maker
    from . import btm_studio, btm_smart, btm_manager

bl_info = blender_theme_maker.bl_info


def register():
    blender_theme_maker.register()


def unregister():
    blender_theme_maker.unregister()

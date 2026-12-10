<div align="center">

# 🎨 Blender Theme Maker

**Design, live-preview, save and share Blender themes - right inside Blender.**

[![Blender](https://img.shields.io/badge/Blender-4.5%20LTS%20%E2%86%92%205.3-E87D0D?logo=blender&logoColor=white)](#-compatibility)
[![Version](https://img.shields.io/badge/version-2.2.0-2EA44F)](https://github.com/180LVL/Blender-Theme-Maker/releases/latest)
[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python](https://img.shields.io/badge/python-bpy%20only-3776AB?logo=python&logoColor=white)](#-for-developers)
[![No dependencies](https://img.shields.io/badge/dependencies-none-success)](#-for-developers)
[![Languages](https://img.shields.io/badge/UI-English%20%7C%20T%C3%BCrk%C3%A7e-informational)](#-interface-language)

**English** · **[Türkçe](README.tr.md)** · **[⬇ Download](https://github.com/180LVL/Blender-Theme-Maker/releases/latest)** · **[📖 User Guide](docs/USER_GUIDE.md)**

<img src="docs/images/screenshots/manager_library.png" alt="Theme Maker window (F7) - Library" width="780">

<sub>The Theme Maker window: press <b>F7</b> in the 3D Viewport</sub>

</div>

Blender Theme Maker is a full theme studio for Blender. It edits Blender's **real** theme, so every color you
change shows up in the interface immediately - no mock-ups, no guessing. Build a palette, generate a theme from
an image, check contrast for readability, and share your themes as files or packages.

---

### 📸 Screenshots

<table>
<tr>
<td width="50%"><img src="docs/images/screenshots/design_palette.png" alt="Palette"><br><b>Palette</b> · 10-color palette, harmony rules, live mapping</td>
<td width="50%"><img src="docs/images/screenshots/smart_image.png" alt="Image → Theme"><br><b>Image → Theme</b> · build a theme from any picture</td>
</tr>
<tr>
<td><img src="docs/images/screenshots/smart_generator.png" alt="Generator"><br><b>Generator</b> · 16 styles, dark / light tone, seed</td>
<td><img src="docs/images/screenshots/smart_access.png" alt="Contrast"><br><b>Contrast</b> · WCAG checks with one-click Fix</td>
</tr>
<tr>
<td><img src="docs/images/screenshots/design_editor.png" alt="Colors"><br><b>Colors</b> · every theme color and value, searchable</td>
<td><img src="docs/images/screenshots/design_preview.png" alt="Preview Studio"><br><b>Preview Studio</b> · sample components in any theme</td>
</tr>
</table>

### ✨ Features

| | |
|---|---|
| 🎨 **Design Studio** | 10-color palette system, color harmony rules, live palette-to-theme mapping, HEX / RGB / RGBA editing, Preview Studio, A/B theme comparison, undo/redo timeline and snapshots |
| 🧠 **Smart Designer** | **Image → Theme** (PNG, JPG, EXR, ...), theme generator with **16 styles** (12 dark, 4 light) and a reproducible seed, **WCAG contrast checker** with one-click Smart Fix, color suggestions |
| 🗂 **Theme Manager** | Library with categories, tags, favorites and search, Quick Switch, `.zip` theme packages, restore points and automatic backups |
| ☀️ **Light themes** *(new in 2.2)* | Professional Light, Minimal Light, Paper, Soft Pastel, plus a **Tone** option that turns any style dark or light |
| 📄 **Blender XML themes** *(new in 2.2)* | Import Blender's own `.xml` theme presets and export your theme as `.xml` for *Preferences > Themes* |
| 🌍 **Turkish interface** *(new in 2.2)* | Shown automatically when Blender's language is Turkish; English otherwise |

**Safe by design:** every imported file is validated (size limits, structure, value types), packages are checked
for unsafe paths and zip bombs, XML is parsed with strict limits, and **nothing inside a theme file is ever
executed**. No internet access, no telemetry, no third-party packages.

### ⬇ Installation

1. Download **`blender_theme_maker-2.2.0.zip`** from the [latest release](https://github.com/180LVL/Blender-Theme-Maker/releases/latest).
2. In Blender open **Edit > Preferences > Get Extensions**.
3. Click the **⌄** menu (top right) > **Install from Disk...** and pick the ZIP (or drag the ZIP onto Blender).
4. Done - the add-on is enabled automatically.

### 🚀 Quick start

- Press **F7** with the mouse over the 3D Viewport to open the Theme Maker window,
  or use the **Theme Maker** tab in the 3D Viewport sidebar (**N**).
- Pick a page on the left: *Palette*, *Image*, *Generator*, *Library*, ...
- Edits are live and undoable. When you like the result, click **Save Theme**; click **Save Preferences** to
  make Blender start with it.

### ✅ Compatibility

| Blender | Status |
|---|---|
| 5.3 | ✅ Tested (5.3.1) |
| 5.2 LTS | ✅ Tested (5.2.5) |
| 5.1 | ✅ Tested (5.1.2) |
| 4.5 LTS | ✅ Tested (4.5.17) |
| older than 4.5 | ❌ Not supported |

Every release is checked with 300 automated tests per Blender version plus GUI tests driven by Blender's own
event simulation. Theme properties are discovered at runtime, so each version shows exactly the colors it has.

### 🌍 Interface language

The add-on uses Blender's translation system. It is in English by default and switches to **Turkish** when
*Edit > Preferences > Interface > Translation* is set to Türkçe.

### 📖 Documentation

The **[User Guide](docs/USER_GUIDE.md)** covers every page in detail: palettes and mapping, the theme file
format, packages, restore and backups, keyboard shortcut, file locations and troubleshooting.
See **[CHANGELOG.md](CHANGELOG.md)** for the version history.

### 🛠 For developers

Pure Python on top of `bpy`; the color science, package and XML modules have no Blender dependency.
Tests always run in a throwaway Blender profile and never touch your own configuration:

```bash
bash tests/run_tests.sh "/path/to/blender"
```

Build the extension ZIP:

```bash
blender --factory-startup --command extension build --source-dir . --output-dir dist
```

### 🤝 Contributing

Bug reports and ideas are welcome in [Issues](https://github.com/180LVL/Blender-Theme-Maker/issues).
Pull requests are welcome too - please run the test suite first.

### 📜 License

Copyright © 2026 180LVL. Licensed under [GPL-3.0-or-later](LICENSE), like Blender itself. Blender Theme Maker is an independent add-on and is **not**
made, endorsed or supported by the Blender Foundation. "Blender" is a trademark of the Blender Foundation.

---

<div align="center">
<sub>Made by <a href="https://github.com/180LVL">180LVL</a></sub>
</div>

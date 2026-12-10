# Blender Theme Maker - User Guide

**Design, live-preview, save and share Blender themes.** ([Back to the README](../README.md))

Blender Theme Maker is a theme editor that works on Blender's *real* theme. Every color you pick is written
directly into the active theme (`Preferences > Themes`), so the actual Blender interface changes at once. There
is no fake mock-up and no "Apply" step.

> Blender Theme Maker is an independent add-on. It is **not** made, endorsed or supported by Blender or the
> Blender Foundation. "Blender" is a trademark of the Blender Foundation.

---

## Features

Version 2.0 groups the add-on into three areas. In the **F7 window** every page is listed by name in the
navigation column on the left; in the narrow **sidebar (N)** you pick the area with the three tabs and the
page from the menu below them:

| Area | Pages |
|---|---|
| **Design Studio** | Palette, Colors, Advanced, Preview, Compare, History |
| **Smart Designer** | Image, Generator, Contrast, Suggestions |
| **Theme Manager** | Library, Quick Switch, Packages, Categories, Restore |

New in 2.2:

- **Light themes**: 4 light generator styles (Professional Light, Minimal Light, Paper, Soft Pastel) and a
  **Tone** option (Style Default / Dark / Light) that turns any style into a dark or a light theme. Light themes
  get dark text and pass the same contrast checks as dark ones.
- **Blender XML themes**: import Blender's own `.xml` theme presets (and themes shared in that format) and
  export the current theme as `.xml`, which Blender's *Preferences > Themes* menu opens directly.
- **Turkish interface**: when Blender's interface language is Turkish, the add-on is shown in Turkish. It stays
  English otherwise.

New in 2.0:

- **Palette system**: 10 design tokens (Primary, Secondary, Accent, Background, Surface, Text, Selection, Grid,
  Highlight, Border). HEX/RGB/RGBA editing, copy/paste, reset, favorites, saved palettes (new, save, rename,
  duplicate, delete, favorite, import/export as JSON so you can reuse them in other projects).
- **Color harmony**: complementary, analogous, triadic, split-complementary, monochromatic, tetradic.
- **Editable palette mapping**: every token shows the real theme properties it writes to; add or remove properties.
- **Preview Studio**: rendered sample components (panel, buttons, menus, list, text field, sidebar, editor,
  viewport selection, palette) in any theme's colors, without touching the real theme.
- **Theme comparison A/B**: side-by-side preview, differences with HEX and ΔE, filtered by category, click a
  color to edit it, apply A or B.
- **History & snapshots**: timeline with old/new values, jump to any step, snapshots that survive restarts.
- **Image → Theme**: extract a palette from PNG/JPG/EXR/... and build a theme from it.
- **Smart generator**: 16 styles (12 dark, 4 light) with brightness/contrast/saturation/harmony/complexity and a reproducible seed.
- **Accessibility checker**: WCAG contrast ratios (GOOD / WARNING / POOR) with Smart Fix (preview, apply, ignore).
- **Suggestions** computed from your theme's actual values; nothing is applied unless you click it.
- **Library**: categories, custom categories, tags, search, filters, sorting, list or card view.
- **Theme packages**: share a theme as a `.zip` with `theme.json`, `metadata.json`, `preview.png`, `README.txt`.
- **Quick Switch**: switch themes from the header in one click, with a safety snapshot of unsaved edits.

Everything from 1.0:

- **Live preview on the real interface.** Viewport background, grid, selection, widgets, panels, every editor.
- **F7 quick access** in the 3D Viewport, plus a permanent **Theme Maker** tab in the Sidebar (N).
- **8 built-in themes**: Midnight Graphite, Ocean Studio, Cyberpunk Neon, Arctic Blue, Ember Red,
  Minimal Monochrome, Forest Green, Solarized Studio.
- **Your own themes**: New, Save, Save As, Rename, Duplicate, Delete, Favorite, Restore.
- **Import / Export** themes as portable JSON files that work on other computers, or as Blender XML themes.
- **Generate a full theme from 4 colors** (background, accent, selection, text).
- **Advanced color editing**: native color picker, HEX (`#1E2430` / `#1E2430FF`), RGB(A) 0-255, RGB(A) 0-1, alpha.
- **Search** across all theme colors (type "grid", "selected", "header" ...), category filter, *Changed only* filter.
- **Quick access**: starred favorite colors, recently changed, frequently used.
- **Safety net**: real undo/redo history, Before/After comparison, restore session-start theme, restore last
  saved theme, reset a color / group / category, timestamped backups, automatic first-run backup.
- **Sizes & values**: line widths, vertex/face-dot size, outline width, roundness, shading and other
  non-color values that the theme exposes.
- **Discovers the theme at runtime** through Blender's RNA system, so it adapts to each Blender version and
  only ever shows properties that really exist and are editable.

What it does *not* do: Blender's theme system has no settings for fonts, custom corner effects, animations
or CSS-like styling of arbitrary UI, so the add-on doesn't pretend to offer them. (Fonts live in
*Preferences > Interface > Text Rendering*.)

---

## Requirements

| Blender            | Status                                                        |
|--------------------|---------------------------------------------------------------|
| 5.3                | Tested (automated + GUI tests, 5.3.1)                         |
| 5.2 LTS            | Tested (automated + GUI tests, 5.2.5)                         |
| 5.1                | Tested (automated + GUI tests, 5.1.2)                         |
| 4.5 LTS            | Tested (automated + GUI tests, 4.5.17)                        |
| older than 4.5     | Not supported                                                 |

Theme properties are discovered at runtime, so each version shows exactly the colors it has. Themes and
XML files made in one version open in the others; values a version doesn't have are skipped and reported.

No internet connection and no third-party Python packages are needed.

---

## Installation

### As an Extension (recommended, Blender 4.2+)

1. Download `blender_theme_maker-2.2.0.zip`.
2. In Blender open **Edit > Preferences > Get Extensions**.
3. Click the **v** menu (top right) > **Install from Disk...** and choose the ZIP.
   *(You can also drag and drop the ZIP onto the Blender window.)*
4. The add-on is enabled automatically. If not, enable **Blender Theme Maker** under *Add-ons*.

### Classic add-on install (single file)

`blender_theme_maker.py` also works on its own as a classic add-on, **with the 1.0 feature set only**: the
editor, library, import/export and restore work, but the Design Studio / Smart Designer / Theme Manager pages
that live in the other modules (`btm_*.py`) show *"This page needs the complete add-on package"*. Install the
ZIP to get everything.

1. **Edit > Preferences > Add-ons**, click **v** > **Install from Disk...**, choose `blender_theme_maker.py`.
2. Tick the checkbox to enable it.

In single-file mode the `presets/` folder is not present. The 8 built-in themes are then generated from the
palettes embedded in the file, the first time you apply one. This takes a moment.

---

## Quick start

1. Hover the mouse over a 3D Viewport and press **F7**. Press **Esc** (or move the mouse away) to close it.
   You can also use the **Theme Maker** tab in the 3D Viewport sidebar (**N**).
2. In **Theme Manager > Library** click any theme. It is applied to the whole interface immediately.
   Or click the theme name in the header (**Quick Switch**) and type to search.
3. Don't like it? **Design Studio > History > Undo**, or **Theme Manager > Restore > Restore Original Theme**.
4. When you are happy, click **Save Preferences** so Blender starts with this theme next time.

### Pages

| Area | Page | What it is for |
|---|---|---|
| Design Studio | **Palette** | 10 tokens, harmony, mapping, saved palettes |
| Design Studio | **Colors** | Edit every theme color by category, search, filters, reset, favorites |
| Design Studio | **Advanced** | One color in detail: HEX, RGB(A) 0-255, RGB(A) 0-1, alpha, reset targets |
| Design Studio | **Preview** | Preview Studio (sample components rendered as images) |
| Design Studio | **Compare** | Theme A vs Theme B |
| Design Studio | **History** | Undo/redo timeline, Before/After, snapshots |
| Smart Designer | **Image** | Image → palette → theme |
| Smart Designer | **Generator** | Style-based theme generator |
| Smart Designer | **Contrast** | Accessibility checker and Smart Fix |
| Smart Designer | **Suggestions** | Suggestions from the current theme |
| Theme Manager | **Library** | Theme collection: categories, tags, search, filters, cards |
| Theme Manager | **Quick Switch** | Favorite and recent themes, previous theme |
| Theme Manager | **Packages** | Export / import `.zip` theme packages |
| Theme Manager | **Categories** | Create, rename, delete categories |
| Theme Manager | **Restore** | Restore, backups, save Blender preferences |

The top bar shows the active theme (click it to switch, the arrow goes back to the previous one) and
only what needs your attention: **Modified** (unsaved theme edits) and **Prefs not saved**. Secondary options
on each page sit in collapsible sections (click the arrow) so the window fits on the screen.

---

## Changing colors

- **Colors** page: pick a **Category** (3D Viewport, User Interface, Properties Editor, Outliner, Node Editors,
  Image & UV Editor, Dope Sheet & Timeline, Graph Editor, Video Sequencer, Text Editor ...). Open a group and
  click a color swatch. Blender's own color picker opens, and the interface updates as you drag.
- Notes on how Blender groups editors: **Shader Editor, Geometry Nodes and Compositor** share the *Node
  Editors* theme, the **UV Editor** uses the *Image Editor* theme, and the **Timeline** uses the *Dope Sheet*
  theme.
- The **X/Y/Z axis** and **gizmo** colors are stored in *User Interface*. They are also listed under
  *3D Viewport > Axes & Gizmos* for convenience.
- Row icons: **star** = favorite, **eyedropper** = open in Advanced page, **circular arrow** = reset to the
  value at session start. A dot before the name means the value differs from the session start.
- **Search**: type words in the search field, e.g. `grid`, `vertex select`, `header text`.
- **Changed Only** (dot button next to the filter) shows only what you changed.

### HEX codes

On the **Advanced** page, type a code into **HEX** and press Enter: `#1E2430`, `1E2430`, `#1E2430CC`
(with alpha) or short forms like `#FFF`. Invalid codes are rejected with a message, and the theme is not
changed. **Copy / Paste** buttons use the system clipboard.

Theme colors in Blender are display (sRGB) colors, so a HEX code shows exactly the color you typed. If a
future Blender version adds linear-color theme properties, the add-on converts sRGB to linear automatically.

---

## Creating your own theme

- **New Theme**: *Start From: Current Colors* saves what you see now as a new theme.
  *Start From: Base Colors* generates a complete theme from four colors you pick.
- **Save As**: saves the current colors under a new name. Built-in themes are read-only, so **Save** on a
  built-in theme asks for a new name.
- **Save Theme**: overwrites your active custom theme with the current colors.
- **Rename / Duplicate / Delete / Favorite**: buttons next to the theme list. Deleted themes are moved to a
  `trash` folder, not destroyed.
- **Restore Theme**: discards unsaved edits and re-applies the active theme as saved.

---

## Import & export (sharing themes)

- **Export** (menu) writes the current theme as **Theme Maker JSON** (`.json`, with name, author, description)
  or as a **Blender XML theme** (`.xml`, the format of Blender's own theme presets: put it in
  `scripts/presets/interface_theme` or open it from *Preferences > Themes*).
- **Import** reads a `.json` or `.xml` theme, adds it to your collection and (optionally) applies it.
  Like Blender itself, an XML theme starts from Blender's default theme and the file's values are applied on
  top, so a theme that only lists a few colors looks the same as in Blender. The theme name comes from the
  file name.
- XML files are read with strict limits (8 MB, nesting depth, element and attribute counts); files with a
  DOCTYPE or entities are rejected and every value must be a color code, number, true/false or an option name.
  Nothing in a theme file is ever executed.
- Every file is validated before use: size limit, JSON structure, color codes, value types and ranges.
  Properties that don't exist in the running Blender version are **skipped** and listed in the System Console
  (*Window > Toggle System Console* on Windows), and you get a short summary message.

### File format (schema version 1)

```json
{
  "format": "blender_theme_maker",
  "schema_version": 1,
  "name": "Ocean Studio",
  "description": "Deep sea blues with a teal accent.",
  "author": "Your Name",
  "created": "2026-12-05T10:00:00",
  "modified": "2026-12-05T10:30:00",
  "blender_version": "5.1.2",
  "addon_version": "2.2.0",
  "color_encoding": "sRGB hex (display referred), #RRGGBB or #RRGGBBAA",
  "colors":   { "view_3d.space.gradients.high_gradient": "#1A3346", "view_3d.grid": "#2A4458CC" },
  "settings": { "view_3d.vertex_size": 3, "user_interface.wcol_regular.roundness": 0.2 }
}
```

Keys in `colors` / `settings` are paths below `bpy.context.preferences.themes[0]`.

---

## Design Studio

### Palette

A palette is 10 **design tokens**. Click a token to edit it: color picker, HEX (`#E8A33D` / `#E8A33DFF`),
RGBA 0-255 and 0-1, copy/paste through the clipboard, reset to the palette's saved value, star it as a
favorite color. Favorite colors appear below the editor; click one to use it on the active token.

- **Live**: when on, every token edit is written to the mapped theme colors immediately.
- **Apply to Theme** writes the tokens to the mapped properties only. **Generate Full Theme** builds a
  complete theme from the tokens. **Preview** shows it in Preview Studio first.
  **Read From Theme** reads tokens back from the active theme.
- **Color Harmony**: choose a rule and **Apply**. Primary is the base color; Secondary, Accent and Selection
  are filled from the rule. The resulting codes are shown before you apply.
- **Where It Is Used** (mapping): this section lists every real theme property the selected token writes to
  (e.g. *3D Viewport › Active Object*). **Add Theme Color...** opens a searchable list of all color properties
  this Blender version has; **x** removes one; **Default** resets the mapping. The alpha of each property is kept.
- **Saved Palettes**: new / save / rename / duplicate / delete / favorite, export to and import from `.json`.

Palette file format:

```json
{
  "format": "blender_theme_maker_palette",
  "schema_version": 1,
  "name": "My Palette",
  "tokens": { "primary": "#E8A33D", "secondary": "#3D82E8", "accent": "#EEBD74", "background": "#1B1D22",
              "surface": "#24272D", "text": "#E6E6E6", "selection": "#4A7FD6", "grid": "#33363C",
              "highlight": "#FFFFFF", "border": "#101114" }
}
```

### Preview Studio

Choose a source (current theme, session start, working palette, generated theme, image theme, any saved theme
or snapshot) and the page draws sample components with those colors. **The real interface is not changed.**
Options: preview size, labels on/off, HEX codes of the colors each component uses. **Apply** makes the
previewed theme real (undoable).

> Blender add-ons cannot draw real UI widgets with another theme's colors, so the components are rendered
> as images that use the theme's actual property values. They are representative, not pixel-exact.

### Compare (A/B)

Pick Theme A and Theme B. The page shows both previews side by side, the number of differing colors, and a
list of differences per category with both HEX codes and the ΔE (CIE76) distance, with search. Click a row
to open that color in the Advanced editor. **Apply Theme A / Apply Theme B** makes one of them live.

> Blender can only display one theme at a time, so A and B are shown as rendered previews, not as two live UIs.

### History & snapshots

- The timeline lists every change with old → new values; click a step to jump there (undo/redo all the way).
  Saves are marked in the timeline. Picker drags are grouped (debounced) into one step. The maximum number of
  steps is set in the add-on preferences (*Undo Steps*, default 100). **Clear** empties it.
- **Snapshots** are named copies of the whole theme stored on disk (`snapshots/`); they survive restarts.
  Create, restore, delete, or compare one with the current theme.

## Smart Designer

### Image → Theme

**Select Image...** (any format Blender can open: PNG, JPG, EXR, TGA, BMP, TIFF, WebP ...), then **Analyze**.
The image is loaded through Blender, scaled down to at most 96 px, transparent pixels are ignored, float
images are treated as linear and converted to sRGB, and the colors are clustered (weighted k-means, similar
clusters merged). Nothing is applied: you see the extracted colors, can click one to use it as background /
accent / selection, choose dark/light/auto mode, intensity and palette size, then **Generate** and preview.
Apply or save the candidate as a theme or palette only when you want.

### Generator

16 styles: Professional Dark, Minimal Dark, Cyberpunk, Gaming, Cinematic, Ocean, Forest, Arctic, Warm Studio,
Monochrome, High Contrast, Creative Studio, and the light styles Professional Light, Minimal Light, Paper,
Soft Pastel. **Tone** chooses Style Default, Dark or Light: a light tone keeps the style's hues but gives a light
background, dark text and accents dark enough for the contrast checks. Options: base and accent color, brightness, contrast, saturation,
harmony rule, complexity and **seed**: the same settings and seed always give the same theme. Actions:
Generate, Regenerate (new seed), new accent, new background, alternatives. The result is previewed first;
apply or save it explicitly.

### Contrast (accessibility checker)

Checks text/background, buttons, menus, lists, selection and viewport pairs with the WCAG 2 contrast ratio:
4.5:1 for normal text, 3:1 for large text and UI components. Each pair is **GOOD**, **WARNING** or **POOR**.
Grid and panel separation are checked against a design guideline, not WCAG. **Smart Fix** finds the smallest
lightness change that reaches the target: Preview, Apply, or Ignore (ignored checks can be restored).

> Contrast checks are a guide, not a guarantee of accessibility for every user.

### Suggestions

Computed from the theme's real values (e.g. grid too close to background, accent too close to selection,
low text contrast, a harmonious palette). Each suggestion shows the colors and is applied only when you click it.

## Theme Manager

### Library, categories & tags

- Categories: Professional, Dark, Light, Gaming, Minimal, Creative, Cinematic, Custom, plus your own (Categories page:
  create, rename, delete; deleting a category moves its themes to *Custom*, it never deletes themes).
- Tags: free text per theme. Search finds names, descriptions and tags.
- Filters: category, all / favorites / recently used / recently created. Sort favorites first, by name, by date
  modified or by category. List view or **Cards** view (preview, colors, category, dates, actions).

### Theme packages (.zip)

**Export Package** writes `BlenderThemeMaker_<Name>.zip`:

```
BlenderThemeMaker_OceanStudio/
  theme.json      the theme (same format as JSON export)
  metadata.json   name, author, version, description, category, tags, Blender compatibility,
                  supported properties, dates
  preview.png     rendered preview
  README.txt      how to install
```

**Import Package** validates before using anything: ZIP size, number and size of members, compression
ratio, encrypted members, absolute paths, `..` and drive letters (path traversal) are all rejected; unknown
files are ignored; nothing is extracted to disk and nothing is executed. An imported theme never overwrites
an existing one; it gets a new name if needed.

### Quick Switch

Click the theme name in the header (F7 popup and sidebar) to search and switch themes; the arrow button
returns to the previous theme. The Quick Switch page lists favorites and recent themes. If you have unsaved
edits, switching first stores them as a snapshot and tells you so.

---

## Limitations (Blender API)

- Preview Studio and Compare show **rendered images**, not the real widgets: an add-on cannot draw Blender's UI
  with a different theme, and only one theme can be active at a time.
- Image analysis works on a downscaled copy (≤ 96 px). Very small details may not become palette colors.
- Theme changes are not part of Blender's own Ctrl+Z; use the add-on's History.
- Fonts, animations and arbitrary widget styling are not part of Blender's theme system.
- The single-file install has only the 1.0 pages (see *Installation*).

---

## Saving: two different things

| Button                | What it saves                                    | Where                      |
|-----------------------|--------------------------------------------------|----------------------------|
| **Save Theme**        | The theme inside your Theme Maker collection     | Theme Maker's `themes/` folder |
| **Save Preferences**  | Blender's preferences, so Blender starts with the current theme | Blender's `userpref.blend` |

The add-on never writes Blender preferences by itself. If Blender's own *Auto-Save Preferences* option is
on (Preferences > hamburger menu), Blender saves them when it quits, like with any other preference change.

---

## Restore, undo & backups

- **Undo / Redo** (Restore page): every theme change is recorded, including edits made with the color picker.
  Picker drags are grouped into one step. Theme changes are not part of Blender's Ctrl+Z (Blender doesn't
  include preferences in its undo), so use these buttons.
- **Before / After**: temporarily shows the real interface as it was when the session started, then switches
  back to your edits. Editing is paused while BEFORE is shown.
- **Restore Original Theme**: the theme as it was when this Blender session started.
- **Restore Last Saved Theme**: the theme as last saved to Blender preferences.
- **Reset**: per color (to session start, last saved, active theme or Blender default), per group, or per
  category.
- **Backups**: *Backup Now* writes a timestamped file; *Restore Backup* lists them. The first time the add-on
  is enabled it automatically saves `original_theme_before_theme_maker.json`, a permanent copy of your theme
  from before you used Theme Maker.

---

## Interface language

The add-on uses Blender's own translation system. It is English by default; when *Edit > Preferences >
Interface > Translation* is set to **Türkçe (Turkish)** with *Interface* (and optionally *Tooltips*) ticked,
menus, buttons, page names and tooltips of the add-on are shown in Turkish. Theme property names
(e.g. `view_3d.grid`) and a few short messages stay in English. Common words that Blender itself translates
use Blender's translation.

## Keyboard shortcut

- Default: **F7** while the mouse is over a **3D Viewport**.
- Change or disable it in **Preferences > Add-ons > Blender Theme Maker > Keyboard Shortcut**. Click the key
  to choose another one, or untick it to disable.
- The shortcut is registered in Blender's *add-on* keymap. Your own keymap is never modified, and the
  shortcut is removed when the add-on is disabled.
- If another active F7 binding exists in a related keymap, the preferences show a warning.

---

## Where files are stored

| Content     | Location                                                                                   |
|-------------|--------------------------------------------------------------------------------------------|
| Your themes | Extension user folder: `.../extensions/.user/user_default/blender_theme_maker/themes/`     |
| Backups     | `.../blender_theme_maker/backups/`                                                         |
| Trash       | `.../blender_theme_maker/trash/`                                                           |
| Palettes    | `.../blender_theme_maker/palettes/`                                                        |
| Snapshots   | `.../blender_theme_maker/snapshots/`                                                       |

The exact paths are shown in the add-on preferences (**Open Themes Folder** / **Open Backups Folder**).
For classic single-file installs the folder is `<Blender config>/blender_theme_maker/`.

> Blender may delete an extension's user folder when you **uninstall** the extension. **Export** your favorite
> themes first if you plan to uninstall.

---

## Troubleshooting

| Problem | Solution |
|---|---|
| F7 does nothing | The mouse must be over a 3D Viewport. Check that the shortcut is enabled in the add-on preferences. A conflict warning there means another tool also uses F7. Use **Restore F7 Shortcut** if it was removed. |
| Theme is gone after restarting Blender | You didn't **Save Preferences**. Re-apply your theme (it is in your collection) and click **Save Preferences**. |
| "N value(s) not supported ... were skipped" | The theme was made in another Blender version. Everything that exists in your version was applied. Details are in the System Console. |
| "This JSON file is not a Blender Theme Maker theme" | The `.json` file is not a theme in this add-on's format (for example a palette file: import it on the Palette page). Blender's own `.xml` themes can be imported directly. |
| "Permission denied" when saving/exporting | Choose a folder you are allowed to write to. |
| Interface looks wrong after experimenting | Restore page > **Restore Original Theme**, or **Restore Backup** > *Original theme (first run)*. |
| Something else | Enable **Developer Mode** in the add-on preferences to print detailed logs to the System Console. |

---

## Privacy & safety

- No network access, no telemetry, no data leaves your computer.
- Never touches your scene, objects or .blend data. Only `Preferences > Themes` is changed.
- Writes only inside its own user folder, and to files you choose for export.
- Theme files are parsed as data: paths are checked against the properties Blender really has, and nothing
  in a theme file is ever executed.

---

## For developers

```
blender_theme_maker.py   core: theme access, editor, library, history, restore (works standalone)
btm_color.py             pure-Python color science: conversions, WCAG, ΔE, harmony, tokens, generator,
                         image clustering, small raster canvas
btm_package.py           pure-Python .zip package writer/reader (safety checks, PNG encoder)
btm_xml.py               pure-Python reader for Blender XML themes (safety limits)
btm_i18n.py              Turkish interface translation (Blender's translation system)
btm_studio.py            Design Studio: palettes, mapping, Preview Studio, Compare, History, snapshots
btm_smart.py             Smart Designer: image → theme, generator, contrast checker, suggestions
btm_manager.py           Theme Manager: quick switch, packages, categories
__init__.py              extension entry point, forwards to blender_theme_maker.py
blender_manifest.toml    Blender Extensions manifest
presets/*.json           built-in themes (generated by tools/build_presets.py)
tools/build_presets.py   regenerates presets from the embedded palettes
tests/run_tests.sh       builds, installs into a throwaway profile, runs all background suites
tests/test_background.py 1.0 regression checks (110)
tests/test_studio.py     2.0 checks (157): palettes, harmony, mapping, preview, compare, history, snapshots,
                         images, generator, contrast, suggestions, library, packages (incl. malicious ZIPs),
                         categories, quick switch, persistence
tests/test_features22.py 2.2 checks: light themes, XML import/export/round trip, malicious XML, translation
tests/gui_events.py      GUI test driven by Blender's event simulation (every page, popup, screenshots)
tests/gui_f7_popup.json  F7 window script for gui_events.py: opens every page with F7 and checks which
                         page the window really drew
```

Build the extension ZIP:

```
blender --factory-startup --command extension build --source-dir . --output-dir dist
```

Run the tests (they always use a throwaway profile and abort otherwise):

```
bash tests/run_tests.sh "/path/to/blender"
```

---

## License

Blender Theme Maker is free software under the **GNU General Public License v3.0 or later** (see `LICENSE`),
as required for add-ons that use Blender's Python API. You may use it for any purpose, including commercial
work, and you may sell it. Anyone who receives it also receives the GPL rights to the source.
The built-in themes and documentation are distributed under the same license.

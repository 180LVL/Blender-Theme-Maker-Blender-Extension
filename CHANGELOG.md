# Changelog

All notable changes to Blender Theme Maker are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/) and the project uses semantic versioning.

## [2.2.0] - 2026-12-09 - Light themes, Blender XML, Turkish

### Added
- Light themes: generator styles Professional Light, Minimal Light, Paper and Soft Pastel, and a **Tone**
  option (Style Default / Dark / Light) in the generator. Light themes (also from Image → Theme in Light
  mode) get dark text, readable selected-text colors and a grid that stays visible; no style has a failing
  (POOR) contrast check in any tone.
- Blender XML themes: **Import** accepts Blender's own `.xml` theme presets (starting from Blender's default
  theme, like Blender does); **Export** is now a menu with Theme Maker JSON and **Blender XML Theme**.
  XML files are parsed with strict safety limits (size, depth, element/attribute counts, no DOCTYPE/entities).
- Turkish interface translation through Blender's translation system: shown when Blender's interface
  language is Turkish, English otherwise.
- `tests/test_features22.py`: light themes, XML round trip, Blender presets, malicious XML, translation.

### Fixed
- Light palettes from Base Colors / Image → Theme used light text on light backgrounds in a few places.
- History timeline could list a 'Theme Saved' marker after a change made in the same clock tick (seen on
  Windows); entries are now ordered by creation.

- F7 window: the page list now uses a property instead of operator buttons, so an open window reliably
  redraws the chosen page.
- F7 window: the Colors page of large sections (e.g. User Interface, 24 groups) was taller than a 1080p
  screen; closed groups are now listed compactly (two columns in the F7 window).
- `tests/run_tests.sh` now fails when a test script cannot run (`--python-exit-code 1`).

### Tested
- Blender 4.5.17 LTS, 5.1.2, 5.2.5 LTS and 5.3.1: all background suites, the event-simulated GUI test and
  the new F7 window test (`tests/gui_f7_popup.json`: every page opened with F7).

## [2.1.0] - 2026-12-05 - Interface redesign

### Changed
- F7 window: wider two-column layout with a labelled navigation list (all 15 pages by name, grouped by
  area) instead of icon-only tabs; page title and a one-line description above each page.
- Sidebar (N): area tabs plus a labelled page menu; narrower lists hide secondary columns.
- One-line top bar: theme switcher, previous theme, and only the statuses that need attention
  (Modified, Prefs not saved); a clickable banner while Before is shown.
- Pages reorganised around the main task, secondary tools in collapsible sections: Palette (harmony,
  mapping, saved palettes), Preview (display options), Compare (preview, differences), History (timeline,
  snapshots), Image (numbered steps, analysis settings), Generator (fine-tune, variations), Contrast
  (problems first, passed checks folded), Library (selected theme, category & tags).
- Shorter lists so pages fit on a 1080p screen: 10 differences, 8 timeline steps, 6 or 4 theme cards per page.

### Fixed
- Sidebar panel title overlapped its icon.
- A/B source names and RGBA fields were cut off in the narrow sidebar.

## [2.0.0] - 2026-12-05 - Professional Studio Edition

The add-on is reorganised into three areas (Design Studio, Smart Designer, Theme Manager). Everything from
1.0 keeps working; themes, favorites and settings from 1.0 are read as before.

### Added
- **Palette system** with 10 design tokens, HEX/RGB/RGBA editing, copy/paste/reset, favorite colors, saved
  palettes (new, save, rename, duplicate, delete, favorite, import/export JSON).
- **Color harmony**: complementary, analogous, triadic, split-complementary, monochromatic, tetradic.
- **Editable palette-to-theme mapping** listing the real theme properties; searchable "Add Theme Color".
- **Preview Studio**: rendered sample components in any theme's colors, without changing the real theme.
- **Theme comparison A/B**: side-by-side previews, differences with HEX and ΔE, category filter, search,
  open a color in the editor, Apply A / Apply B.
- **History timeline** (old/new values, jump to any step, save markers) and persistent **snapshots**
  (create, restore, delete, compare).
- **Image → Theme**: Blender-loaded images, downsampling, alpha handling, linear/sRGB handling, weighted
  k-means clustering, pick colors, preview before applying.
- **Smart generator**: 12 styles, brightness/contrast/saturation/harmony/complexity options, reproducible seed,
  alternatives.
- **Accessibility checker** (WCAG 2 contrast, GOOD/WARNING/POOR) with Smart Fix: preview, apply, ignore.
- **Suggestions** derived from the current theme's values (never applied automatically).
- **Library**: categories (default and custom), tags, search, view filters, sorting, card view.
- **Theme packages** (.zip with theme.json, metadata.json, preview.png, README.txt) with safe import
  (size/ratio/member limits, path-traversal and encryption rejection, no extraction, never overwrites).
- **Quick Switch** from the header, previous theme, unsaved edits kept as a snapshot.
- New modules `btm_color.py`, `btm_package.py`, `btm_studio.py`, `btm_smart.py`, `btm_manager.py`;
  test suite `tests/test_studio.py` (157 checks) and event-simulated GUI test `tests/gui_events.py`.

### Changed
- The four 1.0 pages moved: Themes → Theme Manager › Library, Editor → Design Studio › Colors,
  Advanced → Design Studio › Advanced, Restore → Theme Manager › Restore (history → Design Studio › History).
- Theme JSON files may contain optional `category` and `tags` fields (schema version unchanged).

### Notes
- The single-file install (`blender_theme_maker.py` alone) keeps the 1.0 feature set; the new pages need the
  full ZIP.

## [1.0.0] - 2026-12-05

### Added
- Live theme editing on Blender's real active theme (no simulated preview).
- F7 popup in the 3D Viewport (add-on keymap, configurable, removed on disable) and a permanent
  *Theme Maker* tab in the 3D Viewport sidebar.
- Runtime discovery of all editable theme properties through RNA introspection (colors, sizes, factors,
  toggles, options), with cycle protection and depth limit. Read-only properties are never shown.
- Categorised editor with curated groups for the 3D Viewport and User Interface, collapsible groups,
  search, color/value filter and *Changed only* filter.
- Advanced page: HEX input (#RGB, #RGBA, #RRGGBB, #RRGGBBAA), RGB(A) 0-255 and 0-1, alpha, clipboard
  copy/paste, readable error messages, reset to session start / last saved / active theme / Blender default.
- 8 built-in themes: Midnight Graphite, Ocean Studio, Cyberpunk Neon, Arctic Blue, Ember Red,
  Minimal Monochrome, Forest Green, Solarized Studio. They are re-generated for the running Blender
  version when it differs from the one they were built on.
- Theme preset manager: New (from current colors or from 4 base colors), Save, Save As, Rename,
  Duplicate, Delete (to trash), Favorite, Restore, Import, Export (JSON, schema version 1).
- Safe JSON loading: size limit, structure and type validation, unknown and invalid entries are skipped
  and reported.
- Undo/redo history built from real value diffs, including edits made with the native color picker
  (grouped per drag).
- Before/After comparison, Restore Original Theme, Restore Last Saved Theme, reset per color / group /
  category, timestamped backups, automatic first-run backup.
- Status indicators: active theme, modified since saved, live preview, unsaved Blender preferences.
- Favorite colors, recently changed and frequently used quick-access lists.
- Add-on preferences: shortcut editor with conflict warnings, apply-on-click, show sizes & values,
  undo steps, default author, developer mode, folder shortcuts.
- Background test suite (100+ checks) and GUI screenshot smoke test.

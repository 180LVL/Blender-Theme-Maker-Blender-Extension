# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Theme package (.zip) writer and safe reader (pure Python, no bpy).

A package looks like::

    BlenderThemeMaker_MidnightGraphite.zip
        BlenderThemeMaker_MidnightGraphite/
            theme.json       the theme (same format as exported .json themes)
            metadata.json    name, author, version, category, compatibility...
            preview.png      generated preview image
            README.txt       how to install

Reading never extracts anything to disk and never executes anything: only
the known members are read into memory, with size, count, ratio and path
checks. Theme values are validated later by the add-on against the real
Blender theme (no eval / exec of property paths).
"""

import io
import json
import re
import struct
import zipfile
import zlib

PACKAGE_FORMAT = "blender_theme_maker_package"
PACKAGE_SCHEMA = 1

MAX_ZIP_BYTES = 24 * 1024 * 1024
MAX_MEMBERS = 32
MAX_MEMBER_BYTES = {
    "theme.json": 8 * 1024 * 1024,
    "metadata.json": 256 * 1024,
    "preview.png": 8 * 1024 * 1024,
    "README.txt": 256 * 1024,
}
MAX_TOTAL_UNCOMPRESSED = 20 * 1024 * 1024
MAX_RATIO = 200  # compressed -> uncompressed, guards against zip bombs
KNOWN_MEMBERS = tuple(MAX_MEMBER_BYTES.keys())
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class PackageError(Exception):
    """Readable reason why a package was rejected."""


def package_folder_name(theme_name):
    camel = "".join(w[:1].upper() + w[1:] for w in re.split(r"[^A-Za-z0-9]+", theme_name) if w)
    return "BlenderThemeMaker_" + (camel[:48] or "Theme")


# ---------------------------------------------------------------------------
# PNG encoder (8-bit RGBA, no external libraries)
# ---------------------------------------------------------------------------

def encode_png(width, height, rows):
    """rows: list of `height` byte strings with width*4 RGBA bytes, top row first."""
    raw = b"".join(b"\x00" + r for r in rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return PNG_SIGNATURE + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


# ---------------------------------------------------------------------------
# Writer
# ---------------------------------------------------------------------------

def readme_text(meta):
    return "\n".join((
        f"{meta.get('name', 'Theme')} - Blender theme package",
        "=" * 60,
        "",
        meta.get("description", "") or "",
        "",
        f"Author:   {meta.get('author') or '-'}",
        f"Version:  {meta.get('version') or '-'}",
        f"Category: {meta.get('category') or '-'}",
        f"Made with Blender {meta.get('blender_version', '?')} and Blender Theme Maker {meta.get('addon_version', '?')}",
        "",
        "How to install",
        "--------------",
        "1. Install the 'Blender Theme Maker' add-on.",
        "2. Press F7 in the 3D Viewport (or open the 'Theme Maker' sidebar tab).",
        "3. Theme Manager > Packages > Import Package, and pick this .zip file.",
        "",
        "theme.json can also be imported on its own (Theme Manager > Library > Import).",
        "This package contains only data (JSON and a PNG image) - no scripts.",
        "",
    ))


def write_package(zip_path, theme_doc, metadata, preview_png=None):
    folder = package_folder_name(metadata.get("name", "Theme"))
    meta = dict(metadata)
    meta["format"] = PACKAGE_FORMAT
    meta["package_schema"] = PACKAGE_SCHEMA
    tmp = zip_path + ".tmp"
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"{folder}/theme.json", json.dumps(theme_doc, indent=2, ensure_ascii=False) + "\n")
        zf.writestr(f"{folder}/metadata.json", json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
        if preview_png:
            zf.writestr(f"{folder}/preview.png", preview_png)
        zf.writestr(f"{folder}/README.txt", readme_text(meta))
    import os
    os.replace(tmp, zip_path)
    return folder


# ---------------------------------------------------------------------------
# Safe reader
# ---------------------------------------------------------------------------

_SAFE_PART = re.compile(r"^[A-Za-z0-9 _.\-()]{1,120}$")


def _member_key(name):
    """Map a zip member name to a known member, or None. Raises on unsafe names."""
    if "\\" in name or name.startswith("/") or "\x00" in name or re.match(r"^[A-Za-z]:", name):
        raise PackageError(f"Unsafe file path in package: {name[:60]}")
    parts = [p for p in name.split("/") if p]
    if any(p in (".", "..") for p in parts):
        raise PackageError(f"Unsafe file path in package: {name[:60]}")
    if not parts:
        return None
    if len(parts) > 2 or not all(_SAFE_PART.match(p) for p in parts):
        raise PackageError(f"Unexpected file in package: {name[:60]}")
    return parts[-1] if parts[-1] in KNOWN_MEMBERS else None


def read_package(zip_path, file_size):
    """Return (theme_doc, metadata, preview_png_or_None, notes). Raises PackageError."""
    if file_size > MAX_ZIP_BYTES:
        raise PackageError("This package is too large (limit 24 MB).")
    try:
        if not zipfile.is_zipfile(zip_path):
            raise PackageError("This file is not a valid .zip package.")
        zf = zipfile.ZipFile(zip_path, "r")
    except PackageError:
        raise
    except (OSError, zipfile.BadZipFile):
        raise PackageError("This file is not a valid .zip package (it may be damaged).")
    notes = []
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise PackageError("The package contains too many files.")
        found = {}
        total = 0
        ignored = []
        for info in infos:
            if info.is_dir():
                _member_key(info.filename)
                continue
            key = _member_key(info.filename)
            if key is None:
                ignored.append(info.filename)
                continue
            if key in found:
                raise PackageError(f"The package contains '{key}' more than once.")
            if info.flag_bits & 0x1:
                raise PackageError("Encrypted packages are not supported.")
            if info.file_size > MAX_MEMBER_BYTES[key]:
                raise PackageError(f"'{key}' in the package is too large.")
            if info.compress_size and info.file_size / max(1, info.compress_size) > MAX_RATIO:
                raise PackageError(f"'{key}' has a suspicious compression ratio and was rejected.")
            total += info.file_size
            if total > MAX_TOTAL_UNCOMPRESSED:
                raise PackageError("The package contents are too large.")
            found[key] = info
        if ignored:
            notes.append(f"{len(ignored)} unknown file(s) in the package were ignored (never opened or run)")
        if "theme.json" not in found:
            raise PackageError("The package has no theme.json - it is not a Blender Theme Maker package.")

        def read_json(key):
            try:
                data = zf.read(found[key])
            except (zipfile.BadZipFile, OSError, RuntimeError, zlib.error):
                raise PackageError(f"'{key}' could not be read (the package may be damaged).")
            if len(data) > MAX_MEMBER_BYTES[key]:
                raise PackageError(f"'{key}' in the package is too large.")
            try:
                return json.loads(data.decode("utf-8"))
            except UnicodeDecodeError:
                raise PackageError(f"'{key}' is not UTF-8 text.")
            except json.JSONDecodeError as ex:
                raise PackageError(f"'{key}' is not valid JSON (line {ex.lineno}).")

        theme_doc = read_json("theme.json")
        metadata = {}
        if "metadata.json" in found:
            metadata = read_json("metadata.json")
            if not isinstance(metadata, dict):
                metadata = {}
                notes.append("metadata.json is invalid and was ignored")
        else:
            notes.append("the package has no metadata.json")
        preview = None
        if "preview.png" in found:
            try:
                data = zf.read(found["preview.png"])
                if data.startswith(PNG_SIGNATURE):
                    preview = data
                else:
                    notes.append("preview.png is not a PNG image and was ignored")
            except (zipfile.BadZipFile, OSError, RuntimeError, zlib.error):
                notes.append("preview.png could not be read and was ignored")
    return theme_doc, metadata, preview, notes

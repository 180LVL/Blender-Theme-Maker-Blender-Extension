# SPDX-FileCopyrightText: 2026 180LVL
# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender's own XML theme format (Preferences > Themes presets, .xml files shared online).

Pure Python, no bpy. Reading is defensive: the XML is treated as untrusted data.

    <bpy>
      <Theme>
        <view_3d>                       property element (RNA property name)
          <ThemeView3D grid="#4B534025" wire="#52584C" ...>   struct element: attributes = values
            <space>
              <ThemeSpaceGradient ...>
                <gradients><ThemeGradientColors high_gradient="#..."/></gradients>
        <bone_color_sets>               collection: one struct element per item
          <ThemeBoneColorSet .../> <ThemeBoneColorSet .../> ...
      </Theme>
      <ThemeStyle> ... fonts (not part of the color theme, ignored) ... </ThemeStyle>
    </bpy>

read_theme_xml() flattens this into {"view_3d.grid": "#4B534025", "bone_color_sets[0].normal": ...}
using the same property paths as the rest of the add-on.
"""

import os
import re
import xml.etree.ElementTree as ET

MAX_XML_BYTES = 8 * 1024 * 1024
MAX_ELEMENTS = 20000
MAX_DEPTH = 16
MAX_ATTRIBUTES = 600
MAX_VALUE_LEN = 64
# Collections in the Theme struct: their items get an index in the path.
COLLECTIONS = {"bone_color_sets", "collection_color", "strip_color"}

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_HEX = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
_NUMBER = re.compile(r"^-?\d+(\.\d+)?([eE][-+]?\d+)?$")


class XmlThemeError(Exception):
    pass


def theme_name_from_filename(path):
    """'blender_light.xml' -> 'Blender Light', 'DeepBlueDark.xml' -> 'DeepBlueDark'."""
    stem = os.path.splitext(os.path.basename(path))[0]
    stem = stem.replace("_", " ").replace("-", " ").strip()
    if stem.islower():
        stem = stem.title()
    return " ".join(stem.split())[:64] or "Imported Theme"


def parse_value(text):
    """XML attribute text -> python value. Colors stay hex strings."""
    if not isinstance(text, str) or len(text) > MAX_VALUE_LEN:
        raise ValueError("value too long")
    t = text.strip()
    if _HEX.match(t):
        return t.upper()
    if t in ("TRUE", "FALSE"):
        return t == "TRUE"
    if _NUMBER.match(t):
        return float(t) if any(c in t for c in ".eE") else int(t)
    if re.match(r"^[A-Z0-9_]{1,40}$", t):
        return t                      # enum identifier
    raise ValueError("unsupported value")


def read_theme_xml(data):
    """bytes -> (values {path: value}, skipped [(path, reason)]). Raises XmlThemeError."""
    if not isinstance(data, (bytes, bytearray)):
        raise XmlThemeError("The file could not be read.")
    if len(data) > MAX_XML_BYTES:
        raise XmlThemeError("This file is too large to be a theme (limit 8 MB).")
    head = bytes(data).upper()
    # No document type definitions: they are how entity-expansion and external-entity attacks work.
    if b"<!DOCTYPE" in head or b"<!ENTITY" in head:
        raise XmlThemeError("XML files with a DOCTYPE or ENTITY declaration are not accepted.")
    try:
        root = ET.fromstring(bytes(data))
    except ET.ParseError as ex:
        line = getattr(ex, "position", (0, 0))[0]
        raise XmlThemeError(f"This is not a valid XML file (line {line}).")
    if root.tag != "bpy":
        raise XmlThemeError("This XML file is not a Blender theme (no <bpy> root).")
    theme = root.find("Theme")
    if theme is None:
        raise XmlThemeError("This XML file is not a Blender theme (no <Theme> element).")

    values = {}
    skipped = []
    count = [0]

    def visit_struct(elem, prefix, depth):
        count[0] += 1
        if count[0] > MAX_ELEMENTS:
            raise XmlThemeError("The XML file has too many elements.")
        if depth > MAX_DEPTH:
            raise XmlThemeError("The XML file is nested too deeply.")
        if len(elem.attrib) > MAX_ATTRIBUTES:
            raise XmlThemeError("An XML element has too many attributes.")
        for key, text in elem.attrib.items():
            if not _IDENT.match(key):
                skipped.append((f"{prefix}{key}"[:80], "invalid name"))
                continue
            path = f"{prefix}{key}"
            try:
                values[path] = parse_value(text)
            except ValueError as ex:
                skipped.append((path, str(ex)))
        for prop in elem:
            if not isinstance(prop.tag, str) or not _IDENT.match(prop.tag):
                continue
            structs = [c for c in prop if isinstance(c.tag, str)]
            if not structs:
                continue
            is_collection = prop.tag in COLLECTIONS or len(structs) > 1
            for i, child in enumerate(structs):
                sub = f"{prefix}{prop.tag}[{i}]." if is_collection else f"{prefix}{prop.tag}."
                visit_struct(child, sub, depth + 1)

    visit_struct(theme, "", 0)
    # An empty <Theme/> is valid: Blender's own "Blender Dark" preset is just the default theme.
    return values, skipped


def read_theme_xml_file(path):
    try:
        size = os.path.getsize(path)
    except OSError:
        raise XmlThemeError("File not found.")
    if size > MAX_XML_BYTES:
        raise XmlThemeError("This file is too large to be a theme (limit 8 MB).")
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_XML_BYTES + 1)
    except PermissionError:
        raise XmlThemeError("Permission denied while reading the file.")
    except OSError:
        raise XmlThemeError("The file could not be read.")
    return read_theme_xml(data)

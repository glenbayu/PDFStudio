"""Character-targeted PDF text editing. Mutations are committed only after validation."""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
import difflib
import hashlib
import json
import io
import math
import re
import struct

from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable

try:
    import pymupdf as fitz
except ImportError:
    import fitz


_STYLE = ("font_name", "font_xref", "size", "color", "bold", "italic")
_BASE = {
    "helvetica": "helv", "helvetica-bold": "hebo", "helvetica-oblique": "heit",
    "helvetica-boldoblique": "hebi", "times-roman": "tiro", "times-bold": "tibo",
    "times-italic": "tiit", "times-bolditalic": "tibi", "courier": "cour",
    "courier-bold": "cobo", "courier-oblique": "coit", "courier-boldoblique": "cobi",
}
_STANDARD = {
    "helv": "Helvetica", "hebo": "Helvetica-Bold", "heit": "Helvetica-Oblique",
    "hebi": "Helvetica-BoldOblique", "tiro": "Times-Roman", "tibo": "Times-Bold",
    "tiit": "Times-Italic", "tibi": "Times-BoldItalic", "cour": "Courier",
    "cobo": "Courier-Bold", "coit": "Courier-Oblique", "cobi": "Courier-BoldOblique",
}



def _name(value):
    return (value or "").split("+")[-1].replace(" ", "").lower()


def _rgb(value):
    return [(value >> shift & 255) / 255 for shift in (16, 8, 0)]


def _union(chars):
    rect = fitz.Rect(chars[0]["rect"])
    for char in chars[1:]:
        rect |= fitz.Rect(char["rect"])
    return rect


def _fingerprint(model):
    return hashlib.sha256(json.dumps(model["chars"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _font_identity(data):
    """Compare sfnt faces independently of their Unicode lookup table.

    Restoring a subset's cmap changes encoding, not its glyphs or metrics.
    Resource aliases for those equivalent faces must not become ambiguous.
    """
    if len(data) < 12 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return hashlib.sha256(data).digest()
    try:
        tables = {}
        for index in range(struct.unpack_from(">H", data, 4)[0]):
            tag, _checksum, offset, size = struct.unpack_from(">4sIII", data, 12 + 16 * index)
            if offset + size > len(data):
                return hashlib.sha256(data).digest()
            if tag in (b"cmap", b"DSIG"):
                continue
            content = data[offset:offset + size]
            if tag == b"head":
                content = content[:8] + b"\x00" * 4 + content[12:]
            tables[tag] = content
        digest = hashlib.sha256()
        for tag, content in sorted(tables.items()):
            digest.update(tag)
            digest.update(struct.pack(">I", len(content)))
            digest.update(content)
        return digest.digest()
    except struct.error:
        return hashlib.sha256(data).digest()


def _valid_font_name(value):
    return bool(value) and _name(value) not in ("(null)", "null", "unknown", "unnamed")


def _font_name_value(doc, xref, key):
    if not xref:
        return ""
    kind, value = doc.xref_get_key(xref, key)
    name = value[1:] if kind == "name" else ""
    return name if _valid_font_name(name) else ""


def _descendant_refs(doc, xref):
    if not xref:
        return []
    kind, value = doc.xref_get_key(xref, "DescendantFonts")
    return [int(ref) for ref in re.findall(r"(\d+)\s+\d+\s+R", value)] if kind == "array" else []


def _external_font_names(doc, xref, face, identity):
    base = _font_name_value(doc, xref, "BaseFont") or _font_name_value(doc, xref, "Name")
    descendants = _descendant_refs(doc, xref)
    descendant = next((_font_name_value(doc, child, "BaseFont") for child in descendants
                       if _font_name_value(doc, child, "BaseFont")), "")
    descriptor = ""
    for font in descendants + [xref]:
        if not font:
            continue
        kind, value = doc.xref_get_key(font, "FontDescriptor")
        if kind == "xref":
            descriptor = _font_name_value(doc, int(value.split()[0]), "FontName")
            if descriptor:
                break
    embedded_name = face.name if face is not None and _valid_font_name(face.name) else ""
    fallback = base or descendant or descriptor or embedded_name
    if not fallback:
        digest = identity.hex() if isinstance(identity, bytes) else hashlib.sha256(repr(identity).encode()).hexdigest()
        fallback = "EmbeddedFont-" + digest[:16]
    return {"base": base or fallback, "descendant": descendant or fallback,
            "descriptor": descriptor or fallback}


def _font_records(doc, pno):
    records = []
    for row in doc[pno].get_fonts(full=True):
        aliases = {_name(row[3])}
        data, face = b"", None
        try:
            extracted, _ext, _kind, data = doc.extract_font(row[0])
            aliases.add(_name(extracted))
            if data:
                face = fitz.Font(fontbuffer=data)
                aliases.add(_name(face.name))
                # PDF extraction may report a PostScript name even when both
                # /BaseFont and FreeType report the full display name.
                if data[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                    with TTFont(io.BytesIO(data), lazy=True) as sfnt:
                        if "name" in sfnt:
                            for name in sfnt["name"].names:
                                if name.nameID in (4, 6):
                                    aliases.add(_name(name.toUnicode()))
        except Exception:
            pass
        identity = _font_identity(data) if data else (row[2], _name(row[3]))
        names = _external_font_names(doc, row[0], face, identity)
        aliases.update(_name(name) for name in names.values())
        records.append({"row": row, "aliases": aliases, "data": data, "face": face,
                        "identity": identity, "pdf_names": names})
    return records


def _glyph_box(face, text, size, origin):
    precise = getattr(face, "_pdfstudio_ink", None)
    if precise is None:
        # PyMuPDF creates buffer fonts with use_glyph_bbox=0: glyph_bbox then
        # returns the entire font box. Request actual cached outline bounds.
        buffer = fitz.mupdf.fz_new_buffer_from_copied_data(face.buffer)
        precise = fitz.mupdf.fz_new_font_from_buffer(None, buffer, 0, 1)
        face._pdfstudio_ink = precise
    glyph_id = fitz.mupdf.fz_encode_character(precise, ord(text))
    glyph = fitz.Rect(fitz.mupdf.fz_bound_glyph(precise, glyph_id, fitz.mupdf.FzMatrix()))
    x, y = origin
    return fitz.Rect(x + glyph.x0 * size, y - glyph.y1 * size,
                     x + glyph.x1 * size, y - glyph.y0 * size)


def _annotate_trace_properties(chars, trace, records):
    traced = {}
    aliases = {}
    for record in records:
        for alias in record["aliases"]:
            aliases.setdefault(alias, set()).update(record["aliases"])
    for span in trace:
        visible = span["type"] != 3 and span.get("opacity", 1) > 0
        for codepoint, glyph, origin, *_bbox in span["chars"]:
            for alias in aliases.get(_name(span["font"]), {_name(span["font"])}):
                key = (alias, codepoint, round(origin[0], 2), round(origin[1], 2))
                traced.setdefault(key, []).append((glyph, visible))
    faces = {}
    for record in records:
        face = record["face"]
        if face is None and record["row"][2] == "Type1":
            code = _BASE.get(_name(record["row"][3]))
            if code:
                face = fitz.Font(code)
        faces[record["row"][0]] = face
    for char in chars:
        char["visible"] = None
        if len(char["text"]) != 1:
            continue
        codepoint = ord(char["text"])
        key = (_name(char["font_name"]), codepoint,
               round(char["origin"][0], 2), round(char["origin"][1], 2))
        entries = traced.get(key)
        if not entries:
            continue
        char["visible"] = any(visible for _gid, visible in entries)
        face = faces.get(char["font_xref"])
        if face is None or char["text"].isspace() or char["direction"] != [1., 0.]:
            continue
        glyph = face.has_glyph(codepoint, fallback=False)
        if not glyph or any(gid != glyph for gid, _visible in entries):
            continue
        advance = face.text_length(char["text"], fontsize=char["size"])
        if abs(fitz.Rect(char["rect"]).width - advance) > max(.05, advance * .01):
            continue
        ink = _glyph_box(face, char["text"], char["size"], char["origin"])
        if not ink.is_empty and not ink.is_infinite:
            char["ink_rect"] = list(ink)


def _ink_union(chars):
    painted = [char for char in chars if not char["text"].isspace()]
    chars = painted or chars
    rect = fitz.Rect(chars[0].get("ink_rect", chars[0]["rect"]))
    for char in chars[1:]:
        rect |= fitz.Rect(char.get("ink_rect", char["rect"]))
    return rect


def _annotate_clusters(chars, trace):
    """Link raw characters only when a traced ligature proves their grouping."""
    def attach(span, entries):
        if len(entries) < 2:
            return
        codepoint, _glyph, origin, *_bbox = entries[0]
        anchors = [c for c in chars if c["text"] == chr(codepoint)
                   and _name(c["font_name"]) == _name(span["font"])
                   and abs(c["origin"][0] - origin[0]) < .05
                   and abs(c["origin"][1] - origin[1]) < .05]
        if len(anchors) != 1:
            return
        first = anchors[0]
        group = chars[first["id"]:first["id"] + len(entries)]
        if len(group) != len(entries):
            return
        if any(c["text"] != chr(entry[0])
               or (c["block"], c["line"], c["span"]) != (first["block"], first["line"], first["span"])
               for c, entry in zip(group, entries)):
            return
        ids = [c["id"] for c in group]
        for char in group:
            char["cluster"] = ids
            char["visible"] = bool(char.get("visible")) or (span["type"] != 3 and span.get("opacity", 1) > 0)
    for span in trace:
        entries = []
        for entry in span["chars"]:
            if entry[1] >= 0:
                attach(span, entries)
                entries = [entry]
            elif entries:
                entries.append(entry)
        attach(span, entries)


@contextmanager
def _content_page(page):
    if not page.rotation and page.first_annot is None and page.first_widget is None:
        yield page
        return
    # Appearances belong to annotation/form tools, not ordinary PDF text.
    # Tracing/drawings may temporarily set /Rotate; never do that on the source.
    with fitz.open() as content:
        content.insert_pdf(page.parent, from_page=page.number, to_page=page.number,
                           annots=False, widgets=False)
        yield content[0]


def text_model(doc, pno):
    page = doc[pno]
    resources = {}
    records = _font_records(doc, pno)
    for record in records:
        for alias in record["aliases"]:
            resources.setdefault(alias, []).append(record)
    chars, words = [], []
    with _content_page(page) as content:
        blocks = content.get_text("rawdict")["blocks"]
        trace = content.get_texttrace()
    for bi, block in enumerate(blocks):
        if block.get("type") != 0:
            continue
        for li, line in enumerate(block.get("lines", [])):
            word = []
            def flush():
                if word:
                    words.append({"id": len(words), "text": "".join(c["text"] for c in word),
                                  "rect": list(_union(word)), "chars": [c["id"] for c in word],
                                  "block": bi, "line": li})
                    word.clear()
            for si, span in enumerate(line.get("spans", [])):
                font = span.get("font", "")
                span_records = resources.get(_name(font), [])
                identities = {r["identity"] for r in span_records}
                xref = min((r["row"][0] for r in span_records), default=0) if len(identities) == 1 else 0
                for raw in span.get("chars", []):
                    char = {"id": len(chars), "text": raw["c"], "rect": list(raw["bbox"]),
                            "origin": list(raw["origin"]), "block": bi, "line": li, "span": si,
                            "font_name": font, "font_xref": xref, "size": float(span["size"]),
                            "color": _rgb(span.get("color", 0)),
                            "bold": bool(span.get("flags", 0) & 16) or "bold" in font.lower(),
                            "italic": bool(span.get("flags", 0) & 2) or any(s in font.lower() for s in ("italic", "oblique")),
                            "synthetic": bool(raw.get("synthetic", False)),
                            "direction": list(line.get("dir", (1, 0)))}
                    chars.append(char)
                    if char["text"].isspace():
                        flush()
                    else:
                        if word:
                            gap = char["rect"][0] - word[-1]["rect"][2]
                            if gap > max(2, char["size"] * .35):
                                flush()
                        word.append(char)
            flush()
    _annotate_trace_properties(chars, trace, records)
    _annotate_clusters(chars, trace)
    line_visibility = {}
    for char in chars:
        if not char["text"].isspace():
            key = (char["block"], char["line"])
            line_visibility[key] = line_visibility.get(key, False) or char["visible"] is not False
    for char in chars:
        if char["visible"] is None:
            char["visible"] = line_visibility.get((char["block"], char["line"]), True)
    return {"chars": chars, "words": words}


def _rules(page):
    vertical, horizontal = [], []
    with _content_page(page) as content:
        drawings = content.get_drawings()
    def add(a, b):
        if abs(a.x - b.x) < .3 and abs(a.y - b.y) > 2:
            vertical.append((a.x, min(a.y, b.y), max(a.y, b.y)))
        if abs(a.y - b.y) < .3 and abs(a.x - b.x) > 2:
            horizontal.append((a.y, min(a.x, b.x), max(a.x, b.x)))
    for drawing in drawings:
        for item in drawing.get("items", []):
            if item[0] == "l":
                add(item[1], item[2])
            elif item[0] == "re":
                r = item[1]
                for a, b in ((r.tl, r.tr), (r.tr, r.br), (r.br, r.bl), (r.bl, r.tl)):
                    add(a, b)
    return vertical, horizontal


def _cell(page, point, rules):
    x, y = point
    v, h = rules
    left = [a for a, lo, hi in v if lo - .5 <= y <= hi + .5 and a < x - .3]
    right = [a for a, lo, hi in v if lo - .5 <= y <= hi + .5 and a > x + .3]
    top = [a for a, lo, hi in h if lo - .5 <= x <= hi + .5 and a < y - .3]
    bottom = [a for a, lo, hi in h if lo - .5 <= x <= hi + .5 and a > y + .3]
    return fitz.Rect(max(left, default=page.rect.x0), max(top, default=page.rect.y0),
                     min(right, default=page.rect.x1), min(bottom, default=page.rect.y1)), bool(left and right and top and bottom)


def _segments(chars):
    groups = []
    for char in chars:
        if groups:
            prev = groups[-1][-1]
            gap = char["rect"][0] - prev["rect"][2]
            split = (gap > max(7, char["size"] * .9) or char["text"] == ":" or prev["text"] == ":")
        else:
            split = True
        if split:
            groups.append([])
        groups[-1].append(char)
    trimmed = []
    for group in groups:
        lo, hi = 0, len(group)
        while lo < hi and group[lo]["text"].isspace():
            lo += 1
        while hi > lo and group[hi - 1]["text"].isspace():
            hi -= 1
        if lo < hi:
            trimmed.append(group[lo:hi])
    return trimmed


def _style(char):
    return {key: char[key] for key in _STYLE}


def _runs(chars):
    runs = []
    previous_line = None
    for char in chars:
        line = (char["block"], char["line"])
        if previous_line is not None and previous_line != line:
            runs[-1]["text"] += "\n"
        style = _style(char)
        if runs and runs[-1]["visible"] == char["visible"] and all(runs[-1][k] == style[k] for k in _STYLE):
            runs[-1]["text"] += char["text"]
        else:
            runs.append({"text": char["text"], **style, "visible": char["visible"]})
        previous_line = line
    return runs


def _family_key(name):
    value = _name(name)
    value = re.sub(r"(semibold|bold|italic|oblique|regular|roman|medium)", "", value)
    return re.sub(r"[-_,]", "", value.removesuffix("mt"))


def _resource_name(doc, pno, prefix, identity):
    stem = prefix + hashlib.sha256(identity).hexdigest()[:12]
    used = {r[4] for r in doc[pno].get_fonts(full=True)}
    name, suffix = stem, 0
    while name in used:
        suffix += 1
        name = stem + str(suffix)
    return name


def _standard_font(doc, pno, code):
    face = fitz.Font(code)
    return face, _resource_name(doc, pno, "PSB", code.encode("ascii")), code


def _source_trace(doc, pno):
    with _content_page(doc[pno]) as content:
        return content.get_texttrace()


def _standalone_glyphs(chars):
    """Exclude every multi-codepoint cluster, including its leading glyph."""
    pending = None
    for codepoint, glyph, *_geometry in chars:
        if glyph < 0:
            pending = None
            continue
        if pending is not None:
            yield pending
        pending = (codepoint, glyph)
    if pending is not None:
        yield pending


def _mapped_font(doc, pno, record, required_text):
    """Restore Unicode lookup only from actual source Unicode/glyph pairs."""
    data, face = record["data"], record["face"]
    mappings = {}
    ambiguous = set()
    for span in _source_trace(doc, pno):
        if _name(span["font"]) not in record["aliases"]:
            continue
        for codepoint, glyph in _standalone_glyphs(span["chars"]):
            if not 0 <= codepoint <= 0x10FFFF or glyph < 0:
                continue
            if codepoint in mappings and mappings[codepoint] != glyph:
                ambiguous.add(codepoint)
            mappings[codepoint] = glyph
    if ambiguous.intersection(map(ord, required_text)):
        raise ValueError("The original font has an ambiguous Unicode-to-glyph mapping for the requested text. Choose an explicit font override; no changes were applied.")
    for codepoint in ambiguous:
        mappings.pop(codepoint, None)
    missing = {cp: gid for cp, gid in mappings.items()
               if face.has_glyph(cp, fallback=False) != gid}
    if not missing:
        return face, data
    if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return face, data
    with TTFont(io.BytesIO(data), recalcBBoxes=False, recalcTimestamp=False, lazy=True) as font:
        cmap = dict(font.getBestCmap() or {}) if "cmap" in font else {}
        glyph_order = font.getGlyphOrder()
        for codepoint, glyph in mappings.items():
            if glyph < len(glyph_order):
                cmap[codepoint] = glyph_order[glyph]
        if "cmap" not in font:
            font["cmap"] = newTable("cmap")
            font["cmap"].tableVersion = 0
            font["cmap"].tables = []
        table = CmapSubtable.newSubtable(12)
        table.platformID, table.platEncID, table.language = 3, 10, 0
        table.cmap = cmap
        font["cmap"].tables = [t for t in font["cmap"].tables if not t.isUnicode()] + [table]
        if "DSIG" in font:
            del font["DSIG"]
        output = io.BytesIO()
        font.save(output, reorderTables=False)
    restored = output.getvalue()
    if _font_identity(restored) != record["identity"]:
        raise ValueError("Restoring this subset's Unicode map would change its original glyphs or metrics. Choose an explicit font override.")
    return fitz.Font(fontbuffer=restored), restored


def _requested_style(doc, pno, run, record, records):
    face = record["face"]
    desired = (bool(run.get("bold")), bool(run.get("italic")))
    if desired == (bool(face.is_bold), bool(face.is_italic)):
        face, data = _mapped_font(doc, pno, record, run["text"])
        face._pdfstudio_names = record["pdf_names"]
        return face, _resource_name(doc, pno, "PSE", data), data
    candidates = {}
    families = {_family_key(alias) for alias in record["aliases"]
                if alias not in ("", "(null)", "unknown", "unnamed")}
    for candidate in records:
        original_face = candidate["face"]
        if original_face is None or not families.intersection(_family_key(alias) for alias in candidate["aliases"]):
            continue
        if desired == (bool(original_face.is_bold), bool(original_face.is_italic)):
            candidates[candidate["identity"]] = candidate
    if len(candidates) == 1:
        candidate = next(iter(candidates.values()))
        face, data = _mapped_font(doc, pno, candidate, run["text"])
        face._pdfstudio_names = candidate["pdf_names"]
        return face, _resource_name(doc, pno, "PSE", data), data
    raise ValueError(f"Font '{run['font_name']}' has no unambiguous embedded variant for the requested bold/italic style. Choose an explicit Helvetica, Times, or Courier font override.")


def _resolve(doc, pno, run, override=None):
    from core.pdfdoc import font_code, font_family
    name = run.get("font_name", "")
    desired = (bool(run.get("bold")), bool(run.get("italic")))
    if override is not None:
        if override not in ("Helvetica", "Times", "Courier"):
            raise ValueError("font_override must be Helvetica, Times, or Courier.")
        return _standard_font(doc, pno, font_code(override, *desired))
    xref = run.get("font_xref", 0)
    records = _font_records(doc, pno)
    matches = [r for r in records if (r["row"][0] == xref if xref else _name(name) in r["aliases"])]
    if xref and any(_name(name) not in r["aliases"] for r in matches):
        raise ValueError("Text run font name does not match its original font resource.")
    identities = {r["identity"] for r in matches}
    if len(identities) == 1:
        record = matches[0]
        if record["face"] is not None:
            return _requested_style(doc, pno, run, record, records)
        code = _BASE.get(_name(name))
        if code and all(r["row"][2] == "Type1" for r in matches):
            return _standard_font(doc, pno, font_code(font_family(name), *desired))
    raise ValueError(f"Font '{name}': original font resource is not embedded, writable, or unambiguous. Choose an explicit Helvetica, Times, or Courier font override before applying.")



def _font_status(doc, pno, run):
    if run.get("visible") is False:
        return {"font_available": False, "font_status": "ocr_layer",
                "font_message": "This is an invisible OCR text layer, not the original image font. Text editing or Delete cannot erase image pixels; use image-aware Redact instead."}
    try:
        face, _name_, _data = _resolve(doc, pno, run)
        missing = [c for c in run["text"] if not c.isspace() and not face.has_glyph(ord(c), fallback=False)]
        if missing:
            raise ValueError(f"Font '{run['font_name']}' lacks required glyphs. Choose an explicit Helvetica, Times, or Courier font override.")
        return {"font_available": True, "font_status": "available", "font_message": "Original font available"}
    except ValueError as exc:
        return {"font_available": False, "font_status": "unavailable", "font_message": str(exc)}


def text_at(owner, pno, point, scope="line"):
    if scope not in ("word", "line", "cell", "paragraph"):
        raise ValueError("scope must be word, line, cell, or paragraph")
    model = text_model(owner.doc, pno)
    chars = model["chars"]
    if not chars:
        return None
    x, y = map(float, point)
    def distance(c):
        r = fitz.Rect(c["rect"])
        return math.hypot(max(r.x0 - x, 0, x - r.x1), max(r.y0 - y, 0, y - r.y1))
    hit = min((c for c in chars if not c["text"].isspace()), key=distance, default=None)
    if hit is None or distance(hit) > 5:
        return None
    page = owner.doc[pno]
    rules = _rules(page)
    # Use the glyph center, not a point that can lie just outside a ruled cell.
    box = fitz.Rect(hit["rect"])
    cell, ruled = _cell(page, ((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2), rules)
    inside = [c for c in chars if cell.contains(fitz.Point((c["rect"][0] + c["rect"][2]) / 2,
                                                         (c["rect"][1] + c["rect"][3]) / 2))]
    line = [c for c in inside if (c["block"], c["line"]) == (hit["block"], hit["line"])]
    segment = next(g for g in _segments(line) if hit in g)
    selected = segment
    if scope == "word":
        ids = next(w["chars"] for w in model["words"] if hit["id"] in w["chars"])
        selected = [chars[i] for i in ids]
    elif scope == "cell" and ruled:
        selected = inside
    elif scope == "paragraph":
        # A paragraph cannot cross a PDF block, a cell rule, a field separator,
        # or a conspicuous inter-column gap.
        candidates = []
        keys = dict.fromkeys((c["block"], c["line"]) for c in inside if c["block"] == hit["block"])
        for key in keys:
            row = [c for c in inside if (c["block"], c["line"]) == key]
            for group in _segments(row):
                if abs(_union(group).x0 - _union(segment).x0) <= max(3, hit["size"] * .5):
                    candidates.append(group)
        candidates.sort(key=lambda g: (g[0]["origin"][1], g[0]["origin"][0]))
        index = next(i for i, group in enumerate(candidates) if hit in group)
        lo = hi = index
        while lo and 0 < candidates[lo][0]["origin"][1] - candidates[lo - 1][0]["origin"][1] <= hit["size"] * 1.65:
            lo -= 1
        while hi + 1 < len(candidates) and 0 < candidates[hi + 1][0]["origin"][1] - candidates[hi][0]["origin"][1] <= hit["size"] * 1.65:
            hi += 1
        selected = [c for group in candidates[lo:hi + 1] for c in group]
    selected.sort(key=lambda c: (c["block"], c["line"], c["id"]))
    runs = _runs(selected)
    for run in runs:
        run.update(_font_status(owner.doc, pno, run))
    first = selected[0]
    rect = _union(selected)
    lines = []
    for key in dict.fromkeys((c["block"], c["line"]) for c in selected):
        lines.append(list(_union([c for c in selected if (c["block"], c["line"]) == key])))
    origins = list(dict.fromkeys(c["origin"][1] for c in selected))
    gaps = [b - a for a, b in zip(origins, origins[1:]) if b > a]
    gap = sorted(gaps)[len(gaps) // 2] if gaps else first["size"] * 1.35
    available = all(r["font_available"] for r in runs)
    editable = any(c["visible"] for c in selected if not c["text"].isspace())
    from core.pdfdoc import font_family, display_font_name
    return {"text": "".join(r["text"] for r in runs), "rect": list(rect), "lines": lines,
            "runs": runs, "target": {"char_ids": [c["id"] for c in selected], "fingerprint": _fingerprint(model)},
            "scope": scope, "hit_point": [x, y], "font": font_family(first["font_name"]),
            "font_name": first["font_name"], "font_xref": first["font_xref"],
            "font_display": display_font_name(first["font_name"]),
            "editable": editable,
            "font_available": available,
            "font_status": "ocr_layer" if not editable else ("available" if available else "unavailable"),
            "font_message": "Original fonts available" if available else next(r["font_message"] for r in runs if not r["font_available"]),
            "size": first["size"], "color": first["color"], "bold": first["bold"], "italic": first["italic"],
            "baseline": first["origin"][1], "line_gap": gap, "single": len(lines) == 1,
            "indent": 0., "align": "left", "bg": owner.sample_color(pno, rect),
            "write_rect": list(_write_bounds(page, chars, selected, rules))}


def _write_bounds(page, chars, selected, rules):
    rect, ink = _union(selected), _ink_union(selected)
    cell, _ = _cell(page, ((rect.x0 + rect.x1) / 2, (ink.y0 + ink.y1) / 2), rules)
    top, right, bottom = cell.y0 + .6, cell.x1 - .6, cell.y1 - .6
    ids = {c["id"] for c in selected}
    for c in chars:
        if c["id"] in ids or c["text"].isspace():
            continue
        r = fitz.Rect(c.get("ink_rect", c["rect"]))
        if r.y0 < ink.y1 - .1 and r.y1 > ink.y0 + .1 and r.x0 >= ink.x1 - .1:
            right = min(right, r.x0 - .6)
    for c in chars:
        if c["id"] in ids or c["text"].isspace():
            continue
        r = fitz.Rect(c.get("ink_rect", c["rect"]))
        if r.x0 < right and r.x1 > rect.x0 and r.y0 >= ink.y1 - .1:
            bottom = min(bottom, r.y0 - .6)
        if r.x0 < right and r.x1 > rect.x0 and r.y1 <= ink.y0 + .1:
            top = max(top, r.y1 + .6)
    return fitz.Rect(rect.x0, min(ink.y0, top), max(rect.x1, right), max(ink.y1, bottom))


def _select(model, rect, target):
    chars = model["chars"]
    if target is not None:
        if not isinstance(target, dict) or target.get("fingerprint") != _fingerprint(model):
            raise ValueError("Text target is stale. Select the text again before applying.")
        ids = target.get("char_ids")
        if not isinstance(ids, list) or not ids or any(type(i) is not int or not 0 <= i < len(chars) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError("Text target contains invalid character IDs.")
        selected = [chars[i] for i in sorted(ids)]
    else:
        # Legacy rectangle callers get strict containment, never intersection-
        # based widening into neighboring lines or cells.
        selected = [c for c in chars if rect.contains(fitz.Rect(c["rect"]))]
        crossing = [c for c in chars if not (rect & fitz.Rect(c["rect"])).is_empty and c not in selected]
        if crossing:
            raise ValueError("Edit rectangle cuts through characters. Select exact text before applying.")
        if not selected:
            raise ValueError("No complete text characters in edit rectangle. Select existing text first.")
    if any(abs(c["direction"][0] - 1) > .001 or abs(c["direction"][1]) > .001 for c in selected):
        raise ValueError("Rotated or vertical text cannot be safely edited in place.")
    ids = {c["id"] for c in selected}
    if any(not set(c.get("cluster", [c["id"]])).issubset(ids) for c in selected):
        raise ValueError("Select the entire ligature cluster before replacing or deleting it. No changes were applied.")
    painted = [c for c in selected if not c["text"].isspace()]
    if not any(c["visible"] for c in painted or selected):
        raise ValueError("This is an invisible OCR text layer, not the original image font. Text editing or Delete cannot erase image pixels; use image-aware Redact instead.")
    return selected


def _masks(chars, selected):
    ids = {c["id"] for c in selected}
    others = [fitz.Rect(c["rect"]) for c in chars if c["id"] not in ids]
    masks = []
    for char in selected:
        if char.get("cluster") and char["id"] != char["cluster"][0]:
            # A complete, trace-proven cluster has only one painted glyph.
            continue
        r = fitz.Rect(char["rect"])
        if r.is_empty:
            raise ValueError("Zero-width text target cannot be erased unambiguously.")
        overlaps = [o for o in others if not (r & o).is_empty]
        xs = sorted({r.x0, r.x1, *(max(r.x0, min(r.x1, x)) for o in overlaps for x in (o.x0, o.x1))})
        ys = sorted({r.y0, r.y1, *(max(r.y0, min(r.y1, y)) for o in overlaps for y in (o.y0, o.y1))})
        options = []
        for x0, x1 in zip(xs, xs[1:]):
            for y0, y1 in zip(ys, ys[1:]):
                if x1 - x0 < .02 or y1 - y0 < .02:
                    continue
                center = fitz.Point((x0 + x1) / 2, (y0 + y1) / 2)
                if not any(o.contains(center) for o in overlaps):
                    options.append((min(x1 - x0, y1 - y0), center))
        if not options:
            raise ValueError("Overlapping text makes this character target ambiguous. No content was changed.")
        width, center = max(options, key=lambda pair: pair[0])
        epsilon = min(.08, width / 4)
        masks.append(fitz.Rect(center.x - epsilon, center.y - epsilon, center.x + epsilon, center.y + epsilon))
    return masks


def _remap_runs(selected, text, defaults):
    original = _runs(selected)
    old = "".join(r["text"] for r in original)
    styles = [r for r in original for _ in r["text"]]
    out = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, text, autojunk=False).get_opcodes():
        if tag == "delete":
            continue
        for offset, ch in enumerate(text[c:d]):
            source = styles[min(a + offset, b - 1)] if tag == "equal" else styles[min(max(a - 1, 0), len(styles) - 1)]
            style = {k: source[k] for k in _STYLE}
            # Scalar styling changes remain useful for non-rich direct callers.
            for key in ("size", "color", "bold", "italic"):
                if defaults[key] != original[0][key]:
                    style[key] = defaults[key]
            if defaults.get("font_name") and defaults["font_name"] != original[0]["font_name"]:
                style["font_name"], style["font_xref"] = defaults["font_name"], 0
            if out and all(out[-1][k] == style[k] for k in _STYLE):
                out[-1]["text"] += ch
            else:
                out.append({"text": ch, **style})
    return out


def _layout(doc, pno, text, runs, bounds, baseline, gap, single, indent, align, override):
    if align not in ("left", "center", "right", "justify"):
        raise ValueError("Text alignment must be left, center, right, or justify.")
    glyphs, resources = [], {}
    for run in runs:
        if not isinstance(run, dict) or not isinstance(run.get("text"), str):
            raise ValueError("runs must contain text and original font metadata.")
        size = float(run.get("size", 0))
        color = run.get("color")
        if not math.isfinite(size) or size <= 0 or not isinstance(color, (list, tuple)) or len(color) != 3 or any(not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1 for v in color):
            raise ValueError("Each text run needs a positive size and RGB color in 0..1.")
        face, name, data = _resolve(doc, pno, run, override)
        resources[name] = (face, data)
        for ch in run["text"]:
            if ch not in "\n\t" and not face.has_glyph(ord(ch), fallback=False):
                raise ValueError(f"Font '{run['font_name']}' lacks glyph U+{ord(ch):04X}. Choose an explicit Helvetica, Times, or Courier font override supporting that character.")
            if ch == "\t":
                raise ValueError("Tabs are ambiguous in PDF text. Replace tabs with spaces before applying.")
            glyphs.append((ch, name, size, tuple(color), face.text_length(ch, fontsize=size) if ch != "\n" else 0))
    if "".join(g[0] for g in glyphs) != text:
        raise ValueError("Text runs must concatenate exactly to new_text.")
    if single and "\n" not in text and sum(g[4] for g in glyphs) > bounds.width + .05:
        raise ValueError("Text overflows this field. Shorten it, reduce the font size explicitly, or choose a larger empty writing area.")
    lines = [[]]
    for token in re.findall(r"[^\S\n]+|\n|[^\s]+", text):
        count = len(token)
        part, glyphs = glyphs[:count], glyphs[count:]
        if token == "\n":
            lines.append([])
            continue
        width = sum(g[4] for g in part)
        limit = bounds.width - (indent if len(lines) == 1 else 0)
        if not token.isspace() and lines[-1] and sum(g[4] for g in lines[-1]) + width > limit + .05:
            lines.append([])
            limit = bounds.width
        if width > limit + .05:
            raise ValueError("A word is wider than the writing area. No content was changed.")
        lines[-1].extend(part)
    placements = []
    y = baseline
    for index, line in enumerate(lines):
        if index:
            previous = lines[index - 1]
            height = max((-_glyph_box(resources[g[1]][0], g[0], g[2], (0, 0)).y0
                          for g in line if not g[0].isspace()), default=0)
            descent = max((_glyph_box(resources[g[1]][0], g[0], g[2], (0, 0)).y1
                           for g in previous if not g[0].isspace()), default=0)
            y += max(gap, height + descent)
        width = sum(g[4] for g in line)
        x = bounds.x0 + (indent if index == 0 else 0)
        if align in ("center", "right"):
            x += max(0, bounds.x1 - x - width) * (.5 if align == "center" else 1)
        spaces = sum(g[0] == " " for g in line)
        extra = max(0, bounds.x1 - x - width) / spaces if align == "justify" and index + 1 < len(lines) and spaces else 0
        for ch, name, size, color, advance in line:
            face = resources[name][0]
            rect = _glyph_box(face, ch, size, (x, y)) if not ch.isspace() else fitz.Rect(x, y, x + advance, y)
            if x + advance > bounds.x1 + .1 or (not ch.isspace() and (rect.x0 < bounds.x0 - .1 or rect.x1 > bounds.x1 + .1 or rect.y0 < bounds.y0 - .8 or rect.y1 > bounds.y1 + .1)):
                raise ValueError("Text overflows the writing area or next row. Shorten the text or explicitly adjust its size/area; no content was changed.")
            placements.append((ch, name, size, color, (x, y), rect))
            x += advance + (extra if ch == " " else 0)
    return placements, resources


def _signature(char):
    return (char["text"], *[round(v, 2) for v in char["origin"]], round(char["size"], 2),
            _name(char["font_name"]), *[round(v, 3) for v in char["color"]])


def _copy_resource_dictionary(doc, value):
    kind, content = value
    if kind == "xref":
        content = doc.xref_object(int(content.split()[0]), compressed=False)
    elif kind != "dict":
        content = "<<>>"
    xref = doc.get_new_xref()
    doc.update_object(xref, content)
    return xref


def _page_resource_copy(page):
    doc = page.parent
    parent, visited = page.xref, set()
    resources = ("null", "null")
    while parent and parent not in visited:
        visited.add(parent)
        resources = doc.xref_get_key(parent, "Resources")
        if resources[0] in ("xref", "dict"):
            break
        kind, value = doc.xref_get_key(parent, "Parent")
        parent = int(value.split()[0]) if kind == "xref" else 0
    return _copy_resource_dictionary(doc, resources)


def _install_standard_font(page, name, code):
    """Bind a new Base14 resource without ever reusing a user's font alias."""
    doc = page.parent
    base = _STANDARD[code]
    if any(row[4] == name and row[3] == base and row[2] == "Type1"
           for row in page.get_fonts(full=True)):
        return
    resource_xref = _page_resource_copy(page)
    fonts_xref = _copy_resource_dictionary(doc, doc.xref_get_key(resource_xref, "Font"))
    font_xref = doc.get_new_xref()
    doc.update_object(font_xref, f"<< /Type /Font /Subtype /Type1 /BaseFont /{base} /Encoding /WinAnsiEncoding >>")
    doc.xref_set_key(fonts_xref, name, f"{font_xref} 0 R")
    doc.xref_set_key(resource_xref, "Font", f"{fonts_xref} 0 R")
    doc.xref_set_key(page.xref, "Resources", f"{resource_xref} 0 R")


def _pdf_name(name):
    return "/" + "".join(chr(byte) if 33 <= byte <= 126 and chr(byte) not in "#/%()<>[]{}"
                         else f"#{byte:02X}" for byte in name.encode("utf-8"))


def _clone_named_font(doc, source, names):
    """Copy PDF naming dictionaries; never modify shared glyph programs."""
    root = _copy_resource_dictionary(doc, ("xref", f"{source} 0 R"))
    doc.xref_set_key(root, "BaseFont", _pdf_name(names["base"]))
    descendants = []
    for old_child in _descendant_refs(doc, root):
        child = _copy_resource_dictionary(doc, ("xref", f"{old_child} 0 R"))
        doc.xref_set_key(child, "BaseFont", _pdf_name(names["descendant"]))
        descendants.append(child)
    if descendants:
        doc.xref_set_key(root, "DescendantFonts",
                         "[" + " ".join(f"{child} 0 R" for child in descendants) + "]")
    for font in descendants + [root]:
        descriptor = doc.xref_get_key(font, "FontDescriptor")
        if descriptor[0] in ("xref", "dict"):
            copied = _copy_resource_dictionary(doc, descriptor)
            doc.xref_set_key(copied, "FontName", _pdf_name(names["descriptor"]))
            doc.xref_set_key(font, "FontDescriptor", f"{copied} 0 R")
    return root


def _install_embedded_font(page, name, face):
    if any(row[4] == name for row in page.get_fonts(full=True)):
        return
    doc = page.parent
    pdf = fitz.mupdf.pdf_document_from_fz_document(doc)
    added = fitz.mupdf.pdf_add_cid_font(pdf, face.this)
    source = fitz.mupdf.pdf_to_num(added)
    font = _clone_named_font(doc, source, face._pdfstudio_names)
    resource_xref = _page_resource_copy(page)
    fonts_xref = _copy_resource_dictionary(doc, doc.xref_get_key(resource_xref, "Font"))
    doc.xref_set_key(fonts_xref, name, f"{font} 0 R")
    doc.xref_set_key(resource_xref, "Font", f"{fonts_xref} 0 R")
    doc.xref_set_key(page.xref, "Resources", f"{resource_xref} 0 R")


def _install_fonts(page, resources):
    for name, (face, data) in resources.items():
        try:
            if isinstance(data, str):
                _install_standard_font(page, name, data)
            else:
                _install_embedded_font(page, name, face)
        except Exception as exc:
            raise ValueError("The original font cannot be registered for writing. Choose an explicit Helvetica, Times, or Courier font override; no changes were applied.") from exc


def _commit(owner, pno, selected, model, masks, placements, resources):
    source = owner.doc
    if any(annot.type[0] == fitz.PDF_ANNOT_REDACT for annot in source[pno].annots() or []):
        raise ValueError("Apply or remove existing redaction annotations before editing text on this page.")
    # Never mutate the live document until font registration, redaction, writing,
    # and neighboring-character validation have all succeeded on an isolated PDF.
    blob = source.tobytes(garbage=0, deflate=False, encryption=fitz.PDF_ENCRYPT_KEEP,
                          no_new_id=True)
    work = fitz.open(stream=blob, filetype="pdf")
    try:
        if work.needs_pass and not work.authenticate(owner.password or ""):
            raise ValueError("Cannot authenticate isolated text-edit checkpoint.")
        page = work[pno]
        _install_fonts(page, resources)
        for mask in masks:
            page.add_redact_annot(mask, fill=False, cross_out=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
        selected_ids = {c["id"] for c in selected}
        # Inferred spaces are layout observations, not painted PDF glyphs.
        # They may disappear temporarily when an adjacent target is erased.
        expected = Counter(_signature(c) for c in model["chars"]
                           if c["id"] not in selected_ids and not (c["synthetic"] and c["text"].isspace()))
        remaining = Counter(_signature(c) for c in text_model(work, pno)["chars"]
                            if not (c["synthetic"] and c["text"].isspace()))
        if remaining != expected:
            raise ValueError("Exact character erasure could not be verified. Neighboring content was protected; no changes were applied.")
        # MuPDF may prune unused font resources while cleaning redacted content.
        # Keep the preflighted font bytes and restore those exact resources.
        _install_fonts(page, resources)
        for ch, name, size, color, origin, _rect in placements:
            try:
                page.insert_text(origin, ch, fontname=name, fontsize=size, color=color)
            except Exception as exc:
                raise ValueError("The original font cannot encode the requested text. Choose an explicit font override; no changes were applied.") from exc
        after = text_model(work, pno)
        actual = Counter(_signature(c) for c in after["chars"])
        if expected - actual:
            raise ValueError("Writing altered neighboring text. No changes were applied.")
        # Subtract intact neighbors, then compare new glyphs with a real
        # tolerance: PDF float serialization can cross a decimal rounding bucket.
        before = Counter((c["text"], round(c["origin"][0], 2), round(c["origin"][1], 2))
                         for c in model["chars"] if c["id"] not in selected_ids and not c["text"].isspace())
        inserted = []
        for char in after["chars"]:
            if char["text"].isspace():
                continue
            key = (char["text"], round(char["origin"][0], 2), round(char["origin"][1], 2))
            if before[key]:
                before[key] -= 1
            else:
                inserted.append((char["text"], char["origin"][1], char["origin"][0]))
        inserted.sort()
        wanted = sorted((ch, origin[1], origin[0])
                        for ch, _name_, _size, _color, origin, _r in placements if not ch.isspace())
        if len(inserted) != len(wanted) or any(
                actual[0] != target[0] or abs(actual[1] - target[1]) > .01
                or abs(actual[2] - target[2]) > .01
                for actual, target in zip(inserted, wanted)):
            raise ValueError("The original font could not encode the requested text reliably. Choose an explicit font override; no changes were applied.")
        owner.doc = work
        work = None
        owner._font_cache.clear()
        source.close()
        return True
    finally:
        if work is not None:
            work.close()


def replace_text(owner, pno, rect, new_text, fontsize, font, color, bg, bold=False,
                 italic=False, baseline=None, single=False, font_name=None, line_gap=None,
                 indent=0., align="left", write_rect=None, target=None, runs=None, font_override=None):
    if not isinstance(new_text, str):
        raise ValueError("new_text must be text")
    text = new_text.replace("\r\n", "\n").replace("\r", "\n")
    model = text_model(owner.doc, pno)
    r = fitz.Rect(rect)
    if r.is_empty or r.is_infinite:
        raise ValueError("Edit rectangle must be finite and nonempty.")
    selected = _select(model, r, target)
    masks = _masks(model["chars"], selected)
    placements, resources = [], {}
    if text:
        if not math.isfinite(float(fontsize)) or float(fontsize) <= 0:
            raise ValueError("Font size must be positive and finite.")
        defaults = {"font_name": font_name, "size": float(fontsize), "color": list(color), "bold": bool(bold), "italic": bool(italic)}
        chosen = _remap_runs(selected, text, defaults) if runs is None else runs
        bounds = fitz.Rect(write_rect) if write_rect is not None else _write_bounds(owner.doc[pno], model["chars"], selected, _rules(owner.doc[pno]))
        if bounds.is_empty or bounds.is_infinite or not owner.doc[pno].rect.contains(bounds):
            raise ValueError("Writing area must be finite, nonempty, and inside the page.")
        base = float(baseline) if baseline is not None else selected[0]["origin"][1]
        gap = float(line_gap) if line_gap is not None else float(fontsize) * 1.35
        if not math.isfinite(base) or not math.isfinite(gap) or gap <= 0 or not math.isfinite(float(indent)) or indent < 0:
            raise ValueError("Baseline, line gap, and indent must be finite; line gap must be positive.")
        placements, resources = _layout(owner.doc, pno, text, chosen, bounds, base, gap, single, float(indent), align, font_override)
        ids = {c["id"] for c in selected}
        others = [fitz.Rect(c.get("ink_rect", c["rect"])) for c in model["chars"]
                  if c["id"] not in ids and not c["text"].isspace()]
        old_rect = _union(selected)
        rules = _rules(owner.doc[pno])
        images = [fitz.Rect(i["bbox"]) for i in owner.doc[pno].get_image_info()]
        for ch, _name_, _size, _color, _origin, box in placements:
            if ch.isspace():
                continue
            inset = fitz.Rect(box.x0 + .05, box.y0 + .1, box.x1 - .05, box.y1 - .1)
            if any(not (inset & other).is_empty for other in others):
                raise ValueError("Replacement collides with neighboring text. No content was changed.")
            if not old_rect.contains(box):
                if any(not (inset & image).is_empty and (old_rect & image).is_empty for image in images):
                    raise ValueError("Replacement would overlap an image. Choose an empty writing area.")
                vertical, horizontal = rules
                if any(box.x0 + .1 < x < box.x1 - .1 and lo < box.y1 and hi > box.y0 for x, lo, hi in vertical) or any(box.y0 + .1 < y < box.y1 - .1 and lo < box.x1 and hi > box.x0 for y, lo, hi in horizontal):
                    raise ValueError("Replacement would cross a table rule. Shorten the text or explicitly reduce its size.")
    return _commit(owner, pno, selected, model, masks, placements, resources)


def delete_text(owner, pno, char_ids):
    model = text_model(owner.doc, pno)
    target = {"char_ids": char_ids, "fingerprint": _fingerprint(model)}
    selected = _select(model, owner.doc[pno].rect, target)
    return _commit(owner, pno, selected, model, _masks(model["chars"], selected), [], {})

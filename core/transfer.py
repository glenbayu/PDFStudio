"""Smart Scan & Header-Matched Form/Table Transfer engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
import os
import re
import tempfile

import pymupdf as fitz

from core import ocr as _winocr


@dataclass
class ExtractedData:
    source_name: str = ""
    page: int = 0
    key_values: list[tuple[str, str]] = field(default_factory=list)
    table_headers: list[str] = field(default_factory=list)
    table_rows: list[dict[str, str]] = field(default_factory=list)
    raw_lines: list[str] = field(default_factory=list)
    used_ocr: bool = False
    diagnostics: dict = field(default_factory=dict)

    def all_paste_items(self) -> list[tuple[str, str]]:
        """Flat list of (label, value) items convenient for Click-to-Paste."""
        items: list[tuple[str, str]] = []
        for k, v in self.key_values:
            if v.strip():
                items.append((k, v.strip()))
        for r_idx, row in enumerate(self.table_rows, 1):
            for col in self.table_headers:
                val = (row.get(col) or "").strip()
                if val and val != "-":
                    items.append((f"Baris {r_idx} · {col}", val))
        if not items:
            for i, ln in enumerate(self.raw_lines, 1):
                if ln.strip():
                    items.append((f"Baris {i}", ln.strip()))
        return items

    def summary_text(self) -> str:
        parts: list[str] = []
        if self.key_values:
            parts.append("=== RINGKASAN HEADER ===")
            for k, v in self.key_values:
                parts.append(f"{k}: {v}")
        if self.table_rows and self.table_headers:
            parts.append("\n=== TABEL DATA ===")
            for i, row in enumerate(self.table_rows, 1):
                cells = [f"{h}={row.get(h, '')}" for h in self.table_headers if row.get(h)]
                parts.append(f"[{i}] " + " | ".join(cells))
        if not parts and self.raw_lines:
            parts.append("=== TEKS TERBACA ===")
            parts.extend(self.raw_lines)
        return "\n".join(parts)


@dataclass
class FillPlacement:
    kind: str               # "kv" | "table" | "widget" | "unmatched"
    row_label: str          # "Header" | "Baris 1" | "Kolom Baru"
    source_header: str
    target_header: str
    page: int
    rect: tuple[float, float, float, float] | None
    text: str
    fontsize: float = 9.0
    widget_name: str = ""
    enabled: bool = True
    status: str = "Cocok"


_HEADER_ALIASES = {
    "nama": "nama lengkap",
    "nama lengkap": "nama lengkap",
    "nik": "nik",
    "jenis kelamin": "jenis kelamin",
    "kelamin": "jenis kelamin",
    "tempat lahir": "tempat lahir",
    "tanggal lahir": "tanggal lahir",
    "tgl lahir": "tanggal lahir",
    "agama": "agama",
    "pendidikan": "pendidikan",
    "jenis pekerjaan": "jenis pekerjaan",
    "pekerjaan": "jenis pekerjaan",
    "golongan darah": "golongan darah",
    "gol darah": "golongan darah",
    "status perkawinan": "status perkawinan",
    "status kawin": "status perkawinan",
    "tanggal perkawinan": "tanggal perkawinan",
    "tgl perkawinan": "tanggal perkawinan",
    "status hubungan dalam keluarga": "status hubungan dalam keluarga",
    "hubungan keluarga": "status hubungan dalam keluarga",
    "kewarganegaraan": "kewarganegaraan",
    "no paspor": "no paspor",
    "no kitap": "no kitap",
    "ayah": "ayah",
    "nama ayah": "ayah",
    "ibu": "ibu",
    "nama ibu": "ibu",
    "nama kepala keluarga": "nama kepala keluarga",
    "kepala keluarga": "nama kepala keluarga",
    "alamat": "alamat",
    "rt rw": "rt rw",
    "kode pos": "kode pos",
    "desa kelurahan": "desa kelurahan",
    "kelurahan": "desa kelurahan",
    "kecamatan": "kecamatan",
    "kabupaten kota": "kabupaten kota",
    "provinsi": "provinsi",
    "dikeluarkan tanggal": "dikeluarkan tanggal",
    "no": "no",
    "nomor": "no",
}


_CANONICAL_TITLES = {
    "nama lengkap": "Nama Lengkap",
    "nik": "NIK",
    "jenis kelamin": "Jenis Kelamin",
    "tempat lahir": "Tempat Lahir",
    "tanggal lahir": "Tanggal Lahir",
    "agama": "Agama",
    "pendidikan": "Pendidikan",
    "jenis pekerjaan": "Jenis Pekerjaan",
    "golongan darah": "Golongan Darah",
    "status perkawinan": "Status Perkawinan",
    "tanggal perkawinan": "Tanggal Perkawinan",
    "status hubungan dalam keluarga": "Status Hubungan Dalam Keluarga",
    "kewarganegaraan": "Kewarganegaraan",
    "no paspor": "No. Paspor",
    "no kitap": "No. KITAP",
    "ayah": "Ayah",
    "ibu": "Ibu",
    "nama kepala keluarga": "Nama Kepala Keluarga",
    "alamat": "Alamat",
    "rt rw": "RT/RW",
    "kode pos": "Kode Pos",
    "desa kelurahan": "Desa/Kelurahan",
    "kecamatan": "Kecamatan",
    "kabupaten kota": "Kabupaten/Kota",
    "provinsi": "Provinsi",
    "dikeluarkan tanggal": "Dikeluarkan Tanggal",
}

_KV_KNOWN_KEYS = [
    "nama kepala keluarga",
    "alamat",
    "rt rw",
    "kode pos",
    "desa kelurahan",
    "kecamatan",
    "kabupaten kota",
    "provinsi",
    "dikeluarkan tanggal",
    "telepon",
    "email",
]

_TABLE_KNOWN_KEYS = [
    "nama lengkap",
    "nik",
    "jenis kelamin",
    "tempat lahir",
    "tanggal lahir",
    "agama",
    "pendidikan",
    "jenis pekerjaan",
    "golongan darah",
    "status perkawinan",
    "tanggal perkawinan",
    "status hubungan dalam keluarga",
    "kewarganegaraan",
    "no paspor",
    "no kitap",
    "ayah",
    "ibu",
]


def normalize_header(text: str) -> str:
    s = (text or "").lower()
    s = re.sub(r"\(\s*\d+\s*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = " ".join(s.split())
    return _HEADER_ALIASES.get(s, s)


def _canonical_label(text: str, candidates: list[str] | None = None) -> str:
    raw = " ".join((text or "").split()).strip()
    if not raw:
        return ""
    norm = normalize_header(raw)
    if norm in _CANONICAL_TITLES:
        # Preserve exact original capitalization/punctuation if already clean (e.g. "Kelamin")
        return _CANONICAL_TITLES[norm] if len(norm) >= 4 else raw
    pool = candidates or list(_CANONICAL_TITLES.keys())
    if len(norm) >= 4:
        best_k = None
        best_sc = 0.0
        for cand in pool:
            sc = header_similarity(norm, cand)
            if sc > best_sc:
                best_sc = sc
                best_k = cand
        thresh = 0.70 if candidates is not None and len(norm) >= 5 else 0.78
        if best_k and best_sc >= thresh and best_k in _CANONICAL_TITLES:
            return _CANONICAL_TITLES[best_k]
    return raw


def header_similarity(a: str, b: str) -> float:
    na, nb = normalize_header(a), normalize_header(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    if inter == len(ta) or inter == len(tb):
        return 0.85 * (inter / union) + 0.15
    jaccard = inter / union
    if jaccard < 0.72 and min(len(na), len(nb)) >= 4:
        wa, wb = na.split(), nb.split()
        if len(wa) == len(wb) and len(wa) >= 2:
            # Guard multi-word pairs that share a common noun ("Tanggal Perkawinan" vs "Status Perkawinan")
            word_sims = [SequenceMatcher(None, x, y).ratio() for x, y in zip(wa, wb)]
            if min(word_sims) < 0.50:
                return jaccard
        na_flat = na.replace(" ", "")
        nb_flat = nb.replace(" ", "")
        seq = SequenceMatcher(None, na_flat, nb_flat).ratio()
        if seq >= 0.72:
            return max(jaccard, seq * 0.94)
    return jaccard


def match_header_key(target: str, candidates: list[str], min_score: float = 0.65) -> str | None:
    scores = sorted(((header_similarity(target, key), key) for key in set(candidates)), reverse=True)
    if not scores or scores[0][0] < min_score:
        return None
    # An ambiguous label must never choose a person's value by list order.
    if len(scores) > 1 and abs(scores[0][0] - scores[1][0]) < 0.05:
        return None
    return scores[0][1]


def assess_text_quality(words, page_rect, images) -> dict:
    """Assess observable extraction coverage, not OCR recognition confidence.

    ``images`` accepts ``page.get_image_info()`` dictionaries or rectangles.
    A few vector labels do not establish that a large raster form is readable.
    """
    page = fitz.Rect(page_rect)
    page_area = max(1.0, page.get_area())
    clean = [w for w in words if len(w) >= 5 and str(w[4]).strip()]
    rects = []
    for image in images:
        box = image.get("bbox") if isinstance(image, dict) else image
        if box is None:
            continue
        rect = fitz.Rect(box) & page
        if not rect.is_empty:
            rects.append(rect)
    # Union area via vertical strips; overlapping images must not inflate coverage.
    xs = sorted({x for rect in rects for x in (rect.x0, rect.x1)})
    image_area = 0.0
    for left, right in zip(xs, xs[1:]):
        bands = sorted((r.y0, r.y1) for r in rects if r.x0 < right and r.x1 > left)
        end = float("-inf")
        for top, bottom in bands:
            image_area += (right - left) * max(0.0, bottom - max(top, end))
            end = max(end, bottom)
    characters = sum(len(str(w[4]).strip()) for w in clean)
    bad_characters = sum(str(w[4]).count("\ufffd") for w in clean)
    text_area = sum((fitz.Rect(w[:4]) & page).get_area() for w in clean)
    warnings = []
    if len(clean) < 3:
        warnings.append("Little or no native text was extracted; OCR is needed.")
    if bad_characters:
        warnings.append("Native text contains replacement characters; verify all extracted values.")
    low_coverage_images = 0
    for rect in rects:
        if rect.get_area() / page_area < 0.15:
            continue
        occupied = set()
        for word in clean:
            box = fitz.Rect(word[:4]) & rect
            if box.is_empty:
                continue
            for row in range(8):
                for col in range(8):
                    cell = fitz.Rect(rect.x0 + col * rect.width / 8, rect.y0 + row * rect.height / 8,
                                     rect.x0 + (col + 1) * rect.width / 8, rect.y0 + (row + 1) * rect.height / 8)
                    if box.intersects(cell):
                        occupied.add((row, col))
        if len(occupied) < 24:
            low_coverage_images += 1
    if low_coverage_images:
        warnings.append("Large raster regions have sparse native text; extraction may omit scanned fields.")
    return {
        "needs_ocr": len(clean) < 3 or bool(bad_characters) or bool(low_coverage_images),
        "native_word_count": len(clean), "native_character_count": characters,
        "image_count": len(rects), "image_area_ratio": min(1.0, image_area / page_area),
        "text_area_ratio": min(1.0, text_area / page_area),
        "low_coverage_image_count": low_coverage_images, "warnings": warnings,
    }


def _merge_page_words(native, recognized):
    """Prefer native glyphs wherever OCR overlaps; retain OCR-only regions."""
    merged = list(native)
    for word in recognized:
        box = fitz.Rect(word[:4])
        duplicate = False
        for existing in merged:
            other = fitz.Rect(existing[:4])
            overlap = (box & other).get_area()
            smaller = min(box.get_area(), other.get_area())
            if smaller > 0 and overlap / smaller >= 0.5:
                duplicate = True
                break
        if not duplicate:
            merged.append(word)
    return sorted(merged, key=lambda word: (word[1], word[0]))


def extract_page_words(pdf_doc, pno: int, *, dpi: int = 300,
                       precomputed_ocr: dict | None = None,
                       img_w: float = 0.0) -> tuple[list[tuple[float, float, float, float, str]], bool]:
    """Read native and OCR words without adding an OCR layer to the document."""
    raw = pdf_doc.words(pno)
    clean = [(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
             for w in raw if len(w) >= 5 and str(w[4]).strip()]
    page = pdf_doc.doc[pno]
    quality = assess_text_quality(clean, page.rect, page.get_image_info())
    if not quality["needs_ocr"] and precomputed_ocr is None:
        return clean, False

    data = precomputed_ocr
    if data is None and _winocr.available():
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        fd, png = tempfile.mkstemp(prefix="pdfstudio_xfer_", suffix=".png")
        os.close(fd)
        try:
            pix.save(png)
            data = _winocr.recognize(png)
        finally:
            os.unlink(png)
        img_w = float(pix.width)
    if data is not None:
        if data.get("ok") is False:
            raise RuntimeError(data.get("error") or "OCR could not read this page")
        scale = page.rect.width / max(1.0, float(data.get("width") or img_w or page.rect.width))
        out = []
        for line in data.get("lines", []):
            for word in line.get("words", []):
                text = str(word.get("t") or "").strip()
                x, y = float(word["x"]), float(word["y"])
                width, height = float(word["w"]), float(word["h"])
                if text and width > 0 and height > 0:
                    out.append((x * scale, y * scale, (x + width) * scale, (y + height) * scale, text))
        return _merge_page_words(clean, out), True

    if pdf_doc.ocr_available():
        # TextPage OCR is read-only, unlike PdfDoc.ocr_page's inserted layer.
        textpage = page.get_textpage_ocr(dpi=dpi, full=True)
        recognized = [tuple(w[:4]) + (str(w[4]).strip(),) for w in page.get_text("words", textpage=textpage)
                      if str(w[4]).strip()]
        return _merge_page_words(clean, recognized), True
    return clean, False


def _group_lines(words: list[tuple[float, float, float, float, str]]) -> list[dict]:
    if not words:
        return []
    heights = sorted(max(2.0, w[3] - w[1]) for w in words)
    med_h = heights[len(heights) // 2]
    tol = max(3.5, med_h * 0.55)

    ordered = sorted(words, key=lambda w: ((w[1] + w[3]) * 0.5, w[0]))
    lines: list[dict] = []
    for w in ordered:
        ymid = (w[1] + w[3]) * 0.5
        if lines and abs(ymid - lines[-1]["ymid"]) <= tol:
            ln = lines[-1]
            ln["words"].append(w)
            ln["y0"] = min(ln["y0"], w[1])
            ln["y1"] = max(ln["y1"], w[3])
            n = len(ln["words"])
            ln["ymid"] = (ln["ymid"] * (n - 1) + ymid) / n
        else:
            lines.append({"y0": w[1], "y1": w[3], "ymid": ymid, "words": [w]})

    for ln in lines:
        ln["words"].sort(key=lambda w: w[0])
        ln["h"] = max(2.0, ln["y1"] - ln["y0"])
        ln["text"] = " ".join(w[4] for w in ln["words"])
    return lines


def _split_line_segments(words: list[tuple], gap_factor: float = 2.0) -> list[dict]:
    if not words:
        return []
    heights = [max(2.0, w[3] - w[1]) for w in words]
    med_h = sorted(heights)[len(heights) // 2]
    gap = max(10.0, med_h * gap_factor)

    segs: list[list[tuple]] = [[words[0]]]
    for w in words[1:]:
        prev = segs[-1][-1]
        if w[0] - prev[2] > gap:
            segs.append([w])
        else:
            segs[-1].append(w)

    out = []
    for grp in segs:
        out.append({
            "x0": grp[0][0],
            "x1": grp[-1][2],
            "y0": min(w[1] for w in grp),
            "y1": max(w[3] for w in grp),
            "xmid": (grp[0][0] + grp[-1][2]) * 0.5,
            "text": " ".join(w[4] for w in grp),
            "words": grp,
        })
    return out


def _detect_grid_lines(page) -> tuple[list[tuple[float, float, float]], list[float]]:
    """Extract vertical segments (x, y0, y1) and horizontal y positions from PDF drawings."""
    v_segs: list[tuple[float, float, float]] = []
    ys: list[float] = []
    try:
        drawings = page.get_drawings() or []
    except Exception:
        drawings = []
    for d in drawings:
        rect = d.get("rect")
        if rect is not None:
            if rect.width > 120 and rect.height <= 2.5:
                ys.append((rect.y0 + rect.y1) * 0.5)
            elif rect.height > 20 and rect.width <= 2.5:
                v_segs.append(((rect.x0 + rect.x1) * 0.5, rect.y0, rect.y1))
        for it in d.get("items") or []:
            op = it[0]
            if op == "l":
                p1, p2 = it[1], it[2]
                if abs(p1.y - p2.y) < 1.5 and abs(p1.x - p2.x) > 120:
                    ys.append((p1.y + p2.y) * 0.5)
                elif abs(p1.x - p2.x) < 1.5 and abs(p1.y - p2.y) > 20:
                    v_segs.append(((p1.x + p2.x) * 0.5, min(p1.y, p2.y), max(p1.y, p2.y)))
            elif op == "re":
                r = it[1]
                if r.width > 120 and r.height > 8:
                    ys.extend([r.y0, r.y1])
                    v_segs.append((r.x0, r.y0, r.y1))
                    v_segs.append((r.x1, r.y0, r.y1))

    h_out: list[float] = []
    for v in sorted(ys):
        if not h_out or v - h_out[-1] > 2.5:
            h_out.append(v)
    return v_segs, h_out


def _v_xs_for_band(v_segs: list[tuple[float, float, float]], y_top: float, y_bot: float) -> list[float]:
    xs = [
        x for x, y0, y1 in v_segs
        if min(y1, y_bot) - max(y0, y_top) >= 12.0
    ]
    out: list[float] = []
    for x in sorted(xs):
        if not out or x - out[-1] > 2.5:
            out.append(x)
    return out


def _parse_marker_tokens(words: list[tuple]) -> list[tuple[int, float, float, float]]:
    """Extract column-index markers like `(1)` (strict) or OCR-stripped `1 2 3` rows."""
    strict_re = re.compile(r"^\(\s*(\d{1,2})\s*\)$")
    strict: list[tuple[int, float, float, float]] = []
    for w in words:
        m = strict_re.match(w[4].strip())
        if m:
            n = int(m.group(1))
            if 1 <= n <= 25:
                strict.append((n, w[0], w[2], (w[0] + w[2]) * 0.5))
    if len(strict) >= 3:
        return strict

    # Relaxed OCR marker row: only small numbers / partial parens, NO multi-letter words
    if any(len(re.findall(r"[A-Za-z]", w[4])) >= 2 for w in words):
        return []
    loose_re = re.compile(r"^[\(\[\{]?\s*(\d{1,2})\s*[\)\]\}\.,]?$")
    loose: list[tuple[int, float, float, float]] = []
    for w in words:
        m = loose_re.match(w[4].strip())
        if m:
            n = int(m.group(1))
            if 1 <= n <= 20:
                loose.append((n, w[0], w[2], (w[0] + w[2]) * 0.5))
    if len(loose) >= 3 and len({m[0] for m in loose}) >= 3:
        return loose
    return []


def _collect_header_lines(lines: list[dict], idx: int) -> list[dict]:
    ref = lines[idx]
    hdr_lines = []
    for prev_i in range(max(0, idx - 3), idx):
        if ref["y0"] - lines[prev_i]["y1"] <= max(28.0, ref["h"] * 3.4):
            txt_low = lines[prev_i]["text"].lower()
            if ":" in txt_low or "kartu keluarga" in txt_low:
                continue
            # Also avoid pulling in KV lines where OCR omitted `:`
            if any(k in normalize_header(txt_low) for k in ("nama kepala keluarga", "kecamatan", "kabupaten kota", "provinsi", "desa kelurahan", "alamat")):
                continue
            hdr_lines.append(lines[prev_i])
    return hdr_lines


def _build_raster_columns(hdr_lines: list[dict], markers: list[tuple[int, float, float, float]], page_w: float) -> list[dict]:
    """Infer non-overlapping table columns for raster/scanned pages using both header segments and markers."""
    clusters: list[dict] = []

    # Process from bottom-most header row upward so leaf columns stay separate under spanning group titles
    for hl in reversed(hdr_lines):
        segs = _split_line_segments(hl["words"], gap_factor=1.35)
        for seg in segs:
            txt = seg["text"].strip()
            if not txt or re.fullmatch(r"[\.\-_,;:]+", txt):
                continue
            overlapping = [
                c for c in clusters
                if not (seg["x1"] + 4.0 < c["x0"] or seg["x0"] - 4.0 > c["x1"])
            ]
            if not overlapping:
                clusters.append({
                    "x0": seg["x0"],
                    "x1": seg["x1"],
                    "xmid": seg["xmid"],
                    "parts": [(hl["y0"], txt)],
                    "num": None,
                })
            elif len(overlapping) == 1:
                c = overlapping[0]
                c["x0"] = min(c["x0"], seg["x0"])
                c["x1"] = max(c["x1"], seg["x1"])
                c["xmid"] = (c["x0"] + c["x1"]) * 0.5
                c["parts"].append((hl["y0"], txt))
            # If >=2 overlapping leaf clusters exist, this upper segment is a spanning parent header
            # (e.g. "Nama Orang Tua" above "Ayah" & "Ibu"); skip merging the children together.

    # Incorporate markers: add columns for headers OCR missed, or split spanning parent clusters
    clusters.sort(key=lambda c: c["xmid"])
    if markers:
        new_clusters: list[dict] = []
        used_markers: set[int] = set()
        for c in clusters:
            inside = [
                (mi, m) for mi, m in enumerate(markers)
                if c["x0"] - 8.0 <= m[3] <= c["x1"] + 8.0
            ]
            if len(inside) >= 2:
                # Split spanning cluster across the markers inside it
                for idx_in, (mi, m) in enumerate(inside):
                    used_markers.add(mi)
                    sx0 = c["x0"] if idx_in == 0 else (inside[idx_in - 1][1][3] + m[3]) * 0.5
                    sx1 = c["x1"] if idx_in == len(inside) - 1 else (m[3] + inside[idx_in + 1][1][3]) * 0.5
                    raw_name = " ".join(p[1] for p in sorted(c["parts"], key=lambda p: p[0])).strip()
                    new_clusters.append({
                        "x0": sx0, "x1": sx1, "xmid": m[3],
                        "parts": [(0.0, f"{raw_name} ({m[0]})" if raw_name else f"Kolom {m[0]}")],
                        "num": m[0],
                    })
            else:
                if len(inside) == 1:
                    mi, m = inside[0]
                    used_markers.add(mi)
                    c["num"] = m[0]
                new_clusters.append(c)

        for mi, m in enumerate(markers):
            if mi not in used_markers:
                new_clusters.append({
                    "x0": m[1], "x1": m[2], "xmid": m[3],
                    "parts": [], "num": m[0],
                })
        clusters = new_clusters

    clusters.sort(key=lambda c: c["xmid"])
    # Drop spanning KK group titles ("Nama Orang Tua" / "Dokumen Imigrasi") when adjacent numbered sub-markers exist
    _KK_PARENT_DEFAULTS = {12: "No. Paspor", 13: "No. KITAP", 14: "Ayah", 15: "Ibu"}
    if markers:
        filtered: list[dict] = []
        for c in clusters:
            raw_c = " ".join(p[1] for p in sorted(c["parts"], key=lambda p: p[0])).strip()
            norm_flat = normalize_header(raw_c).replace(" ", "")
            is_parent = (
                c["num"] is None
                and c["x0"] > page_w * 0.35
                and (
                    "orangtua" in norm_flat
                    or "oraritu" in norm_flat
                    or "imigra" in norm_flat
                    or SequenceMatcher(None, norm_flat, "namaorangtua").ratio() >= 0.68
                    or SequenceMatcher(None, norm_flat, "dokumenimigrasi").ratio() >= 0.68
                )
            )
            if is_parent:
                continue
            filtered.append(c)
        clusters = filtered

    cols: list[dict] = []
    for i, c in enumerate(clusters):
        cx0 = max(0.0, c["x0"] - 25.0) if i == 0 else (clusters[i - 1]["x1"] + c["x0"]) * 0.5
        if i > 0 and cx0 <= clusters[i - 1]["xmid"]:
            cx0 = (clusters[i - 1]["xmid"] + c["xmid"]) * 0.5
        cx1 = page_w if i == len(clusters) - 1 else (c["x1"] + clusters[i + 1]["x0"]) * 0.5
        if i < len(clusters) - 1 and cx1 >= clusters[i + 1]["xmid"]:
            cx1 = (c["xmid"] + clusters[i + 1]["xmid"]) * 0.5
        raw_name = " ".join(p[1] for p in sorted(c["parts"], key=lambda p: p[0])).strip()
        num = c["num"] if c["num"] is not None else (i + 1)
        if raw_name:
            clean_name = _canonical_label(raw_name, _TABLE_KNOWN_KEYS)
        elif num in _KK_PARENT_DEFAULTS:
            clean_name = _KK_PARENT_DEFAULTS[num]
        else:
            clean_name = f"Kolom {num}"
        if clean_name.lower() in ("no", "no.") and i > 0:
            clean_name = f"Kolom {num}"
        cols.append({
            "num": num, "x0": cx0, "x1": cx1,
            "xmid": (cx0 + cx1) * 0.5, "name": clean_name or f"Kolom {num}",
        })
    return cols


def _snap_raster_splits(cols: list[dict], data_lines: list[dict]) -> None:
    """Shift raster column dividers slightly into whitespace gaps between data words."""
    if len(cols) < 2 or not data_lines:
        return
    words = [w for ln in data_lines for w in ln["words"]]
    if not words:
        return
    for i in range(len(cols) - 1):
        nom = cols[i]["x1"]
        lo = max(cols[i]["xmid"] - 10.0, nom - 26.0)
        hi = min(cols[i + 1]["xmid"] + 10.0, nom + 26.0)
        if hi <= lo + 2.0:
            continue
        best_x = nom
        best_score = (10**6, 10**6.0)
        step = max(1.0, (hi - lo) / 26.0)
        x = lo
        while x <= hi + 0.01:
            crosses = sum(1 for w in words if w[0] < x < w[2])
            score = (crosses, abs(x - nom))
            if score < best_score:
                best_score = score
                best_x = x
            x += step
        cols[i]["x1"] = best_x
        cols[i + 1]["x0"] = best_x
    for c in cols:
        c["xmid"] = (c["x0"] + c["x1"]) * 0.5


def _find_table_sections(lines: list[dict], page_w: float, v_segs: list[tuple[float, float, float]]) -> list[dict]:
    """Locate table sections via numbered column rows OR multi-column table header rows."""
    raw_secs: list[dict] = []

    for idx, ln in enumerate(lines):
        markers = _parse_marker_tokens(ln["words"])
        if not markers:
            continue
        hdr_lines = _collect_header_lines(lines, idx)
        raw_secs.append({
            "marker_idx": idx,
            "markers": markers,
            "hdr_lines": hdr_lines,
            "header_y0": hdr_lines[0]["y0"] if hdr_lines else ln["y0"],
            "marker_y1": ln["y1"],
            "data_start": idx + 1,
        })

    # Fallback: detect multi-column known-header rows even if OCR dropped all `(1) (2) (3)` markers
    for idx, ln in enumerate(lines):
        if any(s["header_y0"] - 8.0 <= ln["y0"] <= s["marker_y1"] + 8.0 for s in raw_secs):
            continue
        segs = _split_line_segments(ln["words"], gap_factor=1.35)
        if len(segs) < 3:
            continue
        known_hits = sum(1 for s in segs if match_header_key(s["text"], _TABLE_KNOWN_KEYS, min_score=0.72))
        if known_hits >= 3:
            # Include optional immediate sub-header line (`Kelamin`, `Dalam Keluarga`, etc.)
            hdr_lines = [ln]
            last_idx = idx
            if idx + 1 < len(lines):
                nxt = lines[idx + 1]
                if nxt["y0"] - ln["y1"] <= max(16.0, ln["h"] * 1.8):
                    nxt_low = normalize_header(nxt["text"])
                    if any(tok in nxt_low for tok in ("kelamin", "lahir", "keluarga", "paspor", "kitap", "ayah", "ibu")) and not any(re.search(r"\d{4,}", w[4]) for w in nxt["words"]):
                        hdr_lines.append(nxt)
                        last_idx = idx + 1
            raw_secs.append({
                "marker_idx": last_idx,
                "markers": [],
                "hdr_lines": hdr_lines,
                "header_y0": hdr_lines[0]["y0"],
                "marker_y1": hdr_lines[-1]["y1"],
                "data_start": last_idx + 1,
            })

    raw_secs.sort(key=lambda s: s["header_y0"])

    sections: list[dict] = []
    for si, sec in enumerate(raw_secs):
        start_i = sec.get("data_start", sec["marker_idx"] + 1)
        end_i = len(lines)
        y_end = lines[-1]["y1"] if lines else sec["marker_y1"] + 200.0
        if si + 1 < len(raw_secs):
            nxt_hdr_y = raw_secs[si + 1]["header_y0"]
            y_end = nxt_hdr_y - 4.0
            for li in range(start_i, len(lines)):
                if lines[li]["y0"] >= nxt_hdr_y - 2.0:
                    end_i = li
                    break

        v_xs = _v_xs_for_band(v_segs, sec["header_y0"], y_end)
        markers = sec["markers"]
        if len(v_xs) >= 4 and len(markers) >= 3:
            cols: list[dict] = []
            for mi, (num, mx0, mx1, mxmid) in enumerate(markers):
                lefts = [x for x in v_xs if x <= mxmid]
                rights = [x for x in v_xs if x >= mxmid]
                cx0 = lefts[-1] if lefts else (0.0 if mi == 0 else (markers[mi - 1][3] + mxmid) * 0.5)
                cx1 = rights[0] if rights else (page_w if mi == len(markers) - 1 else (mxmid + markers[mi + 1][3]) * 0.5)
                cols.append({"num": num, "x0": cx0, "x1": cx1, "xmid": (cx0 + cx1) * 0.5, "name": ""})
            for hl in sec["hdr_lines"]:
                for w in hl["words"]:
                    wxmid = (w[0] + w[2]) * 0.5
                    target_col = min(cols, key=lambda c: abs(wxmid - c["xmid"]) if (c["x0"] - 4 <= wxmid <= c["x1"] + 4) else 1e9)
                    if target_col["x0"] - 8 <= wxmid <= target_col["x1"] + 8:
                        t = w[4].strip()
                        if t.lower() in ("no", "no.") and target_col["num"] != 1:
                            continue
                        target_col["name"] = (target_col["name"] + " " + t).strip()
            for c in cols:
                c["name"] = _canonical_label(c["name"], _TABLE_KNOWN_KEYS) if c["name"] else f"Kolom {c['num']}"
        elif len(v_xs) >= 4 and not markers:
            # Blank/markerless table WITH vector grid lines
            cols = []
            for i in range(len(v_xs) - 1):
                cx0, cx1 = v_xs[i], v_xs[i + 1]
                name = ""
                for hl in sec["hdr_lines"]:
                    ws = [w[4].strip() for w in hl["words"] if cx0 - 2 <= (w[0] + w[2]) * 0.5 <= cx1 + 2]
                    if ws:
                        name = (name + " " + " ".join(ws)).strip()
                if name or (cx1 - cx0 >= 28.0):
                    cols.append({
                        "num": len(cols) + 1, "x0": cx0, "x1": cx1,
                        "xmid": (cx0 + cx1) * 0.5,
                        "name": _canonical_label(name, _TABLE_KNOWN_KEYS) if name else f"Kolom {len(cols) + 1}",
                    })
        else:
            cols = _build_raster_columns(sec["hdr_lines"], markers, page_w)
            _snap_raster_splits(cols, lines[start_i:end_i])

        if not cols:
            continue
        sections.append({
            "marker_idx": sec["marker_idx"],
            "header_y0": sec["header_y0"],
            "marker_y1": sec["marker_y1"],
            "cols": cols,
            "data_range": (start_i, end_i),
        })
    return sections


def _extract_kv_pairs(lines: list[dict], first_table_y: float | None) -> list[tuple[str, str]]:
    kv: list[tuple[str, str]] = []
    seen: set[str] = set()

    def _add_kv(raw_k: str, raw_v: str, *, allow_canon: bool = True) -> None:
        k = " ".join(raw_k.split()).strip(" .:-•·")
        v = " ".join(raw_v.split()).strip(" :•·")
        if not k or not v or len(k) > 40:
            return
        if allow_canon and k.lower() not in ("no", "no."):
            k = _canonical_label(k, _KV_KNOWN_KEYS)
        nk = normalize_header(k)
        if nk and nk not in seen:
            kv.append((k, v))
            seen.add(nk)

    for ln in lines:
        if first_table_y is not None and ln["y0"] >= first_table_y - 4.0:
            # Also check footer dates below tables (`Dikeluarkan Tanggal: ...`)
            if "tanggal" not in ln["text"].lower():
                continue
        txt = ln["text"].strip()
        if "kartu keluarga" in txt.lower():
            continue
        # Handle `No. 3216021212102520`
        m_no = re.search(r"\bNo\.?\s*[:\-]?\s*([0-9][0-9\s\-]{5,})", txt, re.IGNORECASE)
        if m_no and "no" not in seen:
            num = re.sub(r"\s+", "", m_no.group(1))
            if len(num) >= 6:
                kv.append(("No.", num))
                seen.add("no")
                continue

        segs = _split_line_segments(ln["words"], gap_factor=1.65)
        # Merge `"Label"` + `": Value"` pairs
        merged: list[str] = []
        for s in segs:
            t = s["text"].strip()
            if not t:
                continue
            if merged and (t.startswith((":", "•", "·")) or merged[-1].endswith((":", "•", "·"))):
                merged[-1] = (merged[-1].rstrip("•·") + (" : " if merged[-1].endswith(("•", "·")) else " ") + t.lstrip("•·")).strip()
            else:
                merged.append(t)

        # Pair consecutive segments or split inline `[Known Label] [Value]` when OCR dropped `:`
        i = 0
        while i < len(merged):
            seg_txt = merged[i]
            if ":" in seg_txt:
                k, v = seg_txt.split(":", 1)
                _add_kv(k, v)
                i += 1
                continue

            # Try inline `[Known Label] [Value]` first when prefix matches BETTER than whole segment
            whole_key = match_header_key(seg_txt, _KV_KNOWN_KEYS, min_score=0.62)
            whole_score = header_similarity(seg_txt, whole_key) if whole_key else 0.0
            parts = seg_txt.split()
            split_done = False
            for split_n in range(min(3, len(parts) - 1), 0, -1):
                cand_k = " ".join(parts[:split_n])
                cand_v = " ".join(parts[split_n:])
                m_in = match_header_key(cand_k, _KV_KNOWN_KEYS, min_score=0.70)
                if m_in and cand_v:
                    in_score = header_similarity(cand_k, m_in)
                    if in_score > whole_score + 0.05 and not match_header_key(cand_v, _KV_KNOWN_KEYS, min_score=0.65):
                        _add_kv(m_in, cand_v)
                        split_done = True
                        break
            if split_done:
                i += 1
                continue

            # Otherwise if segment itself matches a known form KV label -> consume next segment if it isn't another label
            if whole_key and len(seg_txt) <= 32:
                if i + 1 < len(merged):
                    nxt_txt = merged[i + 1]
                    nxt_look = match_header_key(nxt_txt, _KV_KNOWN_KEYS, min_score=0.60)
                    nxt_flat_sc = max(
                        (SequenceMatcher(None, normalize_header(nxt_txt).replace(" ", ""), k.replace(" ", "")).ratio()
                         for k in _KV_KNOWN_KEYS),
                        default=0.0,
                    )
                    if not nxt_look and nxt_flat_sc < 0.64:
                        _add_kv(whole_key, nxt_txt)
                        i += 2
                        continue
                i += 1
                continue
            i += 1
    return kv


def parse_document_data(pdf_doc, pno: int, *, precomputed_ocr: dict | None = None,
                        img_w: float = 0.0) -> ExtractedData:
    """Scan a page (native text or OCR) and return structured Header Key-Values + Column-Named Table."""
    # Diagnostics retain the pre-OCR observations and report actual OCR outcomes.
    words, used_ocr = extract_page_words(pdf_doc, pno, precomputed_ocr=precomputed_ocr, img_w=img_w)
    original_page = pdf_doc.doc[pno]
    diagnostics = assess_text_quality(pdf_doc.words(pno), original_page.rect, original_page.get_image_info())
    page = pdf_doc.doc[pno]
    lines = _group_lines(words)
    diagnostics["used_ocr"] = used_ocr
    diagnostics["extracted_word_count"] = len(words)
    if diagnostics["needs_ocr"] and not used_ocr:
        diagnostics["warnings"].append("OCR is unavailable; the review contains native text only and may be incomplete.")
    if used_ocr:
        diagnostics["warnings"].append("OCR text is not verified. Review names, numbers and empty fields before transfer.")
    if not words:
        diagnostics["warnings"].append("No readable text was found. No personal data has been inferred.")
    v_segs, _h_ys = _detect_grid_lines(page)
    sections = _find_table_sections(lines, page.rect.width, v_segs)
    first_table_y = sections[0]["header_y0"] if sections else None
    kv = _extract_kv_pairs(lines, first_table_y)

    all_headers: list[str] = []
    merged_rows: list[dict[str, str]] = []

    for sec in sections:
        cols = sec["cols"]
        for c in cols:
            if c["name"] not in all_headers:
                all_headers.append(c["name"])
        start_i, end_i = sec["data_range"]
        sec_row_idx = 0
        for li in range(start_i, end_i):
            ln = lines[li]
            txt_low = ln["text"].lower()
            if "dikeluarkan tanggal" in txt_low or "kepala dinas" in txt_low:
                continue
            # Assign words to columns
            row_map: dict[str, list[str]] = {}
            row_num_token = None
            for w in ln["words"]:
                wxmid = (w[0] + w[2]) * 0.5
                # Skip leading row index (`1`, `2`, ...) before col 1
                if wxmid < cols[0]["x0"] - 2.0 and re.fullmatch(r"\d{1,2}\.?", w[4]):
                    row_num_token = int(w[4].rstrip("."))
                    continue
                best_c = None
                for c in cols:
                    if c["x0"] - 4.0 <= wxmid <= c["x1"] + 4.0:
                        best_c = c
                        break
                if best_c is None:
                    best_c = min(cols, key=lambda c: abs(wxmid - c["xmid"]))
                row_map.setdefault(best_c["name"], []).append(w[4])

            clean_row = {k: " ".join(v).strip() for k, v in row_map.items()}
            # Skip completely empty / dash-only placeholder rows
            meaningful = [v for v in clean_row.values() if v and v not in ("-", "—", ".")]
            if not meaningful:
                continue

            target_idx = (row_num_token - 1) if (row_num_token is not None and row_num_token >= 1) else sec_row_idx
            while len(merged_rows) <= target_idx:
                merged_rows.append({})
            merged_rows[target_idx].update(clean_row)
            sec_row_idx += 1

    # Remove trailing empty rows if any
    merged_rows = [r for r in merged_rows if any(v and v != "-" for v in r.values())]

    return ExtractedData(
        source_name=os.path.basename(pdf_doc.path or "Dokumen"),
        page=pno,
        key_values=kv,
        table_headers=all_headers,
        table_rows=merged_rows,
        raw_lines=[ln["text"] for ln in lines],
        used_ocr=used_ocr,
        diagnostics=diagnostics,
    )


def _fit_fontsize(text: str, box_w: float, max_size: float = 9.0, min_size: float = 5.5) -> float:
    t = (text or "").strip()
    if not t:
        return max_size
    size = max_size
    while size > min_size:
        w = fitz.get_text_length(t, fontname="helv", fontsize=size)
        if w <= max(12.0, box_w - 4.0):
            return size
        size -= 0.5
    return min_size


def plan_template_fill(source: ExtractedData, target_doc, target_pno: int, *,
                       precomputed_ocr: dict | None = None,
                       img_w: float = 0.0) -> list[FillPlacement]:
    """Map *source* extracted data onto *target_doc* page *target_pno* by matching header/label names."""
    placements: list[FillPlacement] = []
    if not target_doc or not target_doc.is_open:
        return placements

    # 1. If target has interactive AcroForm widgets, map to matching field names/labels
    widgets = target_doc.widgets(target_pno)
    if widgets:
        flat_kv = {k: v for k, v in source.key_values}
        kv_keys = list(flat_kv.keys())
        for w in widgets:
            wlabel = w.get("label") or w.get("name") or ""
            m_kv = match_header_key(wlabel, kv_keys)
            if m_kv:
                value = str(flat_kv[m_kv] or "").strip()
                exact = normalize_header(wlabel) == normalize_header(m_kv)
                placements.append(FillPlacement(
                    kind="widget", row_label="Form", source_header=m_kv,
                    target_header=wlabel, page=target_pno, rect=w.get("rect"),
                    text=value, widget_name=w["name"], enabled=bool(value) and exact,
                    status="Cocok (Form)" if value and exact else ("Review suggested match" if value else "Empty source value"),
                ))
            else:
                placements.append(FillPlacement(
                    kind="unmatched", row_label="Form", source_header="-",
                    target_header=wlabel, page=target_pno, rect=w.get("rect"),
                    text="", widget_name=w["name"], enabled=False,
                    status="Kosong (tidak ada di sumber)",
                ))
        if placements:
            return placements

    # 2. Scan target page text/OCR + vector lines
    words, _used_ocr = extract_page_words(target_doc, target_pno, precomputed_ocr=precomputed_ocr, img_w=img_w)
    page = target_doc.doc[target_pno]
    lines = _group_lines(words)
    v_segs, h_ys = _detect_grid_lines(page)
    sections = _find_table_sections(lines, page.rect.width, v_segs)
    first_table_y = sections[0]["header_y0"] if sections else None

    # 2a. Key-Value blank spots (labels with empty value after `:` or blank box beside label)
    kv_dict = {k: v for k, v in source.key_values}
    kv_keys = list(kv_dict.keys())
    # Recognition asks whether a segment is a label, not which source value to
    # choose. Canonical aliases appearing in both vocabularies are one label.
    label_keys = sorted({normalize_header(key) for key in kv_keys + _KV_KNOWN_KEYS})
    used_kv_targets: set[str] = set()
    for ln in lines:
        if first_table_y is not None and ln["y0"] >= first_table_y - 4.0:
            continue
        segs = _split_line_segments(ln["words"], gap_factor=2.2)
        for si, s in enumerate(segs):
            txt = s["text"].strip()
            if txt.endswith((":", "•", "·")):
                lbl = txt.rstrip(":•·").strip()
            elif txt in ("No.", "No"):
                lbl = "No."
            elif ":" in txt and not txt.split(":", 1)[1].strip():
                lbl = txt.split(":", 1)[0].strip()
            else:
                # Also match blank labels where OCR dropped `:` (when no value segment follows it)
                m_blank = match_header_key(txt, label_keys, min_score=0.72)
                if not m_blank or len(txt) > 35:
                    continue
                if si + 1 < len(segs) and not match_header_key(segs[si + 1]["text"], label_keys, min_score=0.72):
                    # Next segment is already a populated value (or not a blank label) -> don't overwrite unless empty
                    continue
                lbl = txt
            m_kv = match_header_key(lbl, kv_keys)
            nl = normalize_header(lbl)
            if m_kv and nl not in used_kv_targets:
                used_kv_targets.add(nl)
                rx0 = s["x1"] + 6.0
                rx1 = (segs[si + 1]["x0"] - 8.0) if (si + 1 < len(segs)) else (page.rect.width - 24.0)
                if rx1 - rx0 < 40.0:
                    rx1 = rx0 + 180.0
                val = kv_dict[m_kv]
                placements.append(FillPlacement(
                    kind="kv", row_label="Header", source_header=m_kv,
                    target_header=lbl, page=target_pno,
                    rect=(rx0, ln["y0"] - 1.0, rx1, ln["y1"] + 3.0),
                    text=val, fontsize=_fit_fontsize(val, rx1 - rx0, max_size=min(13.0, ln["h"] * 1.05)),
                    enabled=bool(val.strip()) and normalize_header(lbl) == normalize_header(m_kv),
                    status="Cocok" if normalize_header(lbl) == normalize_header(m_kv) else "Review suggested match",
                ))
            elif not m_kv and lbl and nl not in used_kv_targets:
                used_kv_targets.add(nl)
                placements.append(FillPlacement(
                    kind="unmatched", row_label="Header", source_header="—",
                    target_header=lbl, page=target_pno, rect=None, text="",
                    enabled=False, status="Empty (no matching source field)",
                ))

    # 2b. Table column mapping
    for si, sec in enumerate(sections):
        start_i, end_i = sec["data_range"]
        # Determine row y-bands from horizontal grid lines OR row-number tokens (`1`, `2`, ...)
        row_ys: list[tuple[float, float]] = []
        sec_h_ys = [y for y in h_ys if sec["marker_y1"] - 1.0 <= y <= (lines[end_i - 1]["y1"] + 24.0 if end_i > start_i else page.rect.height)]
        if len(sec_h_ys) >= 2:
            for yi in range(len(sec_h_ys) - 1):
                if 7.0 <= sec_h_ys[yi + 1] - sec_h_ys[yi] <= 40.0:
                    row_ys.append((sec_h_ys[yi], sec_h_ys[yi + 1]))
        if not row_ys:
            for li in range(start_i, end_i):
                ln = lines[li]
                if ln["words"] and re.fullmatch(r"\d{1,2}\.?", ln["words"][0][4]):
                    row_ys.append((ln["y0"] - 1.0, ln["y1"] + 2.0))
        if not row_ys and source.table_rows:
            # Synthesize even row bands when target template is a raster scan with blank rows
            row_h = max(10.0, min(20.0, (sec["marker_y1"] - sec["header_y0"]) * 0.55))
            y_lim = sections[si + 1]["header_y0"] - 4.0 if si + 1 < len(sections) else (page.rect.height * 0.9)
            cur_y = sec["marker_y1"] + 2.0
            for _ri in range(len(source.table_rows)):
                if cur_y + row_h > y_lim:
                    break
                row_ys.append((cur_y, cur_y + row_h))
                cur_y += row_h

        for c in sec["cols"]:
            col_name = c["name"]
            if normalize_header(col_name) == "no" and c["x1"] - c["x0"] < 35.0:
                continue
            matched_src = match_header_key(col_name, source.table_headers)
            if not matched_src:
                placements.append(FillPlacement(
                    kind="unmatched", row_label="Kolom",
                    source_header="—", target_header=col_name,
                    page=target_pno, rect=None, text="",
                    enabled=False, status="Kosong (tidak ada di sumber)",
                ))
                continue

            for r_idx, row in enumerate(source.table_rows):
                if r_idx >= len(row_ys):
                    break
                val = (row.get(matched_src) or "").strip()
                if not val or val == "-":
                    continue
                ry0, ry1 = row_ys[r_idx]
                cx0, cx1 = c["x0"] + 2.5, c["x1"] - 2.5
                fsize = _fit_fontsize(val, cx1 - cx0, max_size=min(9.0, max(6.0, (ry1 - ry0) * 0.68)))
                placements.append(FillPlacement(
                    kind="table", row_label=f"Baris {r_idx + 1}",
                    source_header=matched_src, target_header=col_name,
                    page=target_pno, rect=(cx0, ry0 + 1.0, cx1, ry1 - 0.5),
                    text=val, fontsize=fsize,
                    enabled=normalize_header(col_name) == normalize_header(matched_src),
                    status="Cocok" if normalize_header(col_name) == normalize_header(matched_src) else "Review suggested match",
                ))

    return placements


def apply_placements(pdf_doc, placements: list[FillPlacement], *,
                     font: str = "Helvetica", color=(0.0, 0.0, 0.0)) -> int:
    """Write enabled placements onto *pdf_doc* and return count written."""
    written = 0
    for pl in placements:
        if not pl.enabled or pl.kind == "unmatched" or not (pl.text or "").strip():
            continue
        if pl.kind == "widget" and pl.widget_name:
            if pdf_doc.set_widget(pl.page, pl.widget_name, pl.text):
                written += 1
        elif pl.rect is not None:
            if pdf_doc.add_text(pl.page, pl.rect, pl.text, pl.fontsize, font=font, color=color):
                written += 1
    return written

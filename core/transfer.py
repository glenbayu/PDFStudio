"""Smart Scan & Header-Matched Form/Table Transfer engine."""
from __future__ import annotations

from dataclasses import dataclass, field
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


def normalize_header(text: str) -> str:
    s = (text or "").lower()
    s = re.sub(r"\(\s*\d+\s*\)", " ", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = " ".join(s.split())
    return _HEADER_ALIASES.get(s, s)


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
    return inter / union


def match_header_key(target: str, candidates: list[str], min_score: float = 0.65) -> str | None:
    best_key = None
    best_score = 0.0
    for c in candidates:
        sc = header_similarity(target, c)
        if sc > best_score:
            best_score = sc
            best_key = c
    return best_key if best_score >= min_score else None


def extract_page_words(pdf_doc, pno: int, *, dpi: int = 250,
                       precomputed_ocr: dict | None = None,
                       img_w: float = 0.0) -> tuple[list[tuple[float, float, float, float, str]], bool]:
    """Return [(x0, y0, x1, y1, text), ...] in PDF points + whether OCR ran."""
    raw = pdf_doc.words(pno)
    clean = [(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
             for w in raw if len(w) >= 5 and str(w[4]).strip()]
    if len(clean) >= 3:
        return clean, False

    page = pdf_doc.doc[pno]
    if precomputed_ocr is not None:
        iw = float(precomputed_ocr.get("width") or img_w or 1.0)
        scale = page.rect.width / max(1.0, iw)
        out = []
        for ln in precomputed_ocr.get("lines", []):
            for w in ln.get("words", []):
                t = str(w.get("t") or "").strip()
                if not t:
                    continue
                x, y = float(w["x"]), float(w["y"])
                ww, hh = float(w["w"]), float(w["h"])
                if ww > 0 and hh > 0:
                    out.append((x * scale, y * scale, (x + ww) * scale, (y + hh) * scale, t))
        return out, True

    if _winocr.available():
        pix = page.get_pixmap(dpi=dpi, alpha=False)
        fd, png = tempfile.mkstemp(prefix="pdfstudio_xfer_", suffix=".png")
        os.close(fd)
        try:
            pix.save(png)
            data = _winocr.recognize(png)
        finally:
            try:
                os.unlink(png)
            except Exception:
                pass
        img_w_eff = float(data.get("width") or pix.width or 1.0)
        scale = page.rect.width / max(1.0, img_w_eff)
        out = []
        for ln in data.get("lines", []):
            for w in ln.get("words", []):
                t = str(w.get("t") or "").strip()
                if not t:
                    continue
                x, y = float(w["x"]), float(w["y"])
                ww, hh = float(w["w"]), float(w["h"])
                if ww > 0 and hh > 0:
                    out.append((x * scale, y * scale, (x + ww) * scale, (y + hh) * scale, t))
        return out, True

    if pdf_doc.ocr_available():
        pdf_doc.ocr_page(pno, dpi=dpi)
        raw2 = pdf_doc.words(pno)
        return ([(float(w[0]), float(w[1]), float(w[2]), float(w[3]), str(w[4]).strip())
                 for w in raw2 if len(w) >= 5 and str(w[4]).strip()], True)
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
    xs = [x for x, y0, y1 in v_segs if y1 >= y_top - 4.0 and y0 <= y_bot + 4.0]
    out: list[float] = []
    for x in sorted(xs):
        if not out or x - out[-1] > 2.5:
            out.append(x)
    return out


def _find_table_sections(lines: list[dict], page_w: float, v_segs: list[tuple[float, float, float]]) -> list[dict]:
    """Locate table sections via numbered column rows like `(1) (2) (3)`."""
    marker_re = re.compile(r"^\(\s*(\d{1,2})\s*\)$")
    raw_secs: list[dict] = []

    for idx, ln in enumerate(lines):
        markers = []
        for w in ln["words"]:
            m = marker_re.match(w[4])
            if m:
                markers.append((int(m.group(1)), w[0], w[2], (w[0] + w[2]) * 0.5))
        if len(markers) < 3:
            continue

        hdr_lines = []
        for prev_i in range(max(0, idx - 3), idx):
            if ln["y0"] - lines[prev_i]["y1"] <= max(28.0, ln["h"] * 3.2):
                txt_low = lines[prev_i]["text"].lower()
                if ":" in txt_low or "kartu keluarga" in txt_low:
                    continue
                hdr_lines.append(lines[prev_i])

        raw_secs.append({
            "marker_idx": idx,
            "markers": markers,
            "hdr_lines": hdr_lines,
            "header_y0": hdr_lines[0]["y0"] if hdr_lines else ln["y0"],
            "marker_y1": ln["y1"],
        })

    sections: list[dict] = []
    for si, sec in enumerate(raw_secs):
        start_i = sec["marker_idx"] + 1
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
        cols: list[dict] = []
        for mi, (num, mx0, mx1, mxmid) in enumerate(markers):
            if len(v_xs) >= 4:
                lefts = [x for x in v_xs if x <= mxmid]
                rights = [x for x in v_xs if x >= mxmid]
                cx0 = lefts[-1] if lefts else (0.0 if mi == 0 else (markers[mi - 1][3] + mxmid) * 0.5)
                cx1 = rights[0] if rights else (page_w if mi == len(markers) - 1 else (mxmid + markers[mi + 1][3]) * 0.5)
            else:
                cx0 = max(0.0, mx0 - 25.0) if mi == 0 else (markers[mi - 1][3] + mxmid) * 0.5
                cx1 = page_w if mi == len(markers) - 1 else (mxmid + markers[mi + 1][3]) * 0.5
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
            if not c["name"]:
                c["name"] = f"Kolom {c['num']}"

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
    for ln in lines:
        if first_table_y is not None and ln["y0"] >= first_table_y - 4.0:
            # Also check footer dates below tables (`Dikeluarkan Tanggal: ...`)
            if "tanggal" not in ln["text"].lower():
                continue
        txt = ln["text"].strip()
        # Handle `No. 3216021212102520`
        m_no = re.search(r"\bNo\.?\s*([0-9]{6,})", txt, re.IGNORECASE)
        if m_no and "no" not in seen:
            kv.append(("No.", m_no.group(1)))
            seen.add("no")
            continue

        segs = _split_line_segments(ln["words"], gap_factor=2.4)
        # Merge `"Label"` + `": Value"` pairs
        merged: list[str] = []
        for s in segs:
            t = s["text"].strip()
            if merged and (t.startswith(":") or merged[-1].endswith(":")):
                merged[-1] = (merged[-1] + " " + t).strip()
            else:
                merged.append(t)
        for seg_txt in merged:
            if ":" in seg_txt:
                k, v = seg_txt.split(":", 1)
                k = " ".join(k.split()).strip(" .:-")
                v = " ".join(v.split()).strip()
                if k and v and len(k) <= 40:
                    nk = normalize_header(k)
                    if nk not in seen:
                        kv.append((k, v))
                        seen.add(nk)
    return kv


def parse_document_data(pdf_doc, pno: int, *, precomputed_ocr: dict | None = None,
                        img_w: float = 0.0) -> ExtractedData:
    """Scan a page (native text or OCR) and return structured Header Key-Values + Column-Named Table."""
    words, used_ocr = extract_page_words(pdf_doc, pno, precomputed_ocr=precomputed_ocr, img_w=img_w)
    page = pdf_doc.doc[pno]
    lines = _group_lines(words)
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
                placements.append(FillPlacement(
                    kind="widget", row_label="Form", source_header=m_kv,
                    target_header=wlabel, page=target_pno, rect=w.get("rect"),
                    text=flat_kv[m_kv], widget_name=w["name"], enabled=True, status="Cocok (Form)",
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
    used_kv_targets: set[str] = set()
    for ln in lines:
        if first_table_y is not None and ln["y0"] >= first_table_y - 4.0:
            continue
        segs = _split_line_segments(ln["words"], gap_factor=2.2)
        for si, s in enumerate(segs):
            txt = s["text"].strip()
            if txt.endswith(":"):
                lbl = txt.rstrip(":").strip()
            elif txt in ("No.", "No"):
                lbl = "No."
            elif ":" in txt and not txt.split(":", 1)[1].strip():
                lbl = txt.split(":", 1)[0].strip()
            else:
                continue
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
                    enabled=True, status="Cocok",
                ))

    # 2b. Table column mapping
    for sec in sections:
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
                    text=val, fontsize=fsize, enabled=True, status="Cocok",
                ))

    return placements


def apply_placements(pdf_doc, placements: list[FillPlacement], *,
                     font: str = "Helvetica", color=(0.0, 0.0, 0.0)) -> int:
    """Write enabled placements onto *pdf_doc* and return count written."""
    written = 0
    for pl in placements:
        if not pl.enabled or not (pl.text or "").strip():
            continue
        if pl.kind == "widget" and pl.widget_name:
            if pdf_doc.set_widget(pl.page, pl.widget_name, pl.text):
                written += 1
        elif pl.rect is not None:
            if pdf_doc.add_text(pl.page, pl.rect, pl.text, pl.fontsize, font=font, color=color):
                written += 1
    return written

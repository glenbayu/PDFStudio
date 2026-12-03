"""Tests for Smart Scan & Header-Matched Form/Table Transfer."""
from __future__ import annotations

import os
import sys
import tempfile

import pymupdf as fitz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.pdfdoc import PdfDoc
from core.transfer import (
    ExtractedData, FillPlacement, apply_placements, assess_text_quality,
    extract_page_words, match_header_key, parse_document_data, plan_template_fill,
)


def _build_kk_like_pdf(path: str, *, include_extra_cols: bool, empty_data: bool) -> dict[str, tuple[float, float]]:
    """Build a realistic 2-section KK-like PDF and return target column x-ranges."""
    doc = fitz.open()
    pg = doc.new_page(width=842, height=595)

    pg.insert_text((310, 46), "KARTU KELUARGA", fontsize=18)
    pg.insert_text((315, 66), "No. 3216021212102520" if not empty_data else "No.", fontsize=13)

    # Header Key-Value pairs
    pg.insert_text((80, 92), "Nama Kepala Keluarga", fontsize=9)
    pg.insert_text((200, 92), ": JAROT" if not empty_data else ":", fontsize=9)
    pg.insert_text((480, 92), "Desa/Kelurahan", fontsize=9)
    pg.insert_text((575, 92), ": BAHAGIA" if not empty_data else ":", fontsize=9)
    pg.insert_text((80, 106), "Alamat", fontsize=9)
    pg.insert_text((200, 106), ": UJUNG HARAPAN" if not empty_data else ":", fontsize=9)

    # Top Table
    top_cols = [
        ("Nama Lengkap", 60, 220),
        ("NIK", 220, 320),
        ("Jenis Kelamin", 320, 395),
        ("Tempat Lahir", 395, 480),
        ("Tanggal Lahir", 480, 550),
        ("Agama", 550, 605),
        ("Pendidikan", 605, 695),
        ("Jenis Pekerjaan", 695, 765),
    ]
    if include_extra_cols:
        top_cols.append(("Golongan Darah", 765, 825))

    y_hdr = 135.0
    y_num = 150.0
    pg.draw_rect(fitz.Rect(40, y_hdr - 12, top_cols[-1][2], y_num + 5))
    pg.draw_line((40, y_num + 5), (top_cols[-1][2], y_num + 5))
    col_ranges: dict[str, tuple[float, float]] = {}

    for idx, (cname, x0, x1) in enumerate(top_cols, 1):
        pg.draw_line((x0, y_hdr - 12), (x0, 215))
        pg.insert_text((x0 + 4, y_hdr), cname, fontsize=7.5)
        pg.insert_text(((x0 + x1) * 0.5 - 6, y_num), f"({idx})", fontsize=7.5)
        col_ranges[cname] = (x0, x1)
    pg.draw_line((top_cols[-1][2], y_hdr - 12), (top_cols[-1][2], 215))

    rows_top = [
        {"Nama Lengkap": "JAROT", "NIK": "3216022106760018", "Jenis Kelamin": "LAKI-LAKI",
         "Tempat Lahir": "BANYUWANGI", "Tanggal Lahir": "21-06-1976", "Agama": "ISLAM",
         "Pendidikan": "SLTA/SEDERAJAT", "Jenis Pekerjaan": "KARYAWAN SWASTA"},
        {"Nama Lengkap": "DIAH WAHYU", "NIK": "3216025207800011", "Jenis Kelamin": "PEREMPUAN",
         "Tempat Lahir": "PURWOREJO", "Tanggal Lahir": "12-07-1980", "Agama": "ISLAM",
         "Pendidikan": "SLTA/SEDERAJAT", "Jenis Pekerjaan": "MENGURUS RUMAH TANGGA"},
    ]
    for ri in range(3):
        ry0 = 155.0 + ri * 20.0
        ry1 = ry0 + 20.0
        pg.draw_line((40, ry1), (top_cols[-1][2], ry1))
        pg.insert_text((44, ry0 + 13), str(ri + 1), fontsize=8)
        if not empty_data and ri < len(rows_top):
            for cname, x0, _x1 in top_cols:
                v = rows_top[ri].get(cname, "")
                if v:
                    pg.insert_text((x0 + 4, ry0 + 13), v, fontsize=7.5)

    # Bottom Table (with shifted columns when include_extra_cols=True!)
    bot_cols = [("Status Perkawinan", 60, 155)]
    if include_extra_cols:
        bot_cols.append(("Tanggal Perkawinan", 155, 240))
        x_cur = 240
    else:
        x_cur = 155
    for cname, w in [
        ("Status Hubungan Dalam Keluarga", 130),
        ("Kewarganegaraan", 80),
        ("Ayah", 130),
        ("Ibu", 130),
    ]:
        bot_cols.append((cname, x_cur, x_cur + w))
        x_cur += w

    by_hdr = 250.0
    by_num = 265.0
    pg.draw_rect(fitz.Rect(40, by_hdr - 12, bot_cols[-1][2], by_num + 5))
    start_num = len(top_cols) + 1
    for offset, (cname, x0, x1) in enumerate(bot_cols):
        pg.draw_line((x0, by_hdr - 12), (x0, 330))
        pg.insert_text((x0 + 4, by_hdr), cname, fontsize=7.5)
        pg.insert_text(((x0 + x1) * 0.5 - 6, by_num), f"({start_num + offset})", fontsize=7.5)
        col_ranges[cname] = (x0, x1)
    pg.draw_line((bot_cols[-1][2], by_hdr - 12), (bot_cols[-1][2], 330))

    rows_bot = [
        {"Status Perkawinan": "KAWIN", "Status Hubungan Dalam Keluarga": "KEPALA KELUARGA",
         "Kewarganegaraan": "WNI", "Ayah": "BLIBUK", "Ibu": "SARIYEM"},
        {"Status Perkawinan": "KAWIN", "Status Hubungan Dalam Keluarga": "ISTRI",
         "Kewarganegaraan": "WNI", "Ayah": "PARNO", "Ibu": "SAINEM"},
    ]
    for ri in range(3):
        ry0 = 270.0 + ri * 20.0
        ry1 = ry0 + 20.0
        pg.draw_line((40, ry1), (bot_cols[-1][2], ry1))
        pg.insert_text((44, ry0 + 13), str(ri + 1), fontsize=8)
        if not empty_data and ri < len(rows_bot):
            for cname, x0, _x1 in bot_cols:
                v = rows_bot[ri].get(cname, "")
                if v:
                    pg.insert_text((x0 + 4, ry0 + 13), v, fontsize=7.5)

    doc.save(path)
    doc.close()
    return col_ranges


def test_mixed_raster_native_coverage_requires_ocr():
    words = [(20, 20, 80, 32, "DOCUMENT"), (90, 20, 140, 32, "HEADER"),
             (150, 20, 180, 32, "ONLY"), (190, 20, 220, 32, "TEXT")]
    quality = assess_text_quality(words, (0, 0, 600, 800), [{"bbox": (0, 0, 600, 800)}])
    assert quality["needs_ocr"]
    assert quality["native_word_count"] == 4
    assert quality["low_coverage_image_count"] == 1
    assert quality["warnings"]
    assert quality["image_area_ratio"] == 1.0
    # Sparse text on an otherwise vector-only page is not proof of missing raster fields.
    assert not assess_text_quality(words, (0, 0, 600, 800), [])["needs_ocr"]
    overlap = assess_text_quality(words, (0, 0, 600, 800),
                                  [(0, 0, 300, 800), (150, 0, 450, 800)])
    assert overlap["image_area_ratio"] == 0.75


def test_mixed_extraction_merges_ocr_without_native_duplicates():
    with tempfile.TemporaryDirectory(prefix="transfer_mixed_") as directory:
        path = os.path.join(directory, "mixed.pdf")
        raster = fitz.open()
        background = raster.new_page(width=600, height=800)
        background.insert_text((40, 220), "Raster field: SAMPLE", fontsize=12)
        png = background.get_pixmap().tobytes("png")
        document = fitz.open()
        page = document.new_page(width=600, height=800)
        page.insert_image(page.rect, stream=png)
        page.insert_text((20, 35), "DOCUMENT HEADER ONLY TEXT", fontsize=11)
        document.save(path)
        document.close()
        raster.close()
        pdf = PdfDoc()
        pdf.open(path)
        try:
            before = pdf.doc.tobytes(no_new_id=True)
            native = pdf.words(0)
            ocr_words = [{"t": "D0CUMENT" if index == 0 else word[4],
                          "x": word[0], "y": word[1], "w": word[2] - word[0], "h": word[3] - word[1]}
                         for index, word in enumerate(native)]
            ocr_words.extend([
                {"t": "Raster", "x": 40, "y": 205, "w": 38, "h": 16},
                {"t": "field:", "x": 82, "y": 205, "w": 30, "h": 16},
                {"t": "SAMPLE", "x": 117, "y": 205, "w": 50, "h": 16},
            ])
            ocr = {"ok": True, "width": 600, "height": 800, "lines": [{"words": ocr_words}]}
            words, used_ocr = extract_page_words(pdf, 0, precomputed_ocr=ocr)
            assert used_ocr
            assert len(words) == len(native) + 3
            assert [word[4] for word in words].count("DOCUMENT") == 1
            assert "D0CUMENT" not in [word[4] for word in words]
            extracted = parse_document_data(pdf, 0, precomputed_ocr=ocr)
            assert any("SAMPLE" in line for line in extracted.raw_lines)
            assert extracted.diagnostics["needs_ocr"]
            assert extracted.diagnostics["used_ocr"]
            assert extracted.diagnostics["extracted_word_count"] == len(native) + 3
            assert pdf.doc.tobytes(no_new_id=True) == before, "Read-only extraction changed the source"
        finally:
            pdf.close()


def test_matching_keeps_empty_ambiguous_and_unknown_fields_unfilled():
    with tempfile.TemporaryDirectory(prefix="transfer_fields_") as directory:
        path = os.path.join(directory, "fields.pdf")
        document = fitz.open()
        page = document.new_page()
        for index, label in enumerate(["Nama Lengkap", "NIK", "Tanggal Perkawinan", "Nama lengkap sekali"]):
            widget = fitz.Widget()
            widget.field_name = label
            widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            widget.rect = fitz.Rect(100, 40 + index * 40, 350, 65 + index * 40)
            page.add_widget(widget)
        document.save(path)
        document.close()
        pdf = PdfDoc()
        pdf.open(path)
        try:
            source = ExtractedData(key_values=[("Nama Lengkap", "SAMPLE PERSON"), ("NIK", "")])
            before = pdf.doc.tobytes(no_new_id=True)
            placements = plan_template_fill(source, pdf, 0)
            assert pdf.doc.tobytes(no_new_id=True) == before, "Planning wrote to the destination"
            by_label = {placement.target_header: placement for placement in placements}
            assert by_label["Nama Lengkap"].enabled
            assert not by_label["NIK"].enabled and by_label["NIK"].text == ""
            assert not by_label["Tanggal Perkawinan"].enabled
            assert by_label["Tanggal Perkawinan"].text == ""
            assert not by_label["Nama lengkap sekali"].enabled, "A fuzzy suggestion must require review"
            assert match_header_key("Nama Lengkap", ["Nama Lengkap", "nama lengkap"]) is None
            assert match_header_key("Tanggal Perkawinan", ["Status Perkawinan"]) is None
            assert apply_placements(pdf, placements) == 1
            fields = {widget["name"]: widget.get("value") or "" for widget in pdf.widgets(0)}
            assert fields["Nama Lengkap"] == "SAMPLE PERSON"
            assert fields["NIK"] == fields["Tanggal Perkawinan"] == fields["Nama lengkap sekali"] == ""
            protected = FillPlacement("unmatched", "Manual", "Unknown", "Unknown", 0,
                                      (20, 300, 200, 330), "DO NOT GUESS", enabled=True)
            assert apply_placements(pdf, [protected]) == 0
            assert "DO NOT GUESS" not in pdf.doc[0].get_text()
        finally:
            pdf.close()


def test_blank_template_labels_match_exact_aliases_not_vocabulary_duplicates():
    with tempfile.TemporaryDirectory(prefix="transfer_labels_") as directory:
        path = os.path.join(directory, "labels.pdf")
        document = fitz.open()
        page = document.new_page(width=600, height=400)
        for point, label in [
            ((20, 60), "Nama Kepala Keluarga"), ((320, 60), "Desa/Kelurahan"),
            ((20, 90), "Alamat"), ((320, 90), "Kecamatan"),
        ]:
            page.insert_text(point, label, fontsize=10)
        document.save(path)
        document.close()
        pdf = PdfDoc()
        pdf.open(path)
        try:
            source = ExtractedData(key_values=[
                ("Nama Kepala Keluarga", "SAMPLE PERSON"),
                ("Alamat", "REVIEWED ROAD"),
                ("Kelurahan", "SAMPLE REGION"),
            ])
            placements = plan_template_fill(source, pdf, 0)
            enabled = {placement.target_header: placement for placement in placements if placement.enabled}
            assert enabled["Nama Kepala Keluarga"].text == "SAMPLE PERSON"
            assert enabled["Alamat"].text == "REVIEWED ROAD"
            assert enabled["Desa/Kelurahan"].text == "SAMPLE REGION"
            assert enabled["Desa/Kelurahan"].source_header == "Kelurahan"
            missing = [placement for placement in placements if placement.target_header == "Kecamatan"]
            assert missing and all(not placement.enabled and not placement.text for placement in missing)
            # Real ambiguity between distinct source fields is still rejected.
            assert match_header_key("Alamat", ["Alamat", "ALAMAT"]) is None
        finally:
            pdf.close()


def main():
    test_mixed_raster_native_coverage_requires_ocr()
    test_mixed_extraction_merges_ocr_without_native_duplicates()
    test_matching_keeps_empty_ambiguous_and_unknown_fields_unfilled()
    test_blank_template_labels_match_exact_aliases_not_vocabulary_duplicates()
    tmp = tempfile.mkdtemp(prefix="pdfxfer_")
    src_path = os.path.join(tmp, "source_15col.pdf")
    dst_path = os.path.join(tmp, "template_17col.pdf")
    _build_kk_like_pdf(src_path, include_extra_cols=False, empty_data=False)
    dst_cols = _build_kk_like_pdf(dst_path, include_extra_cols=True, empty_data=True)

    # 1. Scan source (15-column)
    sdoc = PdfDoc()
    sdoc.open(src_path)
    extracted = parse_document_data(sdoc, 0)
    kv_map = dict(extracted.key_values)
    assert kv_map.get("No.") == "3216021212102520", kv_map
    assert kv_map.get("Nama Kepala Keluarga") == "JAROT", kv_map
    assert kv_map.get("Alamat") == "UJUNG HARAPAN", kv_map
    assert len(extracted.table_rows) == 2, extracted.table_rows
    assert extracted.table_rows[0]["Nama Lengkap"] == "JAROT"
    assert extracted.table_rows[0]["Status Perkawinan"] == "KAWIN"
    assert extracted.table_rows[1]["Ibu"] == "SAINEM"
    assert "Golongan Darah" not in extracted.table_headers
    print("[ok] parse_document_data extracted Header KVs + 2 unified table rows")

    # 2. Plan fill on 17-column template (with Golongan Darah & Tanggal Perkawinan)
    tdoc = PdfDoc()
    tdoc.open(dst_path)
    placements = plan_template_fill(extracted, tdoc, 0)
    unmatched = {p.target_header for p in placements if p.kind == "unmatched"}
    assert "Golongan Darah" in unmatched, unmatched
    assert "Tanggal Perkawinan" in unmatched, unmatched
    assert not any(p.enabled and p.target_header in ("Golongan Darah", "Tanggal Perkawinan") for p in placements)
    print("[ok] unmatched columns (Golongan Darah, Tanggal Perkawinan) left empty")

    # 3. Apply placements and verify shifted column x-positions
    tdoc.snapshot("Tempel data", 0)
    written = apply_placements(tdoc, placements)
    assert written >= 25, written

    words_after = tdoc.words(0)
    # Check that BLIBUK landed inside shifted Ayah column, and nothing landed inside Tanggal Perkawinan!
    ayah_x0, ayah_x1 = dst_cols["Ayah"]
    tp_x0, tp_x1 = dst_cols["Tanggal Perkawinan"]
    gd_x0, gd_x1 = dst_cols["Golongan Darah"]
    blibuk_words = [w for w in words_after if "BLIBUK" in w[4]]
    assert blibuk_words, "BLIBUK missing in target PDF"
    bx_mid = (blibuk_words[0][0] + blibuk_words[0][2]) * 0.5
    assert ayah_x0 <= bx_mid <= ayah_x1, (bx_mid, ayah_x0, ayah_x1)

    for w in words_after:
        if w[1] > 155 and w[1] < 215:
            wx_mid = (w[0] + w[2]) * 0.5
            assert not (gd_x0 + 4 <= wx_mid <= gd_x1 - 4), f"Unexpected text in Golongan Darah: {w}"
        if w[1] > 270 and w[1] < 330:
            wx_mid = (w[0] + w[2]) * 0.5
            assert not (tp_x0 + 4 <= wx_mid <= tp_x1 - 4), f"Unexpected text in Tanggal Perkawinan: {w}"
    print("[ok] shifted columns matched accurately & missing columns stayed empty")

    # 4. Undo removes pasted text cleanly
    assert tdoc.undo()
    assert not any("BLIBUK" in w[4] for w in tdoc.words(0))
    print("[ok] undo cleanly reverted pasted transfer data")

    # 5. Scanned/OCR-noisy form (no colons, dropped/unparenthesized markers, typos) -> Blank image template
    scan_src_pdf = os.path.join(tmp, "scan_noisy.pdf")
    d1 = fitz.open()
    d1.new_page(width=792, height=612)
    d1.save(scan_src_pdf)
    d1.close()

    scan_dst_pdf = os.path.join(tmp, "blank_raster_tpl.pdf")
    _build_kk_like_pdf(src_path + ".bg.pdf", include_extra_cols=True, empty_data=True)
    # Render template to PNG and re-embed so it has 0 vector text and 0 vector drawings!
    bg_doc = fitz.open(src_path + ".bg.pdf")
    pix_bg = bg_doc[0].get_pixmap(dpi=150, alpha=False)
    bg_png = os.path.join(tmp, "blank_tpl.png")
    pix_bg.save(bg_png)
    bg_doc.close()
    d2 = fitz.open()
    p2 = d2.new_page(width=842, height=595)
    p2.insert_image(fitz.Rect(0, 0, 842, 595), filename=bg_png)
    d2.save(scan_dst_pdf)
    d2.close()

    def _mk_ocr(lines_spec: list[tuple[float, list[tuple[float, str]]]], w=1584, h=1224, sx=2.0):
        out_lines = []
        for y, toks in lines_spec:
            ws = []
            for x0, txt in toks:
                ws.append({"t": txt, "x": x0 * sx, "y": y * sx, "w": max(10.0, len(txt) * 6.8) * sx, "h": 9.0 * sx})
            out_lines.append({"text": " ".join(t for _, t in toks), "words": ws})
        return {"ok": True, "width": w, "height": h, "lines": out_lines}

    noisy_src_ocr = _mk_ocr([
        (160, [(260, "KARTU"), (340, "KELUARGA")]),
        (185, [(110, "Nama"), (145, "Kepala"), (185, "Keluarga"), (265, "JAROT"),
               (480, "Desa/Kelurahan"), (595, "BAHAGIA")]),
        (198, [(110, "Alarnat"), (265, "UJUNG"), (308, "HARAPAN"),
               (480, "Kecamatan"), (595, "BABELAN")]),
        (211, [(110, "Kode"), (145, "Pos"), (480, "Provinsi"), (595, "JAWA"), (635, "BARAT")]),
        (235, [(60, "Narna"), (100, "Lengkap"), (230, "NIK"), (320, "Jenis"), (358, "Kelamin"),
               (430, "Agama"), (500, "Pendidikan")]),
        (249, [(345, "3"), (440, "6"), (525, "7")]),
        (264, [(60, "JAROT"), (225, "3216022106760018"), (320, "LAKI-LAKI"),
               (430, "ISLAM"), (500, "SLTA/SEDERAJAT")]),
        (278, [(60, "DIAH"), (100, "WAHYU"), (225, "3216025207800011"), (320, "PEREMPUAN"),
               (430, "ISLAM"), (500, "SLTA/SEDERAJAT")]),
    ])

    scan_doc = PdfDoc()
    scan_doc.open(scan_src_pdf)
    scan_ext = parse_document_data(scan_doc, 0, precomputed_ocr=noisy_src_ocr, img_w=1584)
    scan_kv = dict(scan_ext.key_values)
    assert scan_kv.get("Nama Kepala Keluarga") == "JAROT", scan_kv
    assert scan_kv.get("Alamat") == "UJUNG HARAPAN", scan_kv
    assert scan_kv.get("Provinsi") == "JAWA BARAT", scan_kv
    assert "Nama Lengkap" in scan_ext.table_headers, scan_ext.table_headers
    assert "Pendidikan" in scan_ext.table_headers, scan_ext.table_headers
    assert len(scan_ext.table_rows) == 2, scan_ext.table_rows
    assert scan_ext.table_rows[0].get("NIK") == "3216022106760018", scan_ext.table_rows[0]

    # Map onto image-only blank template with simulated OCR of the blank template
    blank_tpl_ocr = _mk_ocr([
        (92, [(80, "Nama"), (118, "Kepala"), (160, "Keluarga"), (480, "Desa/Kelurahan")]),
        (106, [(80, "Alamat"), (480, "Kecamatan")]),
        (135, [(65, "Nama"), (105, "Lengkap"), (258, "NIK"), (325, "Jenis"), (365, "Kelamin"),
               (555, "Agama"), (615, "Pendidikan"), (760, "Golongan"), (818, "Darah")]),
        (150, [(110, "(1)"), (262, "(2)"), (355, "(3)"), (570, "(6)"), (640, "(7)"), (795, "(9)")]),
    ], w=1684, h=1190, sx=2.0)

    r_tdoc = PdfDoc()
    r_tdoc.open(scan_dst_pdf)
    r_places = plan_template_fill(scan_ext, r_tdoc, 0, precomputed_ocr=blank_tpl_ocr, img_w=1684)
    r_kv_targets = {p.target_header for p in r_places if p.kind == "kv" and p.enabled}
    r_tbl_cols = {p.target_header for p in r_places if p.kind == "table" and p.enabled}
    r_unmatched = {p.target_header for p in r_places if p.kind == "unmatched"}
    assert "Alamat" in r_kv_targets, r_kv_targets
    assert "Nama Kepala Keluarga" in r_kv_targets, r_kv_targets
    assert "NIK" in r_tbl_cols and "Pendidikan" in r_tbl_cols, r_tbl_cols
    assert "Golongan Darah" in r_unmatched, r_unmatched
    print("[ok] noisy/scanned OCR form mapped cleanly onto rasterized blank template")

    scan_doc.close()
    r_tdoc.close()
    sdoc.close()
    tdoc.close()
    print("\nSEMUA TES TRANSFER LULUS")


if __name__ == "__main__":
    main()

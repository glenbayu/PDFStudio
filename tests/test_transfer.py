"""Tests for Smart Scan & Header-Matched Form/Table Transfer."""
from __future__ import annotations

import os
import sys
import tempfile

import pymupdf as fitz

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.pdfdoc import PdfDoc
from core.transfer import apply_placements, parse_document_data, plan_template_fill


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


def main():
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

    sdoc.close()
    tdoc.close()
    print("\nSEMUA TES TRANSFER LULUS")


if __name__ == "__main__":
    main()

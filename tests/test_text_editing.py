"""Persisted, synthetic regression cases for character-targeted PDF edits."""
from __future__ import annotations

from collections import Counter
import copy
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest

from fontTools.ttLib import TTFont
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.pdfdoc import PdfDoc
from core import textedit

try:
    import pymupdf as fitz
except ImportError:
    import fitz


class TextEditingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pdfstudio-text-test-")
        self.root = Path(self.tmp.name)
        self.doc = PdfDoc(str(self.root / "history"))

    def tearDown(self):
        self.doc.close()
        self.tmp.cleanup()

    def load(self, pdf):
        path = self.root / "input.pdf"
        pdf.save(path, garbage=3, deflate=True, no_new_id=True)
        pdf.close()
        self.doc.open(str(path))

    def remove_subset_cmaps(self, pdf):
        """Keep native subset outlines/ToUnicode, but guarantee absent sfnt cmap."""
        seen = set()
        for row in pdf[0].get_fonts(full=True):
            font_xref = row[0]
            kind, value = pdf.xref_get_key(font_xref, "DescendantFonts")
            if kind == "array":
                font_xref = int(value.lstrip("[ ").split()[0])
            kind, value = pdf.xref_get_key(font_xref, "FontDescriptor")
            if kind != "xref":
                continue
            descriptor = int(value.split()[0])
            kind, value = pdf.xref_get_key(descriptor, "FontFile2")
            if kind != "xref":
                continue
            stream = int(value.split()[0])
            if stream in seen:
                continue
            seen.add(stream)
            data = pdf.xref_stream(stream)
            with TTFont(io.BytesIO(data), recalcBBoxes=False, recalcTimestamp=False,
                        lazy=True) as subset:
                if "cmap" in subset:
                    del subset["cmap"]
                output = io.BytesIO()
                subset.save(output, reorderTables=False)
            stripped = output.getvalue()
            self.assertEqual(textedit._font_identity(stripped), textedit._font_identity(data))
            pdf.update_stream(stream, stripped)
        self.assertTrue(seen, "The subset fixture must contain an embedded TrueType font")

    def fixture(self, *, embedded=False):
        pdf = fitz.open()
        page = pdf.new_page(width=500, height=250)
        name = "helv"
        if embedded:
            candidates = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "arial.ttf",
                          Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
            font = next((p for p in candidates if p.is_file()), None)
            if font is None:
                self.skipTest("A system TrueType font is required for the embedded subset regression")
            name = "original"
            page.insert_font(fontname=name, fontfile=str(font))
        page.insert_text((40, 40), "HOUSEHOLD RECORD", fontsize=20, fontname="hebo")
        for y in (60, 110, 155):
            page.draw_line((40, y), (400, y), width=.6)
        for x in (40, 250, 400):
            page.draw_line((x, 60), (x, 155), width=.6)
        page.insert_text((45, 90), "ID :", fontsize=10)
        page.insert_text((80, 90), "12345678", fontsize=10, fontname=name)
        page.insert_text((260, 90), "NEIGHBOR", fontsize=10)
        page.insert_text((45, 135), "NEXT ROW", fontsize=10)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 6, 6), False)
        pix.clear_with(140)
        page.insert_image((420, 65, 470, 115), pixmap=pix)
        if embedded:
            # Keep every digit present in this synthetic subset, just as in the
            # real supported TrueType number field (without copying user data).
            page.insert_text((40, 200), "REFERENCE 90", fontsize=10, fontname=name)
            bold_path = font.with_name("arialbd.ttf" if font.name == "arial.ttf" else "DejaVuSans-Bold.ttf")
            if bold_path.is_file():
                page.insert_font(fontname="originalbold", fontfile=str(bold_path))
                page.insert_text((40, 225), "BOLD 0123456789", fontsize=10, fontname="originalbold")
            pdf.subset_fonts(fallback=False)
            self.remove_subset_cmaps(pdf)
        self.load(pdf)
        return self.doc.text_at(0, (95, 87), scope="line")

    def args(self, info, text, **extra):
        return {"pno": 0, "rect": info["rect"], "new_text": text,
                "fontsize": info["size"], "font": info["font"], "color": info["color"],
                "bg": info["bg"], "bold": info["bold"], "italic": info["italic"],
                "baseline": info["baseline"], "single": info["single"],
                "font_name": info["font_name"], "line_gap": info["line_gap"],
                "target": info["target"], "write_rect": info["write_rect"], **extra}

    def signatures(self, excluded=()):
        return Counter(textedit._signature(c) for c in self.doc.text_model(0)["chars"]
                       if c["id"] not in excluded)

    def drawings(self):
        # Content sequence numbers can change when the replaced text is appended
        # after existing graphics; actual geometry, colors and strokes cannot.
        return [{k: v for k, v in d.items() if k != "seqno"}
                for d in self.doc.doc[0].get_drawings()]

    def persisted(self):
        path = self.root / "result.pdf"
        self.doc.save_as(str(path))
        self.doc.close()
        self.doc.open(str(path))

    def font_program(self, info):
        """Compare every font table except Unicode lookup and its checksum."""
        self.assertGreater(info["font_xref"], 0)
        data = self.doc.doc.extract_font(info["font_xref"])[3]
        self.assertTrue(data, "Expected the original embedded font program")
        with TTFont(io.BytesIO(data), lazy=True) as font:
            tables = {}
            for tag in font.keys():
                if tag in ("GlyphOrder", "cmap", "DSIG"):
                    continue
                content = font.getTableData(tag)
                if tag == "head":
                    content = content[:8] + b"\x00" * 4 + content[12:]
                tables[tag] = content
        return tables

    def test_appending_digits_retains_heading_cells_images_rules_and_font(self):
        for embedded in (False, True):
            with self.subTest(embedded=embedded):
                self.doc.close()
                info = self.fixture(embedded=embedded)
                self.assertEqual(info["text"], "12345678")
                self.assertEqual(info["font_status"], "available")
                neighboring = self.signatures(info["target"]["char_ids"])
                image = self.doc.doc.extract_image(self.doc.doc[0].get_images()[0][0])["image"]
                drawings = self.drawings()
                original_font = self.font_program(info) if embedded else info["font_name"]
                self.assertTrue(self.doc.replace_text(**self.args(info, "1234567890")))
                self.persisted()
                self.assertFalse(neighboring - self.signatures())
                updated = self.doc.text_at(0, (95, 87))
                self.assertEqual(updated["text"], "1234567890")
                if embedded:
                    self.assertEqual(self.font_program(updated), original_font)
                else:
                    self.assertEqual(updated["font_name"], original_font)
                self.assertEqual(self.drawings(), drawings)
                self.assertEqual(self.doc.doc.extract_image(self.doc.doc[0].get_images()[0][0])["image"], image)
                self.assertIn("HOUSEHOLD RECORD", self.doc.text(0))
                self.assertIn("NEIGHBOR", self.doc.text(0))
                self.assertIn("NEXT ROW", self.doc.text(0))

    def test_runs_with_identical_style_flags_keep_distinct_fonts_sizes_and_colors(self):
        pdf = fitz.open()
        page = pdf.new_page(width=400, height=200)
        page.insert_text((40, 70), "AB", fontname="tiro", fontsize=10, color=(1, 0, 0))
        x = 40 + fitz.get_text_length("AB", fontname="tiro", fontsize=10)
        page.insert_text((x, 70), "CD", fontname="cour", fontsize=12, color=(0, 0, 1))
        self.load(pdf)
        info = self.doc.text_at(0, (45, 67))
        self.assertEqual(info["text"], "ABCD")
        self.assertEqual(len(info["runs"]), 2)
        self.assertEqual([r["bold"] for r in info["runs"]], [False, False])
        runs = copy.deepcopy(info["runs"])
        runs[-1]["text"] += "9"
        self.doc.replace_text(**self.args(info, "ABCD9", runs=runs))
        self.persisted()
        model = self.doc.text_model(0)
        for char in model["chars"]:
            run = runs[0] if char["text"] in "AB" else runs[1]
            self.assertEqual(char["font_name"], run["font_name"])
            self.assertAlmostEqual(char["size"], run["size"], places=2)
            self.assertEqual(char["color"], run["color"])

    def test_requested_styles_use_original_family_variants_or_require_override(self):
        info = self.fixture(embedded=True)
        runs = copy.deepcopy(info["runs"])
        runs[0]["bold"] = True
        self.doc.replace_text(**self.args(info, info["text"], runs=runs))
        changed = self.doc.text_at(0, (95, 87))
        self.assertTrue(changed["bold"])
        self.assertEqual(textedit._family_key(changed["font_name"]),
                         textedit._family_key(info["font_name"]))
        runs = copy.deepcopy(changed["runs"])
        runs[0]["italic"] = True
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):
            self.doc.replace_text(**self.args(changed, changed["text"], runs=runs))
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        self.doc.replace_text(**self.args(changed, changed["text"], runs=runs,
                                          font_override="Helvetica"))
        overridden = self.doc.text_at(0, (95, 87))
        self.assertEqual(overridden["font_name"], "Helvetica-BoldOblique")

    def test_word_line_cell_paragraph_targets_do_not_cross_table_boundaries(self):
        info = self.fixture()
        for scope in ("word", "line", "paragraph"):
            selected = self.doc.text_at(0, (95, 87), scope=scope)
            self.assertEqual(selected["text"], "12345678")
            self.assertEqual(selected["target"], info["target"])
        cell = self.doc.text_at(0, (95, 87), scope="cell")
        self.assertIn("ID", cell["text"])
        self.assertIn("12345678", cell["text"])
        self.assertNotIn("NEIGHBOR", cell["text"])
        self.assertNotIn("NEXT ROW", cell["text"])
        model = self.doc.text_model(0)
        self.assertTrue(any(c["text"].isspace() for c in model["chars"]))
        self.assertTrue(all(all(model["chars"][i]["text"] for i in w["chars"]) for w in model["words"]))

    def test_disjoint_delete_preserves_neighbors_and_single_caller_undo(self):
        self.fixture()
        model = self.doc.text_model(0)
        number = self.doc.text_at(0, (95, 87), scope="word")
        other = self.doc.text_at(0, (275, 87), scope="word")
        ids = number["target"]["char_ids"][2:5] + other["target"]["char_ids"]
        expected = Counter(textedit._signature(c) for c in model["chars"] if c["id"] not in ids)
        before = self.doc.text(0)
        self.doc.snapshot("Delete selected words", 0)
        self.assertTrue(self.doc.delete_text(0, ids))
        self.assertEqual(self.signatures(), expected)
        self.assertEqual(len(self.doc._undo), 1)
        self.assertIsNotNone(self.doc.undo())
        self.assertEqual(self.doc.text(0), before)
        self.doc.redo()
        self.assertEqual(self.signatures(), expected)

    def test_empty_replacement_is_text_only_deletion(self):
        info = self.fixture()
        expected = self.signatures(info["target"]["char_ids"])
        drawings = self.drawings()
        self.doc.replace_text(**self.args(info, ""))
        self.assertEqual(self.signatures(), expected)
        self.assertEqual(self.drawings(), drawings)
        self.assertEqual(len(self.doc.doc[0].get_images()), 1)

    def test_overflow_collision_stale_and_invalid_runs_leave_live_bytes_unchanged(self):
        info = self.fixture()
        source = self.doc.doc
        before = source.tobytes(no_new_id=True)
        cases = [self.args(info, "9" * 200),
                 self.args(info, "12345678\nSECOND\nTHIRD", single=False),
                 self.args(info, "9" * 40, write_rect=[80, 70, 400, 110]),
                 self.args(info, "123", target={"char_ids": info["target"]["char_ids"], "fingerprint": "stale"}),
                 self.args(info, "123", runs=[{**info["runs"][0], "text": "different"}])]
        for args in cases:
            with self.subTest(text=args["new_text"]):
                with self.assertRaises(ValueError):
                    self.doc.replace_text(**args)
                self.assertIs(self.doc.doc, source)
                self.assertEqual(source.tobytes(no_new_id=True), before)
                self.assertFalse(self.doc.can_undo)

    def test_missing_glyph_requires_explicit_fallback_without_silent_substitution(self):
        info = self.fixture()
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError, "glyph.*override"):
            self.doc.replace_text(**self.args(info, "123\U0001f642"))
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        self.assertTrue(self.doc.replace_text(**self.args(info, "123", font_override="Times")))
        self.assertEqual(self.doc.text_at(0, (85, 87))["font_name"], "Times-Roman")

    def test_unavailable_type3_font_rejects_then_explicit_override_works(self):
        pdf = fitz.open()
        page = pdf.new_page(width=300, height=180)
        page.insert_text((40, 70), "A", fontsize=12)
        font_xref = page.get_fonts()[0][0]
        proc = pdf.get_new_xref()
        pdf.update_object(proc, "<<>>")
        pdf.update_stream(proc, b"600 0 0 0 600 700 d1 0 0 500 700 re f")
        pdf.update_object(font_xref,
                          "<< /Type /Font /Subtype /Type3 /Name /SyntheticType3 "
                          "/FontBBox [0 0 600 700] /FontMatrix [.001 0 0 .001 0 0] "
                          f"/CharProcs << /A {proc} 0 R >> "
                          "/Encoding << /Type /Encoding /Differences [65 /A] >> "
                          "/FirstChar 65 /LastChar 65 /Widths [600] /Resources <<>> >>")
        self.load(pdf)
        info = self.doc.text_at(0, (43, 66))
        self.assertIsNotNone(info)
        self.assertEqual(info["font_status"], "unavailable")
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError, "explicit.*override"):
            self.doc.replace_text(**self.args(info, "AB"))
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        self.doc.replace_text(**self.args(info, "AB", font_override="Helvetica"))
        self.assertIn("AB", self.doc.text(0))
        self.assertEqual(self.doc.text_at(0, (43, 66))["font_name"], "Helvetica")

    def test_existing_redactions_cannot_apply_as_a_text_edit_side_effect(self):
        info = self.fixture()
        self.doc.doc[0].add_redact_annot((40, 15, 300, 45))
        source = self.doc.doc
        before = source.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError, "existing redaction"):
            self.doc.replace_text(**self.args(info, "123456789"))
        self.assertIs(self.doc.doc, source)
        self.assertEqual(source.tobytes(no_new_id=True), before)
        self.assertIn("HOUSEHOLD RECORD", self.doc.text(0))

    def test_explicit_newline_reflows_in_empty_cell_without_touching_next_row(self):
        info = self.fixture()
        before = self.signatures(info["target"]["char_ids"])
        self.doc.replace_text(**self.args(info, "1234\n5678", single=False, fontsize=7,
                                          line_gap=9, runs=None))
        self.persisted()
        self.assertFalse(before - self.signatures())
        chars = [c for c in self.doc.text_model(0)["chars"] if c["text"].isdigit()]
        self.assertEqual("".join(c["text"] for c in chars), "12345678")
        self.assertEqual(len(set(round(c["origin"][1], 1) for c in chars)), 2)
        self.assertIn("NEXT ROW", self.doc.text(0))

    def test_overlapping_unselected_glyph_is_rejected_not_widened(self):
        pdf = fitz.open()
        page = pdf.new_page(width=250, height=150)
        page.insert_text((40, 70), "A", fontsize=12)
        page.insert_text((40, 70), "B", fontsize=12)
        self.load(pdf)
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.doc.delete_text(0, [0])
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)

    def test_encrypted_document_is_edited_in_authenticated_isolation(self):
        self.fixture()
        encrypted = self.root / "encrypted.pdf"
        self.doc.doc.save(encrypted, encryption=fitz.PDF_ENCRYPT_AES_256,
                          owner_pw="synthetic-owner", user_pw="synthetic-user")
        self.doc.close()
        self.doc.open(str(encrypted), "synthetic-user")
        before_file = encrypted.read_bytes()
        info = self.doc.text_at(0, (95, 87))
        source = self.doc.doc
        with self.assertRaises(ValueError):
            self.doc.replace_text(**self.args(info, "9" * 200))
        self.assertIs(self.doc.doc, source)
        self.doc.replace_text(**self.args(info, "1234567890"))
        self.assertEqual(self.doc.text_at(0, (95, 87))["text"], "1234567890")
        self.assertEqual(encrypted.read_bytes(), before_file)
        serialized = self.doc.doc.tobytes(encryption=fitz.PDF_ENCRYPT_KEEP)
        with fitz.open(stream=serialized, filetype="pdf") as reopened:
            self.assertTrue(reopened.needs_pass)
            self.assertTrue(reopened.authenticate("synthetic-user"))
            self.assertIn("1234567890", reopened[0].get_text())

    def test_search_replace_counts_occurrences_and_preserves_original_font(self):
        pdf = fitz.open()
        page = pdf.new_page(width=350, height=180)
        page.insert_text((40, 70), "red red red", fontsize=10, fontname="tiro",
                         color=(.2, .3, .4))
        page.insert_text((40, 110), "UNRELATED", fontsize=10)
        self.load(pdf)
        original = self.doc.text_at(0, (45, 67))
        self.assertEqual(self.doc.search_replace("red", "blue"), [(0, 3)])
        self.persisted()
        changed = self.doc.text_at(0, (45, 67))
        self.assertEqual(changed["text"], "blue blue blue")
        self.assertEqual(changed["font_name"], original["font_name"])
        self.assertEqual(changed["color"], original["color"])
        self.assertIn("UNRELATED", self.doc.text(0))

    def test_native_subset_without_cmap_keeps_exact_glyphs_across_repeated_edits(self):
        info = self.fixture(embedded=True)
        self.assertGreater(info["font_xref"], 0)
        data = self.doc.doc.extract_font(info["font_xref"])[3]
        with TTFont(io.BytesIO(data), lazy=True) as subset:
            self.assertNotIn("cmap", subset)
        self.assertFalse(fitz.Font(fontbuffer=data).has_glyph(ord("1"), fallback=False))
        face, _resource, restored = textedit._resolve(self.doc.doc, 0, info["runs"][0])
        self.assertEqual(textedit._font_identity(restored), textedit._font_identity(data))
        self.assertTrue(all(face.has_glyph(ord(c), fallback=False) for c in "0123456789"))
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaisesRegex(ValueError, "glyph.*override"):
            self.doc.replace_text(**self.args(info, "12345678Z"))
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        neighbors = self.signatures(info["target"]["char_ids"])
        original_program = self.font_program(info)
        self.doc.replace_text(**self.args(info, "123456789"))
        updated = self.doc.text_at(0, (95, 87))
        self.assertEqual(updated["font_status"], "available")
        self.assertGreater(updated["font_xref"], 0)
        self.doc.replace_text(**self.args(updated, "1234567890"))
        self.persisted()
        final = self.doc.text_at(0, (95, 87))
        self.assertEqual(final["text"], "1234567890")
        self.assertEqual(self.font_program(final), original_program)
        self.assertFalse(neighbors - self.signatures())

    def test_ligature_cluster_cannot_supply_an_inferred_standalone_character(self):
        builder = FontBuilder(1000, isTTF=True)
        order = [".notdef", "f", "i", "fi"]
        builder.setupGlyphOrder(order)
        builder.setupCharacterMap({ord("f"): "f", ord("i"): "i", 0xFB01: "fi"})
        glyphs = {}
        outlines = {".notdef": [], "f": [(0, 250)], "i": [(0, 100)],
                    "fi": [(0, 250), (350, 450)]}
        for name, rectangles in outlines.items():
            pen = TTGlyphPen(None)
            for left, right in rectangles:
                pen.moveTo((left, 0))
                pen.lineTo((right, 0))
                pen.lineTo((right, 700))
                pen.lineTo((left, 700))
                pen.closePath()
            glyphs[name] = pen.glyph()
        builder.setupGlyf(glyphs)
        builder.setupHorizontalMetrics({".notdef": (600, 0), "f": (350, 0),
                                        "i": (200, 0), "fi": (550, 0)})
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({"familyName": "Synthetic Ligature", "styleName": "Regular",
                                "uniqueFontIdentifier": "SyntheticLigature-Regular",
                                "fullName": "Synthetic Ligature Regular",
                                "psName": "SyntheticLigature-Regular", "version": "Version 1.0"})
        builder.setupOS2(sTypoAscender=800, sTypoDescender=-200,
                         usWinAscent=800, usWinDescent=200)
        builder.setupPost()
        builder.setupMaxp()
        builder.font["head"].created = builder.font["head"].modified = 2082844800
        builder.font.recalcTimestamp = False
        buffer = io.BytesIO()
        builder.font.save(buffer)
        pdf = fitz.open()
        page = pdf.new_page(width=250, height=150)
        page.insert_font(fontname="ligature", fontbuffer=buffer.getvalue())
        page.insert_text((40, 70), "\ufb01", fontsize=12, fontname="ligature")
        font_xref = page.get_fonts()[0][0]
        kind, value = pdf.xref_get_key(font_xref, "ToUnicode")
        self.assertEqual(kind, "xref")
        cmap_xref = int(value.split()[0])
        cmap = pdf.xref_stream(cmap_xref)
        expanded = cmap.replace(b"<fb01>", b"<00660069>").replace(b"<FB01>", b"<00660069>")
        self.assertNotEqual(expanded, cmap)
        pdf.update_stream(cmap_xref, expanded)
        pdf.subset_fonts(fallback=False)
        self.remove_subset_cmaps(pdf)
        self.load(pdf)
        trace = self.doc.doc[0].get_texttrace()
        self.assertIn(-1, [char[1] for span in trace for char in span["chars"]])
        info = self.doc.text_at(0, (42, 66))
        self.assertEqual(info["text"], "fi")
        self.assertEqual(info["font_status"], "unavailable")
        self.assertEqual(len(info["target"]["char_ids"]), 2)
        for char_id in info["target"]["char_ids"]:
            with self.assertRaises(ValueError):
                self.doc.delete_text(0, [char_id])
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):
            self.doc.replace_text(**self.args(info, "f"))
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        self.doc.replace_text(**self.args(info, "f", font_override="Helvetica"))
        self.assertEqual(self.doc.text_at(0, (42, 66))["text"], "f")

    def test_large_font_line_box_does_not_block_empty_same_row_extension(self):
        builder = FontBuilder(1000, isTTF=True)
        order = [".notdef", "space"] + ["digit" + str(i) for i in range(10)]
        builder.setupGlyphOrder(order)
        builder.setupCharacterMap({32: "space", **{ord(str(i)): order[i + 2] for i in range(10)}})
        glyphs = {}
        for name in order:
            pen = TTGlyphPen(None)
            if name not in (".notdef", "space"):
                pen.moveTo((50, 0))
                pen.lineTo((550, 0))
                pen.lineTo((550, 700))
                pen.lineTo((50, 700))
                pen.closePath()
            glyphs[name] = pen.glyph()
        builder.setupGlyf(glyphs)
        builder.setupHorizontalMetrics({name: (600, 0) for name in order})
        builder.setupHorizontalHeader(ascent=900, descent=-200)
        builder.setupNameTable({"familyName": "Metric Fixture", "styleName": "Regular",
                                "uniqueFontIdentifier": "MetricFixture-Regular",
                                "fullName": "Metric Fixture Regular", "psName": "MetricFixture-Regular",
                                "version": "Version 1.0"})
        builder.setupOS2(sTypoAscender=900, sTypoDescender=-200,
                         usWinAscent=900, usWinDescent=200)
        builder.setupPost()
        builder.setupMaxp()
        builder.font["head"].created = builder.font["head"].modified = 2082844800
        builder.font.recalcTimestamp = False
        font = io.BytesIO()
        builder.font.save(font)
        pdf = fitz.open()
        page = pdf.new_page(width=400, height=160)
        page.insert_font(fontname="metric", fontbuffer=font.getvalue())
        page.insert_text((80, 60), "1234 5678", fontsize=29, fontname="metric")
        page.insert_text((250, 70), "LOWER ROW", fontsize=9)
        page.insert_text((40, 25), "KEEP HEADING", fontsize=12, fontname="hebo")
        page.draw_line((320, 35), (320, 90), width=.6)
        page.draw_line((40, 90), (320, 90), width=.6)
        self.load(pdf)
        info = self.doc.text_at(0, (100, 52))
        self.assertTrue(info["editable"])
        model = self.doc.text_model(0)
        lower = self.doc.text_at(0, (260, 67))
        self.assertGreater(info["rect"][3], lower["rect"][1])
        selected = [model["chars"][i] for i in info["target"]["char_ids"]]
        lower_chars = [model["chars"][i] for i in lower["target"]["char_ids"]]
        self.assertLess(textedit._ink_union(selected).y1, textedit._ink_union(lower_chars).y0)
        expected = self.signatures(info["target"]["char_ids"])
        program = self.font_program(info)
        self.doc.replace_text(**self.args(info, "1234 567812"))
        self.persisted()
        updated = self.doc.text_at(0, (100, 52))
        self.assertEqual(updated["text"], "1234 567812")
        self.assertEqual(updated["size"], info["size"])
        self.assertEqual(self.font_program(updated), program)
        self.assertFalse(expected - self.signatures())
        self.assertIn("KEEP HEADING", self.doc.text(0))
        self.assertIn("LOWER ROW", self.doc.text(0))

    def test_invisible_ocr_and_zero_opacity_text_are_readonly_not_image_edits(self):
        scan = fitz.open()
        scan_page = scan.new_page(width=250, height=150)
        scan_page.insert_text((20, 70), "SCAN DATA", fontsize=12)
        pixels = scan_page.get_pixmap(alpha=False)
        pdf = fitz.open()
        page = pdf.new_page(width=250, height=150)
        page.insert_image(page.rect, pixmap=pixels)
        scan.close()
        page.insert_text((20, 70), "SCAN", fontsize=12, render_mode=3)
        page.insert_text((58, 70), "DATA", fontsize=12, render_mode=3)
        page.insert_text((20, 95), "TRANSPARENT", fontsize=12, fill_opacity=0)
        page.insert_text((20, 125), "VISIBLE", fontsize=12)
        self.load(pdf)
        source = self.doc.doc
        before = source.tobytes(no_new_id=True)
        self.assertIn("SCAN DATA", self.doc.text(0))
        self.assertTrue(any(c["synthetic"] and c["text"].isspace()
                            for c in self.doc.text_model(0)["chars"]))
        for point in ((35, 66), (35, 91)):
            info = self.doc.text_at(0, point)
            self.assertFalse(info["editable"])
            self.assertFalse(info["font_available"])
            self.assertEqual(info["font_status"], "ocr_layer")
            self.assertTrue(all(not run["font_available"] for run in info["runs"]))
            with self.assertRaises(ValueError):
                self.doc.replace_text(**self.args(info, "NEW", font_override="Helvetica"))
            with self.assertRaises(ValueError):
                self.doc.delete_text(0, info["target"]["char_ids"])
            self.assertIs(self.doc.doc, source)
            self.assertEqual(source.tobytes(no_new_id=True), before)
        self.assertTrue(self.doc.text_at(0, (35, 121))["editable"])

    def test_nameless_sfnt_keeps_external_pdf_name_after_save_and_reedit(self):
        info = self.fixture(embedded=True)
        records = textedit._font_records(self.doc.doc, 0)
        regular = next(r for r in records if r["row"][0] == info["font_xref"])
        bold = next(r for r in records if r["face"] is not None and r["face"].is_bold)
        programs = []
        for record in (regular, bold):
            _face, data = textedit._mapped_font(self.doc.doc, 0, record, "0123456789")
            with TTFont(io.BytesIO(data), recalcBBoxes=False, recalcTimestamp=False,
                        lazy=True) as font:
                if "name" in font:
                    del font["name"]
                output = io.BytesIO()
                font.save(output, reorderTables=False)
            programs.append(output.getvalue())
        pdf = fitz.open()
        page = pdf.new_page(width=500, height=200)
        source = page.insert_font(fontname="source_number", fontbuffer=programs[0])
        pdf.xref_set_key(source, "BaseFont", "/ExternalNumberFont")
        kind, value = pdf.xref_get_key(source, "DescendantFonts")
        self.assertEqual(kind, "array")
        child = int(value.lstrip("[ ").split()[0])
        pdf.xref_set_key(child, "BaseFont", "/ExternalNumberFont")
        kind, value = pdf.xref_get_key(child, "FontDescriptor")
        self.assertEqual(kind, "xref")
        descriptor = int(value.split()[0])
        pdf.xref_set_key(descriptor, "FontName", "/ExternalNumberFont")
        page.insert_text((80, 90), "12345678", fontsize=10, fontname="source_number")
        page.insert_font(fontname="other_null", fontbuffer=programs[1])
        page.insert_text((40, 150), "BOLD 0123456789", fontsize=10, fontname="other_null")
        # Close the old generated fixture before replacing its path.
        self.doc.close()
        self.load(pdf)
        original = self.doc.text_at(0, (95, 87))
        self.assertEqual(original["font_name"], "ExternalNumberFont")
        self.assertEqual(original["font_status"], "available")
        with TTFont(io.BytesIO(self.doc.doc.extract_font(original["font_xref"])[3]),
                    lazy=True) as font:
            self.assertNotIn("name", font)
        program = self.font_program(original)
        neighbors = self.signatures(original["target"]["char_ids"])
        self.doc.replace_text(**self.args(original, "123456789"))
        self.persisted()
        self.assertNotIn("source_number", [row[4] for row in self.doc.doc[0].get_fonts()])
        self.assertTrue(any(row[3] == "(null)" for row in self.doc.doc[0].get_fonts()))
        updated = self.doc.text_at(0, (95, 87))
        self.assertEqual(updated["font_name"], "ExternalNumberFont")
        self.assertEqual(updated["font_status"], "available")
        self.assertEqual(self.font_program(updated), program)
        self.doc.replace_text(**self.args(updated, "1234567890"))
        self.persisted()
        final = self.doc.text_at(0, (95, 87))
        self.assertEqual(final["text"], "1234567890")
        self.assertEqual(final["font_name"], "ExternalNumberFont")
        self.assertEqual(final["font_status"], "available")
        self.assertEqual(self.font_program(final), program)
        self.assertFalse(neighbors - self.signatures())
        root = final["font_xref"]
        self.assertEqual(self.doc.doc.xref_get_key(root, "BaseFont"),
                         ("name", "/ExternalNumberFont"))
        child = int(self.doc.doc.xref_get_key(root, "DescendantFonts")[1].lstrip("[ ").split()[0])
        self.assertEqual(self.doc.doc.xref_get_key(child, "BaseFont"),
                         ("name", "/ExternalNumberFont"))
        descriptor = int(self.doc.doc.xref_get_key(child, "FontDescriptor")[1].split()[0])
        self.assertEqual(self.doc.doc.xref_get_key(descriptor, "FontName"),
                         ("name", "/ExternalNumberFont"))

    def test_annotation_border_does_not_limit_page_text_and_comment_survives(self):
        pdf = fitz.open()
        page = pdf.new_page(width=360, height=180)
        page.insert_text((40, 80), "alpha", fontsize=12)
        annotation = page.add_rect_annot(fitz.Rect(77, 65, 125, 90))
        annotation.set_info(content="Keep this comment")
        annotation.set_colors(stroke=(1, 0, 0))
        annotation.update()
        original_rect = tuple(annotation.rect)
        self.load(pdf)
        info = self.doc.text_at(0, (45, 77))
        self.doc.replace_text(**self.args(info, "alphabet"))
        self.persisted()
        self.assertIn("alphabet", self.doc.text(0))
        page = self.doc.doc[0]
        comments = list(page.annots())
        self.assertEqual(len(comments), 1)
        self.assertEqual(comments[0].info["content"], "Keep this comment")
        self.assertEqual(tuple(comments[0].rect), original_rect)
        self.assertEqual(comments[0].colors["stroke"], [1., 0., 0.])

    def test_page_search_replace_excludes_comments_and_preserves_their_appearance(self):
        pdf = fitz.open()
        page = pdf.new_page(width=360, height=180)
        page.insert_text((40, 80), "alpha", fontsize=12)
        comment_rect = fitz.Rect(210, 35, 345, 70)
        page.add_freetext_annot(comment_rect, "COMMENT TEXT", fontsize=9)
        self.load(pdf)
        page = self.doc.doc[0]
        before = page.get_pixmap(clip=comment_rect, annots=True).samples
        self.assertIsNone(self.doc.text_at(0, (220, 45)))
        self.assertEqual(self.doc.search_replace("COMMENT", "CHANGED"), [])
        self.assertEqual(self.doc.search_replace("alpha", "alphabet"), [(0, 1)])
        self.persisted()
        page = self.doc.doc[0]
        self.assertEqual(page.get_pixmap(clip=comment_rect, annots=True).samples, before)
        self.assertEqual(page.first_annot.info["content"], "COMMENT TEXT")

    def test_search_replace_preserves_fractional_font_advances_after_pdf_serialization(self):
        pdf = fitz.open()
        page = pdf.new_page(width=500, height=200)
        page.insert_text((60, 118), "Contoh dokumen untuk mencoba editor", fontsize=13)
        page.insert_text((60, 160), "KEEP NEIGHBOR", fontsize=13)
        self.load(pdf)
        self.assertEqual(self.doc.search_replace("Coba", "Uji coba"), [(0, 1)])
        self.persisted()
        self.assertIn("menUji coba", self.doc.text(0))
        self.assertIn("KEEP NEIGHBOR", self.doc.text(0))
        spans = [s for b in self.doc.doc[0].get_text("dict")["blocks"]
                 for line in b.get("lines", []) for s in line["spans"]]
        self.assertTrue(all(abs(s["size"] - 13) < .001 for s in spans))



    def test_replace_all_rolls_back_earlier_matches_when_later_field_overflows(self):
        pdf = fitz.open()
        page = pdf.new_page(width=360, height=200)
        page.draw_rect(fitz.Rect(40, 35, 90, 90), color=(0, 0, 0))
        page.insert_text((43, 70), "token", fontsize=11)
        page.insert_text((40, 150), "token", fontsize=11)
        self.load(pdf)
        before = self.doc.doc.tobytes(no_new_id=True)
        with self.assertRaises(ValueError):
            self.doc.search_replace("token", "replacement")
        self.assertEqual(self.doc.doc.tobytes(no_new_id=True), before)
        self.assertEqual(self.doc.text(0).count("token"), 2)
        self.assertNotIn("replacement", self.doc.text(0))

    def test_raster_only_page_has_no_fabricated_text_target(self):
        pdf = fitz.open()
        page = pdf.new_page(width=250, height=150)
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 6, 6), False)
        pix.clear_with(140)
        page.insert_image(page.rect, pixmap=pix)
        self.load(pdf)
        self.assertEqual(self.doc.text_model(0), {"chars": [], "words": []})
        self.assertIsNone(self.doc.text_at(0, (80, 80)))


if __name__ == "__main__":
    unittest.main()

"""Gesture-equivalent public operations, not synthetic native mouse tests.

The sidecar receives the same PDF-space geometry as a frontend gesture. Saved
PDF assertions verify the visible result independently of controller state.
"""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf as fitz
from native_client import NativeClient
from sample.make_demo import build


def annotations(client, ident):
    return client.request("inspect", doc=ident, page=0)["annotations"]


def test_annotation_operations(client, tmp):
    source = tmp / "gestures.pdf"
    build(str(source))
    ident = client.request("open", path=str(source))["id"]
    words = client.request("inspect", doc=ident, page=0)["words"]
    assert any(word[4] == "Coba" for word in words), words
    client.execute(ident, "annot_text_markup", page=0, rect=[55, 165, 410, 183], kind="highlight")
    assert any(a["kind"] == "highlight" for a in annotations(client, ident))
    client.execute(ident, "add_ink", page=0, strokes=[[[300, 330], [340, 350], [380, 340]]])
    assert any(a["kind"] == "ink" for a in annotations(client, ident))
    client.execute(ident, "add_line", page=0, p1=[60, 260], p2=[200, 300], arrow=True)
    arrow = next(a for a in annotations(client, ident) if a["kind"] == "arrow")
    client.execute(ident, "update_annotation", page=0, xref=arrow["xref"], content="arrow survives")
    client.execute(ident, "add_callout", page=0, rect=[260, 300, 380, 350],
                   target=[230, 380], text="Callout persists")
    client.execute(ident, "add_stamp_text", page=0, rect=[350, 540, 490, 580], text="APPROVED")
    client.execute(ident, "add_polyline", page=0, points=[[60, 550], [110, 590], [160, 550]], closed=True)
    assert any(a["kind"] == "polygon" for a in annotations(client, ident))
    client.execute(ident, "add_shape", page=0, rect=[120, 480, 220, 540], kind="rect")
    shape = next(a for a in annotations(client, ident) if a["kind"] == "rect")
    xref = shape["xref"]
    # Move and resize use explicit geometry just as the inspector and canvas do.
    requested = [155, 505, 285, 583]
    client.execute(ident, "update_annotation", page=0, xref=xref,
                   rect=requested, color=[0.1, 0.5, 0.2], width=3, content="delete this rectangle")
    moved = next(a for a in annotations(client, ident) if a["xref"] == xref)
    bounds = moved["rect"]
    assert abs((bounds[0] + bounds[2]) - (requested[0] + requested[2])) < 0.01, moved
    assert abs((bounds[1] + bounds[3]) - (requested[1] + requested[3])) < 0.01, moved
    # Appearance bounds may include the selected stroke outside the requested rectangle.
    for start, end in ((0, 2), (1, 3)):
        requested_size = requested[end] - requested[start]
        assert requested_size <= bounds[end] - bounds[start] <= requested_size + 2 * moved["width"], moved
    assert moved["width"] == 3, moved
    client.execute(ident, "delete_annotation", page=0, xref=xref)
    assert not any(a["xref"] == xref for a in annotations(client, ident))
    client.execute(ident, "undo")
    assert any(a["content"] == "delete this rectangle" for a in annotations(client, ident))
    client.execute(ident, "redo")
    assert not any(a["content"] == "delete this rectangle" for a in annotations(client, ident))
    output = tmp / "gestures_saved.pdf"
    client.execute(ident, "save_as", out_path=str(output))
    with fitz.open(output) as doc:
        page = doc[0]
        saved = list(page.annots())
        types = {a.type[0] for a in saved}
        assert {fitz.PDF_ANNOT_HIGHLIGHT, fitz.PDF_ANNOT_INK,
                fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_POLYGON} <= types
        contents = {a.info["content"] for a in saved}
        assert {"arrow survives", "Callout persists", "APPROVED"} <= contents
        assert "delete this rectangle" not in contents
        assert page.search_for("Coba sorot"), "Markup destroyed the original selectable text"
    print("[ok] PDF-space highlight/ink/arrow/callout/stamp/polygon and annotation move/resize/delete persist")


def test_paragraph_reflow(client, tmp):
    source = tmp / "paragraph.pdf"
    build(str(source))
    ident = client.request("open", path=str(source))["id"]
    info = client.request("text_at", doc=ident, page=0, point=[120, 170], scope="paragraph")
    assert info and "Coba" in info["text"], info
    args = {key: info[key] for key in (
        "rect", "font", "color", "bg", "bold", "italic", "baseline", "single",
        "font_name", "line_gap", "indent", "align", "target") if key in info}
    args["line_gap"] = 13.5  # Explicit leading fits two 12pt lines before the next paragraph.
    client.execute(ident, "replace_text", page=0, fontsize=info["size"],
                   new_text="Baris satu\nBaris dua", **args)
    output = tmp / "paragraph_saved.pdf"
    client.execute(ident, "save_as", out_path=str(output))
    with fitz.open(output) as doc:
        page = doc[0]
        assert page.search_for("Baris satu") and page.search_for("Baris dua")
        assert not page.search_for("Coba sorot")
        first, second = page.search_for("Baris satu")[0], page.search_for("Baris dua")[0]
        assert abs((second.y0 - first.y0) - 13.5) < 0.05, (first, second)
        assert page.search_for("Klik di sini"), "Editing one paragraph removed its neighbour"
    print("[ok] paragraph replacement preserves explicit newline and adjacent text after save")


def test_transfer_operations(client, tmp):
    source = tmp / "transfer_source.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "Nama: Alice Example")
        page.insert_text((72, 130), "Alamat: Jalan Melati 7")
        doc.save(source)
    source_id = client.request("open", path=str(source))["id"]
    scanned = client.execute(source_id, "scan_transfer", page=0)["value"]
    assert scanned["source"] == {"doc": source_id, "page": 0, "revision": 0}
    assert any("Alice Example" == value for _label, value in scanned["paste_items"]), scanned
    target = client.request("new")
    target_id = target["id"]
    for index, name in enumerate(("Nama", "Alamat")):
        client.execute(target_id, "add_form_field", page=0, rect=[72, 100 + index * 40, 360, 124 + index * 40],
                       kind="text", name=name)
    # Transfer-panel edits are sent through the public source override.
    edited = dict(scanned)
    edited["key_values"] = [[key, "Bob Reviewed" if value == "Alice Example" else value]
                            for key, value in scanned["key_values"]]
    planned = client.execute(target_id, "plan_template_fill", page=0, source=edited)["value"]
    plan = planned["placements"]
    chosen = {placement["widget_name"]: placement for placement in plan}
    assert chosen["Nama"]["text"] == "Bob Reviewed", plan
    assert chosen["Alamat"]["text"] == "Jalan Melati 7", plan
    chosen["Alamat"]["enabled"] = False
    applied = client.execute(target_id, "apply_placements", placements=plan,
                             source=planned["source"],
                             expected_revision=planned["destination"]["revision"])
    assert applied["value"] == 1
    # Manual Transfer uses the same reviewed placement transaction as templates.
    manual = {"kind": "kv", "row_label": "Manual", "source_header": "Nama",
              "target_header": "Manual", "page": 0, "rect": [72, 240, 400, 270],
              "text": "Alice Example", "fontsize": 12}
    client.execute(target_id, "apply_placements", placements=[manual], source=scanned["source"],
                   expected_revision=applied["document"]["revision"])
    output = tmp / "transfer_saved.pdf"
    client.execute(target_id, "save_as", out_path=str(output))
    with fitz.open(output) as doc:
        values = {widget.field_name: widget.field_value for widget in doc[0].widgets()}
        assert values == {"Nama": "Bob Reviewed", "Alamat": ""}, values
        assert doc[0].search_for("Alice Example"), "Selected scan item was not pasted as real text"
    assert client.request("search", doc=source_id, query="Alice Example")
    assert client.request("search", doc=source_id, query="Bob Reviewed") == []
    print("[ok] cross-document scan, reviewed template values, disabled placement and text paste persist")


def main():
    with tempfile.TemporaryDirectory(prefix="pdfstudio_operations_") as directory:
        tmp = Path(directory)
        with NativeClient(tmp / "rpc") as client:
            test_annotation_operations(client, tmp)
            test_paragraph_reflow(client, tmp)
            test_transfer_operations(client, tmp)
    print("Gesture-equivalent operation contracts passed (no mouse automation)")


if __name__ == "__main__":
    main()

"""Desktop feature contracts exercised through the real native JSONL sidecar."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf as fitz
from native_client import NativeClient
from sample.make_demo import build


def make_image(path, width, height, color):
    with fitz.open() as doc:
        page = doc.new_page(width=width, height=height)
        page.draw_rect(page.rect, color=None, fill=color)
        page.get_pixmap(alpha=False).save(str(path))


def test_workspace_recovery(tmp):
    paths = [tmp / "workspace1.pdf", tmp / "workspace2.pdf"]
    for path in paths:
        build(str(path))
    with NativeClient(tmp / "workspace_rpc") as client:
        documents = [client.request("open", path=str(path)) for path in paths]
        assert documents[0]["id"] != documents[1]["id"]
        assert client.request("open", path=str(paths[0].parent / "." / paths[0].name))["id"] == documents[0]["id"]
        assert len(client.request("state")["documents"]) == 2
        for index, doc in enumerate(documents):
            client.execute(doc["id"], "add_note", page=0, point=[120, 120], text=f"recover tab {index}")
        saved = client.request("autosave")
        assert set(saved["saved"]) == {doc["id"] for doc in documents}, saved
        snapshots = client.request("hello")["recovery"]
        assert {Path(entry["original"]) for entry in snapshots} == set(paths), snapshots
        for index, path in enumerate(paths):
            entry = next(entry for entry in snapshots if Path(entry["original"]) == path)
            with fitz.open(entry["snapshot"]) as snapshot:
                assert any(a.info["content"] == f"recover tab {index}" for a in snapshot[0].annots())
            with fitz.open(path) as original:
                assert not any(a.info["content"].startswith("recover tab") for a in original[0].annots() or [])
    # Shutdown retains unsaved snapshots; a new real sidecar can restore them.
    with NativeClient(tmp / "workspace_rpc") as client:
        entries = client.request("hello")["recovery"]
        assert len(entries) == 2, entries
        for index, path in enumerate(paths):
            entry = next(entry for entry in entries if Path(entry["original"]) == path)
            restored = client.execute(None, "recover", snapshot=entry["snapshot"])["value"]
            assert restored["dirty"] and Path(restored["path"]) == path
            annotations = client.request("inspect", doc=restored["id"], page=0)["annotations"]
            assert any(a["content"] == f"recover tab {index}" for a in annotations)
            if index == 0:
                saved = client.execute(restored["id"], "save")["document"]
                assert not saved["dirty"]
                client.request("close", doc=restored["id"])
                with fitz.open(path) as persisted:
                    assert any(a.info["content"] == "recover tab 0" for a in persisted[0].annots())
            else:
                client.request("close", doc=restored["id"], discard=True)
            assert not Path(entry["snapshot"]).exists()
        assert client.request("hello")["recovery"] == []
        assert client.request("state")["documents"] == []
    print("[ok] multi-document dedup, all-tab autosave, restart recovery, save/discard cleanup")


def test_search(client, tmp):
    source = tmp / "search.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), "Sorot sorot SOROT sorotan")
        doc.new_page().insert_text((72, 100), "sorot")
        doc.save(source)
    ident = client.request("open", path=str(source))["id"]
    assert len(client.request("search", doc=ident, query="sorot")) == 5
    whole = client.request("search", doc=ident, query="sorot", whole_word=True)
    assert [hit["page"] for hit in whole] == [0, 0, 0, 1], whole
    assert all(hit["snippet"] and len(hit["rect"]) == 4 for hit in whole)
    assert len(client.request("search", doc=ident, query="sorot", whole_word=True, match_case=True)) == 2
    assert len(client.request("search", doc=ident, query="SOROT", whole_word=True, match_case=True)) == 1
    assert client.request("search", doc=ident, query="Sorotan", match_case=True) == []
    print("[ok] case-sensitive and whole-word search preserve page/context results")


def test_paragraph_styles(client, tmp):
    source = tmp / "mixed.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 120), "Teks biasa dengan ", fontsize=12, fontname="tiro")
        page.insert_text((170, 120), "kata miring", fontsize=12, fontname="tiit")
        page.insert_text((232, 120), " di tengah.", fontsize=12, fontname="tiro")
        doc.save(source)
    ident = client.request("open", path=str(source))["id"]
    info = client.request("text_at", doc=ident, page=0, point=[120, 116])
    assert info and any(run["italic"] for run in info["runs"]), info
    assert any(not run["italic"] for run in info["runs"]), info
    args = {key: info[key] for key in (
        "rect", "font", "color", "bg", "bold", "italic", "baseline", "single",
        "font_name", "line_gap", "indent", "align", "target") if key in info}
    regular = next(run for run in info["runs"] if not run["italic"])
    italic = next(run for run in info["runs"] if run["italic"])
    args.update(page=0, fontsize=info["size"], new_text="Teks tebal dan miring",
                runs=[{**regular, "text": "Teks "},
                      {**regular, "text": "tebal", "bold": True},
                      {**regular, "text": " dan "},
                      {**italic, "text": "miring"}])
    client.execute(ident, "replace_text", **args)
    output = tmp / "styled.pdf"
    client.execute(ident, "save_as", out_path=str(output))
    with fitz.open(output) as doc:
        spans = [span for block in doc[0].get_text("dict")["blocks"]
                 for line in block.get("lines", []) for span in line["spans"]]
        assert "Teks tebal dan miring" in " ".join(doc[0].get_text().split())
        assert any("tebal" in s["text"] and (s["flags"] & 16) for s in spans), spans
        assert any("miring" in s["text"] and (s["flags"] & 2) for s in spans), spans
    print("[ok] serialized paragraph styles survive RPC edit and PDF save")


def test_forms_images_crop(client, tmp, images):
    source = tmp / "forms_images.pdf"
    build(str(source))
    ident = client.request("open", path=str(source))["id"]
    client.execute(ident, "insert_image", page=0, rect=[340, 480, 460, 580], image_path=str(images[0]))
    embedded = client.request("inspect", doc=ident, page=0)["images"]
    assert len(embedded) == 1, embedded
    extracted = tmp / "extracted.png"
    client.execute(ident, "extract_page_image", xref=embedded[0]["xref"], out_path=str(extracted))
    assert fitz.Pixmap(str(extracted)).samples == fitz.Pixmap(str(images[0])).samples
    client.execute(ident, "replace_page_image", page=0, xref=embedded[0]["xref"], image_path=str(images[1]))
    replaced = client.request("inspect", doc=ident, page=0)["images"]
    assert len(replaced) == 1 and (replaced[0]["width"], replaced[0]["height"]) == (180, 80), replaced
    client.execute(ident, "delete_page_image", page=0, xref=replaced[0]["xref"])
    assert client.request("inspect", doc=ident, page=0)["images"] == []
    fields = [
        ("text", "email_user", [60, 620, 220, 646], {"default": "a@b.com"}),
        ("checkbox", "approved", [240, 620, 260, 640], {}),
        ("combobox", "jurusan", [280, 620, 430, 646], {"options": ["SIIO", "ABO", "TIO"]}),
    ]
    for kind, name, rect, extra in fields:
        assert client.execute(ident, "add_form_field", page=0, rect=rect, kind=kind, name=name, **extra)["value"] == name
    client.execute(ident, "set_widget", page=0, field_name="nama", value="Glend")
    client.execute(ident, "set_widget", page=0, field_name="approved", value="Yes")
    client.execute(ident, "set_widget", page=0, field_name="jurusan", value="ABO")
    original = client.request("state")["documents"]
    size = next(doc for doc in original if doc["id"] == ident)["pages"][1]
    auto = client.execute(ident, "auto_crop_pages", pages=[1], margin=10)["document"]["pages"][1]
    assert auto["width"] < size["width"] and auto["height"] < size["height"], (size, auto)
    client.execute(ident, "reset_crop", pages=[1])
    cropped = client.execute(ident, "crop_pages", pages=[1], left=20, right=20, top=20, bottom=20)["document"]["pages"][1]
    assert abs(cropped["width"] - (size["width"] - 40)) < 1
    reset = client.execute(ident, "reset_crop", pages=[1])["document"]["pages"][1]
    assert reset == size
    output = tmp / "forms_saved.pdf"
    client.execute(ident, "save_as", out_path=str(output))
    with fitz.open(output) as doc:
        widgets = {widget.field_name: widget for widget in doc[0].widgets()}
        assert widgets["nama"].field_value == "Glend"
        assert widgets["email_user"].field_value == "a@b.com"
        assert widgets["approved"].field_value not in ("Off", "", False)
        assert widgets["jurusan"].field_value == "ABO"
        assert widgets["jurusan"].choice_values == ["SIIO", "ABO", "TIO"]
        assert not any(info["width"] > 1 or info["height"] > 1 for info in doc[0].get_image_info())
    print("[ok] image extract/replace/delete, persisted form values/options, auto/manual/reset crop")


def test_document_capabilities(client, tmp):
    source = tmp / "document_capabilities.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.new_page()
        layer = doc.add_ocg("Watermark Layer", on=True)
        page = doc[0]
        page.insert_text((72, 100), "Layer content", fontsize=24, oc=layer)
        page.insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(60, 130, 200, 160), "page": 1})
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(220, 130, 380, 160),
                          "uri": "https://example.com"})
        doc.embfile_add("notes.txt", b"private attachment")
        doc.set_metadata({"title": "Original title", "author": "Original author"})
        doc.save(source)
    ident = client.request("open", path=str(source))["id"]
    inspected = client.request("inspect", doc=ident, page=0)
    assert any(link.get("page") == 1 for link in inspected["links"]), inspected["links"]
    assert any(link.get("uri") == "https://example.com" for link in inspected["links"])
    assert inspected["layers"][0]["name"] == "Watermark Layer"
    rendered_on = client.request("render", doc=ident, page=0, zoom=0.5)
    visible = Path(rendered_on["path"]).read_bytes()
    client.execute(ident, "set_layer_visible", xref=inspected["layers"][0]["xref"], on=False)
    assert not client.request("inspect", doc=ident, page=0)["layers"][0]["on"]
    rendered_off = client.request("render", doc=ident, page=0, zoom=0.5)
    assert Path(rendered_off["path"]).read_bytes() != visible, "Layer visibility did not affect the rendered page"
    client.execute(ident, "set_layer_visible", xref=inspected["layers"][0]["xref"], on=True)
    client.execute(ident, "set_metadata", title="Reviewed title", author="Reviewer")
    outline = [{"level": 1, "title": "Start", "page": 0},
               {"level": 2, "title": "Details", "page": 1}]
    client.execute(ident, "set_outline", entries=outline)
    client.execute(ident, "add_shape", page=0, rect=[300, 200, 400, 250], kind="circle")
    assert any(a["kind"] == "ellipse" for a in client.request("inspect", doc=ident, page=0)["annotations"])
    # Removing attachments must not silently erase requested metadata or links.
    client.execute(ident, "sanitize", metadata=False, javascript=True, embedded=True,
                   hidden=False, attachments=True)
    assert client.request("inspect", doc=ident, page=0)["attachments"] == []
    encrypted = tmp / "encrypted.pdf"
    client.execute(ident, "protect", out_path=str(encrypted), user_pw="secret123",
                   owner_pw="owner123", allow_print=True, allow_copy=True, allow_modify=True)
    protected = client.request("open", path=str(encrypted), password="secret123")
    assert protected["encrypted"]
    client.execute(protected["id"], "add_note", page=0, point=[100, 200], text="encrypted note")
    client.execute(protected["id"], "save")
    with fitz.open(encrypted) as doc:
        assert doc.needs_pass and doc.authenticate("secret123")
        assert doc.metadata["title"] == "Reviewed title" and doc.metadata["author"] == "Reviewer"
        assert doc.get_toc() == [[1, "Start", 1], [2, "Details", 2]]
        assert doc.embfile_count() == 0
        page = doc[0]
        assert any(a.info["content"] == "encrypted note" for a in page.annots())
        assert any(a.type[0] == fitz.PDF_ANNOT_CIRCLE for a in page.annots())
        assert any(link.get("uri") == "https://example.com" for link in page.get_links())
    print("[ok] inspector links/layers, visible layer toggle, metadata/outline/sanitize and encrypted save")


def test_signatures_exports(client, tmp, images):
    converted = tmp / "from_images.pdf"
    client.execute(None, "create_pdf_from_images", image_paths=[str(p) for p in images], out_path=str(converted))
    with fitz.open(converted) as doc:
        assert doc.page_count == 2
        assert [(page.get_image_info()[0]["width"], page.get_image_info()[0]["height"])
                for page in doc] == [(160, 60), (180, 80)]
    saved_sig = client.execute(None, "save_signature", image_path=str(images[0]), name="Paraf Resmi")["value"]
    library_path = saved_sig["path"]
    assert Path(library_path).is_file()
    assert any(entry["path"] == library_path for entry in client.request("hello")["signatures"])
    source = tmp / "export_source.pdf"
    build(str(source))
    ident = client.request("open", path=str(source))["id"]
    client.execute(ident, "insert_image", page=0, rect=[360, 500, 480, 600], image_path=library_path)
    client.execute(None, "delete_signature", path=library_path)
    assert not Path(library_path).exists() and client.request("hello")["signatures"] == []
    text = tmp / "export.txt"
    word = tmp / "export.docx"
    assert client.execute(ident, "export_text", out_path=str(text))["value"] == 3
    assert "PDF Studio" in text.read_text(encoding="utf-8")
    assert client.execute(ident, "export_docx", out_path=str(word))["value"] == 3
    with zipfile.ZipFile(word) as archive:
        assert any(name.startswith("word/media/image") for name in archive.namelist())
        assert "PDF Studio" in "".join(ET.fromstring(archive.read("word/document.xml")).itertext())
    pfx = tmp / "cert.pfx"
    client.execute(None, "make_self_signed_pfx", out_path=str(pfx), name="PDF Studio Test", password="secret123")
    for index, rect in enumerate(([60, 620, 220, 680], [260, 620, 420, 680]), 1):
        signed = tmp / f"signed{index}.pdf"
        client.execute(ident, "digital_sign", out_path=str(signed), page=0, rect=rect,
                       pfx_path=str(pfx), passphrase="secret123", reason=f"Approval {index}", location="Test")
        opened = client.request("open", path=str(signed))
        assert opened["has_signatures"], opened
        ident = opened["id"]
    verified = client.execute(ident, "verify_signatures")["value"]
    assert {entry["field_name"] for entry in verified} == {"Signature1", "Signature2"}, verified
    assert all(entry["intact"] and entry["valid"] for entry in verified), verified
    print("[ok] image import, signature library stamping, DOCX/text export, two intact digital signatures")


def main():
    with tempfile.TemporaryDirectory(prefix="pdfstudio_desktop_") as directory:
        tmp = Path(directory)
        test_workspace_recovery(tmp)
        images = [tmp / "first.png", tmp / "second.png"]
        make_image(images[0], 160, 60, (1, 0, 0))
        make_image(images[1], 180, 80, (0, 0, 1))
        with NativeClient(tmp / "features_rpc") as client:
            test_search(client, tmp)
            test_paragraph_styles(client, tmp)
            test_forms_images_crop(client, tmp, images)
            test_document_capabilities(client, tmp)
            test_signatures_exports(client, tmp, images)
    print("Desktop feature contracts passed")


if __name__ == "__main__":
    main()

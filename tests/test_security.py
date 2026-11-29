"""Security regressions at the real JSONL boundary and exported file formats."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pymupdf as fitz
from core import ocr as winocr
from native_client import NativeClient


def test_ocr_input_validation(tmp):
    if os.name != "nt":
        print("[skip] Windows OCR input validation requires Windows PowerShell")
        return
    for path in (tmp / "missing.png", tmp):
        try:
            winocr.recognize(str(path))
        except FileNotFoundError:
            pass
        else:
            raise AssertionError(f"OCR accepted a missing image or directory: {path}")
    print("[ok] OCR rejects missing image files and directories")


def test_attachment_path_traversal(client, tmp):
    source = tmp / "hostile_attachments.pdf"
    names = ("../escaped.txt", "../../escape.txt", r"..\escape.txt", "a/b\\c:evil?.txt")
    payload = b"attachment payload, not an executable"
    with fitz.open() as doc:
        doc.new_page()
        for name in names:
            doc.embfile_add(name, payload, filename=name)
        doc.save(source)
    ident = client.request("open", path=str(source))["id"]
    listed = client.request("inspect", doc=ident, page=0)["attachments"]
    assert {entry["name"] for entry in listed} == set(names), listed
    destination = tmp / "exports"
    destination.mkdir()
    before = set(tmp.rglob("*"))
    for i, name in enumerate(names):
        selected = destination / f"selected-{i}.txt"
        client.execute(ident, "extract_attachment", name=name, out_path=str(selected))
        assert selected.read_bytes() == payload
    created = set(tmp.rglob("*")) - before
    assert created == {destination / f"selected-{i}.txt" for i in range(len(names))}, created
    print("[ok] untrusted embedded names cannot override the selected extraction path")


def test_docx_xml_escaping(client, tmp):
    source = tmp / "xml.pdf"
    text = 'Test <w:p/> & "quotes" ]]> <script>alert(1)</script>'
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), text, fontsize=12)
        doc.save(source)
    ident = client.request("open", path=str(source))["id"]
    output = tmp / "safe.docx"
    client.execute(ident, "export_docx", out_path=str(output))
    with zipfile.ZipFile(output) as archive:
        xml = archive.read("word/document.xml")
        root = ET.fromstring(xml)
    assert text in "".join(root.itertext())
    assert b"&lt;w:p/&gt;" in xml and b"&lt;script&gt;" in xml
    assert not any(element.tag.endswith("script") for element in root.iter())
    print("[ok] exported DOCX preserves hostile text as escaped XML, not markup")


def test_rpc_boundary(client, tmp):
    ident = client.request("new")["id"]
    before = client.request("state")
    for frame in ("{", "[]", '{"id":true,"method":"state"}',
                  '{"id":-1,"method":"state"}',
                  '{"id":18446744073709551616,"method":"state"}'):
        response = client.exchange(frame)
        assert "error" in response, response
    response = client.exchange('{"id":900,"method":"state","params":[]}')
    assert response["id"] == 900 and response["error"]["code"] == "invalid_params", response
    for method in ("__getattribute__", "cleanup", "eval", "os.system"):
        client.reject(method, "method_not_found")
    for operation in ("__class__", "snapshot", "cleanup", "doc.save", "eval"):
        client.reject("execute", "operation_not_found", doc=ident, operation=operation, args={})
    client.reject("execute", "invalid_params", doc=ident, operation="add_note",
                  args={"point": [10, 10], "text": "injected", "target": "cleanup"})
    client.reject("execute", "invalid_params", doc=ident, operation="add_note",
                  args={"point": [10], "text": "bad geometry"})
    client.reject("execute", "invalid_params", doc=ident, operation="delete_page",
                  args={"page": True})
    invalid = tmp / "not-a-pdf.txt"
    invalid.write_text("not PDF bytes", encoding="utf-8")
    response = client.exchange(json.dumps({"id": 901, "method": "open", "params": {"path": str(invalid)}}))
    assert response["id"] == 901 and "error" in response, response
    assert client.request("state") == before, "Rejected requests changed open documents/history"
    assert client.request("inspect", doc=ident, page=0)["annotations"] == []
    print("[ok] malformed frames, private methods, unknown args and invalid files rejected without state changes")


def main():
    with tempfile.TemporaryDirectory(prefix="pdfstudio_security_") as directory:
        tmp = Path(directory)
        test_ocr_input_validation(tmp)
        with NativeClient(tmp / "rpc") as client:
            test_rpc_boundary(client, tmp)
            test_attachment_path_traversal(client, tmp)
            test_docx_xml_escaping(client, tmp)
    print("Security regressions passed")


if __name__ == "__main__":
    main()

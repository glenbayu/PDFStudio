"""Serial native-sidecar API. PDF state, history and durable writes live here.

The registry contains callable objects, never user-controlled Python attribute names.
The catalog and dispatcher share the same schemas, checked against callable signatures.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager, ExitStack
from dataclasses import asdict, dataclass, field
import copy
import inspect
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid

from core.pdfdoc import PdfDoc, fitz, make_self_signed_pfx, create_pdf_from_images
from core import exporter, ocr as windows_ocr, recovery, signatures, transfer


class RpcError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def json_value(value):
    """Convert PDF geometry to JSON, omitting binary font/image payloads."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()
                if not isinstance(v, (bytes, bytearray, memoryview, fitz.Font))}
    if isinstance(value, (list, tuple, fitz.Rect, fitz.Point, fitz.Quad)):
        return [json_value(v) for v in value]
    raise TypeError(f"Unsupported result type: {type(value).__name__}")


def F(key, kind="text", default=None, required=False, choices=None, label=None):
    item = {"key": key, "label": label or key.replace("_", " ").title(),
            "kind": kind, "default": default, "required": required}
    if choices is not None:
        item["choices"] = choices
    return item


PAGE = F("page", "integer", 0)
PAGES = F("pages", "pages", "")
RECT = F("rect", "rect", None, True)
POINT = F("point", "point", None, True)
COLOR = F("color", "color", [0.0, 0.0, 0.0])
FONT = F("font", "choice", "Helvetica", choices=["Helvetica", "Times", "Courier"])
SIZE = F("fontsize", "number", 12.0)
OUT = F("out_path", "save_file", None, True)
WIDTH = F("width", "number", 1.5)
TEXT = F("text", "multiline", "", True)
BOLD = F("bold", "boolean", False)
ITALIC = F("italic", "boolean", False)


@dataclass
class Operation:
    spec: dict
    target: object
    engine: bool = True
    page_alias: bool | str = True


OPERATIONS: dict[str, Operation] = {}


def register(name, target, group, fields=(), *, mutates=True, document=True,
             kind=None, engine=True, label=None, page_alias=True):
    fields = [copy.deepcopy(f) for f in fields]
    if kind is None:
        kind = "tool" if any(f["kind"] in ("rect", "point") and f["required"] for f in fields) else ("dialog" if any(f["key"] != "page" for f in fields) else "action")
    OPERATIONS[name] = Operation(
        {"id": name, "label": label or name.replace("_", " ").title(), "group": group,
         "icon": {"File": "file", "Edit": "pencil", "Pages": "layers", "Comments": "message-square",
                  "Forms": "text-cursor-input", "Sign": "signature", "Document": "file-cog",
                  "Export": "download", "Transfer": "scan-text"}.get(group, "file"),
         "kind": kind, "needs_document": document, "mutates": mutates, "fields": fields},
        target, engine, page_alias)


# Every exposed engine operation has explicit native field types/defaults.
register("rotate_page", PdfDoc.rotate_page, "Pages", [PAGE, F("delta", "integer", 90)])
register("delete_page", PdfDoc.delete_page, "Pages", [PAGE])
register("insert_blank", PdfDoc.insert_blank, "Pages", [PAGE])
register("duplicate_page", PdfDoc.duplicate_page, "Pages", [PAGE])
register("move_page", PdfDoc.move_page, "Pages", [F("src", "integer", 0), F("dst", "integer", 0)])
register("merge", PdfDoc.merge, "Pages", [F("other_path", "file", None, True)])
register("insert_pages_from", PdfDoc.insert_pages_from, "Pages", [F("path", "file", None, True), PAGES, F("at", "integer", 0)])
register("export_png", PdfDoc.export_png, "Export", [PAGE, OUT, F("dpi", "integer", 200)], mutates=False)
register("export_all_png", PdfDoc.export_all_png, "Export", [F("folder", "directory", None, True), F("dpi", "integer", 150)], mutates=False)
register("export_text", exporter.export_text, "Export", [OUT, PAGES], mutates=False)
register("export_docx", exporter.export_docx, "Export", [OUT, PAGES, F("include_images", "boolean", True)], mutates=False)
register("annot_text_markup", PdfDoc.annot_text_markup, "Comments", [PAGE, RECT, F("kind", "choice", "highlight", choices=["highlight", "underline", "strikeout", "squiggly"]), F("color", "color", [1.0, 0.85, 0.2]), F("opacity", "number", 0.4)])
register("add_note", PdfDoc.add_note, "Comments", [PAGE, POINT, TEXT, F("color", "color", [1.0, 0.85, 0.2])])
register("add_text", PdfDoc.add_text, "Edit", [PAGE, RECT, TEXT, SIZE, FONT, COLOR, F("align", "integer", 0), BOLD, ITALIC])
register("replace_text", PdfDoc.replace_text, "Edit", [PAGE, RECT, F("new_text", "multiline", ""), SIZE, FONT, COLOR, F("bg", "color", [1, 1, 1]), BOLD, ITALIC, F("baseline", "number"), F("single", "boolean", False), F("font_name"), F("line_gap", "number"), F("indent", "number", 0.0), F("align", "choice", "left", choices=["left", "center", "right", "justify"]), F("runs", "json"), F("target", "json"), F("font_override", "choice", choices=["Helvetica", "Times", "Courier"]), F("write_rect", "rect")])
register("delete_text", PdfDoc.delete_text, "Edit", [PAGE, F("char_ids", "json", [], True)], kind="action")
register("add_ink", PdfDoc.add_ink, "Comments", [PAGE, F("strokes", "json", None, True), COLOR, F("width", "number", 2.0)], kind="tool")
register("add_shape", PdfDoc.add_shape, "Comments", [PAGE, RECT, F("kind", "choice", "rect", choices=["rect", "circle"]), COLOR, WIDTH])
register("insert_image", PdfDoc.insert_image, "Edit", [PAGE, RECT, F("image_path", "file", None, True), F("keep_proportion", "boolean", True)])
register("redact", PdfDoc.redact, "Edit", [PAGE, RECT])
register("add_form_field", PdfDoc.add_form_field, "Forms", [PAGE, RECT, F("kind", "choice", "text", choices=["text", "checkbox", "combobox"]), F("name", default=""), F("options", "multiline", ""), F("default", default=""), F("fontsize", "number", 11.0)])
register("crop_pages", PdfDoc.crop_pages, "Pages", [PAGES] + [F(k, "number", 0.0) for k in ("top", "bottom", "left", "right")])
register("auto_crop_pages", PdfDoc.auto_crop_pages, "Pages", [PAGES, F("margin", "number", 14.0)])
register("reset_crop", PdfDoc.reset_crop, "Pages", [PAGES])
register("delete_page_image", PdfDoc.delete_page_image, "Edit", [PAGE, F("xref", "integer", None, True)])
register("replace_page_image", PdfDoc.replace_page_image, "Edit", [PAGE, F("xref", "integer", None, True), F("image_path", "file", None, True)])
register("extract_page_image", PdfDoc.extract_page_image, "Export", [F("xref", "integer", None, True), OUT], mutates=False)
register("delete_annotation", PdfDoc.delete_annotation, "Comments", [PAGE, F("xref", "integer", None, True)])
register("remove_highlight_bands", PdfDoc.remove_highlight_bands, "Edit", [PAGE])
register("add_line", PdfDoc.add_line, "Comments", [PAGE, F("p1", "point", None, True), F("p2", "point", None, True), COLOR, WIDTH, F("arrow", "boolean", False)])
register("add_polyline", PdfDoc.add_polyline, "Comments", [PAGE, F("points", "json", None, True), COLOR, WIDTH, F("closed", "boolean", False)], kind="tool")
register("add_callout", PdfDoc.add_callout, "Comments", [PAGE, RECT, TEXT, F("target", "point"), COLOR, F("fill", "color", [1, 1, 0.85]), F("fontsize", "number", 10.0)])
register("add_stamp_text", PdfDoc.add_stamp_text, "Comments", [PAGE, RECT, F("text", "multiline", "DRAFT"), F("color", "color", [0.8, 0.1, 0.1]), F("fill", "color", [1, 1, 1]), F("fontsize", "number", 18.0), F("border", "boolean", True)])
register("watermark", PdfDoc.watermark, "Document", [TEXT, PAGES, F("size", "number", 46.0), F("color", "color", [0.85, 0.1, 0.1]), F("opacity", "number", 0.18), F("diagonal", "boolean", True), F("tiled", "boolean", False), F("bold", "boolean", True)])
register("page_numbers", PdfDoc.page_numbers, "Document", [F("position", "choice", "center-bottom", choices=["left-top", "center-top", "right-top", "left-bottom", "center-bottom", "right-bottom"]), F("start", "integer", 1), F("fmt", default="Page {page} of {total}"), F("size", "number", 9.0), F("color", "color", [0.25, 0.25, 0.25]), F("margin", "number", 26.0), PAGES, FONT, BOLD])
register("header_footer", PdfDoc.header_footer, "Document", [F("header", default=""), F("footer", default=""), F("size", "number", 9.0), F("color", "color", [0.25, 0.25, 0.25]), F("margin", "number", 26.0), PAGES, FONT, BOLD, F("align", "choice", "center", choices=["left", "center", "right"])])
register("sanitize", PdfDoc.sanitize, "Document", [
    F("metadata", "boolean", True, label="Document metadata"),
    F("javascript", "boolean", True, label="JavaScript"),
    F("embedded", "boolean", True, label="Embedded file attachments"),
    F("hidden", "boolean", True, label="Invisible text (including OCR)"),
    F("thumbnails", "boolean", False, label="Embedded thumbnails"),
    F("xml", "boolean", False, label="XML metadata"),
    F("links", "boolean", False, label="Document links"),
    F("annotations", "boolean", False, label="Apply redaction annotations"),
    F("attachments", "boolean", True, label="File attachment annotations"),
])
register("set_outline", PdfDoc.set_outline, "Document", [F("entries", "json", [], True)])
register("add_attachment", PdfDoc.add_attachment, "Document", [F("path", "file", None, True), F("desc", default="")])
register("extract_attachment", PdfDoc.extract_attachment, "Export", [F("name", required=True), OUT], mutates=False)
register("delete_attachment", PdfDoc.delete_attachment, "Document", [F("name", required=True)])
register("compare_text", PdfDoc.compare_text, "Document", [F("other_path", "file", None, True)], mutates=False)
register("make_self_signed_pfx", make_self_signed_pfx, "Sign", [OUT, F("name", default="PDF Studio"), F("password", "password", ""), F("valid_days", "integer", 365)], mutates=False, document=False)
register("create_pdf_from_images", create_pdf_from_images, "File", [F("image_paths", "multiline", "", True), OUT], mutates=False, document=False)
register("ocr_pages", PdfDoc.ocr_pages, "Document", [PAGES, F("language", default="eng")])
register("ocr_page", PdfDoc.ocr_page, "Document", [PAGE, F("language", default="eng"), F("dpi", "integer", 300)])
register("set_layer_visible", PdfDoc.set_layer_visible, "Document", [F("xref", "integer", None, True), F("on", "boolean", True)])
# Read-only engine capabilities are also available to palette/inspector consumers.
for name, target, fields in [
    ("page_images", PdfDoc.page_images, [PAGE]), ("highlight_bands", PdfDoc.highlight_bands, [PAGE]),
    ("all_fonts", PdfDoc.all_fonts, []), ("all_widgets", PdfDoc.all_widgets, []),
    ("pages_without_text", PdfDoc.pages_without_text, []), ("needs_ocr", PdfDoc.needs_ocr, [PAGE]),
    ("sample_color", PdfDoc.sample_color, [PAGE, RECT, F("fallback", "color", [1, 1, 1])]),
    ("document_details", PdfDoc.document_details, [])]:
    register(name, target, "Document", fields, mutates=False, page_alias="i" if name == "sample_color" else True)


@dataclass
class Snapshot:
    path: str
    token: int
    layers: dict


@dataclass
class Document:
    id: int
    pdf: PdfDoc
    revision: int = 0
    token: int = 0
    saved_token: int | None = 0
    encrypted: bool = False
    permissions: int = -1
    undo: list[Snapshot] = field(default_factory=list)
    redo: list[Snapshot] = field(default_factory=list)
    recovery_key: str = ""
    recovery_source: str | None = None
    working_path: str | None = None
    expected_stamp: tuple[int, int] | None = None
    comments_revision: int = -1
    comments_cache: list[dict] = field(default_factory=list)

    @property
    def dirty(self):
        return self.token != self.saved_token


class NativeBackend:
    MAX_RENDER_PIXELS = 16_000_000
    MAX_RENDER_FILES = 32

    def __init__(self):
        self.documents: dict[int, Document] = {}
        self.next_id = 1
        self.next_token = 1
        self.root = tempfile.mkdtemp(prefix="pdfstudio_native_")
        self.renders: OrderedDict[tuple, str] = OrderedDict()
        self.last_scan = None
        self.scan_source = None
        self.stopping = False
        self._qt_app = None

    def dispatch(self, method, params):
        handlers = {"hello": self.hello, "open": self.open, "new": self.new,
                    "state": self.state, "inspect": self.inspect, "render": self.render,
                    "text_at": self.text_at, "preview_text": self.preview_text,
                    "search": self.search, "execute": self.execute,
                    "close": self.close, "autosave": self.autosave, "shutdown": self.shutdown,
                    "external_changes": self.external_changes, "comments": self.comments}
        handler = handlers.get(method)
        if handler is None:
            raise RpcError("method_not_found", f"Unknown method: {method}")
        try:
            inspect.signature(handler).bind(**params)
        except TypeError as exc:
            raise RpcError("invalid_params", str(exc)) from None
        return handler(**params)

    def _document(self, doc):
        if type(doc) is not int or doc not in self.documents:
            raise RpcError("document_not_found", "Document is not open")
        return self.documents[doc]

    def _page(self, item, page):
        if type(page) is not int or not 0 <= page < item.pdf.page_count:
            raise RpcError("invalid_params", "Page index is out of range")
        return item.pdf.doc[page]

    def _info(self, item):
        pdf = item.pdf
        return {"id": item.id, "path": pdf.path, "title": os.path.basename(pdf.path) if pdf.path else f"Untitled {item.id}",
                "revision": item.revision, "dirty": item.dirty, "can_undo": bool(item.undo), "can_redo": bool(item.redo),
                "pages": [{"width": p.rect.width, "height": p.rect.height, "label": p.get_label() or str(i + 1)} for i, p in enumerate(pdf.doc)],
                "metadata": pdf.metadata, "encrypted": item.encrypted, "has_signatures": pdf.has_signatures()}

    def hello(self):
        return {"protocol": 1, "version": "2.0.1", "catalog": [copy.deepcopy(o.spec) for o in OPERATIONS.values()],
                "recovery": recovery.list_snapshots(), "signatures": signatures.list_signatures(),
                "ocr_engine": PdfDoc.ocr_engine_name(), "printers": self._printers()}

    def state(self):
        return {"documents": [self._info(d) for d in self.documents.values()]}

    @staticmethod
    def _file_stamp(path):
        if not path:
            return None
        try:
            stat = os.stat(path)
        except FileNotFoundError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def external_changes(self):
        changes = []
        for item in self.documents.values():
            stamp = self._file_stamp(item.pdf.path)
            changes.append({"doc": item.id, "changed": stamp != item.expected_stamp,
                            "missing": bool(item.pdf.path and stamp is None)})
        return {"changes": changes}

    def _adopt(self, pdf, *, dirty=False):
        ident = self.next_id
        self.next_id += 1
        item = Document(ident, pdf, saved_token=None if dirty else 0,
                        encrypted=bool(pdf.info()["encrypted"]), permissions=int(pdf.doc.permissions),
                        recovery_key=uuid.uuid4().hex, expected_stamp=self._file_stamp(pdf.path))
        self.documents[ident] = item
        return item

    def open(self, path, password=None):
        if not isinstance(path, str) or not path:
            raise RpcError("invalid_params", "path is required")
        if password is not None and not isinstance(password, str):
            raise RpcError("invalid_params", "password must be a string")
        path = os.path.realpath(os.path.abspath(path))
        for item in self.documents.values():
            if item.pdf.path and os.path.normcase(item.pdf.path) == os.path.normcase(path):
                return self._info(item)
        pdf = PdfDoc()
        try:
            pdf.open(path, password)
        except PermissionError:
            pdf.cleanup()
            raise RpcError("password_incorrect" if password else "password_required", "Incorrect password" if password else "Password required") from None
        except Exception:
            pdf.cleanup()
            raise
        return self._info(self._adopt(pdf))

    def new(self, width=595, height=842):
        for value in (width, height):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 1 <= value <= 14400:
                raise RpcError("invalid_params", "Page dimensions must be between 1 and 14400 points")
        pdf = PdfDoc()
        pdf.doc = fitz.open()
        pdf.doc.new_page(width=width, height=height)
        return self._info(self._adopt(pdf, dirty=True))

    def inspect(self, doc, page):
        item = self._document(doc)
        self._page(item, page)
        pdf = item.pdf
        model = pdf.text_model(page)
        model["revision"] = item.revision
        model["page"] = page
        return json_value({"annotations": pdf.annotations(page), "words": pdf.words(page), "widgets": pdf.widgets(page),
                           "outline": pdf.outline(), "layers": pdf.layers(), "attachments": pdf.attachments(),
                           "links": pdf.links(page), "metadata": pdf.metadata, "details": pdf.document_details(),
                           "images": pdf.page_images(page), "fonts": pdf.all_fonts(),
                           "text_model": model, "revision": item.revision})

    def comments(self, doc):
        item = self._document(doc)
        if item.comments_revision != item.revision:
            item.comments_cache = [
                {**annotation, "page": page}
                for page in range(item.pdf.page_count)
                for annotation in item.pdf.annotations(page)
            ]
            item.comments_revision = item.revision
        return json_value(item.comments_cache)

    def _clear_renders(self, ident):
        for key in list(self.renders):
            if key[0] == ident:
                path = self.renders.pop(key)
                Path(path).unlink(missing_ok=True)

    def render(self, doc, page, zoom, dpr=1.0, clip=None):
        item = self._document(doc)
        p = self._page(item, page)
        for value in (zoom, dpr):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise RpcError("invalid_params", "Zoom and DPR must be positive finite numbers")
        rect = p.rect
        if clip is not None:
            clip = self._geometry(clip, 4, "clip")
            rect = fitz.Rect(clip) & rect
            if rect.is_empty:
                raise RpcError("invalid_params", "Render clip is outside the page")
        scale = min(zoom * dpr, math.sqrt(self.MAX_RENDER_PIXELS / max(1.0, rect.width * rect.height)), 8192 / max(rect.width, rect.height))
        effective_zoom = scale / dpr
        # Retired revisions remain in the bounded LRU long enough for the
        # asynchronous frontend to decode already-delivered PNG paths.
        key = (doc, item.revision, page, scale, tuple(rect))
        path = self.renders.get(key)
        if path is None:
            pix = p.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=rect, alpha=False, annots=True)
            path = os.path.join(self.root, uuid.uuid4().hex + ".png")
            pix.save(path)
            self.renders[key] = path
            width, height = pix.width, pix.height
            while len(self.renders) > self.MAX_RENDER_FILES:
                _, old = self.renders.popitem(last=False)
                Path(old).unlink(missing_ok=True)
        else:
            self.renders.move_to_end(key)
            # Geometry-only cache metadata; no image decode is necessary.
            bounds = (rect * fitz.Matrix(scale, scale)).irect
            width, height = bounds.width, bounds.height
        return {"doc": doc, "revision": item.revision, "page": page, "path": path,
                "width": width, "height": height, "zoom": effective_zoom}

    def text_at(self, doc, page, point, scope="line"):
        item = self._document(doc)
        self._page(item, page)
        if scope not in ("word", "line", "cell", "paragraph"):
            raise RpcError("invalid_params", "Text scope must be word, line, cell, or paragraph")
        info = item.pdf.text_at(page, self._geometry(point, 2, "point"), scope=scope)
        if info is not None:
            info["revision"] = item.revision
        return json_value(info)

    @staticmethod
    def _check_revision(item, expected_revision):
        if expected_revision is None:
            return
        if type(expected_revision) is not int or expected_revision < 0:
            raise RpcError("invalid_params", "Expected revision must be a nonnegative integer")
        if expected_revision != item.revision:
            raise RpcError("stale_revision", "The document changed. Refresh the selection or preview before applying.")

    def preview_text(self, doc, expected_revision, args):
        item = self._document(doc)
        if expected_revision is None:
            raise RpcError("invalid_params", "Text preview requires a document revision")
        self._check_revision(item, expected_revision)
        values = self._arguments(OPERATIONS["replace_text"], args, item)
        with self._checkpoint(item) as source:
            draft = PdfDoc()
            try:
                draft.doc = self._open_checkpoint(item, source.path)
                draft.path = item.pdf.path
                draft.password = item.pdf.password
                draft.replace_text(**values)
                page = draft.doc[values["pno"]]
                bounds = fitz.Rect(values.get("write_rect") or values["rect"])
                clip = (bounds + (-24, -48, 24, 48)) & page.rect
                if clip.is_empty:
                    raise RpcError("invalid_params", "The text preview is outside the page")
                scale = min(2.0, math.sqrt(self.MAX_RENDER_PIXELS / (clip.width * clip.height)))
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False, annots=True)
                path = os.path.join(self.root, uuid.uuid4().hex + ".png")
                pix.save(path)
                self.renders[(doc, item.revision, "text-preview", uuid.uuid4().hex)] = path
                while len(self.renders) > self.MAX_RENDER_FILES:
                    _, old = self.renders.popitem(last=False)
                    Path(old).unlink(missing_ok=True)
                return {"path": path, "width": pix.width, "height": pix.height,
                        "rect": list(clip), "revision": item.revision}
            except ValueError as exc:
                raise RpcError("text_edit_rejected", str(exc)) from None
            finally:
                draft.cleanup()

    def search(self, doc, query, match_case=False, whole_word=False):
        item = self._document(doc)
        if not isinstance(query, str) or type(match_case) is not bool or type(whole_word) is not bool:
            raise RpcError("invalid_params", "Invalid search parameters")
        return item.pdf.search_with_context(query, match_case=match_case, whole_word=whole_word)

    @staticmethod
    def _geometry(value, size, name):
        if not isinstance(value, (list, tuple)) or len(value) != size or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in value):
            raise RpcError("invalid_params", f"{name} requires {size} finite coordinates")
        if size == 4 and (value[2] <= value[0] or value[3] <= value[1]):
            raise RpcError("invalid_params", f"{name} must have positive width and height")
        return list(value)

    @staticmethod
    def _pages(value, count):
        if value is None or value == "" or value == "all":
            return list(range(count))
        if isinstance(value, str):
            result = []
            for part in value.split(","):
                match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
                if not match:
                    raise RpcError("invalid_params", "Pages must use ranges such as 1,3-5")
                start, end = int(match[1]), int(match[2] or match[1])
                if start < 1 or end < start or end > count:
                    raise RpcError("invalid_params", "Page range is out of bounds")
                result.extend(range(start - 1, end))
        elif isinstance(value, list):
            result = value
        else:
            raise RpcError("invalid_params", "Pages must be a range string or zero-based list")
        if not result or any(type(p) is not int or not 0 <= p < count for p in result):
            raise RpcError("invalid_params", "Page selection is empty or out of bounds")
        return list(dict.fromkeys(result))

    def _arguments(self, op, args, item):
        if not isinstance(args, dict):
            raise RpcError("invalid_params", "args must be an object")
        fields = {f["key"]: f for f in op.spec["fields"]}
        unknown = set(args) - fields.keys()
        if unknown:
            raise RpcError("invalid_params", "Unknown arguments: " + ", ".join(sorted(unknown)))
        result = {}
        for key, spec in fields.items():
            value = args.get(key, copy.deepcopy(spec["default"]))
            kind = spec["kind"]
            if value is None and kind == "pages":
                value = ""
            if value is None:
                if spec["required"] or spec["default"] is not None:
                    raise RpcError("invalid_params", f"{key} may not be null")
                result[key] = None
                continue
            if kind in ("text", "multiline", "password", "file", "save_file", "directory", "choice"):
                widget_scalar = op.spec["id"] == "set_widget" and key == "value" and isinstance(value, (bool, int, float))
                if not isinstance(value, str) and not widget_scalar and not (key in ("options", "image_paths", "files") and isinstance(value, list)):
                    raise RpcError("invalid_params", f"{key} must be text")
                if spec["required"] and not value:
                    raise RpcError("invalid_params", f"{key} is required")
            elif kind == "boolean":
                if type(value) is not bool:
                    raise RpcError("invalid_params", f"{key} must be boolean")
            elif kind in ("integer", "number"):
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (kind == "integer" and type(value) is not int):
                    raise RpcError("invalid_params", f"{key} must be {kind}")
            elif kind in ("rect", "point"):
                value = self._geometry(value, 4 if kind == "rect" else 2, key)
            elif kind == "color":
                if isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):
                    value = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
                value = self._geometry(value, 3, key)
                if any(not 0 <= c <= 1 for c in value):
                    raise RpcError("invalid_params", f"{key} color components must be 0..1")
            if "choices" in spec and value not in spec["choices"]:
                raise RpcError("invalid_params", f"Invalid {key} choice")
            if kind == "pages":
                count = item.pdf.page_count if item else 0
                if op.spec["id"] == "insert_pages_from":
                    with fitz.open(args["path"]) as source:
                        if source.needs_pass:
                            raise RpcError("password_required", "Source PDF requires a password")
                        count = source.page_count
                value = self._pages(value, count)
            if key in ("options", "image_paths", "files") and isinstance(value, str):
                value = [v.strip() for v in value.splitlines() if v.strip()]
            result[key] = value
        if "page" in result:
            page = result["page"]
            if op.spec["id"] == "insert_blank":
                if type(page) is not int or not 0 <= page <= item.pdf.page_count:
                    raise RpcError("invalid_params", "Insertion page is out of bounds")
            else:
                self._page(item, page)
            if op.page_alias:
                result[op.page_alias if isinstance(op.page_alias, str) else "pno"] = result.pop("page")
        for key in ("fontsize", "size", "width", "dpi"):
            if result.get(key) is not None and result[key] <= 0:
                raise RpcError("invalid_params", f"{key} must be positive")
        if "dpi" in result and result["dpi"] > 600:
            raise RpcError("invalid_params", "Export DPI must be at most 600")
        if op.spec["id"] == "delete_page" and item.pdf.page_count == 1:
            raise RpcError("invalid_params", "A PDF must retain at least one page")
        if op.spec["id"] == "rotate_page" and result["delta"] % 90:
            raise RpcError("invalid_params", "Rotation must be a multiple of 90 degrees")
        if op.spec["id"] == "add_shape" and (result["rect"][2] - result["rect"][0] < 2 or result["rect"][3] - result["rect"][1] < 2):
            raise RpcError("invalid_params", "Shape rectangle is too small")
        if op.spec["id"] == "add_ink":
            strokes = result["strokes"]
            if not isinstance(strokes, list) or not strokes or any(not isinstance(s, list) or len(s) < 2 for s in strokes):
                raise RpcError("invalid_params", "Ink requires strokes with at least two points")
            result["strokes"] = [[self._geometry(p, 2, "ink point") for p in s] for s in strokes]
        if op.spec["id"] == "add_polyline":
            points = result["points"]
            if not isinstance(points, list) or len(points) < 2:
                raise RpcError("invalid_params", "Polyline requires at least two points")
            result["points"] = [self._geometry(p, 2, "polyline point") for p in points]
        if result.get("out_path") and op.spec["id"] not in ("save", "save_as"):
            self._assert_output(result["out_path"])
        return result

    def _snapshot(self, item):
        fd, path = tempfile.mkstemp(prefix="history_", suffix=".pdf", dir=item.pdf.tmpdir)
        os.close(fd)
        try:
            # Checkpoints use the same encryption policy as durable saves. No
            # password or decrypted PDF bytes are persisted alongside them.
            item.pdf.doc.save(path, garbage=0, deflate=False, **self._encryption(item))
        except Exception:
            Path(path).unlink(missing_ok=True)
            raise
        return Snapshot(path, item.token, dict(getattr(item.pdf, "_layer_overrides", {})))

    @staticmethod
    def _release_checkpoint(snapshot):
        Path(snapshot.path).unlink(missing_ok=True)

    @contextmanager
    def _checkpoint(self, item):
        snapshot = self._snapshot(item)
        try:
            yield snapshot
        finally:
            self._release_checkpoint(snapshot)

    def _open_checkpoint(self, item, path):
        restored = fitz.open(path)
        if restored.needs_pass and (not item.pdf.password or not restored.authenticate(item.pdf.password)):
            restored.close()
            raise RpcError("history_failed", "Could not authenticate the document checkpoint")
        return restored

    def _restore(self, item, snapshot):
        # A separate on-disk working copy lets Windows release the consumed
        # checkpoint immediately without keeping a full PDF buffer in memory.
        fd, working = tempfile.mkstemp(prefix="working_", suffix=".pdf", dir=item.pdf.tmpdir)
        os.close(fd)
        try:
            shutil.copyfile(snapshot.path, working)
            restored = self._open_checkpoint(item, working)
        except Exception:
            Path(working).unlink(missing_ok=True)
            raise
        if not item.pdf.doc.is_closed:
            item.pdf.doc.close()
        old_working = item.working_path
        item.pdf.doc = restored
        item.working_path = working
        if old_working:
            Path(old_working).unlink(missing_ok=True)
        item.pdf._font_cache.clear()
        item.pdf._layer_overrides = dict(snapshot.layers)
        for xref, on in snapshot.layers.items():
            item.pdf.set_layer_visible(xref, on)
        item.token = snapshot.token

    def _clear_history(self, item):
        for snapshot in item.undo + item.redo:
            self._release_checkpoint(snapshot)
        item.undo.clear()
        item.redo.clear()

    def _assert_output(self, path):
        normalized = os.path.normcase(os.path.realpath(path))
        if any(d.pdf.path and os.path.normcase(os.path.realpath(d.pdf.path)) == normalized for d in self.documents.values()):
            raise RpcError("path_in_use", "Choose a different filename from every open PDF")

    def execute(self, operation, args, doc=None, expected_revision=None):
        op = OPERATIONS.get(operation)
        if op is None:
            raise RpcError("operation_not_found", f"Unknown operation: {operation}")
        item = self._document(doc) if op.spec["needs_document"] else None
        if item is not None:
            self._check_revision(item, expected_revision)
        elif expected_revision is not None:
            raise RpcError("invalid_params", "This operation has no document revision")
        if operation == "delete_text" and expected_revision is None:
            raise RpcError("invalid_params", "Deleting selected text requires its document revision")
        values = self._arguments(op, args, item)
        before = self._snapshot(item) if item and op.spec["mutates"] else None
        try:
            if op.engine:
                value = op.target(item.pdf, **values) if item else op.target(**values)
            else:
                value = op.target(self, item, **values)
            if (value is False and (op.spec["mutates"] or operation == "extract_page_image")) or (operation in ("add_line", "add_polyline", "add_callout", "add_stamp_text") and value is None):
                raise RpcError("operation_failed", "The PDF engine could not apply the operation")
            value = json_value(value)
        except Exception as exc:
            if before is not None:
                try:
                    self._restore(item, before)
                finally:
                    self._release_checkpoint(before)
            if operation in ("replace_text", "delete_text") and isinstance(exc, ValueError):
                raise RpcError("text_edit_rejected", str(exc)) from None
            raise
        if before is not None:
            item.undo.append(before)
            while len(item.undo) > 20:
                self._release_checkpoint(item.undo.pop(0))
            for snapshot in item.redo:
                self._release_checkpoint(snapshot)
            item.redo.clear()
            item.token = self.next_token
            self.next_token += 1
            item.revision += 1
        if operation == "recover":
            item = self.documents[value["id"]]
        return {"document": self._info(item) if item else None, "value": value}

    def _undo(self, item):
        if not item.undo:
            raise RpcError("history_empty", "Nothing to undo")
        now = self._snapshot(item)
        previous = item.undo[-1]
        try:
            self._restore(item, previous)
        except Exception:
            self._release_checkpoint(now)
            raise
        item.undo.pop()
        self._release_checkpoint(previous)
        item.redo.append(now)
        item.revision += 1
        return None

    def _redo(self, item):
        if not item.redo:
            raise RpcError("history_empty", "Nothing to redo")
        now = self._snapshot(item)
        following = item.redo[-1]
        try:
            self._restore(item, following)
        except Exception:
            self._release_checkpoint(now)
            raise
        item.redo.pop()
        self._release_checkpoint(following)
        item.undo.append(now)
        item.revision += 1
        return None

    def _encryption(self, item):
        if not item.encrypted:
            return {"encryption": fitz.PDF_ENCRYPT_NONE}
        if not item.pdf.password:
            return {"encryption": fitz.PDF_ENCRYPT_KEEP}
        return {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": item.pdf.password,
                "owner_pw": item.pdf.password, "permissions": item.permissions}

    @staticmethod
    def _atomic_pdf(pdf, out_path, kwargs, *, reopen_password=None):
        kwargs = dict(kwargs)
        encryption = kwargs.get("encryption", fitz.PDF_ENCRYPT_NONE)
        expected_encrypted = encryption not in (fitz.PDF_ENCRYPT_NONE, fitz.PDF_ENCRYPT_KEEP) or (
            encryption == fitz.PDF_ENCRYPT_KEEP and bool(pdf.info()["encrypted"]))
        if encryption == fitz.PDF_ENCRYPT_KEEP:
            # Renumbering xrefs under KEEP can corrupt AES-256 encryption.
            kwargs["garbage"] = 0
        out_path = os.path.abspath(out_path)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".pdfstudio_", suffix=".pdf", dir=os.path.dirname(out_path))
        os.close(fd)
        try:
            pdf.doc.save(tmp, **kwargs)
            # Validate encryption/authentication BEFORE replacing any user file.
            with fitz.open(tmp) as probe:
                if probe.needs_pass and (not reopen_password or not probe.authenticate(reopen_password)):
                    raise RpcError("save_failed", "Saved PDF could not be authenticated")
                actual_encrypted = bool(probe.is_encrypted or probe.needs_pass or (probe.metadata or {}).get("encryption"))
                if expected_encrypted != actual_encrypted:
                    raise RpcError("save_failed", "Saved PDF encryption did not match the requested policy")
            os.replace(tmp, out_path)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return out_path

    def _save(self, item, out_path=None, compress=False):
        path = out_path or item.pdf.path
        if not path:
            raise RpcError("save_path_required", "Choose a filename for this document")
        path = os.path.realpath(os.path.abspath(path))
        for other in self.documents.values():
            if other.id != item.id and other.pdf.path and os.path.normcase(other.pdf.path) == os.path.normcase(path):
                raise RpcError("path_in_use", "Another open tab owns this filename")
        kwargs = {"garbage": 4 if compress else 3, "deflate": True, **self._encryption(item)}
        if compress:
            kwargs.update(deflate_images=True, deflate_fonts=True, clean=True)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        original = item.pdf.path
        with self._checkpoint(item) as before:
            fd, pending = tempfile.mkstemp(prefix=".pdfstudio_pending_", suffix=".pdf", dir=os.path.dirname(path))
            os.close(fd)
            try:
                self._atomic_pdf(item.pdf, pending, kwargs, reopen_password=item.pdf.password)
                item.pdf.doc.close()
                os.replace(pending, path)
                reopened = fitz.open(path)
                if reopened.needs_pass and (not item.pdf.password or not reopened.authenticate(item.pdf.password)):
                    reopened.close()
                    raise RpcError("save_failed", "Cannot authenticate saved PDF")
                item.pdf.doc = reopened
                item.pdf.path = path
                item.pdf._font_cache.clear()
                if item.working_path:
                    Path(item.working_path).unlink(missing_ok=True)
                    item.working_path = None
            except Exception:
                self._restore(item, before)
                item.pdf.path = original
                raise
            finally:
                Path(pending).unlink(missing_ok=True)
        item.saved_token = item.token
        item.expected_stamp = self._file_stamp(path)
        item.revision += 1
        self._discard_recovery(item)
        return {"path": path}

    def _reload(self, item, discard=False, password=None):
        if item.dirty and not discard:
            raise RpcError("unsaved_changes", "Save or explicitly discard this document before reloading")
        if not item.pdf.path:
            raise RpcError("file_path_required", "This document has no file to reload")
        path = item.pdf.path
        supplied_password = item.pdf.password if password is None else password
        loaded = PdfDoc()
        try:
            loaded.open(path, supplied_password)
            encrypted = bool(loaded.info()["encrypted"])
            permissions = int(loaded.doc.permissions)
            stamp = self._file_stamp(path)
        except PermissionError:
            loaded.cleanup()
            raise RpcError("password_incorrect" if supplied_password else "password_required",
                           "Incorrect password" if supplied_password else "Password required") from None
        except Exception:
            loaded.cleanup()
            raise
        # Opening and authenticating the replacement must not touch this tab.
        old = item.pdf
        self._clear_history(item)
        item.pdf = loaded
        item.working_path = None
        item.encrypted = encrypted
        item.permissions = permissions
        item.expected_stamp = stamp
        item.token = self.next_token
        self.next_token += 1
        item.saved_token = item.token
        item.revision += 1
        old.cleanup()
        self._discard_recovery(item)
        return None

    def _update_annotation(self, item, page, xref, rect=None, color=None, fill=None, width=None,
                           opacity=None, content=None, title=None, line_ends=None):
        return item.pdf.update_annotation(page, xref, **{k: v for k, v in {
            "rect": rect, "color": color, "fill": fill, "width": width, "opacity": opacity,
            "content": content, "title": title, "line_ends": line_ends}.items() if v is not None})

    def _set_widget(self, item, page, field_name, value=""):
        widget = next((w for w in item.pdf.widgets(page) if w["name"] == field_name), None)
        if widget is None:
            return False
        if widget["type"] in ("CheckBox", "RadioButton") and isinstance(value, str):
            normalized = value.strip().lower()
            if normalized not in ("true", "false", "yes", "no", "1", "0", "on", "off", ""):
                raise RpcError("invalid_params", "Checkbox value must be true or false")
            value = normalized in ("true", "yes", "1", "on")
        return item.pdf.set_widget(page, field_name, value)


    def _search_replace(self, item, query, replacement, pages, match_case=False, whole_word=False, regex=False):
        return item.pdf.search_replace(query, replacement, pages=pages,
                                       match_case=match_case, whole_word=whole_word, regex=regex)

    def _organize(self, item, pages, action="rotate", delta=90):
        if action == "rotate":
            if delta % 90:
                raise RpcError("invalid_params", "Rotation must be a multiple of 90 degrees")
            for page in pages:
                item.pdf.rotate_page(page, delta)
        elif action == "delete":
            if len(pages) >= item.pdf.page_count:
                raise RpcError("invalid_params", "A PDF must retain at least one page")
            for page in sorted(pages, reverse=True):
                item.pdf.delete_page(page)
        elif action == "duplicate":
            for page in sorted(pages, reverse=True):
                item.pdf.duplicate_page(page)
        return len(pages)

    def _extract(self, item, pages, out_path):
        with self._checkpoint(item) as source:
            output = PdfDoc()
            try:
                output.doc = self._open_checkpoint(item, source.path)
                output.doc.select(sorted(pages))
                path = self._atomic_pdf(output, out_path, {"garbage": 3, "deflate": True, **self._encryption(item)},
                                        reopen_password=item.pdf.password)
                return {"path": path}
            finally:
                output.cleanup()

    def _protect(self, item, out_path, user_pw, owner_pw="", allow_print=True, allow_copy=True, allow_modify=False):
        if not user_pw and not owner_pw:
            raise RpcError("invalid_params", "Provide a user or owner password")
        permissions = 0
        if allow_print:
            permissions |= fitz.PDF_PERM_PRINT
        if allow_copy:
            permissions |= fitz.PDF_PERM_COPY
        if allow_modify:
            permissions |= fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE
        path = self._atomic_pdf(item.pdf, out_path, {"garbage": 3, "deflate": True,
                                "encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": user_pw,
                                "owner_pw": owner_pw or user_pw, "permissions": permissions},
                                reopen_password=user_pw)
        return {"path": path}

    def _flatten(self, item, widgets=True):
        item.pdf.doc.bake(annots=True, widgets=widgets)

    def _set_metadata(self, item, title="", author="", subject="", keywords="", creator="", producer=""):
        meta = item.pdf.metadata
        meta.update(title=title, author=author, subject=subject, keywords=keywords, creator=creator, producer=producer)
        item.pdf.set_metadata(meta)

    def _run_ocr_if_needed(self, item, page, quality):
        if not quality["needs_ocr"] or not windows_ocr.available():
            return None, 0.0
        pix = item.pdf.doc[page].get_pixmap(dpi=300, alpha=False)
        image_width = float(pix.width)
        with tempfile.TemporaryDirectory(prefix="transfer_ocr_", dir=self.root) as folder:
            original = os.path.join(folder, "original.png")
            enhanced = os.path.join(folder, "contrast.png")
            pix.save(original)
            result = windows_ocr.recognize(original)
            if not result.get("lines"):
                self._contrast_red(original, enhanced)
                retry = windows_ocr.recognize(enhanced)
                if retry.get("lines"):
                    result = retry
            return result, image_width

    @staticmethod
    def _contrast_red(source, destination):
        from PySide6.QtGui import QImage
        image = QImage(source).convertToFormat(QImage.Format.Format_ARGB32)
        if image.isNull():
            raise RpcError("ocr_failed", "Could not decode the scan for contrast enhancement")
        width, height = image.width(), image.height()
        red = bytes(memoryview(image.bits())[2::4])
        histogram = [0] * 256
        for value in red:
            histogram[value] += 1
        total = width * height
        low, high = 0, 255
        accumulated = 0
        for value, count in enumerate(histogram):
            accumulated += count
            if accumulated >= int(total * 0.01):
                low = value
                break
        accumulated = 0
        for value, count in enumerate(histogram):
            accumulated += count
            if accumulated >= int(total * 0.82):
                high = value
                break
        if high <= low + 10:
            low, high = 0, 255
        lookup = bytes(0 if value <= low else (255 if value >= high else int((value - low) * 255 / (high - low)))
                       for value in range(256))
        mapped = red.translate(lookup)
        gray = QImage(width, height, QImage.Format.Format_Grayscale8)
        pixels = memoryview(gray.bits())
        stride = gray.bytesPerLine()
        if stride == width:
            pixels[:width * height] = mapped
        else:
            for row in range(height):
                pixels[row * stride:row * stride + width] = mapped[row * width:(row + 1) * width]
        if not gray.save(destination):
            raise RpcError("ocr_failed", "Could not save the enhanced scan")

    @contextmanager
    def _transfer_input(self, item, page):
        current_page = item.pdf.doc[page]
        quality = transfer.assess_text_quality(item.pdf.words(page), current_page.rect,
                                               current_page.get_image_info(xrefs=False))
        precomputed, image_width = self._run_ocr_if_needed(item, page, quality)
        # Tesseract can insert an OCR layer; analyse an isolated encrypted
        # checkpoint when extraction may need it, never the live source.
        if precomputed is None and quality["needs_ocr"] and item.pdf.ocr_available():
            with self._checkpoint(item) as source:
                analysis = PdfDoc()
                try:
                    analysis.doc = self._open_checkpoint(item, source.path)
                    analysis.path = item.pdf.path
                    yield analysis, precomputed, image_width
                finally:
                    analysis.cleanup()
        else:
            yield item.pdf, precomputed, image_width

    def _scan(self, item, page):
        with self._transfer_input(item, page) as (pdf, precomputed, image_width):
            result = transfer.parse_document_data(pdf, page, precomputed_ocr=precomputed, img_w=image_width)
        self.last_scan = result
        self.scan_source = {"doc": item.id, "page": page, "revision": item.revision}
        return {**asdict(result), "paste_items": result.all_paste_items(), "source": self.scan_source}

    def _transfer_source(self, metadata):
        if metadata is None:
            return None
        if not isinstance(metadata, dict) or not all(k in metadata for k in ("doc", "page", "revision")):
            raise RpcError("invalid_params", "Transfer source requires doc, page, and revision")
        source = self._document(metadata["doc"])
        self._page(source, metadata["page"])
        if type(metadata["revision"]) is not int or metadata["revision"] < 0:
            raise RpcError("invalid_params", "Transfer source revision must be a nonnegative integer")
        if source.revision != metadata["revision"]:
            raise RpcError("stale_revision", "The transfer source changed. Scan and review it again before applying.")
        self._check_revision(source, metadata["revision"])
        return {"doc": source.id, "page": metadata["page"], "revision": source.revision}

    def _plan(self, item, page, source=None, review_revision=0):
        if type(review_revision) is not int or review_revision < 0:
            raise RpcError("invalid_params", "Review revision must be a nonnegative integer")
        metadata = self.scan_source
        if source is not None:
            if not isinstance(source, dict):
                raise RpcError("invalid_params", "source must contain edited extracted data")
            metadata = source.get("source", metadata)
            extracted = transfer.ExtractedData(**{k: source[k] for k in transfer.ExtractedData.__dataclass_fields__ if k in source})
        else:
            extracted = self.last_scan
        metadata = self._transfer_source(metadata)
        if extracted is None:
            raise RpcError("scan_required", "Scan a source page first")
        if item.pdf.widgets(page):
            placements = [asdict(p) for p in transfer.plan_template_fill(extracted, item.pdf, page)]
        else:
            with self._transfer_input(item, page) as (pdf, precomputed, image_width):
                placements = [asdict(p) for p in transfer.plan_template_fill(
                    extracted, pdf, page, precomputed_ocr=precomputed, img_w=image_width)]
        return {"placements": placements, "source": metadata,
                "destination": {"doc": item.id, "page": page, "revision": item.revision},
                "review_revision": review_revision}

    def _placements(self, item, placements, font="Helvetica", color=(0, 0, 0), source=None):
        if not isinstance(placements, list):
            raise RpcError("invalid_params", "placements must be a list")
        self._transfer_source(source)
        chosen = [transfer.FillPlacement(**p) for p in placements]
        enabled = [pl for pl in chosen if pl.enabled and pl.text.strip()]
        if not enabled:
            raise RpcError("invalid_params", "Choose at least one reviewed placement to apply")
        if any(pl.kind == "unmatched" for pl in enabled):
            raise RpcError("invalid_params", "Map unmatched fields explicitly before enabling them")
        written = 0
        for pl in chosen:
            if not pl.enabled or not pl.text.strip():
                continue
            self._page(item, pl.page)
            if pl.kind == "widget" and pl.widget_name:
                ok = self._set_widget(item, pl.page, pl.widget_name, pl.text)
            elif pl.rect is not None:
                rect = self._geometry(pl.rect, 4, "placement rect")
                if not math.isfinite(pl.fontsize) or pl.fontsize <= 0:
                    raise RpcError("invalid_params", "Placement fontsize must be positive")
                ok = item.pdf.add_text(pl.page, rect, pl.text, pl.fontsize, font=font, color=color)
            else:
                raise RpcError("invalid_params", "Enabled placement requires a widget or rectangle")
            if not ok:
                raise RpcError("operation_failed", f"Could not place {pl.target_header}")
            written += 1
        return written

    def _split(self, item, folder, every=1, prefix="part"):
        if every < 1:
            raise RpcError("invalid_params", "Pages per split must be positive")
        os.makedirs(folder, exist_ok=True)
        prefix = self._filename(prefix)
        paths = []
        # Serialize the source once, not once for each output part.
        with self._checkpoint(item) as source:
            for start in range(0, item.pdf.page_count, every):
                path = os.path.join(folder, f"{prefix}_{len(paths) + 1:03d}.pdf")
                self._assert_output(path)
                output = PdfDoc()
                try:
                    output.doc = self._open_checkpoint(item, source.path)
                    output.doc.select(list(range(start, min(start + every, item.pdf.page_count))))
                    self._atomic_pdf(output, path, {"garbage": 3, "deflate": True, **self._encryption(item)}, reopen_password=item.pdf.password)
                    paths.append(os.path.abspath(path))
                finally:
                    output.cleanup()
        return paths

    def _strip_password(self, item, out_path):
        if item.pdf.path and os.path.normcase(os.path.abspath(out_path)) == os.path.normcase(item.pdf.path):
            raise RpcError("invalid_params", "Choose a different file for the unencrypted copy")
        return {"path": self._atomic_pdf(item.pdf, out_path, {"garbage": 3, "deflate": True, "encryption": fitz.PDF_ENCRYPT_NONE})}

    def _compress(self, item, out_path):
        if item.pdf.path and os.path.normcase(os.path.abspath(out_path)) == os.path.normcase(item.pdf.path):
            raise RpcError("invalid_params", "Choose a different filename for the compressed copy")
        return {"path": self._atomic_pdf(item.pdf, out_path, {"garbage": 4, "deflate": True, "deflate_images": True,
                "deflate_fonts": True, "clean": True, **self._encryption(item)}, reopen_password=item.pdf.password)}

    def _sign(self, item, out_path, page, rect, pfx_path, passphrase, reason="Digitally signed", location=""):
        from pyhanko.sign import signers, fields
        from pyhanko.sign.fields import SigSeedSubFilter
        from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter

        if item.pdf.path and os.path.normcase(os.path.abspath(out_path)) == os.path.normcase(item.pdf.path):
            raise RpcError("invalid_params", "Save the signed PDF to a new filename")
        out_path = os.path.abspath(out_path)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        fd, pending = tempfile.mkstemp(prefix=".pdfstudio_sign_", suffix=".pdf", dir=os.path.dirname(out_path))
        os.close(fd)
        height = item.pdf.page_size(page)[1]
        box = (rect[0], height - rect[3], rect[2], height - rect[1])
        field_name = item.pdf._next_signature_field_name()
        try:
            with ExitStack() as stack:
                # Incremental multi-signing requires the untouched original
                # bytes; dirty documents instead use an immutable current copy.
                source = item.pdf.path if not item.dirty and item.pdf.has_signatures() and item.pdf.path and os.path.isfile(item.pdf.path) else None
                if source is None:
                    source = stack.enter_context(self._checkpoint(item)).path
                input_file = stack.enter_context(open(source, "rb"))
                writer = IncrementalPdfFileWriter(input_file, strict=False)
                if writer.security_handler is not None:
                    writer.encrypt(item.pdf.password or "")
                fields.append_signature_field(writer, fields.SigFieldSpec(sig_field_name=field_name, on_page=page, box=box))
                signer = signers.SimpleSigner.load_pkcs12(pfx_file=pfx_path,
                                                          passphrase=passphrase.encode("utf-8") if passphrase else None)
                if signer is None:
                    raise RpcError("signing_failed", "Could not load the signing certificate")
                metadata = signers.PdfSignatureMetadata(field_name=field_name, reason=reason,
                                                        location=location or None, subfilter=SigSeedSubFilter.PADES)
                pdf_signer = signers.PdfSigner(metadata, signer=signer)
                with open(pending, "wb") as output:
                    pdf_signer.sign_pdf(writer, output=output)
            os.replace(pending, out_path)
        finally:
            Path(pending).unlink(missing_ok=True)
        return {"path": out_path}

    def _verify(self, item):
        if not item.dirty:
            return item.pdf.verify_signatures()
        with self._checkpoint(item) as source:
            current = PdfDoc()
            try:
                current.open(source.path, item.pdf.password)
                return current.verify_signatures()
            finally:
                current.cleanup()

    @staticmethod
    def _filename(name):
        clean = re.sub(r"[^a-zA-Z0-9_\- ]+", "", name).strip().replace(" ", "_")
        return clean or "signature"

    def _save_signature(self, item, image_path=None, strokes=None, width=600, height=220, name=""):
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen

        if strokes is not None and not isinstance(strokes, list):
            raise RpcError("invalid_params", "Signature strokes must be a list")
        if bool(image_path) == bool(strokes):
            raise RpcError("invalid_params", "Provide exactly one signature image or nonempty drawing")
        if type(width) is not int or type(height) is not int or not 1 <= width <= 8192 or not 1 <= height <= 8192 or width * height > self.MAX_RENDER_PIXELS:
            raise RpcError("invalid_params", "Signature canvas dimensions are out of bounds")
        if image_path:
            image = QImage(image_path)
            if image.isNull():
                raise RpcError("invalid_params", "Signature image could not be decoded")
        else:
            drawing = []
            for stroke in strokes:
                if not isinstance(stroke, list) or not stroke:
                    raise RpcError("invalid_params", "Every signature stroke must contain a point")
                points = [self._geometry(point, 2, "signature point") for point in stroke]
                if any(not 0 <= x <= width or not 0 <= y <= height for x, y in points):
                    raise RpcError("invalid_params", "Signature points must be within the canvas")
                drawing.append(points)
            image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            if image.isNull():
                raise RpcError("signature_failed", "Could not allocate the signature image")
            image.fill(Qt.GlobalColor.transparent)
            painter = QPainter(image)
            if not painter.isActive():
                raise RpcError("signature_failed", "Could not draw the signature")
            try:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                pen = QPen(QColor(20, 20, 20))
                pen.setWidthF(3.0)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(pen)
                for points in drawing:
                    if len(points) == 1:
                        painter.drawPoint(QPointF(*points[0]))
                    else:
                        path = QPainterPath()
                        path.moveTo(QPointF(*points[0]))
                        for point in points[1:]:
                            path.lineTo(QPointF(*point))
                        painter.drawPath(path)
            finally:
                painter.end()
        return {"path": signatures.save_signature_image(image, name), "signatures": signatures.list_signatures()}

    def _delete_signature(self, item, path):
        allowed = {os.path.normcase(os.path.realpath(s["path"])): s["path"] for s in signatures.list_signatures()}
        if os.path.normcase(os.path.realpath(path)) not in allowed:
            raise RpcError("invalid_params", "Path is not in the signature library")
        if not signatures.delete_signature(allowed[os.path.normcase(os.path.realpath(path))]):
            raise RpcError("operation_failed", "Could not delete signature")
        return {"signatures": signatures.list_signatures()}

    def _qt(self):
        from PySide6.QtWidgets import QApplication
        self._qt_app = QApplication.instance() or QApplication(["PDFStudioBackend"])
        return self._qt_app

    def _printers(self):
        try:
            self._qt()
            from PySide6.QtPrintSupport import QPrinterInfo
            return QPrinterInfo.availablePrinterNames()
        except ImportError:
            return []

    def _print(self, item, pages, printer="", copies=1, duplex=False, landscape=False, dpi=200, out_path=""):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QImage, QPageLayout
        from PySide6.QtPrintSupport import QPrinter, QPrinterInfo
        self._qt()
        if not 1 <= copies <= 999 or not 72 <= dpi <= 300:
            raise RpcError("invalid_params", "Print copies must be 1..999 and DPI 72..300")
        output = QPrinter(QPrinter.PrinterMode.HighResolution)
        if out_path:
            output.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            output.setOutputFileName(out_path)
        else:
            chosen = printer or QPrinterInfo.defaultPrinterName()
            if not chosen or chosen not in QPrinterInfo.availablePrinterNames():
                raise RpcError("printer_unavailable", "Select an installed printer")
            output.setPrinterName(chosen)
        output.setResolution(dpi)
        output.setCopyCount(copies)
        output.setDuplex(QPrinter.DuplexMode.DuplexAuto if duplex else QPrinter.DuplexMode.DuplexNone)
        output.setPageOrientation(QPageLayout.Orientation.Landscape if landscape else QPageLayout.Orientation.Portrait)
        output.setDocName(os.path.basename(item.pdf.path or "Untitled.pdf"))
        painter = QPainter()
        if not painter.begin(output):
            raise RpcError("print_failed", "Cannot open print device")
        try:
            for n, page in enumerate(pages):
                if n and not output.newPage():
                    raise RpcError("print_failed", "Printer rejected a page")
                pix = item.pdf.doc[page].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72), alpha=False, annots=True)
                image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888)
                rect = output.pageRect(QPrinter.Unit.DevicePixel)
                scale = min(rect.width() / pix.width, rect.height() / pix.height)
                w, h = pix.width * scale, pix.height * scale
                painter.drawImage(QRectF(rect.x() + (rect.width() - w) / 2, rect.y() + (rect.height() - h) / 2, w, h), image)
        finally:
            painter.end()
        return {"pages": len(pages), "printer": output.printerName(), "path": out_path or None}

    def _combine(self, item, files, out_path):
        if not isinstance(files, list) or len(files) < 2 or any(not isinstance(path, str) or not path.strip() for path in files):
            raise RpcError("invalid_params", "Select at least two PDF files")
        sources = [os.path.realpath(os.path.abspath(path)) for path in files]
        target = os.path.realpath(os.path.abspath(out_path))
        self._assert_output(target)
        protected_paths = sources + [doc.pdf.path for doc in self.documents.values() if doc.pdf.path]
        for path in protected_paths:
            if os.path.normcase(target) == os.path.normcase(os.path.realpath(path)) or (
                    os.path.exists(target) and os.path.exists(path) and os.path.samefile(target, path)):
                raise RpcError("path_in_use", "Choose a different output filename from every source and open PDF")
        combined = PdfDoc()
        try:
            combined.doc = fitz.open()
            for source in sources:
                combined.merge(source)
            pages = combined.page_count
            path = self._atomic_pdf(combined, target, {"garbage": 3, "deflate": True,
                                                      "encryption": fitz.PDF_ENCRYPT_NONE})
            return {"path": path, "pages": pages}
        finally:
            combined.cleanup()

    def _batch(self, item, files, folder, watermark="", numbers=False, flatten=False, compress=True,
               protect=False, password="", png=False):
        if not files:
            raise RpcError("invalid_params", "Select at least one PDF")
        if protect and not password:
            raise RpcError("invalid_params", "A protection password is required")
        os.makedirs(folder, exist_ok=True)
        results, errors = [], []
        for path in files:
            pdf = PdfDoc()
            try:
                pdf.open(path)
                if watermark.strip():
                    pdf.watermark(watermark)
                if numbers:
                    pdf.page_numbers()
                if flatten:
                    pdf.doc.bake(annots=True, widgets=True)
                stem = Path(path).stem
                out = os.path.join(folder, stem + "_pdfstudio.pdf")
                self._assert_output(out)
                kwargs = {"garbage": 4 if compress else 3, "deflate": True,
                          "encryption": fitz.PDF_ENCRYPT_AES_256 if protect else fitz.PDF_ENCRYPT_NONE}
                if protect:
                    kwargs.update(user_pw=password, owner_pw=password)
                if compress:
                    kwargs.update(deflate_images=True, deflate_fonts=True, clean=True)
                self._atomic_pdf(pdf, out, kwargs, reopen_password=password)
                if png:
                    png_dir = os.path.join(folder, stem + "_png")
                    os.makedirs(png_dir, exist_ok=True)
                    pdf.export_all_png(png_dir, dpi=150)
                results.append(os.path.abspath(out))
            except Exception as exc:
                errors.append({"path": path, "message": str(exc)})
            finally:
                pdf.cleanup()
        return {"saved": results, "errors": errors}

    def _recovery_paths(self, item):
        stem = os.path.join(recovery.recovery_dir(), "native_" + item.recovery_key)
        return stem + ".pdf", stem + ".json"

    def _discard_recovery(self, item):
        paths = list(self._recovery_paths(item))
        if item.recovery_source:
            paths.extend([item.recovery_source, str(Path(item.recovery_source).with_suffix(".json"))])
        for path in set(paths):
            Path(path).unlink(missing_ok=True)
        item.recovery_source = None

    def autosave(self):
        saved, errors = [], []
        for item in self.documents.values():
            if not item.dirty:
                continue
            pdf_path, meta_path = self._recovery_paths(item)
            try:
                self._atomic_pdf(item.pdf, pdf_path, {"garbage": 3, "deflate": True, **self._encryption(item)}, reopen_password=item.pdf.password)
                meta = {"original": item.pdf.path or "", "name": self._info(item)["title"], "page": 0, "zoom": 1.0,
                        "saved_at": time.time(), "pages": item.pdf.page_count, "snapshot": pdf_path,
                        "encrypted": item.encrypted, "native_key": item.recovery_key}
                with open(meta_path + ".tmp", "w", encoding="utf-8") as handle:
                    json.dump(meta, handle)
                os.replace(meta_path + ".tmp", meta_path)
                saved.append(item.id)
            except Exception as exc:
                errors.append({"doc": item.id, "message": str(exc)})
        return {"saved": saved, "errors": errors}

    def _recover(self, item, snapshot, password=""):
        candidates = {os.path.normcase(os.path.realpath(m["snapshot"])): m for m in recovery.list_snapshots()}
        meta = candidates.get(os.path.normcase(os.path.realpath(snapshot)))
        if meta is None:
            raise RpcError("invalid_params", "Recovery snapshot is not available")
        for existing in self.documents.values():
            if existing.recovery_source and os.path.normcase(os.path.realpath(existing.recovery_source)) == os.path.normcase(os.path.realpath(snapshot)):
                return self._info(existing)
        original = meta.get("original") or None
        if original and any(d.pdf.path and os.path.normcase(os.path.realpath(d.pdf.path)) == os.path.normcase(os.path.realpath(original)) for d in self.documents.values()):
            raise RpcError("path_in_use", "Close the original tab before recovering its snapshot")
        opened = self.open(snapshot, password or None)
        restored = self.documents[opened["id"]]
        # Release the recovery file handle, so autosave and intentional deletion
        # work on Windows as well as POSIX.
        with self._checkpoint(restored) as checkpoint:
            self._restore(restored, checkpoint)
        restored.recovery_source = os.path.realpath(snapshot)
        restored.pdf.path = meta.get("original") or None
        restored.expected_stamp = self._file_stamp(restored.pdf.path)
        restored.saved_token = None
        restored.recovery_key = meta.get("native_key") or restored.recovery_key
        restored.revision += 1
        return self._info(restored)

    def _discard_snapshot(self, item, snapshot):
        allowed = {os.path.normcase(os.path.realpath(m["snapshot"])) for m in recovery.list_snapshots()}
        if os.path.normcase(os.path.realpath(snapshot)) not in allowed:
            raise RpcError("invalid_params", "Recovery snapshot is not available")
        Path(snapshot).unlink(missing_ok=True)
        Path(snapshot).with_suffix(".json").unlink(missing_ok=True)
        return None

    def close(self, doc, discard=False):
        item = self._document(doc)
        if type(discard) is not bool:
            raise RpcError("invalid_params", "discard must be boolean")
        if item.dirty and not discard:
            raise RpcError("unsaved_changes", "Save or explicitly discard this document")
        self._clear_history(item)
        item.pdf.cleanup()
        self._discard_recovery(item)
        self._clear_renders(doc)
        del self.documents[doc]
        return {"closed": doc}

    def shutdown(self):
        autosaved = self.autosave()
        if autosaved["errors"]:
            raise RpcError("autosave_failed", "Could not preserve all unsaved documents")
        self.stopping = True
        return {"ok": True}

    def cleanup(self):
        # EOF/pipe failure is also a crash-recovery boundary. Never remove snapshots.
        if self.documents:
            self.autosave()
        for item in self.documents.values():
            self._clear_history(item)
            item.pdf.cleanup()
        self.documents.clear()
        shutil.rmtree(self.root, ignore_errors=True)
        self.renders.clear()


# Workflows use the same explicit schemas, with no dynamic attribute dispatch.
register("undo", NativeBackend._undo, "Edit", mutates=False, engine=False)
register("redo", NativeBackend._redo, "Edit", mutates=False, engine=False)
register("save", NativeBackend._save, "File", mutates=False, engine=False)
register("save_as", NativeBackend._save, "File", [OUT, F("compress", "boolean", False)], mutates=False, engine=False)
register("reload", NativeBackend._reload, "File", [F("discard", "boolean", False), F("password", "password")], mutates=False, engine=False)
register("update_annotation", NativeBackend._update_annotation, "Comments", [PAGE, F("xref", "integer", None, True), F("rect", "rect"), F("color", "color"), F("fill", "color"), F("width", "number"), F("opacity", "number"), F("content", "multiline"), F("title"), F("line_ends", "json")], engine=False, page_alias=False)
register("set_metadata", NativeBackend._set_metadata, "Document", [F(k, default="") for k in ("title", "author", "subject", "keywords", "creator", "producer")], engine=False)
register("flatten_annotations", NativeBackend._flatten, "Document", [F("widgets", "boolean", True)], engine=False)
register("extract", NativeBackend._extract, "Pages", [PAGES, OUT], mutates=False, engine=False)
register("protect", NativeBackend._protect, "Document", [OUT, F("user_pw", "password", ""), F("owner_pw", "password", ""), F("allow_print", "boolean", True), F("allow_copy", "boolean", True), F("allow_modify", "boolean", False)], mutates=False, engine=False)
register("search_replace", NativeBackend._search_replace, "Edit", [F("query", required=True), F("replacement", default=""), PAGES, F("match_case", "boolean", False), F("whole_word", "boolean", False), F("regex", "boolean", False)], engine=False)
register("organize_pages", NativeBackend._organize, "Pages", [PAGES, F("action", "choice", "rotate", choices=["rotate", "delete", "duplicate"]), F("delta", "integer", 90)], engine=False)
register("set_widget", NativeBackend._set_widget, "Forms", [PAGE, F("field_name", required=True), F("value", default="")], engine=False, page_alias=False)
register("strip_password", NativeBackend._strip_password, "Document", [OUT], mutates=False, engine=False)
register("compress_to", NativeBackend._compress, "Document", [OUT], mutates=False, engine=False)
register("digital_sign", NativeBackend._sign, "Sign", [OUT, PAGE, RECT, F("pfx_path", "file", None, True), F("passphrase", "password", ""), F("reason", default="Digitally signed"), F("location", default="")], mutates=False, engine=False, page_alias=False)
register("verify_signatures", NativeBackend._verify, "Sign", mutates=False, engine=False)
register("scan_transfer", NativeBackend._scan, "Transfer", [PAGE], mutates=False, engine=False, page_alias=False)
register("plan_template_fill", NativeBackend._plan, "Transfer", [PAGE, F("source", "json"), F("review_revision", "integer", 0)], mutates=False, engine=False, page_alias=False)
register("apply_placements", NativeBackend._placements, "Transfer", [F("placements", "json", [], True), FONT, COLOR, F("source", "json")], engine=False)
register("split", NativeBackend._split, "Pages", [F("folder", "directory", None, True), F("every", "integer", 1), F("prefix", default="part")], mutates=False, engine=False)
register("save_signature", NativeBackend._save_signature, "Sign", [F("image_path", "file"), F("strokes", "json"), F("width", "integer", 600), F("height", "integer", 220), F("name", default="")], document=False, mutates=False, engine=False)
register("delete_signature", NativeBackend._delete_signature, "Sign", [F("path", "file", None, True)], document=False, mutates=False, engine=False)
register("batch", NativeBackend._batch, "Document", [F("files", "multiline", "", True), F("folder", "directory", None, True), F("watermark", default=""), F("numbers", "boolean", False), F("flatten", "boolean", False), F("compress", "boolean", True), F("protect", "boolean", False), F("password", "password", ""), F("png", "boolean", False)], document=False, mutates=False, engine=False)
register("combine", NativeBackend._combine, "File", [F("files", "multiline", "", True), OUT], document=False, mutates=False, engine=False, kind="dialog", label="Combine files")
register("print", NativeBackend._print, "File", [PAGES, F("printer", default=""), F("copies", "integer", 1), F("duplex", "boolean", False), F("landscape", "boolean", False), F("dpi", "integer", 200), F("out_path", "save_file", "")], mutates=False, engine=False)
register("recover", NativeBackend._recover, "File", [F("snapshot", "file", None, True), F("password", "password", "")], document=False, mutates=False, engine=False)
register("discard_recovery", NativeBackend._discard_snapshot, "File", [F("snapshot", "file", None, True)], document=False, mutates=False, engine=False)


def validate_catalog():
    """Check schema/signature compatibility without opening PDFs or running tools."""
    for name, op in OPERATIONS.items():
        keys = [f["key"] for f in op.spec["fields"]]
        if len(keys) != len(set(keys)):
            raise RuntimeError(f"Duplicate fields in {name}")
        alias = op.page_alias if isinstance(op.page_alias, str) else "pno"
        kwargs = {(alias if k == "page" and op.page_alias else k): None for k in keys}
        prefix = [None] if op.engine and op.spec["needs_document"] else ([None, None] if not op.engine else [])
        try:
            inspect.signature(op.target).bind(*prefix, **kwargs)
        except TypeError as exc:
            raise RuntimeError(f"Invalid schema for {name}: {exc}") from exc


validate_catalog()

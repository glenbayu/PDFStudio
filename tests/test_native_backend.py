"""Focused native-sidecar regressions. Run with unittest or pytest."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.native_backend import NativeBackend, RpcError, fitz


class Sidecar:
    """Real subprocess transport with bounded waits and captured diagnostics."""
    def __init__(self, folder):
        env = dict(os.environ, PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen",
                   PDFSTUDIO_RECOVERY_DIR=str(Path(folder) / "recovery"),
                   PDFSTUDIO_SIGNATURES_DIR=str(Path(folder) / "signatures"))
        self.process = subprocess.Popen([sys.executable, "-u", str(ROOT / "backend.py")], cwd=ROOT,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8", env=env)
        self.messages = queue.Queue()
        self.errors = []
        self.next_id = 1
        self.output_thread = threading.Thread(target=self._read, daemon=True)
        self.error_thread = threading.Thread(target=self._errors, daemon=True)
        self.output_thread.start()
        self.error_thread.start()

    def _read(self):
        for line in self.process.stdout:
            try:
                self.messages.put(json.loads(line))
            except ValueError:
                self.messages.put({"protocol_violation": line})
        self.messages.put({"eof": True})

    def _errors(self):
        self.errors.extend(self.process.stderr)

    def request(self, method, **params):
        ident = self.next_id
        self.next_id += 1
        self.process.stdin.write(json.dumps({"id": ident, "method": method, "params": params}) + "\n")
        self.process.stdin.flush()
        try:
            response = self.messages.get(timeout=12)
        except queue.Empty:
            raise AssertionError("Backend did not respond: " + "".join(self.errors)) from None
        if response.get("id") != ident:
            raise AssertionError(f"Unexpected protocol response: {response!r}; {''.join(self.errors)}")
        return response

    def ok(self, method, **params):
        response = self.request(method, **params)
        if "error" in response:
            raise AssertionError(response["error"])
        return response["result"]

    def execute(self, doc, operation, *, expected_revision=None, **args):
        return self.ok("execute", doc=doc, operation=operation, args=args,
                       expected_revision=expected_revision)

    def close(self):
        if self.process.poll() is None:
            try:
                self.ok("shutdown")
            finally:
                self.process.stdin.close()
                try:
                    self.process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=3)
        self.output_thread.join(timeout=2)
        self.error_thread.join(timeout=2)
        self.process.stdout.close()
        self.process.stderr.close()


@contextmanager
def sidecar(folder):
    client = Sidecar(folder)
    try:
        yield client
    finally:
        client.close()


@contextmanager
def backend(folder):
    with patch.dict(os.environ, {"PDFSTUDIO_RECOVERY_DIR": str(Path(folder) / "recovery"),
                                 "PDFSTUDIO_SIGNATURES_DIR": str(Path(folder) / "signatures")}):
        api = NativeBackend()
        try:
            yield api
        finally:
            api.cleanup()


def make_pdf(path, text="Original paragraph", password=None):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), text)
    kwargs = {"encryption": fitz.PDF_ENCRYPT_AES_256, "user_pw": password, "owner_pw": password} if password else {}
    doc.save(path, **kwargs)
    doc.close()


class NativeBackendTests(unittest.TestCase):

    def test_real_ipc_edit_save_undo_redo_and_saved_state(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            source = str(Path(folder) / "source.pdf")
            destination = str(Path(folder) / "saved.pdf")
            make_pdf(source)
            opened = rpc.ok("open", path=source)
            ident = opened["id"]
            self.assertEqual(rpc.ok("open", path=str(Path(folder) / "." / "source.pdf"))["id"], ident)
            edited = rpc.execute(ident, "add_text", page=0, rect=[72, 130, 320, 175], text="Native edit", fontsize=12)["document"]
            self.assertTrue(edited["dirty"])
            self.assertTrue(edited["can_undo"])
            saved = rpc.execute(ident, "save_as", out_path=destination)["document"]
            self.assertFalse(saved["dirty"])
            with fitz.open(destination) as result:
                self.assertIn("Native edit", result[0].get_text())
            undone = rpc.execute(ident, "undo")["document"]
            self.assertTrue(undone["dirty"])
            self.assertTrue(undone["can_redo"])
            self.assertEqual([], rpc.ok("search", doc=ident, query="Native edit"))
            redone = rpc.execute(ident, "redo")["document"]
            self.assertFalse(redone["dirty"])
            self.assertGreater(redone["revision"], saved["revision"])
            self.assertEqual(1, len(rpc.ok("search", doc=ident, query="Native edit")))
            rpc.ok("close", doc=ident)

    def test_real_ipc_failed_partial_placement_preserves_history_and_content(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            path = str(Path(folder) / "source.pdf")
            make_pdf(path)
            ident = rpc.ok("open", path=path)["id"]
            rpc.execute(ident, "add_note", page=0, point=[30, 30], text="Retained history")
            rpc.execute(ident, "undo")
            before = rpc.ok("state")["documents"][0]
            common = {"row_label": "Header", "source_header": "Name", "target_header": "Name", "page": 0}
            placements = [dict(common, kind="kv", rect=[72, 130, 300, 165], text="MUST ROLL BACK"),
                          dict(common, kind="widget", rect=None, text="Missing", widget_name="absent")]
            failed = rpc.request("execute", doc=ident, operation="apply_placements", args={"placements": placements})
            self.assertEqual("operation_failed", failed["error"]["code"])
            self.assertEqual(before, rpc.ok("state")["documents"][0])
            self.assertEqual([], rpc.ok("search", doc=ident, query="MUST ROLL BACK"))
            self.assertTrue(rpc.execute(ident, "redo")["document"]["dirty"])
            self.assertEqual(1, len(rpc.ok("inspect", doc=ident, page=0)["annotations"]))

    def test_password_open_failure_save_and_recovery_never_remove_encryption(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            plain = str(Path(folder) / "plain.pdf")
            locked = str(Path(folder) / "locked.pdf")
            make_pdf(plain)
            make_pdf(locked, password="correct-secret")
            active = rpc.ok("open", path=plain)
            missing = rpc.request("open", path=locked)
            self.assertEqual("password_required", missing["error"]["code"])
            wrong = rpc.request("open", path=locked, password="wrong-secret")
            self.assertEqual("password_incorrect", wrong["error"]["code"])
            self.assertEqual([active], rpc.ok("state")["documents"])
            protected = rpc.ok("open", path=locked, password="correct-secret")
            ident = protected["id"]
            rpc.execute(ident, "rotate_page", page=0, delta=90)
            rpc.ok("autosave")
            snapshots = list((Path(folder) / "recovery").glob("*.pdf"))
            self.assertEqual(1, len(snapshots))
            with fitz.open(snapshots[0]) as recovered:
                self.assertTrue(recovered.needs_pass)
                self.assertFalse(recovered.authenticate("wrong-secret"))
                self.assertTrue(recovered.authenticate("correct-secret"))
            for meta in (Path(folder) / "recovery").glob("*.json"):
                self.assertNotIn("correct-secret", meta.read_text())
            saved = rpc.execute(ident, "save")["document"]
            self.assertFalse(saved["dirty"])
            self.assertTrue(saved["encrypted"])
            with fitz.open(locked) as result:
                self.assertTrue(result.needs_pass)
                self.assertTrue(result.authenticate("correct-secret"))
                self.assertEqual(90, result[0].rotation)
            self.assertNotIn("correct-secret", json.dumps(rpc.ok("state")))
            self.assertFalse(list((Path(folder) / "recovery").glob("*.pdf")))

    def test_failed_encrypted_save_has_no_unencrypted_fallback(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            path = str(Path(folder) / "locked.pdf")
            make_pdf(path, password="keep-secret")
            ident = api.open(path, "keep-secret")["id"]
            api.execute("rotate_page", {"page": 0, "delta": 90}, ident)
            before = api.state()
            original_bytes = Path(path).read_bytes()
            with patch.object(api, "_atomic_pdf", side_effect=OSError("write denied")) as save:
                with self.assertRaises(OSError):
                    api.execute("save", {}, ident)
                self.assertEqual(1, save.call_count)
            self.assertEqual(original_bytes, Path(path).read_bytes())
            self.assertEqual(before, api.state())
            undone = api.execute("undo", {}, ident)["document"]
            self.assertEqual(before["documents"][0]["revision"] + 1, undone["revision"])
            self.assertFalse(undone["dirty"])

    def test_all_dirty_tabs_get_distinct_autosaves_and_clean_tabs_are_skipped(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            first = api.new()["id"]
            second = api.new()["id"]
            clean_path = str(Path(folder) / "clean.pdf")
            make_pdf(clean_path)
            clean = api.open(clean_path)["id"]
            result = api.autosave()
            self.assertEqual({first, second}, set(result["saved"]))
            self.assertNotIn(clean, result["saved"])
            self.assertEqual([], result["errors"])
            snapshots = list((Path(folder) / "recovery").glob("*.pdf"))
            self.assertEqual(2, len(snapshots))
            api.close(first, discard=True)
            self.assertEqual(1, len(list((Path(folder) / "recovery").glob("*.pdf"))))
            api.execute("save_as", {"out_path": str(Path(folder) / "second.pdf")}, second)
            self.assertFalse(list((Path(folder) / "recovery").glob("*.pdf")))

    def test_render_revisions_limits_and_cache_cleanup(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            ident = api.new()["id"]
            rendered = api.render(ident, 0, 100.0, dpr=2.0)
            self.assertLessEqual(rendered["width"] * rendered["height"], api.MAX_RENDER_PIXELS + 20_000)
            self.assertLess(rendered["zoom"], 100)
            self.assertEqual(rendered, api.render(ident, 0, 100.0, dpr=2.0))
            self.assertTrue(Path(rendered["path"]).is_file())
            edited = api.execute("rotate_page", {"page": 0, "delta": 90}, ident)["document"]
            fresh = api.render(ident, 0, 1.0)
            self.assertEqual(edited["revision"], fresh["revision"])
            self.assertNotEqual(rendered["revision"], fresh["revision"])
            api.MAX_RENDER_FILES = 2
            for zoom in (0.2, 0.3, 0.4):
                api.render(ident, 0, zoom)
            self.assertEqual(2, len(list(Path(api.root).glob("*.png"))))
            api.close(ident, discard=True)
            self.assertFalse(list(Path(api.root).glob("*.png")))

    def test_transfer_matching_uses_retained_source_and_edited_values(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            source = api.new()["id"]
            target = api.new()["id"]
            api.execute("add_text", {"page": 0, "rect": [40, 50, 450, 95], "text": "Nama: ALICE", "fontsize": 12}, source)
            scanned = api.execute("scan_transfer", {"page": 0}, source)["value"]
            self.assertTrue(any(value == "ALICE" for _label, value in scanned["paste_items"]))
            field = api.execute("add_form_field", {"page": 0, "rect": [40, 80, 300, 110], "kind": "text", "name": "Nama"}, target)["value"]
            planned = api.execute("plan_template_fill", {"page": 0}, target)["value"]["placements"]
            self.assertTrue(any(p["widget_name"] == field and p["text"] == "ALICE" and p["enabled"] for p in planned))
            edited = {"key_values": [["Nama", "BOB"]], "source": scanned["source"]}
            planned = api.execute("plan_template_fill", {"page": 0, "source": edited}, target)["value"]
            self.assertTrue(any(p["widget_name"] == field and p["text"] == "BOB" for p in planned["placements"]))
            api.execute("apply_placements", {"placements": planned["placements"], "source": planned["source"]},
                        target, expected_revision=planned["destination"]["revision"])
            widgets = api.inspect(target, 0)["widgets"]
            self.assertEqual("BOB", next(w["value"] for w in widgets if w["name"] == field))

    def test_schema_validation_and_unknown_operations_do_not_change_state(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            ident = api.new()["id"]
            before = api.state()
            cases = [("rotate_page", {"page": 0, "delta": 45}),
                     ("rotate_page", {"page": 0, "unexpected": True}),
                     ("add_note", {"page": 0, "point": [float("nan"), 2], "text": "bad"}),
                     ("delete_page", {"page": 0}),
                     ("crop_pages", {"pages": "0-9"}),
                     ("__class__", {})]
            for operation, args in cases:
                with self.assertRaises(RpcError):
                    api.execute(operation, args, ident)
                self.assertEqual(before, api.state())
            with self.assertRaises(RpcError):
                api.close(ident)

    def test_multi_page_organize_is_one_undo_transaction(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            ident = api.new()["id"]
            api.execute("insert_blank", {"page": 1}, ident)
            api.execute("insert_blank", {"page": 2}, ident)
            original = api.state()["documents"][0]["pages"]
            rotated = api.execute("organize_pages", {"pages": "1-3", "action": "rotate", "delta": 90}, ident)["document"]
            self.assertEqual([p["height"] for p in original], [p["width"] for p in rotated["pages"]])
            undone = api.execute("undo", {}, ident)["document"]
            self.assertEqual(original, undone["pages"])


    def test_empty_user_password_permissions_survive_undo_and_save(self):
        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            path = str(Path(folder) / "restricted.pdf")
            with fitz.open() as source:
                source.new_page().insert_text((72, 100), "Restricted PDF")
                source.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="",
                            owner_pw="owner-secret", permissions=fitz.PDF_PERM_PRINT)
            ident = api.open(path)["id"]
            self.assertTrue(api.state()["documents"][0]["encrypted"])
            api.execute("rotate_page", {"page": 0, "delta": 90}, ident)
            api.execute("undo", {}, ident)
            api.execute("save", {}, ident)
            with fitz.open(path) as saved:
                self.assertFalse(saved.needs_pass)
                self.assertTrue(saved.metadata.get("encryption"))
                self.assertFalse(saved.permissions & fitz.PDF_PERM_MODIFY)
                self.assertTrue(saved.authenticate("owner-secret"))

    def test_recovery_restores_original_destination_and_discard_cleans_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            original = str(Path(folder) / "original.pdf")
            make_pdf(original)
            with backend(folder) as first:
                ident = first.open(original)["id"]
                first.execute("add_text", {"page": 0, "rect": [72, 130, 350, 170],
                                           "text": "Recovered edit", "fontsize": 12}, ident)
                self.assertEqual([ident], first.autosave()["saved"])
                snapshot = str(next((Path(folder) / "recovery").glob("*.pdf")))
            with backend(folder) as second:
                recovered = second.execute("recover", {"snapshot": snapshot})["document"]
                self.assertEqual(os.path.realpath(original), recovered["path"])
                self.assertTrue(recovered["dirty"])
                self.assertEqual(1, len(second.search(recovered["id"], "Recovered edit")))
                second.close(recovered["id"], discard=True)
                self.assertFalse(list((Path(folder) / "recovery").glob("*")))
            with fitz.open(original) as unchanged:
                self.assertNotIn("Recovered edit", unchanged[0].get_text())


    def test_ipc_errors_do_not_desynchronize_utf8_transport(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            ident = rpc.ok("new")["id"]
            unknown = rpc.request("not_a_method")
            self.assertEqual("method_not_found", unknown["error"]["code"])
            wrong = rpc.request("execute", doc=ident, operation="__dict__", args={})
            self.assertEqual("operation_not_found", wrong["error"]["code"])
            invalid = rpc.request("execute", doc=ident, operation="rotate_page",
                                  args={"page": True, "delta": 90})
            self.assertEqual("invalid_params", invalid["error"]["code"])
            content = "Résumé · 漢字"
            rpc.execute(ident, "add_note", page=0, point=[50, 50], text=content)
            annotations = rpc.ok("inspect", doc=ident, page=0)["annotations"]
            self.assertEqual(content, annotations[0]["content"])
            rpc.ok("close", doc=ident, discard=True)


    def test_external_overwrite_reload_and_failed_reload_preserve_current_edits(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            path = str(Path(folder) / "external.pdf")
            make_pdf(path)
            ident = rpc.ok("open", path=path)["id"]
            # Exercise a current working copy while allowing external writers
            # to replace the source on Windows.
            rpc.execute(ident, "add_note", page=0, point=[20, 20], text="temporary")
            rpc.execute(ident, "undo")
            self.assertEqual([{"doc": ident, "changed": False, "missing": False}],
                             rpc.ok("external_changes")["changes"])
            external_text = "Externally replaced document with new contents"
            make_pdf(path, external_text)
            self.assertEqual([{"doc": ident, "changed": True, "missing": False}],
                             rpc.ok("external_changes")["changes"])
            reloaded = rpc.execute(ident, "reload")["document"]
            self.assertEqual(ident, reloaded["id"])
            self.assertFalse(reloaded["dirty"])
            self.assertFalse(reloaded["can_undo"])
            self.assertFalse(reloaded["can_redo"])
            self.assertEqual(1, len(rpc.ok("search", doc=ident, query=external_text)))
            self.assertFalse(rpc.ok("external_changes")["changes"][0]["changed"])
            rpc.execute(ident, "add_text", page=0, rect=[72, 130, 350, 175],
                        text="Local edit survives failure", fontsize=12)
            rpc.execute(ident, "undo")
            rpc.execute(ident, "redo")
            before = rpc.ok("state")["documents"][0]
            make_pdf(path, "New encrypted replacement", password="replacement-secret")
            refused = rpc.request("execute", doc=ident, operation="reload", args={})
            self.assertEqual("unsaved_changes", refused["error"]["code"])
            failed = rpc.request("execute", doc=ident, operation="reload",
                                 args={"discard": True, "password": "incorrect-secret"})
            self.assertEqual("password_incorrect", failed["error"]["code"])
            self.assertEqual(before, rpc.ok("state")["documents"][0])
            self.assertEqual(1, len(rpc.ok("search", doc=ident, query="Local edit survives failure")))
            accepted = rpc.execute(ident, "reload", discard=True, password="replacement-secret")["document"]
            self.assertEqual(ident, accepted["id"])
            self.assertTrue(accepted["encrypted"])
            self.assertFalse(accepted["dirty"])
            self.assertFalse(accepted["can_undo"])
            self.assertGreater(accepted["revision"], before["revision"])
            self.assertFalse(rpc.ok("external_changes")["changes"][0]["changed"])

    def test_drawn_signature_creates_nonempty_png_and_preserves_image_import(self):
        from PySide6.QtGui import QImage

        with tempfile.TemporaryDirectory() as folder, backend(folder) as api:
            drawing = api.execute("save_signature", {"strokes": [[[20, 20], [80, 20], [95, 45]]],
                                                      "width": 120, "height": 60, "name": "Drawn signature"})["value"]
            self.assertTrue(Path(drawing["path"]).is_file())
            image = QImage(drawing["path"])
            self.assertFalse(image.isNull())
            self.assertEqual((120, 60), (image.width(), image.height()))
            self.assertGreater(image.pixelColor(50, 20).alpha(), 0)
            self.assertEqual(0, image.pixelColor(5, 5).alpha())
            imported = api.execute("save_signature", {"image_path": drawing["path"], "name": "Imported signature"})["value"]
            self.assertEqual(2, len(imported["signatures"]))
            for args in ({"strokes": []},
                         {"strokes": [[[float("nan"), 10], [20, 20]]]},
                         {"strokes": [[[1, 1]]], "width": 0},
                         {"strokes": [[[1, 1]]], "image_path": drawing["path"]}):
                with self.assertRaises(RpcError):
                    api.execute("save_signature", args)
            api.execute("delete_signature", {"path": drawing["path"]})
            result = api.execute("delete_signature", {"path": imported["path"]})["value"]
            self.assertEqual([], result["signatures"])

    def test_document_comments_include_other_pages_and_follow_edits_and_undo(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            ident = rpc.ok("new")["id"]
            rpc.execute(ident, "insert_blank", page=1)
            rpc.execute(ident, "add_note", page=0, point=[30, 40], text="First page note")
            rpc.execute(ident, "add_note", page=1, point=[40, 50], text="Second page note")
            comments = rpc.ok("comments", doc=ident)
            self.assertEqual([(0, "First page note"), (1, "Second page note")],
                             [(note["page"], note["content"]) for note in comments])
            rpc.execute(ident, "delete_annotation", page=1, xref=comments[1]["xref"])
            self.assertEqual(["First page note"],
                             [note["content"] for note in rpc.ok("comments", doc=ident)])
            rpc.execute(ident, "undo")
            self.assertEqual(["First page note", "Second page note"],
                             [note["content"] for note in rpc.ok("comments", doc=ident)])
            other = rpc.ok("new")["id"]
            self.assertEqual([], rpc.ok("comments", doc=other))


    def test_rpc_combine_preserves_page_order_sources_and_existing_output_on_failure(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            first = Path(folder) / "first.pdf"
            second = Path(folder) / "second.pdf"
            output = Path(folder) / "combined.pdf"
            invalid = Path(folder) / "invalid.pdf"
            make_pdf(str(first), "First input page")
            with fitz.open() as source:
                source.new_page().insert_text((72, 100), "Second input first page")
                source.new_page().insert_text((72, 100), "Second input last page")
                source.save(second)
            original_first, original_second = first.read_bytes(), second.read_bytes()
            make_pdf(str(output), "Previous output")
            result = rpc.ok("execute", operation="combine",
                            args={"files": f"{first}\n{second}", "out_path": str(output)})
            self.assertIsNone(result["document"])
            self.assertEqual({"path": os.path.realpath(output), "pages": 3}, result["value"])
            self.assertEqual([], rpc.ok("state")["documents"])
            with fitz.open(output) as combined:
                self.assertEqual(["First input page", "Second input first page", "Second input last page"],
                                 [page.get_text().strip() for page in combined])
            self.assertEqual(original_first, first.read_bytes())
            self.assertEqual(original_second, second.read_bytes())
            prior_output = output.read_bytes()
            invalid.write_bytes(b"This is not a PDF")
            failed = rpc.request("execute", operation="combine",
                                 args={"files": [str(first), str(invalid)], "out_path": str(output)})
            self.assertIn("error", failed)
            self.assertEqual(prior_output, output.read_bytes())
            refused_source = rpc.request("execute", operation="combine",
                                         args={"files": [str(first), str(second)], "out_path": str(first)})
            self.assertEqual("path_in_use", refused_source["error"]["code"])
            rpc.ok("open", path=str(output))
            refused_tab = rpc.request("execute", operation="combine",
                                      args={"files": [str(first), str(second)], "out_path": str(output)})
            self.assertEqual("path_in_use", refused_tab["error"]["code"])
            self.assertEqual(prior_output, output.read_bytes())
            self.assertEqual(original_first, first.read_bytes())
            self.assertEqual(original_second, second.read_bytes())

    @staticmethod
    def edit_args(info, text, runs=None):
        args = {key: info[key] for key in (
            "rect", "font", "color", "bg", "bold", "italic", "baseline", "single",
            "font_name", "line_gap", "indent", "align", "target") if key in info}
        args.update(page=0, new_text=text, fontsize=info["size"],
                    runs=runs or [{**info["runs"][0], "text": text}])
        return args

    def test_rpc_mixed_fonts_edit_preserves_heading_neighbor_and_saved_fonts(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            source = Path(folder) / "mixed_numbers.pdf"
            output = Path(folder) / "edited.pdf"
            with fitz.open() as fixture:
                page = fixture.new_page()
                page.insert_text((72, 90), "FAMILY RECORD", fontname="hebo", fontsize=18)
                page.insert_text((72, 120), "No. ", fontname="helv", fontsize=14)
                page.insert_text((100, 120), "12004567", fontname="cour", fontsize=14)
                page.insert_text((300, 120), "Neighbor label", fontsize=11)
                fixture.save(source)
                heading = tuple(page.search_for("FAMILY RECORD")[0])
                neighbor = tuple(page.search_for("Neighbor label")[0])
            source_bytes = source.read_bytes()
            opened = rpc.ok("open", path=str(source))
            info = rpc.ok("text_at", doc=opened["id"], page=0, point=[110, 115], scope="line")
            runs = [{**run, "text": run["text"].replace("12004567", "1200456712")}
                    for run in info["runs"]]
            text = "".join(run["text"] for run in runs)
            args = self.edit_args(info, text, runs)
            args["write_rect"] = [72, 100, 250, 127]
            rpc.execute(opened["id"], "replace_text", expected_revision=opened["revision"], **args)
            rpc.execute(opened["id"], "save_as", out_path=str(output))
            with fitz.open(output) as saved:
                page = saved[0]
                self.assertTrue(page.search_for("1200456712"))
                self.assertEqual(heading, tuple(page.search_for("FAMILY RECORD")[0]))
                self.assertEqual(neighbor, tuple(page.search_for("Neighbor label")[0]))
                spans = [span for block in page.get_text("dict")["blocks"]
                         for line in block.get("lines", []) for span in line["spans"]]
                digits = next(span for span in spans if "1200456712" in span["text"])
                self.assertIn("Courier", digits["font"])
                prefix = next(span for span in spans if "No." in span["text"])
                self.assertIn("Helvetica", prefix["font"])
            self.assertEqual(source_bytes, source.read_bytes())

    def test_rpc_pdf_text_preview_is_real_read_only_and_rejects_stale_apply(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            source = Path(folder) / "preview.pdf"
            make_pdf(source)
            original = source.read_bytes()
            opened = rpc.ok("open", path=str(source))
            ident = opened["id"]
            info = rpc.ok("text_at", doc=ident, page=0, point=[90, 96])
            args = self.edit_args(info, "Edited paragraph")
            preview = rpc.ok("preview_text", doc=ident, expected_revision=opened["revision"], args=args)
            original_render = rpc.ok("render", doc=ident, page=0, zoom=2.0, clip=preview["rect"])
            self.assertNotEqual(fitz.Pixmap(preview["path"]).samples,
                                fitz.Pixmap(original_render["path"]).samples)
            self.assertEqual(opened, rpc.ok("state")["documents"][0])
            self.assertEqual(original, source.read_bytes())
            self.assertTrue(rpc.ok("search", doc=ident, query="Original paragraph"))
            self.assertEqual([], rpc.ok("search", doc=ident, query="Edited paragraph"))
            changed = rpc.execute(ident, "add_note", page=0, point=[30, 30], text="Independent edit")["document"]
            rejected = rpc.request("execute", doc=ident, operation="replace_text",
                                   expected_revision=opened["revision"], args=args)
            self.assertEqual("stale_revision", rejected["error"]["code"])
            self.assertEqual(changed, rpc.ok("state")["documents"][0])
            self.assertTrue(rpc.ok("search", doc=ident, query="Original paragraph"))

    def test_rpc_delete_disjoint_words_preserves_neighbors_rules_and_one_undo(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            source = Path(folder) / "select.pdf"
            output = Path(folder) / "deleted.pdf"
            with fitz.open() as fixture:
                page = fixture.new_page()
                page.draw_rect(fitz.Rect(60, 75, 300, 150), color=(0, 0, 0), width=1)
                page.insert_text((72, 100), "Alpha beta gamma")
                page.insert_text((72, 125), "Delta epsilon")
                kept = {text: tuple(page.search_for(text)[0]) for text in ("Alpha", "gamma", "epsilon")}
                fixture.save(source)
            opened = rpc.ok("open", path=str(source))
            ident = opened["id"]
            model = rpc.ok("inspect", doc=ident, page=0)["text_model"]
            ids = [char for word in model["words"] if word["text"] in ("beta", "Delta")
                   for char in word["chars"]]
            edited = rpc.execute(ident, "delete_text", expected_revision=opened["revision"],
                                 page=0, char_ids=ids)["document"]
            self.assertTrue(edited["can_undo"])
            rpc.execute(ident, "save_as", out_path=str(output))
            with fitz.open(output) as saved:
                page = saved[0]
                self.assertFalse(page.search_for("beta"))
                self.assertFalse(page.search_for("Delta"))
                for text, original_rect in kept.items():
                    actual = tuple(page.search_for(text)[0])
                    self.assertTrue(all(abs(a - b) < 0.05 for a, b in zip(actual, original_rect)),
                                    (text, actual, original_rect))
                self.assertTrue(any(d["rect"] == fitz.Rect(60, 75, 300, 150)
                                    and d["color"] == (0, 0, 0) and d["width"] == 1
                                    for d in page.get_drawings()))
            rpc.execute(ident, "undo")
            self.assertTrue(rpc.ok("search", doc=ident, query="beta"))
            self.assertTrue(rpc.ok("search", doc=ident, query="Delta"))
            self.assertFalse(rpc.ok("state")["documents"][0]["can_undo"])
            stale = rpc.request("execute", doc=ident, operation="delete_text",
                                expected_revision=opened["revision"], args={"page": 0, "char_ids": ids})
            self.assertEqual("stale_revision", stale["error"]["code"])

    def test_rpc_transfer_plan_is_read_only_and_source_target_revisions_are_enforced(self):
        with tempfile.TemporaryDirectory() as folder, sidecar(folder) as rpc:
            source = Path(folder) / "source.pdf"
            with fitz.open() as fixture:
                page = fixture.new_page()
                page.insert_text((72, 100), "Nama: Alice Example")
                page.insert_text((72, 130), "Alamat: Jalan Demo")
                fixture.save(source)
            original = source.read_bytes()
            source_info = rpc.ok("open", path=str(source))
            scanned = rpc.execute(source_info["id"], "scan_transfer", page=0)["value"]
            target = rpc.ok("new")
            target = rpc.execute(target["id"], "add_form_field", page=0, rect=[72, 90, 300, 115],
                                 kind="text", name="Nama")["document"]
            plan = rpc.execute(target["id"], "plan_template_fill", expected_revision=target["revision"],
                               page=0, source=scanned, review_revision=7)["value"]
            self.assertEqual(7, plan["review_revision"])
            self.assertEqual({"doc": target["id"], "page": 0, "revision": target["revision"]},
                             plan["destination"])
            self.assertEqual("", rpc.ok("inspect", doc=target["id"], page=0)["widgets"][0]["value"])
            newer = rpc.execute(target["id"], "add_note", page=0, point=[30, 30], text="Target changed")["document"]
            stale_target = rpc.request("execute", doc=target["id"], operation="apply_placements",
                                       expected_revision=target["revision"],
                                       args={"placements": plan["placements"], "source": scanned["source"]})
            self.assertEqual("stale_revision", stale_target["error"]["code"])
            rpc.execute(source_info["id"], "add_note", page=0, point=[30, 30], text="Source changed")
            stale_source = rpc.request("execute", doc=target["id"], operation="apply_placements",
                                       expected_revision=newer["revision"],
                                       args={"placements": plan["placements"], "source": scanned["source"]})
            self.assertEqual("stale_revision", stale_source["error"]["code"])
            self.assertEqual("", rpc.ok("inspect", doc=target["id"], page=0)["widgets"][0]["value"])
            self.assertEqual(original, source.read_bytes())


if __name__ == "__main__":
    unittest.main()

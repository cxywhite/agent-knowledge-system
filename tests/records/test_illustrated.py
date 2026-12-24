"""Synthetic paper and in-memory storage. Exercise the actual Service and selected view."""
from contextlib import nullcontext
from copy import deepcopy
import json
import unittest
from unittest.mock import Mock
from uuid import uuid4

from agent_knowledge.records import illustrated, references
from agent_knowledge.records.service import Service
from agent_knowledge.search.agent import selected
from agent_knowledge.search.lookup import lookup
from agent_knowledge.storage.safeio import KBError, canonical, digest
from tests.fixtures import block_io


class MemoryStore:
    """Only the storage boundary is replaced. No directories or test artifacts."""

    def __init__(self):
        profile = dict(projects=["demo"], spaces=["personal"], models=["local"], active=True,
                       read_shared=False, write=True, feedback=False, export=False)
        self.initial_policy = dict(owner="owner", profiles={"owner": profile},
                                   entry_limit=100, revision="initial")
        self.events, self.objects = [], {}

    def locked(self):
        return nullcontext()

    def snapshot(self):
        return dict(events=self.events, generation=f"{len(self.events):064x}",
                    sequence=len(self.events), incomplete=[])

    def append(self, event, objects):
        refs = {}
        for name, data in objects.items():
            self.objects[digest(data)] = data
            refs[name] = dict(sha256=digest(data))
        number = len(self.events) + 1
        commit = f"{number:064x}"
        self.events.append(dict(sequence=number, commit=commit, event=dict(deepcopy(event), _objects=refs)))
        return dict(sequence=number, generation=commit)

    def get_object(self, ref):
        return self.objects[ref["sha256"]]


def uid():
    return str(uuid4())


class IllustratedTests(unittest.TestCase):
    def setUp(self):
        block_io(self)
        self.raw = b"\x00Synthetic local paper\xff"
        self.options = dict(source=uid(), edition=uid(), topic="demo/paper", scope="Synthetic", page_count=3)
        self.nodes = [
            dict(key="results", kind="section", reviewed=dict(title="结果", summary="吞吐量")),
            dict(key="method", parent="results", kind="text", page=1,
                 reviewed=dict(title="方法", summary="批量为八")),
            dict(key="fig4", parent="results", kind="figure", page=2, printed_page="iv",
                 region=[0.1, 0.2, 0.9, 0.8], caption="Local caption 100 to 130",
                 depends_on=["legend", "method"],
                 reviewed=dict(title="吞吐量对照图", summary="实验组", aliases=["chart"], tags=["rates"])),
            dict(key="baseline", parent="results", kind="table", page=3, region=[0, 0, 1, 1],
                 reviewed=dict(title="附录表", summary="基线")),
            dict(key="claim", parent="results", kind="conclusion", depends_on=["method", "fig4", "baseline"],
                 reviewed=dict(title="结论", summary="同批量下的结果")),
            dict(key="legend", parent="results", kind="text", page=3, region=[0, 0, 1, 0.2],
                 reviewed=dict(title="图例", summary="坐标单位")),
        ]
        self.rows, manifest = illustrated.prepare(self.raw, nodes=self.nodes, **self.options)
        self.service = Service(MemoryStore())
        batch = [dict(row, operation="submit", change_id="paper-1", candidate_revision="1")
                 for row in self.rows]
        self.receipt = self.service.submit_batch(batch, owner_import=True)
        self.binding = references.bind(json.loads(canonical(manifest)), self.receipt["entries"])
        self.ids = self.binding["by_key"]
        self.allowed = Mock(return_value=True)
        self.load = Mock(return_value=self.raw)
        self.current = Mock(side_effect=lambda cid, rev: selected(self.service, cid, rev))

    def request(self, key):
        return references.request(self.options["source"], self.options["edition"], self.ids[key], uid())

    def read(self, key="fig4", **options):
        return illustrated.read_node(self.binding, self.request(key), allowed=self.allowed,
                                     current=self.current, load=self.load, **options)

    def test_discovery_contains_only_reviewed_fields_and_logical_references(self):
        self.assertEqual("local_only", self.receipt["sharing"])
        hit = lookup(self.service, {"q": "吞吐量对照图"})["matches"][0]
        self.assertEqual(self.ids["fig4"], hit["id"])
        self.assertEqual("实验组", selected(self.service, hit["id"], hit["revision"])["body"])
        meta = self.rows[2]["meta"]
        self.assertEqual(["chart"], meta["question_aliases"])
        self.assertEqual(["rates"], meta["tags"])
        self.assertEqual({references.EXTENSION: dict(source=self.options["source"],
                         edition=self.options["edition"], card=hit["id"])}, meta["extensions"])
        self.assertEqual(digest(self.raw), self.binding["document"]["sha256"])
        public = canonical([self.rows, self.request("fig4")]).decode()
        for private in ("Synthetic local paper", "Local caption", "printed_page", "region",
                        "depends_on", "fig4", "legend", digest(self.raw)):
            self.assertNotIn(private, public)
        rows, _ = illustrated.prepare(b"new", nodes=self.nodes, **dict(self.options, edition=uid()))
        self.assertEqual([r["id"] for r in self.rows], [r["id"] for r in rows])
        self.load.assert_not_called()

    def test_transitive_evidence_once_and_no_implicit_render(self):
        view = self.read("claim")
        self.assertEqual(["method", "fig4", "baseline"], view["depends_on"])
        self.assertEqual({"method", "fig4", "baseline", "legend"}, set(view["evidence"]))
        for key, ref in view["evidence"].items():
            self.assertEqual(self.ids[key], ref["card"])
            self.assertEqual(self.binding["cards"][ref["card"]]["revision"], ref["revision"])
        self.assertEqual(10, self.current.call_count)
        self.load.assert_called_once_with()
        self.assertNotIn("body", view)
        self.assertNotIn("image", view)
        self.assertTrue(view["local_only"] and view["reference_only"])

    def test_render_and_text_are_pinned_to_the_selected_area(self):
        self.nodes[2]["region"][0] = 0
        self.nodes[2]["depends_on"][0] = "baseline"
        render = Mock(return_value=b"\x89PNG synthetic")
        view = self.read(render=render)
        render.assert_called_once_with(self.raw, 2, (0.1, 0.2, 0.9, 0.8))
        self.assertEqual(("results", "iv", "Local caption 100 to 130", render.return_value),
                         (view["parent"], view["printed_page"], view["caption"], view["image"]))
        self.assertEqual(["legend", "method"], view["depends_on"])
        view["region"][0] = 0
        self.assertNotIn("image", self.read())
        text = Mock(return_value="批量为 8")
        self.assertEqual(text.return_value, self.read("method", read_text=text)["body"])
        text.assert_called_once_with(self.raw, 1, None)
        self.read("baseline", render=render)
        render.assert_called_with(self.raw, 3, (0, 0, 1, 1))

    def test_requests_cannot_specify_paths_or_override_locators(self):
        for change in (dict(path="paper.pdf"), dict(page=1), dict(region=[0, 0, 1, 1]),
                       dict(edition=uid()), dict(source=uid()), dict(operation="x"), dict(card=uid())):
            with self.subTest(change=change), self.assertRaises(KBError):
                illustrated.read_node(self.binding, dict(self.request("fig4"), **change),
                                      allowed=self.fail, current=self.fail, load=self.fail)
        with self.assertRaisesRegex(KBError, "invalid_render"):
            self.read("method", render=self.fail)
        self.load.assert_not_called()

    def test_revoked_or_stale_dependency_stops_before_load(self):
        self.allowed.side_effect = lambda src, ed, cid: cid != self.ids["legend"]
        with self.assertRaisesRegex(KBError, "unavailable"):
            self.read(render=self.fail)
        self.allowed.side_effect = None
        rev = self.binding["cards"][self.ids["legend"]]["revision"]
        self.service.submit(dict(self.rows[5], change_id="paper-2", candidate_revision="1",
                                 operation="revise", base_revision=rev, body="更正单位"))
        with self.assertRaisesRegex(KBError, "review_required"):
            self.read("claim")
        self.load.assert_not_called()

    def test_policy_and_selected_projection_fail_closed(self):
        self.allowed.return_value = 1
        with self.assertRaisesRegex(KBError, "unavailable"):
            self.read()
        self.current.assert_not_called()
        self.allowed.return_value = True
        row = self.receipt["entries"][2]
        good = selected(self.service, row["id"], row["revision"])
        self.current.side_effect = None
        for change in (dict(body="changed"), dict(revision="a"*64), dict(state="review_required"),
                       dict(id=uid()), dict(conditions={"kind": "experience"})):
            self.current.return_value = dict(good, **change)
            with self.subTest(change=change), self.assertRaisesRegex(KBError, "review_required"):
                self.read()
        self.load.assert_not_called()

    def test_source_and_private_locator_integrity(self):
        render = Mock()
        for raw in (None, b"changed", bytearray(self.raw)):
            self.load.return_value = raw
            with self.assertRaisesRegex(KBError, "source_changed"):
                self.read(render=render)
        self.load.side_effect = FileNotFoundError("local filename")
        with self.assertRaisesRegex(KBError, "^source_unavailable$"):
            self.read(render=render)
        self.binding["document"]["nodes"]["fig4"]["page"] = 3
        with self.assertRaisesRegex(KBError, "source_changed"):
            self.read(render=render)
        render.assert_not_called()

    def test_revocation_during_decode_blocks_delivery(self):
        for hidden in ("fig4", "legend"):
            def revoke(*args):
                self.allowed.side_effect = lambda src, ed, cid: cid != self.ids[hidden]
                return b"image"

            self.allowed.side_effect = None
            with self.subTest(hidden=hidden), self.assertRaisesRegex(KBError, "^unavailable$"):
                self.read(render=revoke)

    def test_bound_output(self):
        with self.assertRaisesRegex(KBError, "^image_too_large$"):
            self.read(render=lambda *_: b"x" * (8 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(KBError, "^section_too_large$"):
            self.read("method", read_text=lambda *_: "页" * 22000)

    def test_missing_content_is_reported(self):
        for callback in (Mock(return_value=b""), Mock(return_value="path"), Mock(side_effect=ValueError)):
            with self.assertRaisesRegex(KBError, "image_unavailable"):
                self.read(render=callback)
        for body in (" ", b"text", None):
            with self.assertRaisesRegex(KBError, "text_unavailable"):
                self.read("method", read_text=lambda *_: body)

    def test_document_required_and_page_count_checked(self):
        for raw, count in [(b"", 3), ("paper.pdf", 3), (bytearray(self.raw), 3), (self.raw, True),
                           (self.raw, 0), (self.raw, 2)]:
            with self.subTest(count=count), self.assertRaises(KBError):
                illustrated.prepare(raw, nodes=self.nodes, **dict(self.options, page_count=count))

    def test_section_is_navigation_only_and_each_read_rechecks_access(self):
        view = self.read("results")
        self.assertEqual("section", view["kind"])
        self.assertNotIn("body", view)
        self.assertNotIn("image", view)
        self.load.assert_called_once_with()
        self.allowed.return_value = False
        with self.assertRaisesRegex(KBError, "unavailable"):
            self.read("results")
        self.load.assert_called_once_with()

    def test_receipt_and_edition_cannot_be_substituted(self):
        with self.assertRaisesRegex(KBError, "invalid_receipt"):
            references.bind(self.binding, self.receipt["entries"][:-1])
        self.binding["edition"] = self.options["edition"] = uid()
        with self.assertRaisesRegex(KBError, "source_changed"):
            self.read()
        self.load.assert_not_called()

    def test_invalid_tree_and_review(self):
        for i, changes in [
            (0, dict(parent="results")), (1, dict(parent="missing")), (1, dict(parent="fig4")),
            (1, dict(key="fig4")), (1, dict(kind="unknown")), (1, dict(path="paper.pdf")),
            (1, dict(depends_on=["fig4"])), (2, dict(depends_on=["legend", "legend"])),
            (4, dict(depends_on=["unknown"])), (4, dict(depends_on=[])),
            (2, dict(reviewed=None)), (2, dict(reviewed=dict(title="x", summary="private/path"))),
            (2, dict(reviewed=dict(title="x", summary="safe", caption="unreviewed"))),
            (2, dict(caption=" ")), (2, dict(page=True)), (2, dict(page=0)), (2, dict(page=4)),
        ]:
            nodes = deepcopy(self.nodes)
            nodes[i].update(changes)
            with self.subTest(changes=changes), self.assertRaises(KBError):
                illustrated.prepare(self.raw, nodes=nodes, **self.options)

    def test_browse_only_returns_authorized_direct_children(self):
        self.allowed.side_effect = lambda src, ed, cid: cid != self.ids["baseline"]
        out = illustrated.browse(self.binding, self.request("results"),
                                 allowed=self.allowed, current=self.current)
        self.assertEqual({self.ids[k] for k in ("method", "fig4", "legend", "claim")},
                         {c["card"] for c in out["children"]})
        for row in out["children"]:
            self.assertEqual({"card", "revision", "kind"}, set(row))
        with self.assertRaisesRegex(KBError, "invalid_parent"):
            illustrated.browse(self.binding, self.request("method"),
                               allowed=self.allowed, current=self.current)
        self.load.assert_not_called()

    def test_page_layout_bound_privately(self):
        rows, manifest = illustrated.prepare(self.raw, nodes=self.nodes,
                                             page_layout=[[640, 480, 90]] * 3, **self.options)
        self.assertNotIn("page_layout", canonical(rows).decode())
        self.binding = references.bind(manifest, self.receipt["entries"])
        self.assertEqual([640, 480, 90], self.read()["page_layout"])
        self.binding["document"]["page_layout"][1][0] = 1280
        with self.assertRaisesRegex(KBError, "source_changed"):
            self.read()
        for bad in ([], [[0, 480, 90]] * 3, [[1, True, 0]] * 3, [[1, 1, 1]] * 3):
            with self.assertRaisesRegex(KBError, "invalid_layout"):
                illustrated.prepare(self.raw, nodes=self.nodes, page_layout=bad, **self.options)

    def test_invalid_regions(self):
        for region in (None, [0, 1], [0, 0, 0, 1], [0, 1, 1, 0], [-1, 0, 1, 1],
                       [0, 0, 1, 2], [0, False, 1, 1], [0, 0, float("nan"), 1]):
            self.nodes[2]["region"] = region
            with self.subTest(region=region), self.assertRaisesRegex(KBError, "invalid_region"):
                illustrated.prepare(self.raw, nodes=self.nodes, **self.options)

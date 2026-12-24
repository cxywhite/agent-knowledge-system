"""What the existing UTF-8 leaf and reference contracts actually preserve."""
import csv
from io import StringIO
import json
import unittest
from uuid import uuid4

from agent_knowledge.records.model import normalize_meta
from agent_knowledge.records.references import prepare
from agent_knowledge.records.service import Service
from agent_knowledge.search.agent import run, selected
from agent_knowledge.storage.safeio import KBError, canonical
from agent_knowledge.storage.store import Store
from tests.records.test_service import fixture


class StructuredLeafTests(unittest.TestCase):
    def test_save_search_and_read_as_text(self):
        table = "| 模型 | 次数 |\n| --- | ---: |\n| 合成 | 3 |\n"
        data = 'item,count\r\n"a,b",3\r\n"line1\nline2",5\r\n'
        tree = "根\n├─分支甲\n└─分支乙\n"
        flow = "~~~mermaid\nflowchart LR\n  A --> B\n~~~\n"
        rows = [dict(change_id="formats", candidate_revision="1", operation="submit",
                     body=body, meta={"title": title, "summary": "格式核对"})
                for title, body in zip(("说明表格", "样本计数", "树形结构", "文本流程图"),
                                       (table, data, tree, flow), strict=True)]
        service = Service(Store.create(fixture()))
        receipt = service.submit_batch(rows, owner_import=True)
        for row, revision in zip(rows, receipt["entries"], strict=True):
            query = canonical({"q": row["meta"]["title"]})
            first = json.loads(run(query, root=service.store.root))["matches"][0]
            self.assertEqual(first["id"], revision["id"])
            result = selected(service, first["id"], first["revision"])
            self.assertEqual(result["body"].encode(), row["body"].encode())
            if result["body"] == data:
                self.assertEqual(list(csv.reader(StringIO(result["body"], newline=""))),
                                 [["item", "count"], ["a,b", "3"], ["line1\nline2", "5"]])

    def test_binary_is_outside_both_text_contracts(self):
        image_header = b"\x89PNG\r\n\x1a\n"
        with self.assertRaisesRegex(KBError, "invalid_text"):
            normalize_meta({"title": "image", "summary": "fixture"}, image_header)
        with self.assertRaisesRegex(KBError, "invalid_document"):
            prepare(image_header, source=str(uuid4()), edition=str(uuid4()), topic="demo/image",
                    scope="fixture", sections=[])

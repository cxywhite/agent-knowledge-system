"""Frozen fixture runner and isolated package integration. Retain all fixtures."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from scripts import benchmark, build_daily
from agent_knowledge.storage.safeio import canonical, digest, KBError
from agent_knowledge.storage.store import Store
from tests.records.test_service import fixture, request

ROOT = Path(__file__).absolute().parents[1]
DEMO = (ROOT / "examples/benchmark.json").read_bytes()


class BaselineTests(unittest.TestCase):
    def test_isolated_queries(self):
        for part in ("dev", "holdout"):
            for mode in ("lexical", "experimental"):
                result = benchmark.run(DEMO, part, mode)
                scores = result["scores"]
                self.assertEqual(8, scores["case_count"])
                self.assertFalse(scores["adoption_evaluated"])
                self.assertIsNone(result["usage"])
                self.assertEqual(scores["by_kind"]["alias"]["initial"]["top1"], 1)
                self.assertEqual(scores["initial"]["unevaluable"], 0)
                self.assertEqual(scores["supplemented"]["unevaluable"], 0)
                for case in json.loads(DEMO)["cases"]:
                    self.assertNotIn(case["q"], canonical(result).decode())

    def test_changed_projection_duplicate_fields_and_scope_fail(self):
        data = json.loads(DEMO)
        data["documents"][0]["body"] = "changed"
        for raw in (canonical(data), b'{"a":1,"a":2}', b"x"*(benchmark.LIMIT+1)):
            with self.assertRaises((ValueError, KBError)):
                benchmark.run(raw, "dev")
        data = json.loads(DEMO)
        data["cases"][0]["expected"] = data["cases"][8]["expected"]
        with self.assertRaises(ValueError):
            benchmark.run(canonical(data), "holdout")

    def test_usage_counter_scope_and_gaps(self):
        data = json.loads(DEMO)
        task = dict(task_id="t", accepted=True, expected_calls=1)
        call = dict(task_id="t", call_id="c", model="demo", input_tokens=9, cached_tokens=2, output_tokens=3)
        data["usage"] = dict(split="dev", strategy="lexical", kind="synthetic", tasks=[task], calls=[call])
        self.assertEqual(12, benchmark.run(canonical(data), "dev")["usage"]["tokens_per_accepted_task"])
        with self.assertRaises(ValueError):
            benchmark.run(canonical(data), "holdout")
        data["usage"]["calls"] = []
        self.assertIsNone(benchmark.run(canonical(data), "dev")["usage"]["tokens_per_accepted_task"])


class BuildDailyTests(unittest.TestCase):
    def test_new_package_and_cross_directory_launch(self):
        base = fixture()
        (base / "data").mkdir(parents=True)
        Store.create(base / "data" / "personal-kb")
        src = ROOT / "src"
        # Only the test checkout's Python modules, never a site installation.
        pins = {p.relative_to(src).as_posix(): digest(p.read_bytes())
                for p in (src / "agent_knowledge").rglob("*.py")}
        bad = dict(pins)
        bad["agent_knowledge/cli/daily.py"] = "a"*64
        with self.assertRaises(ValueError):
            build_daily.build(src, base / "invalid", bad)
        self.assertFalse((base / "invalid").exists())
        kit = base / "kit"
        build_daily.build(src, kit, pins)
        with self.assertRaises(KBError):
            build_daily.build(src, kit, pins)

        def invoke(folder, role, *args, data=b"", status=0):
            r = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(kit/role), *args],
                               input=data, capture_output=True, cwd=folder, timeout=30)
            self.assertEqual((r.returncode, r.stderr), (status, b""))
            return json.loads(r.stdout)

        saved = invoke(base, "manage.py", "submit", data=canonical(request()))
        hit = saved["result"]["entries"][0]
        read = invoke(base/"data", "personal.py", "read", hit["id"], hit["revision"])
        self.assertEqual(read["body"], request()["body"])
        invoke(base, "personal.py", "submit", data=canonical(request()), status=2)
        invoke(base, "manage.py", "--root", "elsewhere", status=2)
        self.assertEqual(1, invoke(base, "manage.py", "status")["result"]["entries_visible"])

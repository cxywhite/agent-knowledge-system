"""In-memory catalog and usage examples only."""
from copy import deepcopy
import unittest
from uuid import UUID

from agent_knowledge.catalog.summary_plan import distillation_advice, plan_batch, validate_candidate
from agent_knowledge.storage.safeio import KBError
from agent_knowledge.usage.contract import event


def uid(n):
    return str(UUID(int=n))


A, B, SCOPE = "a" * 64, "b" * 64, "c" * 64


def browse(parent=1):
    return {"stage": "candidate", "scope_revision": "initial", "control_checkpoint": A,
            "based_on_revision": B, "category": {"kind": "category", "id": uid(parent),
                "revision": A, "definition": {"title": "Cards", "summary": "omit old summary"}},
            "children": [{"id": uid(n), "revision": B, "title": str(n)} for n in (3, 4)],
            "members": [{"ref": {"knowledge_space": uid(5), "id": uid(6), "revision": A},
                         "title": "Blue", "kind": "reference", "availability": "reference_only",
                         "actionable": False, "body": "omit body"},
                        {"title": "omit unavailable", "availability": "unavailable"}],
            "redirects": [{"title": "omit alias"}], "leaf_redirects": [{"title": "omit route"}]}


def plan(page, scope=SCOPE, cached=()):
    return plan_batch([page], visibility_digest=scope, agent_available=True, cached_keys=cached)[0]


class ParentIndexTests(unittest.TestCase):
    def test_only_direct_sources_order_independent_and_detached(self):
        page = browse()
        before = deepcopy(page)
        result = plan(page)
        self.assertEqual(page, before)
        self.assertNotIn("omit", str(result))
        rows = result["agent_input"]["entries"]
        self.assertEqual([row["title"] for row in rows], ["3", "4", "Blue"])
        page["children"].reverse()
        self.assertEqual(plan(page), result)
        self.assertEqual(plan(page, cached=[result["cache_key"]])["state"], "cached")
        rows[-1]["source"]["revision"] = B
        self.assertEqual(page["members"][0]["ref"]["revision"], A)
        page["children"][0]["revision"] = A
        self.assertNotEqual(plan(page)["cache_key"], result["cache_key"])

    def test_batch_uses_last_complete_directory_even_without_agent(self):
        last = dict(browse(), children=[])
        batch = [browse(), browse(2), last]
        fallback, other = plan_batch(batch, visibility_digest=SCOPE)
        self.assertEqual(other["directory"]["parent"]["id"], uid(2))
        self.assertIsNone(fallback["agent_input"])
        self.assertEqual([r["title"] for r in fallback["directory"]["entries"]], ["Blue"])
        jobs = plan_batch(batch, visibility_digest=SCOPE, agent_available=True)
        self.assertEqual(jobs, [plan(last), plan(browse(2))])
        self.assertEqual(plan(dict(last, members=[]))["state"], "directory")

    def test_reuse_after_unrelated_update_keeps_current_scope_and_content(self):
        first = browse()
        first["members"][0]["summary"] = "Private approved short description"
        original = plan(first)
        self.assertIn("Private approved", str(original["agent_input"]["entries"]))
        keys = [original["reuse_key"]]
        later = dict(first, based_on_revision=A)
        hit = plan(later, cached=keys)
        self.assertEqual(hit["state"], "cached")
        self.assertNotEqual(hit["cache_key"], original["cache_key"])
        self.assertEqual(plan(later, scope=B, cached=keys)["state"], "agent_input")
        later["members"][0]["summary"] = "Different"
        self.assertEqual(plan(later, cached=keys)["state"], "agent_input")
        later["members"][0]["availability"] = "unavailable"
        miss = plan(later, cached=keys)
        self.assertNotIn("Different", str(miss))
        self.assertEqual(miss["state"], "agent_input")

    def test_candidate_exact_coverage_and_freshness(self):
        page = browse()
        packet = plan(page)["agent_input"]
        refs = [row["source"] for row in packet["entries"]]
        candidate = dict(cache_key=packet["cache_key"], summary="Card index", coverage=refs[::-1])

        def check(value=candidate, current=page, scope=SCOPE):
            return validate_candidate(current, value, visibility_digest=scope)

        self.assertEqual(check()["state"], "review_required")
        self.assertFalse(check()["actionable"])
        for coverage in (refs[:-1], refs + refs[:1], [refs[0], refs[0], refs[2]],
                         [*refs[:2], dict(refs[2], revision=B)]):
            with self.assertRaisesRegex(KBError, "invalid_coverage"):
                check(dict(candidate, coverage=coverage))
        for change in ({"summary": " "}, {"actionable": True}):
            with self.assertRaises(KBError):
                check(dict(candidate, **change))
        with self.assertRaisesRegex(KBError, "stale_candidate"):
            check(scope=B)
        for change in ({"stage": "published"}, {"scope_revision": B}, {"control_checkpoint": B},
                       {"based_on_revision": A}, {"category": dict(page["category"], revision=B)},
                       {"children": []}, {"members": []}):
            with self.assertRaisesRegex(KBError, "stale_candidate"):
                check(current=dict(page, **change))
        page["members"][0]["ref"]["revision"] = B
        with self.assertRaisesRegex(KBError, "stale_candidate"):
            check()


class DistillationTests(unittest.TestCase):
    def test_distinct_effective_tasks_only(self):
        policy = dict(node_id=uid(1), owner_actor_id=uid(2), maintenance_actor_ids=[], control_checkpoint=A)
        events = []

        def add(kind, n, **payload):
            events.append(event(kind, uid(n), uid(1), uid(2), payload))

        def advice(revision=A):
            return distillation_advice(events, policy, knowledge_id=uid(6), revision=revision,
                                       data_kind="synthetic", min_tasks=2)

        self.assertEqual(advice()["adopted_tasks"], 0)
        for previous, n in enumerate((10, 20)):
            add("task", n, task_id=uid(n), window_id=uid(n + 1), data_kind="synthetic",
                retrieval_requested=True)
            item = dict(task_id=uid(n), knowledge_id=uid(6), knowledge_revision=A, navigation_id=None)
            add("delivery", n + 2, **item, mode="direct", navigation=None, control_checkpoint=A,
                scope_revision="initial", classification={"ref": A, "version": B})
            self.assertEqual(advice()["adopted_tasks"], previous)
            add("adoption", n + 3, **item, delivery_receipt_id=None)
            self.assertFalse(advice()["suggest_distillation"])
            for offset in (4, 5):
                add("adoption", n + offset, **item, delivery_receipt_id=uid(n + 2))
        self.assertEqual(advice(), {"adopted_tasks": 2, "min_tasks": 2,
                                    "suggest_distillation": True, "actionable": False})
        self.assertEqual(advice(B)["adopted_tasks"], 0)
        for n in (24, 25):
            add("retraction", n + 10, target_event_id=uid(n))
        self.assertEqual(advice()["adopted_tasks"], 1)

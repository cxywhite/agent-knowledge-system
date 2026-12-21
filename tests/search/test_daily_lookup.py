"""Owner read guards on isolated retained fixtures. No production paths or IPC."""
import copy
import json
import unittest
from unittest.mock import patch

from agent_knowledge.search import agent as agent_lookup
from tests.fixtures import block_io
from agent_knowledge.storage.safeio import canonical, inventory
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from tests.records.test_service import fixture, request


class DailyLookup(unittest.TestCase):
    def setUp(self):
        block_io(self, filesystem=False)
        self.store = Store.create(fixture())
        self.service = Service(self.store)
        self.ref = self.service.submit(request(body='目录读取需要核对工具视图'))['entries'][0]
        self.key = [self.ref['id'], self.ref['revision']]
        mock = patch.object(agent_lookup, 'Store', return_value=self.store)
        mock.start()
        self.addCleanup(mock.stop)

    def select(self):
        return json.loads(agent_lookup.run(b'', self.key,root=None))

    def test_select_keeps_conditions_and_omits_provenance(self):
        before = inventory(self.store.root)
        result = json.loads(agent_lookup.run(canonical(dict(q='目录读取')),root=None))
        self.assertEqual(result['state'], 'review')
        self.assertNotIn('body', result['matches'][0])
        selected = self.select()
        self.assertTrue(selected['local_only'] and selected['reference_only'])
        self.assertEqual(selected['conditions']['preconditions'], request()['meta']['preconditions'])
        self.assertNotIn('evidence_refs', selected['conditions'])
        self.assertIn('工具视图', selected['body'])
        self.assertEqual(before, inventory(self.store.root))

    def test_revocation_after_selection(self):
        profiles = copy.deepcopy(self.store.initial_policy['profiles'])
        profiles['owner']['projects'] = ['different']
        self.service.maintenance_policy(profiles)
        self.assertEqual(self.select(), {'state':'unavailable'})

    def test_revised_and_conflicting(self):
        params = dict(operation='revise', id=self.key[0], base_revision=self.key[1])
        first = self.service.submit(request('a', 'first', **params))['entries'][0]
        self.assertEqual(self.select()['state'], 'review_required')
        self.service.submit(request('b', 'second', **params))
        self.key[1] = first['revision']
        self.assertNotIn('body', self.select())

    def test_dispute(self):
        self.service.maintenance_control(self.key[0], dict(lifecycle='active', disputes=['fixture']))
        self.assertEqual(self.select()['state'], 'review_required')

    def test_retired(self):
        self.service.maintenance_control(self.key[0], dict(lifecycle='deprecated', disputes=[]))
        self.assertNotIn('body', self.select())

    def test_no_cross_task_fallback(self):
        self.assertIn('body', self.select())
        self.key[1] = '0'*64
        self.assertEqual(self.select(), {'state':'unavailable'})
        self.assertEqual(json.loads(agent_lookup.run(b'{"q":"x","session":"other"}',root=None)),
                         {'state':'invalid_query'})

    def test_budget_fails_closed(self):
        with patch.object(agent_lookup, 'selected', return_value={'body':'x'*4096}):
            self.assertEqual(self.select(), {'state':'budget_blocked'})

"""Retained local fixtures. No IPC, network or model calls."""
import copy
import json
import unittest
from tests.fixtures import block_io
from tests.records.test_service import fixture, request
from agent_knowledge.search.brief import response
from agent_knowledge.storage.safeio import KBError, inventory
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from agent_knowledge.cli import compact as agent_kb


class RequiredTests(unittest.TestCase):
    def setUp(self):
        block_io(self,filesystem=False)
        self.s=Service(Store.create(fixture()))
        self.ref=self.s.submit(request(body='工作集 缓存过期 E_ACCESS_DENIED'))['entries'][0]
        self.s.submit(request('second','缓存 工作记录 作集 E_ACCESS'))

    def find(self,*args):
        return json.loads(response(self.s,agent_kb.parse(['find',*args])))['result']

    def test_phrase(self):
        # The second record has both Chinese bigrams, but in different places.
        hit=self.find('缓存','--require','工作集')
        self.assertEqual([x['id'] for x in hit['matches']],[self.ref['id']])
        self.assertEqual(self.find('缓存','--require','工作集','--require','E_ACCESS')['matches'],[])
        self.assertEqual(len(self.find('缓存','--require','ｅ_access')['matches']),1)

    def test_before_limit_and_identity(self):
        before=inventory(self.s.store.root)
        rows=self.find('目录','--limit','1','--require','e_access_denied')
        self.assertEqual(rows['matches'][0]['id'],self.ref['id'])
        self.assertFalse(rows['more'])
        self.assertFalse(self.find(self.ref['id'],'--require','other')['matches'])
        self.assertEqual(before,inventory(self.s.store.root))

    def test_changes_scope(self):
        first=self.find('缓存','--require','工作集')
        second=self.find('缓存','--require','缓存过期','--if-known',first['tag'])
        self.assertNotEqual(first['tag'],second['tag'])
        profiles=copy.deepcopy(self.s.store.initial_policy['profiles'])
        profiles['owner']['projects']=['other']
        self.s.maintenance_policy(profiles)
        self.assertFalse(self.find('缓存','--require','工作集','--if-known',first['tag'])['matches'])

    def test_reject_and_incomplete(self):
        for terms in ([''],['*'],['a b'],['a']*9,['a'*81],[False]):
            with self.assertRaises(KBError):
                self.s.search('目录',required=terms)
        self.s.submit(request('third','workset'),auto_index=False)
        hit=self.find('目录','--require','workset')
        self.assertEqual((hit['match_status'],hit['coverage_status']),('no_match','incomplete'))

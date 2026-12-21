"""Retained isolated stores and in-memory query protocol tests."""
import copy,json,unittest
from unittest.mock import patch
from agent_knowledge.search import agent as agent_lookup
from tests.fixtures import block_io
from tests.records.test_service import fixture,request
from agent_knowledge.storage.safeio import KBError,canonical,inventory
from agent_knowledge.search.lookup import parse,lookup,rank,experimental_rank
from agent_knowledge.search.index import build_segment
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store


class Lookup(unittest.TestCase):
    def setUp(self):
        block_io(self,filesystem=False)
        self.a=dict(id='a',revision='1',meta=dict(title='清单内存'),body='限额 缓冲 MemoryError')
        self.b=dict(id='b',revision='2',meta=dict(title='管道'),body='stdout stderr 内存')
        self.seg=build_segment([self.a,self.b])
        self.keys={('a','1'),('b','2')}

    def test_contract(self):
        for wire in (b'{}',b'{"q":"ok","q":"bad"}',b'{"q":"ok","owner":true}',b'{"q":"x","must":[true]}',
                     b'{"q":"ok","hints":"x"}',b'{"q":"ok","must":["one two"]}',b'{"q":"ok","scope":"all"}',
                     b'{"q":"ok","hints":["1","2","3","4","5"]}',b'{"q":"x","text":"private"}',b'a'*2049):
            with self.assertRaises(KBError): parse(wire)
            with patch.object(agent_lookup,'Store') as store:
                self.assertEqual(json.loads(agent_lookup.run(wire,root=None))['state'],'invalid_query')
                store.assert_not_called()

    def test_visibility_and_duplicate_segments(self):
        for method in (rank,experimental_rank):
            req=dict(q='清单内存',hints=['管道'])
            first=method([self.seg],self.keys,req)
            self.assertEqual(first[0]['id'],'a')
            self.assertEqual(first,method([self.seg,self.seg],self.keys,req))
            self.assertFalse(method([self.seg],set(),req))
            self.assertFalse(method([self.seg],{('a','2')},req))

    def test_must_is_hard(self):
        for method in (rank,experimental_rank):
            self.assertFalse(method([self.seg],self.keys,dict(q='清单内存',must=['redis'])))
            hits=method([self.seg],self.keys,dict(q='内存',must=['stdout','stderr']))
            self.assertEqual([h['id'] for h in hits],['b'])

    def test_hint_is_not_confidence(self):
        hit=rank([self.seg],self.keys,dict(q='天气情况',hints=['清单内存']))[0]
        self.assertEqual(hit['evidence'],'hints_only')
        self.assertFalse(rank([self.seg],self.keys,dict(q='清风满月')))

    def test_control_scope_and_index_lag(self):
        s=Service(Store.create(fixture()))
        ref=s.submit(request(body='任务撤权 缓存过期'))['entries'][0]
        s.maintenance_control(ref['id'],{'lifecycle':'deprecated','disputes':['test']})
        q=dict(q='任务撤权')
        before=inventory(s.store.root)
        res=lookup(s,q)
        self.assertEqual(res['state'],'review')
        self.assertTrue(res['matches'][0]['disputed'])
        self.assertEqual(res['matches'][0]['lifecycle'],'deprecated')
        self.assertNotIn('body',res['matches'][0])
        self.assertEqual(before,inventory(s.store.root))
        s.submit(request('second','缺失索引'),auto_index=False)
        self.assertEqual(lookup(s,dict(q='缺失索引'))['state'],'incomplete')
        profiles=copy.deepcopy(s.store.initial_policy['profiles'])
        profiles['owner']['projects']=['other']
        s.maintenance_policy(profiles)
        self.assertFalse(lookup(s,q)['matches'])

    def test_cli_read_only(self):
        s=Service(Store.create(fixture()))
        s.submit(request(body='测试资料'))
        before=inventory(s.store.root)
        with patch.object(agent_lookup,'Store',return_value=s.store):
            data=agent_lookup.run(canonical(dict(q='测试资料',must=['测试'])),root=None)
            self.assertTrue(json.loads(data)['reference_only'])
            self.assertNotIn('测试资料'.encode(),data)
        self.assertEqual(inventory(s.store.root),before)

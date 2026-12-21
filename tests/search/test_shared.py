"""Synthetic texts and local mocks. No real session or IPC."""
import unittest
from unittest.mock import patch
from agent_knowledge.search import shared
from agent_knowledge.storage.safeio import KBError,canonical,digest


class Shared(unittest.TestCase):
    def setUp(self):
        def doc(title,word):
            return ('# '+title+'\n'+('\n'+word+'\n')*6+'\nnot-for-release').encode()
        self.docs={'bounded-read':doc('文件内存约束','清单 内存 缓冲'),
                   'sync-reconciliation':doc('同步断线对账','原编号 续传')}
        def get(root,name,limit):
            return self.docs[name[:-3]]
        mock=patch.object(shared,'read_bytes',side_effect=get)
        mock.start()
        self.addCleanup(mock.stop)
        self.pins={k:digest(v) for k,v in self.docs.items()}

    def lookup(self,raw):
        return shared.lookup_shared(raw,folder=None,pins=self.pins,
            sections={k:(3,5,7) for k in self.pins},aliases={k:[] for k in self.pins})

    def test_select(self):
        for label,q in [('bounded-read','内存约束'),('sync-reconciliation','断线对账')]:
            r=self.lookup(canonical(dict(q=q)))
            self.assertEqual(r['source'],label)
            self.assertNotIn(b'not-for-release',canonical(r))
            self.assertTrue(r['reference_only'])

    def test_unavailable(self):
        self.assertEqual(self.lookup(canonical(dict(q='Kafka')))['state'],'no_candidate')
        with self.assertRaises(KBError):
            self.lookup(canonical(dict(q='内存',scope='personal')))
        self.docs['bounded-read']+=b'changed'
        with self.assertRaises(RuntimeError):
            self.lookup(canonical(dict(q='内存约束')))

    def test_only_reviewed_text_is_searchable(self):
        self.assertEqual(self.lookup(canonical(dict(q='not-for-release')))['state'],'no_candidate')
        self.assertEqual(self.lookup(canonical(dict(q='Kafka',hints=['内存约束'])))['state'],'clarify')
        self.assertNotIn('paragraphs',self.lookup(canonical(dict(q='内存',must=['Kafka']))))

    def test_recheck_before_return(self):
        data=self.docs['bounded-read']
        with patch.object(shared,'read_bytes',side_effect=[data,self.docs['sync-reconciliation'],data+b'!']):
            with self.assertRaises(RuntimeError):
                self.lookup(canonical(dict(q='内存约束')))

if __name__=='__main__':
    unittest.main()

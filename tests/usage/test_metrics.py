"""In-memory fixtures only. No model, real account, user file, or network."""
import unittest
from agent_knowledge.metrics.summary import summary,report,group
from tests.usage.sample import View,Leaf,fixture,DESIGN,prompt


def sample(i=1, **change):
    row=dict(task='one',op=str(i),cohort='business',model='model-1',category='review',day='one',
             accepted=False,terminal=True,completed=True,
             usage=dict(input=20,cache_read=75,cache_write=5,output=10,total=110))
    return dict(row,**change)


class Tests(unittest.TestCase):
    def test_effective(self):
        result=summary([sample(),sample(2,accepted=True),sample(3,task='failed',completed=False)])
        self.assertEqual((result['effective'],result['tasks'],result['per_effective']),(1,2,330))
        self.assertEqual(result['read_pct'],75)
    def test_new_round(self):
        self.assertEqual(summary([sample(accepted=True),sample(2)])['effective'],0)
    def test_incomplete(self):
        self.assertIsNone(summary([])['per_effective'])
        self.assertIsNone(summary([sample()])['per_effective'])
        rows=[sample(accepted=True),sample(2,task='other',usage=dict.fromkeys(sample()['usage']),partial=4)]
        self.assertIsNone(summary(rows)['per_effective'])
        self.assertEqual(summary(rows)['known_total'],114)
        self.assertIsNone(summary([sample(accepted=True),sample(2,task='x',terminal=False)])['per_effective'])
    def test_unknown_cache(self):
        self.assertIsNone(summary([sample(usage=dict(sample()['usage'],cache_write=None))])['read_pct'])
    def test_unreviewed(self):
        a=sample(reviewed=True,accepted=True)
        b=sample(2,task='other',reviewed=False)
        self.assertIsNone(summary([a,b])['per_effective'])
        self.assertEqual(summary([a,dict(b,reviewed=True)])['per_effective'],220)
        self.assertEqual(summary([dict(b,task='one'),a])['per_effective'],220)
    def test_cross_model(self):
        items=[sample(),sample(2,model='model-2',accepted=True)]
        self.assertEqual(summary(items)['per_effective'],220)
        self.assertIsNone(group(items,'model')['model-2']['per_effective'])
    def test_invalid(self):
        for rows in [[sample(),sample()],[sample(accepted=True,completed=False)],
                     [sample(usage=dict(sample()['usage'],total=100))],
                     [sample(),sample(2,cohort='cards')]]:
            with self.assertRaises(RuntimeError):
                report(rows)
    def test_hot(self):
        v=fixture()
        self.assertEqual(len(v.rows),128)
        for leaf in v.rows:
            mode,rows=v.select(v.warm('B0'),leaf.key,exact=True)
            self.assertEqual(mode,'hot' if leaf.branch=='B0' else 'full')
            self.assertEqual([r for r in rows if r.key==leaf.key],[leaf])
    def test_fallback(self):
        a=Leaf('a','k','A','1')
        b=Leaf('b','k','B','1')
        for leaves in [[a,b],[Leaf('a','k','A','1',disputed=True)],
                       [Leaf('a','k','A','1',('missing',))],
                       [Leaf('a','k','A','1',('else',)),Leaf('b','else','B','1')]]:
            v=View('s','1',leaves)
            self.assertEqual(v.select(v.warm('a'),'k',exact=True),('full',v.rows))
        old=View('s','1',[a])
        for v in (View('s','2',[]),View('t','1',[a]),View('s','1',[b])):
            self.assertEqual(v.select(old.warm('a'),'k',exact=True),('full',v.rows))
        self.assertEqual(old.select(old.warm('a'),'k')[0],'full')
        self.assertEqual(old.select(old.warm('a'),'unknown',exact=True)[0],'full')
    def test_balance(self):
        seen=set()
        for i,(order,mode,n) in enumerate(DESIGN):
            message,answer=prompt(i)
            self.assertIn('禁止调用任何工具',message)
            self.assertEqual(message.count(answer),1)
            self.assertIn(f'K{n:03} '+answer,message)
            seen.add(answer)
        self.assertEqual(len(seen),8)
        self.assertEqual([prompt(i)[0].splitlines()[1] for i in (2,5)],[prompt(2)[0].splitlines()[1]]*2)
if __name__=='__main__':
    unittest.main()

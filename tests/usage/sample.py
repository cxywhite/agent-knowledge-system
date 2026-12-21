"""Local, exact-key reference selection. No I/O and no authority from documents."""
from dataclasses import dataclass
from hashlib import sha256
from types import MappingProxyType


@dataclass(frozen=True)
class Leaf:
    branch: str
    key: str
    value: str
    revision: str
    dependencies: tuple = ()
    disputed: bool = False


class View:
    """Construct only from the current authorized reference projection, never model input."""
    def __init__(self, scope, epoch, leaves):
        self.scope, self.epoch = scope, epoch
        self.rows = tuple(leaves)
        by_key = {}
        for item in self.rows:
            if type(item) is not Leaf or type(item.dependencies) is not tuple:
                raise ValueError('invalid_leaf')
            by_key.setdefault(item.key, []).append(item)
        self.index = MappingProxyType({k:tuple(v) for k,v in by_key.items()})
        self.version = sha256(repr((scope,epoch,self.rows)).encode()).digest()

    def warm(self, branch):
        return (self.version, branch, frozenset(x.key for x in self.rows if x.branch==branch))

    def select(self, hot, key, *, exact=False):
        # Stale data never supplied by the hint. A miss goes to the current full scope.
        if not exact or not hot or hot[0]!=self.version or key not in hot[2]:
            return 'full', self.rows
        records, todo = {}, [key]
        while todo:
            name = todo.pop()
            if name in records:
                continue
            candidates = self.index.get(name, ())
            if len(candidates)!=1 or candidates[0].disputed or candidates[0].branch!=hot[1]:
                return 'full', self.rows
            row = records[name] = candidates[0]
            todo.extend(row.dependencies)
        return 'hot', tuple(records[k] for k in sorted(records))


def fixture():
    # Independent synthetic catalogue. No user text or machine data.
    return View('synthetic','v1',(
        Leaf(f'B{n//16}',f'K{n:03}',sha256(f'paper-card-{n}'.encode()).hexdigest()[:8].upper(),'1')
        for n in range(128)))


# Two counterbalanced blocks. Each card is a distinct lookup with its own expected answer.
DESIGN = (('early','full',3),('late','hot',9),('late','full',6),('early','hot',12),
          ('early','hot',4),('late','full',10),('late','hot',7),('early','full',13))
RULE = '只做合成卡片查表。禁止调用任何工具、执行命令、访问文件或网络。只依据本题，summary 仅返回指定卡片的八位校验码。'
HEADER = '以下是虚构的彩纸卡片目录，每行依次为系列、编号、校验码。'


def prompt(index):
    order, mode, n = DESIGN[index]
    view = fixture()
    key = f'K{n:03}'
    selected, rows = view.select(view.warm('B0') if mode=='hot' else None,key,exact=True)
    if selected!=mode:
        raise ValueError('unexpected_fallback')
    question = '查询编号 '+key+'。'
    data = '\n'.join([HEADER]+[f'{x.branch} {x.key} {x.value}' for x in rows])
    parts = [question,data] if order=='early' else [data,question]
    return '\n'.join([RULE,*parts]), view.rows[n].value

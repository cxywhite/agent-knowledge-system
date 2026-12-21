"""Bounded local request interface. The caller supplies the store, never the JSON."""
from agent_knowledge.storage.safeio import KBError,canonical
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from agent_knowledge.search.lookup import lookup,parse
from agent_knowledge.search.brief import read


def selected(service,entry_id,revision):
    # Validate the current policy and head again, even after a successful search.
    view=read(service,entry_id,revision)
    meta=view['meta']
    if (not view['current_head'] or view['control']['lifecycle']!='active'
            or view['control'].get('disputes') or meta.get('dispute_refs')):
        return dict(state='review_required',reference_only=True)
    fields=('title','kind','verification','tested_scope','verified_scope','verification_date',
            'platforms','component_versions','preconditions','excluded_conditions','source_role',
            'finding','learning_state','preference','legacy')
    return dict(state='review',reference_only=True,local_only=True,id=entry_id,revision=revision,
                updated_at=view.get('updated_at'),body=view['body'],
                conditions={key:meta[key] for key in fields if key in meta})


def run(raw,selection=None,*,root):
    try:
        if selection is None:
            q=parse(raw)
        s=Service(Store(root))
        result=lookup(s,q) if selection is None else selected(s,*selection)
        data=canonical(result)+b'\n'
        if len(data)<=4096:
            return data
        return b'{"state":"budget_blocked"}\n'
    except KBError as e:
        if e.code=='invalid_query':
            return b'{"state":"invalid_query"}\n'
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,IndexError):
        pass
    return b'{"state":"unavailable"}\n'

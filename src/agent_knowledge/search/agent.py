"""Bounded local request interface. The caller supplies the store, never the JSON."""
from agent_knowledge.storage.safeio import KBError,canonical
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from agent_knowledge.search.lookup import lookup,parse
from agent_knowledge.search.brief import read
from agent_knowledge.search.pages import LIMIT, body_page, budget, evidence_page, projection


def selected(service,entry_id,revision,*,page=None):
    # Validate the current policy and head again, even after a successful search.
    view=read(service,entry_id,revision)
    meta=view['meta']
    if (not view['current_head'] or view['control']['lifecycle']!='active'
            or view['control'].get('disputes') or meta.get('dispute_refs')):
        return dict(state='review_required',reference_only=True)
    if page is not None and page[0] == "evidence":
        return evidence_page(view, page[1])
    full = projection(entry_id, revision, view.get("updated_at"), meta, view["body"])
    if page is None:
        return full
    if page[0] != "selected-page":
        raise KBError("invalid_page")
    return body_page(full, page[1])


def run(raw,selection=None,*,root,page=None):
    try:
        if selection is None:
            q=parse(raw)
        s=Service(Store(root, read_only=True))
        result=lookup(s,q) if selection is None else selected(s,*selection,page=page)
        data=canonical(result)+b'\n'
        if len(data)<=LIMIT:
            return data
        if selection and page is None and result.get("state") == "review":
            return canonical(dict(state="budget_blocked", evidence_count=result["evidence_count"],
                                  evidence_available=result["evidence_available"],
                                  evidence_pageable=result["evidence_pageable"], **budget(result))) + b"\n"
        return b'{"state":"budget_blocked"}\n'
    except KBError as e:
        if e.code in {"lock_access_denied", "lock_unavailable", "writer_busy",
                      "invalid_page", "conditions_too_large"}:
            return canonical(dict(state=e.code)) + b"\n"
        if e.code=='invalid_query':
            return b'{"state":"invalid_query"}\n'
    except (ValueError,TypeError,KeyError,RuntimeError,OSError,IndexError):
        pass
    return b'{"state":"unavailable"}\n'

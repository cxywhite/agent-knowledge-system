"""Bounded local request interface. The caller supplies the store, never the JSON."""
from agent_knowledge.storage.safeio import KBError,canonical
from agent_knowledge.records.service import Service
from agent_knowledge.storage.store import Store
from agent_knowledge.search.lookup import lookup,parse
from agent_knowledge.search.brief import read
from agent_knowledge.search.pages import LIMIT, body_page, budget, evidence_page, projection, size
from agent_knowledge.metrics.lookup_timing import checkpoint


def selected(service,entry_id,revision,*,page=None,bounded=False):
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
        if bounded and size(full) > LIMIT:
            info = budget(full)
            result = dict(state="budget_blocked", id=entry_id, revision=revision,
                          reference_only=True, local_only=True, total_chars=len(full["body"]),
                          evidence_count=full["evidence_count"], evidence_available=full["evidence_available"],
                          evidence_pageable=full["evidence_pageable"], **info)
            if info["mode"] == "selected-page":
                result["offset"] = 0
            for key, length in (("title", 200), ("summary", 300)):
                result[key] = meta[key][:length]
                result[key + "_truncated"] = len(meta[key]) > length
            return result
        return full
    if page[0] != "selected-page":
        raise KBError("invalid_page")
    return body_page(full, page[1])


def run(raw,selection=None,*,root,page=None,timings=None):
    try:
        if selection is None:
            q=parse(raw)
        checkpoint(timings, "query_parse")
        s=Service(Store(root, read_only=True))
        checkpoint(timings, "store_open")
        result=lookup(s,q,timings=timings) if selection is None else selected(s,*selection,page=page,bounded=True)
        data=canonical(result)+b'\n'
        if selection is None and len(data) > LIMIT:
            # Shorten display text only. Preserve order, IDs and review state for every hit.
            for width in (240, 120, 60):
                for hit in result["matches"]:
                    if len(hit["title"]) > width:
                        hit.update(title=hit["title"][:width], title_truncated=True)
                data = canonical(result) + b"\n"
                if len(data) <= LIMIT:
                    break
        checkpoint(timings, "response_encoding")
        if len(data)<=LIMIT:
            return data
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

"""Bounded lexical retrieval over an owner-supplied, currently authorized projection."""
from collections import defaultdict
from math import log1p
import json
from agent_knowledge.storage.safeio import KBError,canonical
from agent_knowledge.search.index import _normalize,_terms,_check_version,required_keys,query_segments
from agent_knowledge.structure.projection import routed_revision
from agent_knowledge.usage.contract import require
from agent_knowledge.metrics.lookup_timing import checkpoint

WEIGHT={'title':3.5,'aliases':2.8,'summary':1.8,'tags':2.2,'body':1.0}


def parse(raw):
    def unique(pairs):
        require(len(dict(pairs))==len(pairs),'invalid_query')
        return dict(pairs)
    require(type(raw) is bytes and 0<len(raw)<=2048,'invalid_query')
    try:
        obj=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique)
    except (ValueError,RecursionError):
        raise KBError('invalid_query') from None
    require(type(obj) is dict and {'q'}<=obj.keys()<={'q','hints','must'},'invalid_query')
    def text(s,n):
        require(type(s) is str and s.strip() and len(s)<=n and s.isprintable()
                and not any(0xd800<=ord(c)<=0xdfff for c in s) and _terms(s),'invalid_query')
        return s.strip()
    result={'q':text(obj['q'],240)}
    for field in ('hints','must'):
        values=obj.get(field,[])
        require(type(values) is list and len(values)<=4,'invalid_query')
        result[field]=list(dict.fromkeys(text(x,40) for x in values))
    required_keys([],set(),result['must'])
    return result


def tokens(s):
    # CJK single characters alone are noisy. Retain them only for single-character requests.
    terms=set(_terms(s))
    return {t for t in terms if t.startswith('a:') or len(t)>3} or terms


def experimental_rank(segments,allowed,request,limit=3):
    require(type(limit) is int and 1<=limit<=5,'invalid_limit')
    request=parse(canonical(request))
    q=request['q']
    hints=request['hints']
    main=tokens(q)
    alt=set().union(*(tokens(h) for h in hints))-main
    allowed=required_keys(segments,allowed,request['must'])
    if not allowed:
        return []
    # Rare-term evidence and length statistics are scoped to eligible revisions only.
    lengths={}
    postings=defaultdict(dict)
    exact=set()
    for segment in segments:
        _check_version(segment)
        docs=segment['documents']
        eligible={}
        names=set(segment['exact'].get(_normalize(q),()))
        for i,d in enumerate(docs):
            key=(d['id'],d['revision'])
            if key not in allowed or key in lengths:
                continue
            eligible[i]=key
            lengths[key]=max(1,sum(len(s['text']) for s in d['sections']))
            if i in names:
                exact.add(key)
        for term in sorted(main|alt):
            for i,j,tf in segment['postings'].get(term,()):
                if i in eligible:
                    key=eligible[i]
                    weight=WEIGHT[docs[i]['sections'][j]['field']]
                    postings[term][key]=max(postings[term].get(key,0),min(tf,5)*weight)
    if not lengths:
        return []
    mean=sum(lengths.values())/len(lengths)
    scores=[defaultdict(float),defaultdict(float)]
    evidence=defaultdict(set)
    for term,rows in postings.items():
        idf=log1p((len(lengths)-len(rows)+0.5)/(len(rows)+0.5))
        for key,tf in rows.items():
            evidence[key].add(term)
            scores[int(term in alt)][key]+=idf*2.2*tf/(tf+1.2*(.25+.75*lengths[key]/mean))
    # Weighted reciprocal rank fusion. Preserve exact hits and bound weak single-token noise.
    fused=defaultdict(float)
    for table,weight in zip(scores,(1,.9)):
        for pos,key in enumerate(sorted(table,key=lambda k:(-table[k],k))[:50],1):
            fused[key]+=weight/(10+pos)
    for key in exact:
        fused[key]+=2
    result=[]
    for key in sorted(fused,key=lambda k:(-fused[k],k)):
        matched=evidence[key]
        literal=len(matched & main)
        hint=len(matched & alt)
        if key in exact:
            reason='exact'
        elif not literal and not hint:
            continue
        elif literal and hint:
            reason='both'
        elif not literal:
            if hint<2 and not request['must']:
                continue
            reason='hints_only'
        elif literal>=2 or main<=matched or request['must'] or any(t.startswith('a:') for t in matched):
            reason='query'
        else:
            continue
        result.append(dict(id=key[0],revision=key[1],evidence=reason,query_terms=literal,hint_terms=hint))
        if len(result)==limit:
            break
    return result


def rank(segments,allowed,request,limit=3):
    """Keep the existing coverage ranking. Drop results supported only by stray CJK characters."""
    require(type(limit) is int and 1<=limit<=5,'invalid_limit')
    request=parse(canonical(request))
    q=request['q']
    main=tokens(q)
    alt=set().union(*(tokens(h) for h in request['hints']))-main
    allowed=required_keys(segments,allowed,request['must'])
    support=defaultdict(set)
    exact=set()
    for seg in segments:
        _check_version(seg)
        docs=seg['documents']
        for i in seg['exact'].get(_normalize(q),()):
            key=(docs[i]['id'],docs[i]['revision'])
            if key in allowed:
                exact.add(key)
        for term in main|alt:
            for i,_,_ in seg['postings'].get(term,()):
                key=(docs[i]['id'],docs[i]['revision'])
                if key in allowed:
                    support[key].add(term)
    eligible=set(exact)
    for key,terms in support.items():
        if (len(terms)>=2 or main<=terms or request['must'] or
                any(t.startswith('a:') for t in terms)):
            eligible.add(key)
    text=' '.join([q,*request['hints']])
    ranked=query_segments(segments,text,eligible,limit=limit)
    if exact and request['hints']:
        primary=query_segments(segments,q,exact,limit=limit)
        ranked=primary+[x for x in ranked if (x['id'],x['revision']) not in exact]
    out=[]
    for row in ranked[:limit]:
        key=(row['id'],row['revision'])
        literal=len(support[key]&main)
        extra=len(support[key]&alt)
        reason=('exact' if key in exact else 'both' if literal and extra
                else 'hints_only' if not literal else 'query')
        out.append(dict(id=key[0],revision=key[1],evidence=reason,
                        query_terms=literal,hint_terms=extra))
    return out


def search_scope(service, state, *, timings=None):
    """Build the same candidate scope for lookup and receipt checks under the caller's lock."""
    service._profile(state)
    require(not state["snapshot"]["incomplete"], "unavailable")
    allowed = {(eid, rev) for eid, heads in state["heads"].items() for rev in heads
               if not routed_revision(state, eid, rev) and service._visible(state, state["entries"][(eid, rev)])}
    checkpoint(timings, "authorization")
    segments = [service._segment(s["ref"]) for s in state["segments"]]
    checkpoint(timings, "index_read")
    return segments, allowed


def lookup(service,request,limit=3,*,experimental=False,timings=None):
    request=parse(canonical(request))
    checkpoint(timings, "request_check")
    with service.store.locked():
        checkpoint(timings, "lock_acquire")
        state=service._state()
        checkpoint(timings, "snapshot_validation")
        segments,allowed=search_scope(service,state,timings=timings)
        hits=(experimental_rank if experimental else rank)(segments,allowed,request,limit)
        checkpoint(timings, "ranking")
        for item in hits:
            entry=state['entries'][(item['id'],item['revision'])]
            control=service._overlay(state,entry)
            meta=entry['meta']
            item.update(title=meta['title'],lifecycle=control['lifecycle'],
                        kind=meta.get('kind'),verification=meta.get('verification'),
                        disputed=bool(control.get('disputes') or meta.get('dispute_refs')),
                        has_conditions=bool(meta.get('preconditions') or meta.get('excluded_conditions')))
        complete=state['index_content_generation']==state['content_generation']
        result=dict(state='incomplete' if not complete else 'review' if hits else 'no_candidate',
                    reference_only=True,filtered=bool(request['must']),matches=hits)
        checkpoint(timings, "candidate_projection")
    checkpoint(timings, "lock_release")
    return result

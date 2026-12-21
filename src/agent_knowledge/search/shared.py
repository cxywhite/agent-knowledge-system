"""Only owner-approved excerpts participate in matching and output."""
from agent_knowledge.search.lookup import parse,rank
from agent_knowledge.storage.safeio import canonical,read_bytes,digest,KBError
from agent_knowledge.search.index import build_segment
from agent_knowledge.usage.contract import require

def lookup_shared(raw, *, folder, pins, sections, aliases):
    """Trust comes from the local integration. Only raw is request data."""
    req=parse(raw)
    require(1<=len(pins)<=64 and sections.keys()==aliases.keys()==pins.keys(),'invalid_manifest')

    def reviewed(label):
        data=read_bytes(folder,label+'.md',16384)
        if digest(data)!=pins[label]:
            raise RuntimeError('document_changed')
        lines=data.decode('utf-8').splitlines()
        return lines[0].lstrip('# '),[lines[i-1] for i in sections[label]]


    def corpus():
        entries=[]
        for label,revision in pins.items():
            title,lines=reviewed(label)
            entries.append(dict(id=label,revision=revision,
                                meta=dict(title=title,aliases=aliases[label]),body='\n'.join(lines)))
        return build_segment(entries)


    hits=rank([corpus()],set(pins.items()),req,limit=2)
    if not hits:
        return dict(state='no_candidate',reference_only=True)
    top=hits[0]
    if (top['evidence']!='exact' and (not top['query_terms'] or
            top['query_terms']+top['hint_terms']<2 or (len(hits)>1 and
            hits[1]['query_terms']>=top['query_terms'] and hits[1]['hint_terms']>=top['hint_terms']))):
        return dict(state='clarify',reference_only=True)
    label=top['id']
    require(pins[label]==top['revision'],'unavailable')
    _,paragraphs=reviewed(label)
    result=dict(state='review',reference_only=True,publication='proposed',source=label,
                revision=top['revision'],evidence=top['evidence'],
                paragraphs=paragraphs)
    require(len(canonical(result))<=2048,'budget_blocked')
    return result

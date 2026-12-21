"""Small local reference views. Never use as a workset, receipt or grant."""
import re

from agent_knowledge.records.maintenance import Maintenance
from agent_knowledge.records.model import valid_id, request_id
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import require


def _control(value):
    return {k: v for k, v in value.items() if k != 'checkpoint'}


def _reference(request, full, view, known):
    # Include the entire authorized response, even data omitted from this view.
    tag = digest(canonical(['brief/1', request, full, view]))[:32]
    if known is not None and tag == known:
        return {'unchanged': True, 'reference_only': True}
    return dict(view, tag=tag, reference_only=True)


def find(service, query, *, limit=5, project=None, only_project=False, known=None, required=()):
    require(type(limit) is int and 1 <= limit <= 49, 'invalid_limit')
    require(not only_project or bool(project), 'project_required')
    with service.store.locked():
        require(not service.store.snapshot()['incomplete'], 'unavailable')
        raw = service.search(query, limit + 1, project, only_project, required=required)
    hits = []
    for row in raw['matches'][:limit]:
        hit = {k: row[k] for k in ('id', 'revision', 'title', 'preconditions', 'match_status')}
        hit['control'] = _control(row['control'])
        if row['snippet'] != row['title']:
            hit['snippet'] = row['snippet']
        hits.append(hit)
    view = {k: raw[k] for k in ('effective_scope', 'coverage_status', 'sync_state')}
    view.update(matches=hits, more=len(raw['matches']) > limit,
                match_status=('found' if any(r['match_status'] == 'found' for r in hits)
                              else 'weak_match' if hits else 'no_match'))
    request = ['find', query, limit, project, only_project]
    if required:
        request.append(list(required))
        view['required_count'] = len(required)
    return _reference(request, raw, view, known)


def read(service, entry_id, revision, *, known=None):
    valid_id(entry_id)
    require(isinstance(revision, str) and re.fullmatch('[0-9a-f]{64}', revision), 'invalid_revision')
    with service.store.locked():
        raw = service.read(entry_id, revision)
        state = service._state()
        require(not state['snapshot']['incomplete'] and
                raw['generation'] == state['snapshot']['generation'], 'unavailable')
        entry, = raw['entries']
        require((entry['id'], entry['revision']) == (entry_id, revision), 'unavailable')
        current = revision in state['heads'].get(entry_id, ()) and 'routing' not in entry
    meta = entry['meta']
    require(not meta.get('required_extensions'), 'unsupported_extension_use')
    # Preserve the full text, evidence and all semantic conditions. Only known
    # discovery fields and duplicate provenance plumbing move to the full view.
    skip = {'tags', 'aliases', 'question_aliases', 'extensions'}
    brief = {k: v for k, v in meta.items() if k not in skip}
    extra = {k: v for k, v in meta.get('extensions', {}).items()
             if k not in {'source_bindings', 'source_body_sha256'}}
    if extra:
        brief['extensions'] = extra
    view = {'id': entry_id, 'revision': revision, 'current_head': current, 'body': entry['body'],
            'scope': entry['scope'], 'meta': brief, 'control': _control(entry['control'])}
    if 'routing' in entry:
        view['routing'] = entry['routing']
    if 'audit' in entry:
        view['updated_at'] = entry['audit']['updated_at']
    return _reference(['read', entry_id, revision], raw, view, known)


def queue_view(status, job_id=None):
    if job_id is not None:
        request_id(job_id)
    counts = {k: n for k, n in status['counts'].items() if n}
    view = {'counts': counts, 'paused': status['paused'], 'budget': status['budget'],
            'remaining_slots': max(0, status['limits']['max_queue'] - len(status['jobs'])),
            'new_action_authorized': False}
    if status['pause_reason']:
        view['pause_reason'] = status['pause_reason']
    if job_id is not None:
        jobs = [job for job in status['jobs'] if job['job_id'] == job_id]
        require(len(jobs) == 1, 'unavailable')
    else:
        priority = ['execution_unknown', 'paused_auth', 'failed', 'retry_wait',
                    'in_progress', 'waiting_model', 'queued']
        jobs = sorted((j for j in status['jobs'] if j['state'] != 'succeeded'),
                      key=lambda j: priority.index(j['state']))
    view['jobs'] = [{k: j[k] for k in ('job_id', 'state', 'kind', 'attempts', 'last_error',
                                      'due_at', 'claim_until') if j[k] is not None} for j in jobs[:8]]
    view['omitted'] = len(jobs) - len(view['jobs'])
    return view


def health_view(status):
    # The registered adapter delivers a single checked scope and both ledgers.
    obs, maint = status['observer'], status['maintenance']
    view = {'registration': status['registration'], 'new_action_authorized': False,
            'tasks': obs['tasks'], 'scopes': [{k: v for k, v in row.items() if k != 'scope_id'}
                                              for row in maint['scopes']]}
    for key in ('health_state', 'mode', 'blockers', 'budget'):
        view[key] = maint[key]
    for key, source in [('observer', obs), ('maintenance', maint)]:
        cap = source['capacity']
        view[key] = {'capacity': cap['state'], 'available_after_reserve': cap['available_after_reserve'],
                     'pending_calls': cap['pending_calls']}
        if source['recovery']['total']:
            view[key]['recovery'] = source['recovery']
    return view


def response(service, args):
    """Budget includes the complete JSON envelope and final newline."""
    require(type(args.bytes) is int and 256 <= args.bytes <= 65536, 'invalid_budget')
    known = getattr(args, 'if_known', None)
    require(known is None or re.fullmatch('[0-9a-f]{32}', known), 'invalid_tag')
    if args.command == 'find':
        result = find(service, args.query, limit=args.limit, project=args.project,
                      only_project=args.only_project, known=known, required=getattr(args, 'require', ()))
    elif args.command == 'read':
        result = read(service, args.id, args.revision, known=known)
    elif args.command == 'queue':
        result = queue_view(Maintenance(service).status(), args.job)
    else:
        raise KBError('invalid_arguments')
    wire = canonical({'ok': True, 'result': result}) + b'\n'
    if len(wire) > args.bytes:
        return canonical({'ok': False, 'error': 'budget_blocked', 'required_bytes': len(wire),
                          'full_view_required': len(wire) > 65536}) + b'\n'
    return wire

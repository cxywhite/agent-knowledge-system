"""Operation-level accounting. Never partition by untrusted Agent output."""
from collections import defaultdict
from hashlib import sha256
import json


def require(ok,code):
    if not ok:
        raise RuntimeError(code)


FIELDS = ('input','cache_read','cache_write','output','total')


def fingerprint(*parts):
    return sha256(json.dumps(parts, separators=(',',':'),sort_keys=True).encode()).hexdigest()


def validate(row):
    data = row['usage']
    require(all(data[k] is None or type(data[k]) is int and data[k]>=0 for k in FIELDS),'bad_bucket')
    if all(data[k] is not None for k in FIELDS):
        require(sum(data[k] for k in FIELDS[:-1])==data['total'],'bad_total')
    require(row['accepted'] is False or row['accepted'] is True and row['completed'],'invalid_acceptance')


def summary(rows):
    tasks = defaultdict(list)
    for row in rows:
        tasks[row['task']].append(row)
    effective = sum(items[-1]['accepted'] and all(r['terminal'] for r in items)
                    for items in tasks.values())
    require(len({r['op'] for r in rows})==len(rows),'duplicate_operation')
    for row in rows:
        validate(row)
    usage = {}
    for k in FIELDS:
        values = [r['usage'][k] for r in rows]
        usage[k] = sum(values) if rows and None not in values else None
    known = sum(r['usage']['total'] if r['usage']['total'] is not None
                else r.get('partial',0) for r in rows)
    missing = sum(r['usage']['total'] is None for r in rows)
    prompt = None
    if all(usage[k] is not None for k in FIELDS[:3]):
        prompt = sum(usage[k] for k in FIELDS[:3])
    result=dict(operations=len(rows),tasks=len(tasks),effective=effective,
                pending=sum(not r['terminal'] for r in rows),missing=missing,known_total=known,
                success_pct=round(100*effective/len(tasks),2) if tasks else None,
                read_pct=round(100*usage['cache_read']/prompt,2) if prompt else None,
                per_effective=round(known/effective,2) if effective and not missing
                and all(r['terminal'] for r in rows) else None,**usage)
    if any('reviewed' in r for r in rows):
        result['unreviewed']=sum(not items[-1].get('reviewed',False) for items in tasks.values())
        if result['unreviewed']:
            result.update(per_effective=None,success_pct=None)
    return result


def group(rows, field):
    buckets=defaultdict(list)
    for r in rows:
        buckets[r[field]].append(r)
    result={}
    membership=defaultdict(set)
    for r in rows:
        membership[r['task']].add(r[field])
    for key, subset in buckets.items():
        values=summary(subset)
        # If a task crosses models, dates or other buckets, show only the slice cost.
        included={r['task'] for r in subset}
        if any(len(membership[t])>1 for t in included):
            values.update(effective=None,success_pct=None,per_effective=None)
        result[key]=values
    return result


def report(rows):
    summary(rows)
    result={}
    for cohort in sorted({r['cohort'] for r in rows} | {'business'}):
        part=[r for r in rows if r['cohort']==cohort]
        require(not set(x['task'] for x in part).intersection(
            x['task'] for x in rows if x['cohort']!=cohort),'mixed_task')
        result[cohort]=dict(all=summary(part),models=group(part,'model'),days=group(part,'day'),
                            categories=group(part,'category'))
    return result

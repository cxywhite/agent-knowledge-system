"""One-hop discovery from an authorized snapshot. No graph state survives the call."""
from contextlib import closing
import re
import sqlite3

from agent_knowledge.records.model import valid_id
from agent_knowledge.search.pages import LIMIT, evidence_rows, size
from agent_knowledge.storage.safeio import canonical, digest
from agent_knowledge.usage.contract import require


def _eligible(service, state, entry):
    if not service._visible(state, entry):
        return False
    control = service._overlay(state, entry)
    meta = entry["meta"]
    return (control["lifecycle"] == "active" and not control.get("disputes")
            and not meta.get("dispute_refs") and not meta.get("required_extensions")
            and entry["id"] not in state["routes"]
            and state["heads"].get(entry["id"]) == {entry["revision"]})


def _materialize(db, entries):
    db.executescript("""
        PRAGMA temp_store=MEMORY;
        CREATE TABLE edge(src TEXT, dst TEXT, kind TEXT, PRIMARY KEY(src,dst,kind));
        CREATE INDEX incoming ON edge(dst,src);
        CREATE TABLE citation(node TEXT, ref TEXT, PRIMARY KEY(node,ref));
        CREATE INDEX same_ref ON citation(ref,node);
    """)
    for node, entry in entries.items():
        meta = entry["meta"]
        for field, kind in (("related_ids", "related"), ("replacement_ids", "replacement_hint")):
            db.executemany("INSERT OR IGNORE INTO edge VALUES(?,?,?)",
                           ((node, other, kind) for other in meta.get(field, ())
                            if other != node and other in entries))
        # Same collection alone does not imply the same evidence. Require the
        # exact visible reference, including its summary and optional checksum.
        db.executemany("INSERT OR IGNORE INTO citation VALUES(?,?)",
                       ((node, digest(canonical(item))) for item in evidence_rows(meta)))


def neighbors(service, entry_id, revision, *, limit=5):
    valid_id(entry_id)
    require(isinstance(revision, str) and re.fullmatch("[0-9a-f]{64}", revision),
            "invalid_revision")
    require(type(limit) is int and 1 <= limit <= 16, "invalid_limit")
    with service.store.locked(), closing(sqlite3.connect(":memory:")) as db:
        state = service._state()
        require(not state["snapshot"]["incomplete"], "unavailable")
        service._profile(state)
        seed = state["entries"].get((entry_id, revision))
        require(seed is not None and _eligible(service, state, seed), "unavailable")
        entries = {}
        for node, heads in state["heads"].items():
            if len(heads) != 1:
                continue
            entry = state["entries"][node, next(iter(heads))]
            if entry["scope"] == seed["scope"] and _eligible(service, state, entry):
                entries[node] = entry
        _materialize(db, entries)
        rows = db.execute("""
            WITH paths(other,reason,priority) AS (
              SELECT dst,'out:'||kind,0 FROM edge WHERE src=:seed
              UNION ALL SELECT src,'in:'||kind,0 FROM edge WHERE dst=:seed
              UNION ALL SELECT b.node,'same_evidence',1 FROM citation a
                JOIN citation b ON a.ref=b.ref WHERE a.node=:seed AND b.node<>:seed
            )
            SELECT other,group_concat(DISTINCT reason) FROM paths
            GROUP BY other ORDER BY min(priority),other LIMIT :cap
        """, {"seed": entry_id, "cap": limit + 1})
        result = dict(state="review", local_only=True, reference_only=True,
                      neighbors=[], more=False)
        for node, reasons in rows:
            if len(result["neighbors"]) == limit:
                result["more"] = True
                break
            result["neighbors"].append(dict(id=node, revision=entries[node]["revision"],
                                            via=sorted(reasons.split(","))))
            if size(result) > LIMIT:
                result["neighbors"].pop()
                result["more"] = True
                break
        return result

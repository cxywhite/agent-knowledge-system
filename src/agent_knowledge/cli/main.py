"""Versioned local CLI. Knowledge is data; no network or shell dispatch."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


from agent_knowledge.storage.safeio import KBError, canonical, check_local
from agent_knowledge.storage.store import DEFAULT_BYTE_LIMIT, DEFAULT_FILE_LIMIT, MAX_BATCH, Store
from agent_knowledge.records.service import Service


def load_input(path=None):
    if path:
        file = check_local(Path(path))
        if file.stat().st_size > 2 * 1024 * 1024:
            raise KBError("size_limit")
        data = file.read_bytes()
    else:
        data = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise KBError("size_limit")
    try:
        return json.loads(data.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        raise KBError("invalid_json") from None


def parser():
    cli = argparse.ArgumentParser(description="Local append-only personal knowledge")
    cli.add_argument("--root", type=Path, help="Explicit initialized local knowledge directory")
    commands = cli.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init"); init.add_argument("--project", default="demo")
    init.add_argument("--byte-limit", type=int, default=DEFAULT_BYTE_LIMIT)
    init.add_argument("--file-limit", type=int, default=DEFAULT_FILE_LIMIT)
    commands.add_parser("capabilities")
    commands.add_parser("lookup", help="Read one bounded search request from stdin")
    selected = commands.add_parser("selected", help="Read a current undisputed revision")
    selected.add_argument("id")
    selected.add_argument("revision")
    for name, cursor in (("selected-page", "offset"), ("evidence", "page")):
        page = commands.add_parser(name)
        page.add_argument("id")
        page.add_argument("revision")
        page.add_argument(cursor, type=int)
    commands.add_parser("diagnose", help="Check the existing store and lock without writing")
    commands.add_parser("reader-health", help="Query-free reader capability preflight")
    verify = commands.add_parser("verify-import", help="Owner receipt readback; bounded JSON on stdin")
    verify.add_argument("--probe", action="store_true", help="Check target ranks on one verified generation")
    commands.add_parser("edit-prepare", help="Owner-only complete editing document; paged JSON on stdin")
    batch = commands.add_parser("import-jsonl", help="Preview one local batch unless --apply is given")
    batch.add_argument("--input", type=Path)
    batch.add_argument("--change-id", required=True)
    batch.add_argument("--candidate-revision", default="1")
    batch.add_argument("--reviewed", help="Require the SHA-256 from the matching preview on --apply")
    batch.add_argument("--apply", action="store_true")
    commands.add_parser("metadata-capabilities")
    commands.add_parser("serve-stdio", help="Reuse one local process over bounded JSON lines")
    status = commands.add_parser("status")
    status.add_argument("--change-id"); status.add_argument("--candidate-revision", default="1")
    status.add_argument("--operation", default="submit", choices=["submit", "revise", "migrate", "feedback"])
    for command in ("submit", "revise", "feedback", "assess"):
        record = commands.add_parser(command)
        record.add_argument("--input", type=Path, help="JSON file, or UTF-8 JSON on stdin")
        if command == "revise":
            record.add_argument("--edit", action="store_true", help="Preview a generation-pinned owner edit")
            record.add_argument("--reviewed", help="Require the matching owner edit preview digest")
            record.add_argument("--apply", action="store_true")
    search = commands.add_parser("search"); search.add_argument("query")
    search.add_argument("--limit", type=int, default=5); search.add_argument("--project")
    search.add_argument("--only-project", action="store_true")
    read = commands.add_parser("read"); read.add_argument("id")
    read.add_argument("--revision"); read.add_argument("--generation")
    describe = commands.add_parser("describe"); describe.add_argument("id")
    describe.add_argument("--revision"); describe.add_argument("--generation")
    commands.add_parser("index")
    commands.add_parser("relation-propose").add_argument("--input", type=Path)
    commands.add_parser("relation-status").add_argument("proposal_id")
    apply = commands.add_parser("relation-apply")
    apply.add_argument("proposal_id"); apply.add_argument("review_id")
    commands.add_parser("duplicates").add_argument("--limit", type=int, default=20)
    commands.add_parser("maintenance-enqueue").add_argument("job_id")
    commands.add_parser("maintenance-status")
    commands.add_parser("maintenance-tick").add_argument("--max-jobs", type=int, default=1)
    backup = commands.add_parser("backup")
    backup.add_argument("target", type=Path); backup.add_argument("--backup-id", required=True)
    backup_status = commands.add_parser("backup-status")
    backup_status.add_argument("--backup-id"); backup_status.add_argument("--verify", action="store_true")
    migrate = commands.add_parser("migrate-v2")
    migrate.add_argument("source", type=Path); migrate.add_argument("--namespace", required=True)
    migrate.add_argument("--project", required=True); migrate.add_argument("--change-id", required=True)
    migrate.add_argument("--preview", action="store_true", help="Validate the full migration without writing")
    migrate.add_argument("--reviewed", help="Bind a commit to the converted request digest from --preview")
    for command in ("export-tree", "export-recovery"):
        commands.add_parser(command).add_argument("target", type=Path)
    commands.add_parser("verify-recovery").add_argument("package", type=Path)
    commands.add_parser("verify-restored").add_argument("target", type=Path)
    restore = commands.add_parser("restore-recovery")
    restore.add_argument("package", type=Path); restore.add_argument("target", type=Path)
    commands.add_parser("simulate").add_argument("target", type=Path)
    return cli


def dispatch(args):
    if args.command == "metadata-capabilities":
        from agent_knowledge.records.metadata_extensions import ExtensionRegistry
        return {"audit_schema": "knowledge-revision-description/1", "actor_claim_fields": ["client", "model"],
                "actor_claim_authority": "none", "extensions": ExtensionRegistry().describe()}
    if args.command == "capabilities":
        return {"contract_version": 1, "schema_version": 3, "mode": "single-owner-local",
                "network": False, "gpu": False, "model_calls": False, "automatic_session_hook": False,
                "authentication": "current OS owner; no remote or multi-user adapter",
                "capture": "explicit JSON requests only", "storage": "immutable-files",
                "search": "Chinese/English inverted index", "stream_resume": False,
                "sharing": "offline-simulation-only", "recovery": "new-location-quarantine", "persistent_transport": "stdio",
                "recovery_verification": {"package": "verify-recovery", "restored_target": "verify-restored",
                                          "mode": "read-only", "activates": False},
                "relations": "reviewed-split-merge", "review_adapter": "trusted-in-process-only",
                "maintenance": "explicit-bounded-local-index-tick", "backup_receipts": "same-host-copy",
                "owner_edit": "paged-preparation-and-reviewed-generation-pinned-revision",
                "migration": {"max_batch": MAX_BATCH, "preview": "read-only", "review_binding": "converted-request-digest",
                              "entry": "migrate-v2", "default": "commit", "capacity": "checked_on_commit"},
                "shared_backend": "offline-guard-model-only"}
    if args.command in {"verify-recovery", "verify-restored", "restore-recovery", "simulate"}:
        if args.command == "simulate":
            from agent_knowledge.sync.simulation import run_demo
            return run_demo(args.target)
        from agent_knowledge.storage.portable import verify_recovery, verify_restored, restore_recovery
        if args.command == "verify-restored":
            return verify_restored(args.target)
        return verify_recovery(args.package) if args.command == "verify-recovery" else restore_recovery(args.package, args.target)
    if args.root is None:
        raise KBError("explicit_root_required")
    if args.command == "init":
        store = Store.create(args.root, project=args.project, byte_limit=args.byte_limit, file_limit=args.file_limit)
        return {"state": "initialized", "storage_id": store.identity["storage_id"], "network_enabled": False}
    if args.command == "reader-health":
        from agent_knowledge.search.health import reader_health
        return reader_health(args.root.absolute())
    read_only = (args.command in {"verify-import", "status", "edit-prepare"}
                 or (args.command == "migrate-v2" and getattr(args, "preview", False))
                 or (args.command == "import-jsonl" and not args.apply)
                 or (args.command == "revise" and getattr(args, "edit", False) and not args.apply))
    service = Service(Store(args.root, read_only=read_only))
    if args.command == "edit-prepare":
        from agent_knowledge.records.edit import prepare, read_request
        return prepare(service, read_request(sys.stdin.buffer))
    if args.command == "verify-import":
        from agent_knowledge.records.receipt_verify import probe_import, read_request, verify_import
        return (probe_import if args.probe else verify_import)(service, read_request(sys.stdin.buffer))
    if args.command == "diagnose":
        info = service.status()
        return dict(lock="acquired", mode="read_write", incomplete=info["incomplete_artifacts"],
                    indexed=bool(info["searchable_generation"]))
    if args.command == "import-jsonl":
        from agent_knowledge.records.batch import import_batch
        return import_batch(service, args, sys.stdin.buffer)
    if args.command == "serve-stdio":
        return serve_stdio(service)
    if args.command == "status":
        return service.status(args.change_id, args.candidate_revision, args.operation)
    if args.command in {"submit", "revise"}:
        if args.command == "revise" and getattr(args, "edit", False):
            # Use the same bounded, duplicate-key rejecting parser as the fixed owner.
            from agent_knowledge.cli.daily import _submit
            if args.input is not None or (args.reviewed is not None and not args.apply):
                raise KBError("invalid_arguments")
            return _submit(args.root, "revise", owner_edit=True, preview=not args.apply, reviewed=args.reviewed)
        if args.command == "revise" and (getattr(args, "reviewed", None) is not None or getattr(args, "apply", False)):
            raise KBError("invalid_arguments")
        data = load_input(args.input)
        if not isinstance(data, dict):
            raise KBError("invalid_request")
        data["operation"] = args.command
        if args.command == "submit":
            return service.submit_batch([data], with_budget=True)
        return service.submit(data)
    if args.command == "search":
        if args.only_project and not args.project:
            raise KBError("project_required")
        return service.search(args.query, args.limit, args.project, args.only_project)
    if args.command == "read":
        return service.read(args.id, args.revision, args.generation)
    if args.command == "describe":
        return service.describe(args.id, args.revision, args.generation)
    if args.command == "index":
        return service.reindex()
    if args.command in {"relation-propose", "relation-status", "relation-apply", "duplicates"}:
        from agent_knowledge.records.relations import Relations
        relations = Relations(service)
        if args.command == "relation-propose":
            return relations.propose(**load_input(args.input))
        if args.command == "relation-status":
            return relations.status(args.proposal_id)
        if args.command == "relation-apply":
            return relations.apply(args.proposal_id, args.review_id)
        return relations.duplicates(args.limit)
    if args.command in {"maintenance-enqueue", "maintenance-status", "maintenance-tick"}:
        from agent_knowledge.records.maintenance import Maintenance
        queue = Maintenance(service)
        if args.command == "maintenance-enqueue":
            return queue.enqueue(args.job_id)
        return queue.tick(args.max_jobs) if args.command == "maintenance-tick" else queue.status()
    if args.command in {"backup", "backup-status"}:
        from agent_knowledge.storage.recovery_receipts import RecoveryReceipts
        receipts = RecoveryReceipts(service)
        return (receipts.create(args.backup_id, args.target) if args.command == "backup"
                else receipts.status(args.backup_id, args.verify))
    if args.command == "feedback":
        return service.feedback(**load_input(args.input))
    if args.command == "assess":
        return service.assess(**load_input(args.input))
    if args.command == "migrate-v2":
        if args.preview and args.reviewed is not None:
            raise KBError("invalid_arguments")
        from agent_knowledge.storage.portable import migrate_v2
        migrated = migrate_v2(args.source, args.namespace)
        requests = []
        for entry in migrated["entries"]:
            meta = dict(entry["meta"])
            if "legacy" in entry:
                meta["legacy"] = entry["legacy"]
            requests.append({"operation": "migrate", "change_id": args.change_id,
                             "candidate_revision": "1", "project": args.project,
                             "id": entry["id"], "body": entry["body"], "meta": meta})
        if not requests:
            return {"state": "empty_source", "source_digest": migrated["source_digest"]}
        result = service.submit_batch(requests, owner_migration=True, preview=args.preview, reviewed=args.reviewed)
        result["source_digest"] = migrated["source_digest"]
        result["mapping"] = migrated["mapping"]
        return result
    if args.command == "export-tree":
        from agent_knowledge.storage.portable import export_tree
        return export_tree(service.authorized_entries(), args.target)
    if args.command == "export-recovery":
        # Owner-only CLI exports the whole local store. Remote adapters must not
        # expose this operation to a merely project-scoped identity.
        from agent_knowledge.storage.portable import export_recovery
        return export_recovery(args.root, args.target, context=service.context)
    raise KBError("unsupported_operation")


def serve_stdio(service):
    """Local owner process; no listener, caller selector or trust-changing API."""
    from agent_knowledge.records.relations import Relations
    from agent_knowledge.records.maintenance import Maintenance
    from agent_knowledge.storage.recovery_receipts import RecoveryReceipts
    relations, queue = Relations(service), Maintenance(service)
    methods = {name: getattr(service, name) for name in
               ("search", "read", "describe", "assess", "feedback", "status", "reindex")}
    methods.update(relation_propose=relations.propose, relation_status=relations.status,
                   relation_apply=relations.apply, duplicate_candidates=relations.duplicates,
                   maintenance_enqueue=queue.enqueue, maintenance_status=queue.status,
                   maintenance_tick=queue.tick, backup_status=RecoveryReceipts(service).status)
    while True:
        line = sys.stdin.buffer.readline(2 * 1024 * 1024 + 1)
        if not line:
            return None
        try:
            if len(line) > 2 * 1024 * 1024 or not line.endswith(b"\n"):
                raise KBError("invalid_frame")
            message = json.loads(line.decode("utf-8"))
            if not isinstance(message, dict) or set(message) - {"contract_version", "method", "params"}:
                raise KBError("invalid_request")
            if message.get("contract_version") != 1:
                raise KBError("unsupported_capability")
            method, params = message.get("method"), message.get("params", {})
            if not isinstance(params, dict):
                raise KBError("invalid_request")
            if method in {"submit", "revise"}:
                params["operation"] = method
                result = service.submit(params)
            elif method in methods:
                result = methods[method](**params)
            else:
                raise KBError("unsupported_operation")
            response = {"ok": True, "result": result}
        except KBError as error:
            response = {"ok": False, "error": error.code, "detail": error.detail}
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            response = {"ok": False, "error": "invalid_request_or_io_failure"}
        sys.stdout.buffer.write(canonical(response) + b"\n")
        sys.stdout.buffer.flush()
        if response.get("error") == "invalid_frame":
            return None


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command in {"lookup", "selected", "selected-page", "evidence"}:
            from agent_knowledge.search.agent import run
            if args.root is None:
                raise KBError("explicit_root_required")
            if args.command == "lookup":
                data = run(sys.stdin.buffer.read(2049), root=args.root)
            else:
                page = None
                if args.command == "selected-page":
                    page = ("selected-page", args.offset)
                elif args.command == "evidence":
                    page = ("evidence", args.page)
                data = run(b"", (args.id, args.revision), root=args.root, page=page)
            sys.stdout.buffer.write(data)
            return 0 if json.loads(data)["state"] in {"review", "no_candidate"} else 2
        result = dispatch(args)
        if args.command != "serve-stdio":
            sys.stdout.buffer.write(canonical({"ok": True, "result": result}) + b"\n")
        return 0
    except KBError as error:
        sys.stdout.buffer.write(canonical({"ok": False, "error": error.code, "detail": error.detail}) + b"\n")
        return 2
    except OSError:
        sys.stdout.buffer.write(canonical({"ok": False, "error": "storage_unavailable"}) + b"\n")
        return 2
    except (ValueError, TypeError, KeyError, RecursionError):
        # Payloads and real paths never enter an exception response.
        sys.stdout.buffer.write(canonical({"ok": False, "error": "invalid_request_or_io_failure"}) + b"\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())

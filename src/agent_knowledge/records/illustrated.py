"""Owner-only navigation of an illustrated document. No file or network access.

The host retains the original bytes and the private manifest. Only the rows
are discovery candidates. Topic, scope and every node's reviewed fields must
already have been independently approved for that audience.
"""
from collections import deque
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter

from agent_knowledge.records import references
from agent_knowledge.storage.safeio import KBError, canonical, digest
from agent_knowledge.usage.contract import require


_KINDS = ("section", "text", "figure", "table", "conclusion")
_LOCAL = {"key", "kind", "parent", "page", "region", "printed_page", "caption", "depends_on"}


def _node(item, page_count):
    require(type(item) is dict and {"key", "kind", "reviewed"} <= item.keys() <= _LOCAL | {"reviewed"},
            "invalid_node")
    key, kind = item["key"], item["kind"]
    require(type(key) is str and key.isascii() and type(kind) is str and kind in _KINDS, "invalid_node")
    if "parent" in item:
        require(type(item["parent"]) is str, "invalid_parent")
    deps = item.get("depends_on", [])
    require(type(deps) is list and len(deps) <= 100 and all(type(k) is str for k in deps)
            and len(set(deps)) == len(deps) and (kind != "conclusion" or deps), "invalid_dependency")

    visual = kind in ("figure", "table")
    if visual or kind == "text" or item.keys() & {"page", "region", "printed_page"}:
        page = item.get("page")
        require(type(page) is int and 1 <= page <= page_count, "invalid_page")
    if visual or "region" in item:
        box = item.get("region")
        require(type(box) in (list, tuple) and len(box) == 4
                and all(type(v) in (int, float) for v in box)
                and 0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1, "invalid_region")
    require(visual or "caption" not in item, "invalid_caption")
    require(kind != "figure" or "caption" in item, "invalid_caption")
    for field, limit in (("caption", 4000), ("printed_page", 64)):
        if field in item:
            value = item[field]
            require(type(value) is str and 0 < len(value) <= limit and value.strip()
                    and all(line.isprintable() for line in value.split("\n")), "invalid_" + field)

    node = {k: item[k] for k in item.keys() & _LOCAL}
    node["depends_on"] = deps.copy()
    if "region" in node:
        node["region"] = list(node["region"])
    return node


def _check_links(nodes):
    graph = TopologicalSorter()
    for key, node in nodes.items():
        parent = node.get("parent")
        if parent is not None:
            require(parent in nodes and nodes[parent]["kind"] == "section", "invalid_parent")
            graph.add(key, parent)
        deps = node["depends_on"]
        require(all(k in nodes and nodes[k]["kind"] != "section" for k in deps), "invalid_dependency")
        graph.add(key, *deps)
    try:
        graph.prepare()
    except CycleError:
        raise KBError("cyclic_reference") from None


def _directory(document, source, edition):
    # A short UTF-8 line per card lets references.read_page enforce the same
    # policy and revision checks for binary originals. Line 1 pins all locators.
    header = digest(canonical([source, edition, document]))
    return "\n".join([header, *sorted(document["nodes"])]).encode()


def prepare(raw, *, source, edition, topic, scope, page_count, nodes, media_type="application/pdf",
            page_layout=None):
    """Return reference rows and a local manifest for references.bind.

    Use a fresh edition UUID for each revision. Keys are stable within a source.
    The document is the implicit root. A parent names a section and depends_on
    names required evidence keys. Figures require a caption. Figures and tables
    require a 1-based page and normalized [left, top, right, bottom] box in
    displayed page coordinates. A text node without a box denotes a full page.
    Optional page_layout gives (display width, display height, clockwise
    rotation in degrees) per page in PDF points or image pixels. Crop boxes
    always use the displayed orientation. Only the private binding stores this.
    The host verifies the page count and type. The original checksum lives at
    manifest["document"]["sha256"]. The outer checksum covers the directory.
    """
    require(type(raw) is bytes and raw and type(page_count) is int and page_count > 0
            and type(nodes) is list and 1 <= len(nodes) <= 100, "invalid_document")
    require(all(type(v) is str and v.isascii() for v in (source, edition, media_type)),
            "invalid_document")
    require(media_type == "application/pdf"
            or (media_type in ("image/png", "image/jpeg") and page_count == 1), "invalid_document")
    local, sections = {}, []
    for item in nodes:
        node = _node(item, page_count)
        key, reviewed = node["key"], item["reviewed"]
        require(key not in local, "duplicate_card")
        require(type(reviewed) is dict and {"title", "summary"} <= reviewed.keys()
                <= {"title", "summary", "tags", "aliases"}, "invalid_review")
        local[key] = node
        sections.append(dict(key=key, title=reviewed["title"], summary=reviewed["summary"],
                             aliases=reviewed.get("aliases", []), tags=reviewed.get("tags", [])))
    _check_links(local)
    document = dict(sha256=digest(raw), media_type=media_type, page_count=page_count, nodes=local)
    if page_layout is not None:
        require(type(page_layout) is list and len(page_layout) == page_count, "invalid_layout")
        for spec in page_layout:
            require(type(spec) in (tuple, list) and len(spec) == 3
                    and all(type(n) in (int, float) and 0 < n <= 1_000_000 for n in spec[:2])
                    and type(spec[2]) is int and spec[2] in (0, 90, 180, 270), "invalid_layout")
        document["page_layout"] = [list(s) for s in page_layout]
    positions = {key: i for i, key in enumerate(sorted(local), 2)}
    for section in sections:
        section["first"] = section["last"] = positions[section["key"]]
    index = _directory(document, source, edition)
    rows, manifest = references.prepare(index, source=source, edition=edition,
                                        topic=topic, scope=scope, sections=sections)
    by_key = {key: row["id"] for key, row in zip(local, rows, strict=True)}
    return rows, dict(manifest, document=document, by_key=by_key)


def _call(callback, error, *args):
    # A decoder or loader error may contain a private filename.
    try:
        return callback(*args)
    except Exception:
        raise KBError(error) from None


def read_node(binding, message, *, allowed, current, load, read_text=None, render=None):
    """Resolve one references.request against a trusted, receipt-bound manifest.

    allowed(source, edition, card) and current(card, revision) follow read_page.
    load() supplies the fixed original. Optional trusted callbacks receive
    (verified_bytes, page, region_tuple_or_None). They must honor the exact
    locator. No dependency is rendered implicitly. All output is local data.
    """
    require(type(message) is dict, "invalid_request")
    message = message.copy()
    try:
        source, edition = binding["source"], binding["edition"]
        document = deepcopy(binding["document"])
        index = _directory(document, source, edition)
    except (KeyError, TypeError, ValueError):
        raise KBError("invalid_binding") from None

    def check(request):
        try:
            page = references.read_page(binding, request, allowed=allowed, current=current,
                                        load=lambda: index)
            key = page["body"].strip()
            require(binding["by_key"].get(key) == page["card"], "invalid_binding")
            return key, page["revision"]
        except (KeyError, AttributeError, TypeError, ValueError, OSError):
            raise KBError("unavailable") from None

    key, revision = check(message)
    node = document["nodes"][key]
    require(render is None or node["kind"] in ("figure", "table"), "invalid_render")
    require(read_text is None or "page" in node, "invalid_page")
    operation = message["operation"]
    evidence = {}
    pending = deque(node["depends_on"])
    while pending:
        dep = pending.popleft()
        if dep in evidence:
            continue
        card = binding["by_key"].get(dep)
        name, rev = check(references.request(source, edition, card, operation))
        require(name == dep, "invalid_binding")
        evidence[dep] = dict(card=card, revision=rev)
        pending.extend(document["nodes"][dep]["depends_on"])

    raw = _call(load, "source_unavailable")
    require(type(raw) is bytes and digest(raw) == document["sha256"], "source_changed")
    view = dict(node, state="review", local_only=True, reference_only=True,
                source=source, edition=edition, card=message["card"], revision=revision,
                operation=operation, evidence=evidence)
    if "page_layout" in document and "page" in node:
        view["page_layout"] = document["page_layout"][node["page"] - 1]
    region = tuple(node["region"]) if "region" in node else None
    if read_text is not None:
        body = _call(read_text, "text_unavailable", raw, node["page"], region)
        require(type(body) is str and body.strip() and "\x00" not in body, "text_unavailable")
        require(len(body.encode("utf-8")) <= 65536, "section_too_large")
        view["body"] = body
    if render is not None:
        image = _call(render, "image_unavailable", raw, node["page"], region)
        require(type(image) is bytes and image, "image_unavailable")
        require(len(image) <= 8 * 1024 * 1024, "image_too_large")
        view["image"] = image
    # A long decode must not outlive the permission or revision it started with.
    # Revalidate every dependency, without a second copy of the original.
    for name, ref in evidence.items():
        request = references.request(source, edition, ref["card"], operation)
        require(check(request) == (name, ref["revision"]), "unavailable")
    require(check(message) == (key, revision), "unavailable")
    return view


def browse(binding, message, *, allowed, current):
    """List reviewed cards under one section, without opening the original.

    A listing is a discovery hint. Opening the evidence separately rechecks
    every dependency. No private key, caption, geometry or locator is returned.
    """
    require(type(message) is dict, "invalid_request")
    message = message.copy()
    source, edition = binding["source"], binding["edition"]
    document = deepcopy(binding["document"])
    index = _directory(document, source, edition)

    def verify(msg):
        return references.read_page(binding, msg, allowed=allowed, current=current, load=lambda: index)

    root = verify(message)
    key = root["body"].strip()
    require(document["nodes"][key]["kind"] == "section", "invalid_parent")
    children = []
    for name, child in document["nodes"].items():
        if child.get("parent") != key:
            continue
        card = binding["by_key"][name]
        request = references.request(source, edition, card, message["operation"])
        try:
            page = verify(request)
        except KBError as exc:
            if exc.code in ("unavailable", "review_required"):
                continue
            raise
        require(page["body"].strip() == name, "invalid_binding")
        children.append(dict(card=card, revision=page["revision"], kind=child["kind"]))
    require(verify(message) == root, "unavailable")
    return dict(local_only=True, reference_only=True, children=children)

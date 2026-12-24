"""Build an offline node reader from trusted source and reviewed paragraphs only."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
import re

from agent_knowledge.cli.node import catalog, require, stream_hash
from agent_knowledge.storage.safeio import canonical, check_local, digest, new_root, write_new


def build(target, sources, documents):
    """sources maps package-relative Python names to approved (file, sha256) pairs."""
    require(type(documents) is dict and 1 <= len(documents) <= 64 and 1 <= len(sources) <= 180)
    files, table = {}, {}
    for name, (text, aliases) in documents.items():
        require(re.fullmatch(r"[a-z][a-z0-9-]{0,47}", name) and isinstance(text, str))
        data = text.encode("utf-8")
        require(len(data) <= 16384)
        files[name] = data
        table[name] = dict(sha256=digest(data), aliases=aliases)
    meta = canonical(table)
    pin = digest(meta)
    modules = {"__main__.py": ("from agent_knowledge.cli.node import main\n"
                               f"raise SystemExit(main({pin!r}))\n").encode()}
    for name, (file, expected) in sources.items():
        require(re.fullmatch(r"agent_knowledge/(?:[a-z_]+/)*[a-z_0-9]+[.]py", name))
        require(stream_hash(file, 512 * 1024) == expected)
        with check_local(file).open("rb") as src:
            data = src.read(512 * 1024 + 1)
        require(digest(data) == expected)
        modules[name] = data
    require("agent_knowledge/cli/node.py" in modules)
    target = new_root(Path(target))
    write_new(target, "shared/catalog.json", meta)
    for name, data in files.items():
        write_new(target, "shared/" + name + ".md", data)
    catalog(target / "shared", pin)
    app = target / "knowledge.pyz"
    with ZipFile(app, "x") as archive:
        for key, data in sorted(modules.items()):
            archive.writestr(ZipInfo(key), data, compress_type=ZIP_DEFLATED)
    with ZipFile(app) as archive:
        require(archive.namelist() == sorted(modules))
        for key, data in modules.items():
            require(archive.read(key) == data)
    receipt = dict(format="knowledge-reader/1", application=stream_hash(app, 4 * 1024 * 1024),
                   catalog=pin, documents=len(files), modules=len(modules))
    write_new(target, "release.json", canonical(receipt))
    return receipt

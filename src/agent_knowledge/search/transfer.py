"""Cross-domain hints from approved excerpts and an explicit, reviewed vocabulary."""
from dataclasses import dataclass
import re

from agent_knowledge.search.association import _labels
from agent_knowledge.search.task_review import _check, _key
from agent_knowledge.search.reading_order import reading_order


@dataclass(frozen=True)
class Pattern:
    # Each group is one facet. Alternatives inside a group may use different languages.
    mechanism: str
    groups: tuple[tuple[str, ...], ...]
    requires: tuple[str, ...]
    excludes: tuple[str, ...]
    method: str
    difference: str
    test: str


def _match(text, phrases):
    for phrase in phrases:
        p = re.escape(phrase.casefold())
        if phrase.isascii():
            p = r"(?<![a-z0-9])" + p + r"(?![a-z0-9])"
        if re.search(p, text.casefold()):
            return True
    return False


def discover(*, scope, current, seed, excerpts, allowed, pattern, observed):
    """Offer one lead with a verification plan, never an action or a fact.

    The host supplies already authorized (domain, excerpt) pairs in relevance
    order. Use only a pattern approved for this target and one review scope.
    """
    _check(scope, current)
    if (type(pattern) is not Pattern or type(pattern.groups) is not tuple
            or not 2 <= len(pattern.groups) <= 8 or not _key(pattern.mechanism)
            or not all(_key(x) for x in (pattern.method, pattern.difference, pattern.test))
            or type(pattern.requires) is not tuple or not pattern.requires
            or type(pattern.excludes) is not tuple
            or any(type(g) is not tuple or not 1 <= len(g) <= 12 or not all(map(_key, g))
                   for g in pattern.groups)):
        raise ValueError("invalid_pattern")
    if type(excerpts) is not dict or len(excerpts) > 32 or seed not in excerpts:
        raise ValueError("invalid_excerpts")
    refs = reading_order(list(excerpts), allowed=allowed)
    profiles = {}
    for ref in refs:
        domain, text = excerpts[ref]
        if not _key(domain) or type(text) is not str or not 1 <= len(text) <= 4096:
            raise ValueError("invalid_excerpt")
        if all(_match(text, group) for group in pattern.groups):
            profiles[ref] = domain
    result = dict(state="no_lead", actionable=False)
    facts = _labels(observed)
    if (seed in profiles and _labels(pattern.requires) <= facts
            and not _labels(pattern.excludes) & facts):
        for ref, domain in profiles.items():
            if domain != profiles[seed]:
                result.update(state="hypothesis", needs_verification=True, seed=seed, ref=ref,
                              mechanism=pattern.mechanism, method=pattern.method,
                              conditions=pattern.requires, difference=pattern.difference,
                              test=pattern.test)
                break
    _check(scope, current)
    return result

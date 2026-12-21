"""Count trusted v2 completion events independently of business outcomes."""
from dataclasses import dataclass
from uuid import UUID, uuid5

from agent_knowledge.storage.safeio import KBError
from agent_knowledge.metrics.meter import check_day, check_model
from agent_knowledge.usage.contract import identifier, require
from agent_knowledge.metrics.events import settle


@dataclass(frozen=True)
class LocalOperation:
    """Installed owner only. Construct from an authenticated pairing and local intent."""
    pair: str
    operation: str
    conversation: str
    day: str
    model: str = 'unattributed'

    def __post_init__(self):
        for value in (self.pair, self.operation, self.conversation):
            identifier(value)
        check_day(self.day)
        check_model(self.model)


def accept_completion(meter, expected, *, verified_pair, event, inspect_only=False):
    """Call outside the SSH reader after existing peer verification."""
    try:
        require(isinstance(expected, LocalOperation) and expected.pair == identifier(verified_pair),
                'usage_binding_mismatch')
        require(type(event) is dict and event.get('operation_id') == expected.operation
                and event.get('conversation_id') == expected.conversation, 'usage_binding_mismatch')
        if (event.get('kind') != 'agent_completed' or
                event.get('status', 'agent_completed') != 'agent_completed'):
            return dict(state='not_completed')
        # A query includes the original message ID. The push event only has op and conversation.
        if 'message_id' in event:
            mid = uuid5(UUID(expected.operation), 'message-v2')
            require(event['message_id'] == str(mid), 'usage_binding_mismatch')
        if 'usage_receipt' not in event:
            return dict(state='not_reported')
        return settle(meter, event['usage_receipt'], pair_namespace=expected.pair,
                      operation=expected.operation, day=expected.day, model=expected.model,
                      inspect_only=inspect_only)
    except KBError as exc:
        # Never turn a metering failure into a request to dispatch again.
        if exc.code == 'execution_unknown':
            return dict(state='check_original_receipt')
        if exc.code == 'usage_binding_mismatch':
            return dict(state='binding_mismatch')
        if exc.code == 'usage_conflict':
            return dict(state='conflict')
        return dict(state='meter_unavailable')
    except Exception:
        return dict(state='meter_unavailable')


class WindowsReceipts:
    """Installed-owner callback. Use the local intent registry, never the request body."""
    def __init__(self, meter, resolve):
        self.meter = meter
        self.resolve = resolve

    def __call__(self, pair, operation, event):
        try:
            expected = self.resolve(pair, operation)
            if not isinstance(expected, LocalOperation) or expected.operation != operation:
                return dict(state='binding_mismatch')
            return accept_completion(self.meter, expected, verified_pair=pair, event=event)
        except Exception:
            return dict(state='meter_unavailable')

"""Read the Exchange conversation associated with one selected message."""
from datetime import datetime
from typing import Annotated, Any

from pydantic import Field

from guc_mail import NS, add, credentials, get, metadata, request


def read_thread(id: Annotated[str, Field(min_length=1, max_length=2048)],
                offset: Annotated[int, Field(ge=0, lt=100)] = 0,
                limit: Annotated[int, Field(ge=1, le=30)] = 12) -> dict[str, Any]:
    """Check an email for replies. Pass the exact message ID from mailbox search.
    Returns other messages in its Exchange conversation, oldest first. A received direct_reply
    confirms a reply to the selected email. A sent message is the mailbox user's own.
    A thread-only match establishes no direct reply. Use returned IDs to read or cite messages.
    Follow next_offset and respect scope and gaps before making negative claims."""
    auth = credentials()

    def shape(node, fields):
        item_shape = add(node, 'm:ItemShape')
        add(item_shape, 't:BaseShape', 'IdOnly')
        properties = add(item_shape, 't:AdditionalProperties')
        for field in fields:
            add(properties, 't:FieldURI', FieldURI=field)

    def selected(node):
        shape(node, ['item:ConversationId', 'message:InternetMessageId'])
        add(add(node, 'm:ItemIds'), 't:ItemId', Id=id)

    original = request(auth, 'GetItem', selected).find('m:Items/t:Message', NS)
    cid = original.find('t:ConversationId', NS) if original is not None else None
    if cid is None or not cid.get('Id'):
        raise ValueError('Exchange could not identify this conversation. Replies are unverified.')
    anchor = get(original, 't:InternetMessageId').strip().strip('<>')

    def conversation(node):
        shape(node, ['item:Subject', 'item:DateTimeReceived', 'item:DateTimeSent', 'item:IsFromMe',
                     'item:IsDraft', 'item:InReplyTo', 'message:InternetMessageId', 'message:From'])
        add(node, 'm:MaxItemsToReturn', '100')
        add(node, 'm:SortOrder', 'DateOrderDescending')
        add(add(add(node, 'm:Conversations'), 't:Conversation'), 't:ConversationId', Id=cid.get('Id'))

    result = request(auth, 'GetConversationItems', conversation)
    tree = result.find('m:Conversation/t:ConversationNodes', NS)
    returned_id = result.find('m:Conversation/t:ConversationId', NS)
    if tree is None or returned_id is None or returned_id.get('Id') != cid.get('Id'):
        raise ValueError('Exchange could not verify this conversation. Replies are unverified.')
    nodes = tree.findall('t:ConversationNode', NS)
    rows = []
    seen = set()
    found_anchor = False
    incomplete_node = False
    scanned = 0
    for node in nodes:
        items = node.findall('t:Items/t:Message', NS)
        scanned += len(node.findall('t:Items/*', NS))
        if not items:
            incomplete_node = True
        for item in items:
            entry = metadata(item)
            mid = (get(item, 't:InternetMessageId') or get(node, 't:InternetMessageId')).strip().strip('<>')
            if entry['id'] == id or (mid and mid == anchor):
                found_anchor = True
                continue
            if get(item, 't:IsDraft') in ('true', '1'):
                continue
            key = mid or entry['id']
            if key in seen:
                continue
            seen.add(key)
            direction = get(item, 't:IsFromMe')
            parent = (get(item, 't:InReplyTo') or get(node, 't:ParentInternetMessageId')).strip().strip('<>')
            entry.update(direction={'true': 'sent', '1': 'sent', 'false': 'received', '0': 'received'}.get(direction, 'unknown'),
                         relationship='direct_reply' if anchor and parent == anchor else 'same_thread',
                         sent=get(item, 't:DateTimeSent'))
            rows.append(entry)

    def chronology(row):
        try:
            when = datetime.fromisoformat(row['sent'] or row['received'])
            return when.timestamp() if when.tzinfo else float('inf')
        except ValueError:
            return float('inf')

    rows.sort(key=chronology)
    end = offset + limit
    return {'messages': rows[offset:end], 'next_offset': end if end < len(rows) else None,
            'coverage': {'scope': 'Available messages in this Exchange conversation in the primary mailbox; separate threads are outside this lookup.',
                         'selected_message_seen': found_anchor, 'parent_id_available': bool(anchor),
                         'missing_or_unsupported_nodes': incomplete_node,
                         'server_limit_reached': max(scanned, len(nodes)) >= 100}}

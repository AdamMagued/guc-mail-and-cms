"""Exercise read-only Exchange reply lookup with a thread tied to a selected message."""
from unittest.mock import patch
from xml.etree.ElementTree import Element, fromstring

from guc_mail import NS, mailbox_auth
from guc_threads import read_thread


def xml(payload):
    return fromstring(f'<m:Response xmlns:m="{NS["m"]}" xmlns:t="{NS["t"]}">{payload}</m:Response>')


original = xml('''<m:Items><t:Message><t:ConversationId Id="thread+1"/>
    <t:InternetMessageId>&lt;original@test&gt;</t:InternetMessageId></t:Message></m:Items>''')


def node(mid, day, *, parent='', own='false', draft=False, item_id=None, in_reply_to=''):
    return f'''<t:ConversationNode><t:InternetMessageId>{mid}@test</t:InternetMessageId>
        <t:ParentInternetMessageId>{parent}</t:ParentInternetMessageId><t:Items><t:Message>
        <t:ItemId Id="{item_id or mid}"/><t:Subject>Same subject</t:Subject>
        <t:DateTimeSent>2026-11-{day:02}T15:00:00Z</t:DateTimeSent>
        <t:InReplyTo>{in_reply_to}</t:InReplyTo><t:IsFromMe>{own}</t:IsFromMe>
        <t:IsDraft>{str(draft).lower()}</t:IsDraft>
        </t:Message></t:Items></t:ConversationNode>'''


def conversation(nodes):
    return xml(f'<m:Conversation><t:ConversationId Id="thread+1"/><t:ConversationNodes>{nodes}</t:ConversationNodes></m:Conversation>')


def main():
    nodes = ''.join((node('duplicate', 7, draft=True), node('student', 6, own='true', parent='prof@test'),
                     node('prof', 5, in_reply_to='&lt;original@test&gt;'),
                     node('prof', 5, item_id='archive-copy', parent='original@test'), node('original', 4)))
    responses = {'GetItem': original, 'GetConversationItems': conversation(nodes)}

    def exchange(auth, operation, build):
        assert auth == ('student', 'fixture')
        obj = Element('Request')
        build(obj)
        if operation == 'GetItem':
            assert obj.find('m:ItemIds/t:ItemId', NS).get('Id') == 'original'
        else:
            assert operation == 'GetConversationItems'
            assert obj.find('m:Conversations/t:Conversation/t:ConversationId', NS).get('Id') == 'thread+1'
            assert obj.findtext('m:MaxItemsToReturn', namespaces=NS) == '100'
        return responses[operation]

    token = mailbox_auth.set(('student', 'fixture'))
    try:
        with patch('guc_threads.request', side_effect=exchange) as rpc:
            thread = read_thread('original', limit=1)
            assert rpc.call_count == 2 and thread['next_offset'] == 1
            first, = thread['messages']
            assert first['id'] == 'prof' and first['direction'] == 'received'
            assert first['relationship'] == 'direct_reply'
            second, = read_thread('original', offset=1)['messages']
            assert second['id'] == 'student' and second['direction'] == 'sent' and second['relationship'] == 'same_thread'
            assert thread['coverage']['selected_message_seen'] and not thread['coverage']['server_limit_reached']
            responses['GetConversationItems'] = conversation(node('original', 2) * 100)
            assert read_thread('original')['coverage']['server_limit_reached']
            responses['GetConversationItems'] = conversation('<t:ConversationNode/>')
            coverage = read_thread('original')['coverage']
            assert coverage['missing_or_unsupported_nodes'] and not coverage['selected_message_seen']
            responses['GetConversationItems'] = xml('<m:Conversation/>')
            try:
                read_thread('original')
            except ValueError:
                pass
            else:
                raise AssertionError('Unverified threads must raise')
    finally:
        mailbox_auth.reset(token)
    print('PASS: direct replies, received versus sent, missing coverage, duplicate copies, drafts and pagination.')


if __name__ == '__main__':
    main()

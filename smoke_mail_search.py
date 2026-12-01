"""Exercise the mail tools against synthetic Exchange responses."""
import asyncio
from unittest.mock import MagicMock, patch
from xml.etree.ElementTree import fromstring

from guc_mail import NS, mailbox_auth, mcp

COURSE_QUERY = '"CSEN702" quiz'


def response(contents, response_class="Success"):
    reply = MagicMock(status_code=200)
    reply.__enter__.return_value = reply
    reply.iter_content.return_value = [f'''
        <s:Envelope xmlns:s="{NS['s']}" xmlns:m="{NS['m']}" xmlns:t="{NS['t']}">
        <s:Body><m:ResponseMessages><m:Result ResponseClass="{response_class}">
        {contents}
        </m:Result></m:ResponseMessages></s:Body></s:Envelope>
    '''.encode()]
    return reply


def message(item_id, title, body=""):
    return f'''<t:Message><t:ItemId Id="{item_id}"/><t:Subject>{title}</t:Subject>
        <t:DateTimeReceived>2026-12-01T08:00:00Z</t:DateTimeReceived><t:Body>{body}</t:Body>
    </t:Message>'''


def exchange(_url, *, data, **_kwargs):
    operation = fromstring(data).find('s:Body/*', NS)
    if operation.tag == f'{{{NS["m"]}}}FindFolder':
        return response('''<m:RootFolder IncludesLastItemInRange="1"><t:Folders>
            <t:Folder><t:FolderId Id="course-folder"/><t:DisplayName>Courses</t:DisplayName></t:Folder>
            <t:Folder><t:FolderId Id="bad-folder"/><t:DisplayName>Archive</t:DisplayName></t:Folder>
        </t:Folders></m:RootFolder>''')
    if operation.tag == f'{{{NS["m"]}}}GetItem':
        assert operation.find('m:ItemIds/t:ItemId', NS).get('Id') == 'latest'
        return response(f'<m:Items>{message("latest", "Library hours", "The library closes at 7 PM.")}</m:Items>')

    assert operation.tag == f'{{{NS["m"]}}}FindItem'
    assert operation.find('m:ItemShape/t:AdditionalProperties/t:FieldURI', NS).get('FieldURI') == 'item:DateTimeReceived'
    offset = operation.find('m:IndexedPageItemView', NS).get('Offset')
    inbox = operation.find('m:ParentFolderIds/t:DistinguishedFolderId', NS)
    if inbox is not None and inbox.get('Id') == 'sentitems':
        assert operation.find('m:SortOrder/t:FieldOrder/t:FieldURI', NS).get('FieldURI') == 'item:DateTimeSent'
        assert operation.find('m:QueryString', NS) is None
        return response('<m:RootFolder IncludesLastItemInRange="true"><t:Items><t:Message><t:ItemId Id="outgoing"/><t:DateTimeSent>2026-11-30T21:00:00Z</t:DateTimeSent></t:Message></t:Items></m:RootFolder>')
    if inbox is not None:
        assert inbox.get('Id') == 'inbox' and operation.find('m:QueryString', NS) is None
        if offset == '0':
            return response('''<m:RootFolder IncludesLastItemInRange="false" IndexedPagingOffset="1">
                <t:Items><t:MeetingRequest/></t:Items></m:RootFolder>''')
        assert offset == '1'
        return response(f'''<m:RootFolder IncludesLastItemInRange="true">
            <t:Items>{message("latest", "Library hours")}</t:Items></m:RootFolder>''')

    assert operation.findtext('m:QueryString', namespaces=NS) == COURSE_QUERY and offset == '0'
    folder_id = operation.find('m:ParentFolderIds/t:FolderId', NS).get('Id')
    if folder_id == 'course-folder':
        return response(f'''<m:RootFolder IncludesLastItemInRange="true">
            <t:Items>{message("quiz", "CSEN702 quiz postponed")}</t:Items></m:RootFolder>''')
    assert folder_id == 'bad-folder'
    return response('<m:RootFolder IncludesLastItemInRange="1"><t:Items><t:Message/></t:Items></m:RootFolder>')


async def main():
    token = mailbox_auth.set(('student', 'fixture-only'))
    try:
        with patch('requests.Session') as session:
            post = session.return_value.__enter__.return_value.post
            post.side_effect = exchange
            _, latest = await mcp.call_tool('search', {'limit': 1})
            assert [result['id'] for result in latest['results']] == ['latest']
            assert latest['coverage'] == {'scope': 'Inbox', 'folders_unavailable': []}
            assert post.call_count == 2
            failed_read = response('<m:ResponseCode>ErrorNonExistentMailbox</m:ResponseCode>', 'Error')
            post.side_effect = [failed_read, response(f'<m:Items>{message("latest", "Library hours", "The library closes at 7 PM.")}</m:Items>')]
            _, mail = await mcp.call_tool('fetch', {'id': latest['results'][0]['id']})
            assert mail['text'] == 'The library closes at 7 PM.'
            assert post.call_count == 4
            retry_shape = fromstring(post.call_args.kwargs['data']).find('.//m:ItemShape', NS)
            assert retry_shape.find('t:BaseShape', NS).text == 'IdOnly'
            assert any(field.get('FieldURI') == 'item:Body' for field in retry_shape.findall('t:AdditionalProperties/t:FieldURI', NS))
            assert latest['results'][0]['received'] == '2026-12-01T08:00:00Z'
            post.side_effect = exchange
            _, course = await mcp.call_tool('search', {'query': COURSE_QUERY})
            assert [result['id'] for result in course['results']] == ['quiz']
            assert course['coverage']['folders_unavailable'] == ['Archive']
            _, sent = await mcp.call_tool('search', {'scope': 'sent', 'limit': 3})
            assert sent['next_offset'] is None and sent['coverage']['scope'] == 'Sent Items'
            assert sent['results'][0]['sent'] == '2026-11-30T21:00:00Z'
            for days in (7, 14):
                _, page = await mcp.call_tool('search', {'days_back': days, 'limit': 1})
                assert page['results'] == [] and page['next_offset'] == 1
                operation = fromstring(post.call_args.kwargs['data']).find('s:Body/*', NS)
                condition = operation.find('m:Restriction/t:IsGreaterThanOrEqualTo', NS)
                assert condition.find('t:FieldURI', NS).get('FieldURI') == 'item:DateTimeReceived'
                assert condition.find('t:FieldURIOrConstant/t:Constant', NS).get('Value') == page['coverage']['received_since']
                _, next_page = await mcp.call_tool('search', {'days_back': days, 'limit': 1, 'offset': page['next_offset']})
                assert next_page['results'][0]['id'] == 'latest' and next_page['next_offset'] is None
    finally:
        mailbox_auth.reset(token)
    print('PASS: latest Inbox search and read, course search, and incomplete folder coverage.')


if __name__ == '__main__':
    asyncio.run(main())

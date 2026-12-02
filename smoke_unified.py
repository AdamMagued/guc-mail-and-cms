"""Verify unified OAuth and quiz coverage when either upstream is unavailable."""
import asyncio
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from cryptography.fernet import Fernet

import guc_cms
from hosted_mail import Accounts, make_app
from smoke_cms import COURSES, PAGE
from smoke_hosted import CALLBACK, MCP_HEADERS, ORIGIN, sign_in


async def main():
    with TemporaryDirectory() as directory:
        db = Path(directory) / 'oauth.sqlite'
        key = Fernet.generate_key()
        endpoint = ORIGIN + '/guc'
        accounts = Accounts(db, key, ORIGIN, (), True, service='guc', resource_alias=endpoint)
        app = make_app(accounts)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            assert (await client.post('/guc', headers=MCP_HEADERS, json={})).status_code == 401
            with patch('hosted_mail.verify_login') as verify_mail, patch('guc_cms.verify_login') as verify_cms:
                client_id, tokens = await sign_in(client, 'student.demo', 'synthetic', scope='guc', resource=endpoint)
                verify_mail.assert_called_once_with(('student.demo', 'synthetic'))
                verify_cms.assert_not_called()

            with patch('hosted_mail.verify_login', side_effect=ValueError('Mail rejected the test account')), patch(
                'guc_cms.verify_login',
            ) as verify_cms:
                _, cms_tokens = await sign_in(client, 'cms.demo', 'synthetic', scope='guc', resource=endpoint)
                verify_cms.assert_called_once_with(('cms.demo', 'synthetic'))
                assert await accounts.load_access_token(cms_tokens['access_token']) is not None

            authorized = await client.get('/authorize', params={
                'response_type': 'code', 'client_id': client_id, 'redirect_uri': CALLBACK,
                'code_challenge': 'x' * 43, 'code_challenge_method': 'S256', 'scope': 'guc', 'resource': endpoint,
            })
            assert authorized.is_redirect
            target = authorized.headers['location']
            assert (await client.get(target)).status_code == 200
            with patch('hosted_mail.verify_login', side_effect=ValueError('Mail rejected the test account')), patch(
                'guc_cms.verify_login', side_effect=ValueError('CMS rejected the test account'),
            ) as verify_cms, patch.object(accounts, 'finish', wraps=accounts.finish) as finish:
                denial = await client.post(target, data={'username': 'neither.demo', 'password': 'synthetic'},
                                           headers={'Origin': ORIGIN})
                verify_cms.assert_called_once_with(('neither.demo', 'synthetic'))
                assert denial.status_code == 400 and 'sign you in to GUC Mail or student CMS' in denial.text
                assert 'location' not in denial.headers
                finish.assert_not_called()

            headers = {**MCP_HEADERS, 'Authorization': 'Bearer ' + tokens['access_token']}
            reply = await client.post('/guc', headers=headers, json={
                'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
                    'protocolVersion': MCP_HEADERS['MCP-Protocol-Version'], 'capabilities': {},
                    'clientInfo': {'name': 'Smoke test', 'version': '1'},
                },
            })
            server = reply.json()['result']['serverInfo']
            assert server['name'] == 'GUC: Mail & CMS'
            logo, = server['icons']
            home = await client.get(server['websiteUrl'])
            assert home.status_code == 200 and 'rel="icon" href="/guc-icon.png"' in home.text
            assert '<title>GUC: Mail &amp; CMS</title>' in home.text
            favicon = await client.get('/favicon.ico')
            assert favicon.headers['content-type'] == 'image/x-icon' and favicon.content == Path('favicon.ico').read_bytes()
            icon = await client.get(logo['src'])
            assert icon.headers['content-type'] == 'image/png' and icon.content == Path('guc-icon.png').read_bytes()

            reply = await client.post('/guc', headers=headers,
                                      json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
            assert reply.status_code == 200
            tools = reply.json()['result']['tools']
            assert all(tool['icons'] == [logo] for tool in tools)
            names = {tool['name'] for tool in tools}
            assert {'search_mail', 'read_mail', 'search_cms', 'read_cms', 'check_quizzes', 'check_course_updates'} <= names

            async def check(name='check_quizzes', **arguments):
                if name == 'check_quizzes':
                    arguments.setdefault('course_id', 'CSEN 702')
                response = await client.post(
                    '/guc', headers={**MCP_HEADERS, 'Authorization': 'Bearer ' + tokens['access_token']},
                    json={'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call',
                          'params': {'name': name, 'arguments': arguments}},
                )
                call = response.json()['result']
                assert not call.get('isError'), call
                return call['structuredContent']

            course_name = 'Microprocessors (CSEN702)'
            course_page = PAGE.replace('Test Course', course_name)
            student_home = COURSES.replace('Test Course', course_name)
            archived = student_home.replace('prefix_GridViewcourses', 'r_GridView1_0')
            pages = {guc_cms.HOME: student_home, guc_cms.ALL_COURSES: archived,
                     guc_cms.HOST + '/apps/student/CourseViewStn.aspx?id=12&sid=3': course_page}
            with patch('guc_cms.read', side_effect=lambda _, url: (pages[url], 'text/html')):
                first = await check('read_cms', id='Microprocessors', page_count=1)
                assert first['total_items'] == 3 and first['next_page'] == 2
                rest = await check('read_cms', id='CSEN702', page_start=first['next_page'])
                assert rest['next_page'] is None and len(rest['items']) == 2
                desc = await check('read_cms', id='12:3', section='description')
                assert desc['description']['text'] == 'Announcement'
                notices = await check('read_cms', id='CSEN702', section='announcements')
                assert any('Quiz on Thursday' in x['excerpt'] for x in notices['items'])
                materials = await check('read_cms', id='CSEN702', section='materials')
                index = await check('read_cms', id='CSEN702', section='files')
                assert index['items'] == [{k: materials['items'][0][k] for k in ('id', 'title', 'files')}]
                posting = await check('read_cms', id=materials['items'][0]['id'], section='listing')
                assert posting['files'][0].endswith('notes.pdf') and posting['links'][0]['title'] == 'External'
            ta_home = '<html><h1>Teaching Assistant</h1></html>'
            mailbox = {'results': [{'id': 'demo', 'title': 'Course update',
                                    'url': 'https://example.test/mail', 'received': '2026-12-01'}],
                       'coverage': {'folders_unavailable': ['Filed notices']}}
            mail_body = 'The quiz was postponed until Friday, December 4.'

            for cms_available, mail_available in [(False, True), (True, False), (False, False), (True, True)]:
                def cms_read(_client, url):
                    if url == guc_cms.HOME:
                        return (student_home if cms_available else ta_home), 'text/html'
                    assert 'CourseViewStn.aspx?id=12&sid=3' in url
                    assert cms_available
                    return course_page, 'text/html'

                with patch('guc_cms.read', side_effect=cms_read), patch(
                    'hosted_mail.search', return_value=mailbox, side_effect=None if mail_available else ValueError(),
                ) as search, patch('hosted_mail.fetch', return_value={'text': mail_body}) as fetch:
                    result = await check()
                    if cms_available:
                        assert result['course'] == course_name and result['total_matches'] == 1
                        assert 'Quiz on Thursday' in result['evidence'][0]['excerpt']
                        assert 'CourseViewStn.aspx?id=12&sid=3' in result['evidence'][0]['source_url']
                        assert '"CSEN702" OR "Microprocessors"' in search.call_args.args[0]
                    else:
                        assert result['total_matches'] is None and result['evidence'] == []
                        assert 'student course list' in result['coverage']['cms']
                        assert '"CSEN 702"' in search.call_args.args[0]
                    assert '"quiz"' in search.call_args.args[0]
                    search.assert_called_once()
                    if mail_available:
                        fetch.assert_called_once_with('demo')
                        assert result['email_candidates'][0]['excerpt'] == mail_body
                        assert result['email_candidates'][0]['url'] == 'https://example.test/mail'
                        assert result['mail_folders_unavailable'] == ['Filed notices']
                    else:
                        fetch.assert_not_called()
                        assert not result.get('email_candidates')
                        assert 'could not be checked' in result['coverage']['email']

            # Some staff accounts can open CMS but have no enrolled student courses.
            with patch('guc_cms.courses_for', return_value=[]), patch(
                'hosted_mail.search', return_value=mailbox
            ), patch('hosted_mail.fetch', return_value={'text': mail_body}):
                result = await check()
                assert 'Course not found' in result['coverage']['cms']
                assert result['email_candidates'][0]['excerpt'] == mail_body

            # Only the email identifies the event. The room and time live in the course description.
            with patch('guc_cms.read', side_effect=lambda _, url: (
                student_home if url == guc_cms.HOME else course_page.replace('Announcement <script>', 'Group T3: B204 at 09:30 <script>'), 'text/html'
            )), patch('hosted_mail.search', return_value=mailbox) as search, patch(
                'hosted_mail.fetch', return_value={'text': 'For the exam room and time check the CMS course description.'}
            ):
                result = await check('check_course_updates', course_id='Microprocessors', topic='exam')
                assert 'CSEN702' in search.call_args.args[0]
                assert 'B204 at 09:30' in result['course_description']['excerpt']
                assert 'CMS course description' in result['email_candidates'][0]['excerpt']
                assert result['total_matches'] == 1  # An exam question also covers quizzes.

            with patch('guc_cms.courses_for', return_value=[{'id': '315:70', 'name': course_name}]), patch(
                'guc_cms.course_records', side_effect=ValueError('CMS is unavailable')
            ), patch('hosted_mail.search', return_value={'results': []}) as mail_search:
                result = await check('check_course_updates', course_id='CSEN 702', topic='assignment')
                assert 'Could not check' in result['coverage']['cms'] and result['total_matches'] is None
                assert '"deadline"' in mail_search.call_args.args[0]
                assert 'email_candidates' in result
            # Two notices for the same enrolled quiz take precedence over an unrelated broadcast.
            messages = [
                {**mailbox['results'][0], 'id': mid, 'title': title}
                for mid, title in [('broadcast', 'German proficiency exam'),
                                   ('room', 'CSEN 702 Quiz 3 time and location'),
                                   ('scope', 'CSEN702 Quiz 3 notification')]
            ]
            with patch('guc_cms.read', side_effect=lambda _, url: (pages[url], 'text/html')), patch(
                'hosted_mail.search', return_value={'results': messages}
            ) as search, patch('hosted_mail.fetch', side_effect=lambda mid: {
                'text': {'room': 'Tomorrow, group T2 in H13.', 'scope': 'Exam covers lectures 14–16.',
                         'broadcast': 'Open registration.'}[mid],
                'metadata': {'received': '2026-11-30'},
            }):
                schedule = await check('check_course_updates', topic='exam')
                search.assert_called_once()
                assert search.call_args.kwargs['scope'] == 'inbox' and '"quiz"' in search.call_args.args[0]
                assert schedule['courses'][0]['course'] == course_name
                assert [m['id'] for m in schedule['email_candidates']] == ['room', 'scope', 'broadcast']
                assert schedule['email_candidates'][0]['received'] == '2026-11-30'
                assert schedule['email_candidates'][1]['excerpt'] == 'Exam covers lectures 14–16.'
                assert schedule['email_candidates'][2]['course_matches'] == []
            # An ordinary external notification contains the only room change in its body.
            generic = {**messages[0], 'id': 'generic', 'title': '[EXTERNAL EMAIL] Notification System'}
            matches = [{**messages[1], 'id': f'old-{i}'} for i in range(8)] + [generic]
            with patch('guc_cms.read', side_effect=lambda _, url: (pages[url], 'text/html')), patch(
                'hosted_mail.search', return_value={'results': matches}
            ), patch('hosted_mail.fetch', side_effect=lambda mid: {
                'text': 'CSEN 702 quiz moved to H13.' if mid == 'generic' else 'Previous quiz notice.'
            }) as reads:
                schedule = await check('check_course_updates', topic='exam')
                moved = next(item for item in schedule['email_candidates'] if item['id'] == 'generic')
                assert moved['body_status'] == 'Read' and moved['course_matches'] == [course_name]
                assert 'H13' in moved['excerpt'] and reads.call_count == 6
            for service in ('mail', 'cms'):
                legacy = Accounts(db, key, ORIGIN, (), True, service=service)
                assert await legacy.load_access_token(tokens['access_token']) is None
    print('PASS: unified OAuth, isolated legacy grants, and quiz evidence for Mail only, CMS only, neither, or both.')


if __name__ == '__main__':
    asyncio.run(main())

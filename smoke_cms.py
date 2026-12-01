"""CMS parsing, URL restrictions, OAuth account isolation, and optional live checks."""
import asyncio
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from cryptography.fernet import Fernet

import guc_cms
from guc_mail import credentials
from hosted_mail import Accounts, make_app
from smoke_hosted import ORIGIN, MCP_HEADERS, sign_in

COURSES = '''<table id="prefix_GridViewcourses"><tr><th>Name</th></tr><tr>
<td>View</td><td>Test Course</td><td>Active</td><td>Winter</td><td>12</td><td>3</td></tr></table>'''
PAGE = '''<span id="x_LabelCourseName">Test Course</span><div id="x_desc">Announcement <script>hidden()</script></div>
<div class="weeksdata"><h2>Week: 2026-9-1</h2><div class="p-3"><div><strong>Announcement</strong><p>Quiz on Thursday</p></div>
<div class="card"><div class="card-body"><div id="content4"><strong>Lecture notes</strong></div><div>Introduction</div>
<a href="/Uploads/3/12/8/notes.pdf">Download Content</a><input id="control" value="private" />
<a href="https://other.example/file.pdf">External</a></div></div></div></div>'''


def parsing():
    course = guc_cms.parse_courses(COURSES)[0]
    records = guc_cms.parse_course(PAGE, course)
    material = next(r for r in records if r['type'] == 'material')
    assert material['id'] == 'c12-s3-m4' and len(material['files']) == 1
    assert 'private' not in material['text']
    assert next(r for r in records if r['id'].endswith('overview'))['text'] == 'Announcement'
    assert any(r['text'] == 'Quiz on Thursday' for r in records)
    second = {'id': '13:3', 'name': 'Test Course Lab (CSEN 702)'}
    assert guc_cms.select_course([course, second], 'csen702') == second
    try:
        guc_cms.select_course([course, second], 'Test')
    except ValueError as error:
        assert second['id'] in str(error) and course['id'] in str(error)
    else:
        raise AssertionError('Ambiguous course name silently selected')
    def lookup(_auth, selected):
        if selected == second:
            raise ValueError('Course temporarily unavailable.')
        return records
    with patch('guc_cms.credentials', return_value=('student', 'synthetic')), patch(
        'guc_cms.courses_for', return_value=[course, second]
    ), patch('guc_cms.course_records', side_effect=lookup):
        found = guc_cms.search('notes.pdf')
        assert [r['id'] for r in found['results']] == [material['id']]
        assert found['coverage']['courses_unavailable'][0]['id'] == second['id']
        assert not found['coverage']['complete']
        assert guc_cms.search('', course_id=course['id'], limit=1)['next_offset'] == 1
    archive = """<div class="card"><div class="menu-header-title">Season : 3 , Title: Winter 2025</div>
        <table id="r1_GridView1_0"><tr><td></td><td>Course</td><td>Active</td><td>12</td><td>3</td></tr></table></div>"""
    old = guc_cms.parse_courses(archive, 'all')[0]
    assert old['semester'] == 'Winter 2025' and not old['current_season']
    linked = PAGE.replace('Introduction', """Introduction <a href="https://forms.gle/test">Sign up</a>
        <input class="vodbutton" id="lecture" value="Watch Video"/>
        <a href="javascript:void(0)">Ignore</a>""")
    item = next(r for r in guc_cms.parse_course(linked, course) if r['type'] == 'material')
    assert any(r['kind'] == 'form' for r in item['links'])
    assert any(r['kind'] == 'video' for r in item['links'])
    assert not any(r['url'].startswith('javascript:') for r in item['links'])
    assert guc_cms.safe_url('/Uploads/3/12/8/Lab%201%20(Notes).zip').endswith('.zip')
    for url in ['https://other.example/file.pdf', '//other.example/file.pdf', '/apps/student/Chat/StnGroupChat.aspx',
                '/Uploads/3/12/8/..', '/Uploads/3/12/8/%2e%2e', 'http://cms.guc.edu.eg/']:
        try:
            guc_cms.safe_url(url)
        except ValueError:
            pass
        else:
            raise AssertionError('Unsafe URL accepted')
    for operation in [lambda: guc_cms.fetch('c999-s3-m4'), lambda: guc_cms.fetch('invalid')]:
        with patch('guc_cms.courses_for', return_value=[course]), patch('guc_cms.credentials', return_value=('synthetic', 'secret')):
            try:
                operation()
            except ValueError:
                pass
            else:
                raise AssertionError('Unauthorized course accepted')
    print('PASS: CMS parsing, announcements, resource URLs, and unauthorized course rejection.')


async def main():
    parsing()
    with TemporaryDirectory() as directory:
        database = Path(directory) / 'oauth.sqlite'
        key = Fernet.generate_key()
        cms = Accounts(database, key, ORIGIN, (), True, service='cms')
        mail = Accounts(database, key, ORIGIN, (), True)
        app = make_app(cms, verifier=lambda _auth: None)
        async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=ORIGIN,
        ) as client:
            first_id, first = await sign_in(client, 'cms.one', 'synthetic-secret-one', scope='cms')
            _, second = await sign_in(client, 'cms.two', 'synthetic-secret-two', scope='cms')
            assert await mail.load_access_token(first['access_token']) is None
            async def call(token):
                return await client.post('/mcp', headers={**MCP_HEADERS, 'Authorization':'Bearer ' + token}, json={
                    'jsonrpc':'2.0', 'id':1, 'method':'tools/call', 'params':{'name':'list_courses','arguments':{}},
                })
            def own_courses(_client, scope):
                return [{'id':credentials()[0], 'name':'Synthetic course'}]
            with patch('guc_cms.courses_for', side_effect=own_courses):
                responses = await asyncio.gather(call(first['access_token']), call(second['access_token']))
            for response, expected in zip(responses, ['cms.one', 'cms.two']):
                assert response.status_code == 200
                assert response.json()['result'].get('structuredContent'), response.json()
                assert response.json()['result']['structuredContent']['courses'][0]['id'] == expected
            assert b'synthetic-secret' not in database.read_bytes()
            response = await client.post('/revoke', data={'client_id':first_id,'client_secret':'','token':first['refresh_token']})
            assert response.status_code == 200 and (await call(first['access_token'])).status_code == 401
        print('PASS: two CMS users isolated, mail/CMS tokens separated, encrypted credentials, and revocation.')
    if os.environ.get('GUC_LIVE_TEST') == '1':
        courses = guc_cms.list_courses()['courses']
        assert courses
        results = guc_cms.search('', course_id=courses[0]['id'], limit=50)['results']
        item = next(r for r in results if any(f.endswith('.pdf') for f in r.get('files', [])))
        fetched = guc_cms.fetch(item['id'])
        assert fetched['document_text_available'] and len(fetched['document_text']) > 100
        print('PASS: real CMS login, current courses, material search and PDF reading.')


if __name__ == '__main__':
    logging.getLogger('httpx').setLevel(logging.WARNING)
    asyncio.run(main())

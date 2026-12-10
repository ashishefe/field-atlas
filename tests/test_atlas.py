import copy
import io
import json
import urllib.error
from pathlib import Path
import pytest
import atlas as a

ASSETS = Path(__file__).resolve().parents[1] / 'skill/field-atlas/assets'

def recipe(**kwargs):
    return a.validate_recipe({'title': 'Coral reefs: a field atlas', 'search': ['coral reef', 'coral bleaching'], **kwargs})

def work(i=1, **kw):
    return {'id': f'https://openalex.org/W{i}', 'display_name': f'Reef study {i}', 'type': 'article',
            'publication_year': 2025, 'cited_by_count': 100-i,
            'primary_location': {'source': {'id': 'S1', 'display_name': 'Journal', 'type': 'journal'}},
            'primary_topic': {'id': 'https://openalex.org/T1', 'display_name': 'Reefs'},
            'authorships': [{'author': {'id': 'A1', 'display_name': 'Researcher One'}, 'institutions': [{'id': 'I1'}]}], **kw}

def institution(i='I1', **kw):
    return {'id': i, 'display_name': 'Reef University', 'type': 'education', 'country_code': 'AU',
            'lineage': [i], 'geo': {'city': 'Coast', 'country': 'Australia', 'latitude': -20, 'longitude': 145}, **kw}

def bundle(r=None, works=None):
    return {'format': 'field-atlas-papers', 'version': 1, 'fetched_on': '2026-12-10',
            'search': a.search_settings(r or recipe()), 'total_matching': 2,
            'works': [a.slim_work(w) for w in (works if works is not None else [work(), work(2)])],
            'institutions': [a.slim_institution(institution())]}

@pytest.mark.parametrize('change', [{'wat': 1}, {'title': 5}, {'search': []}, {'search': ['   ']},
    {'search': ['\",:|']}, {'search': 'reef'}, {'max_papers': 10001}, {'max_papers': True},
    {'from_year': 2026, 'to_year': 2016}, {'search_in': 'abstract'}, {'only_fields': ['unknown']},
    {'drop_topics': ['bad']}, {'drop_papers': ['T1']}, {'topic_groups': {'Heat': 'T1'}},
    {'add_papers': ['bad']}, {'expect_people': [5]}, {'contact': 9}])
def test_recipe_rejects_bad_values(change):
    with pytest.raises(a.AtlasError) as error: recipe(**change)
    assert '\n' not in str(error.value)

def test_defaults_and_fields():
    r = recipe(only_fields=['Medicine', '11'])
    assert r['from_year'] == a.date.today().year-10 and r['max_papers'] == 5000
    assert r['only_fields'] == ['11', '27']
    assert len(a.FIELDS) == 26

def test_filter():
    assert a.build_filter(recipe(from_year=2016, to_year=2026, only_fields=['11', '23'])) == 'title_and_abstract.search:"coral reef" OR "coral bleaching",publication_year:2016-2026,primary_topic.field.id:11|23'
    assert a.build_filter(recipe(search=['reef\",:| heat'], search_in='title')).startswith('title.search:"reef heat"')

def test_load_rejects_unknown_and_malformed(tmp_path):
    for data in [{}, {**bundle(), 'api_key': 'bad'}, {**bundle(), 'version': 2}, {**bundle(), 'works': [None]},
                 {**bundle(), 'works': [work(authorships='bad')]}, {**bundle(), 'total_matching': -1}]:
        p = tmp_path/'bad.json'; p.write_text(json.dumps(data))
        with pytest.raises(a.AtlasError): a.load_papers(p)
    p.write_text(json.dumps(bundle()))
    assert a.load_papers(p)['format'] == 'field-atlas-papers'

class Fake:
    def __init__(self, replies): self.replies=iter(replies); self.calls=[]; self.key='sensitive-token'
    def get(self, path, params=None):
        self.calls.append((path, params or {})); return next(self.replies)

def test_fetch_paging_cap_and_lineage(tmp_path):
    client=Fake([{'meta': {'count': 8, 'next_cursor': 'next'}, 'results': [work(1),work(2)]},
                 {'meta': {'count': 8, 'next_cursor': None}, 'results': [work(3),work(4)]},
                 {'results': [institution(lineage=['I1','I2'])]}, {'results': [institution('I2')]}])
    result=a.fetch(recipe(max_papers=3), tmp_path, client)
    assert len(result['works'])==3 and len(result['institutions'])==2
    assert client.calls[0][1]['cursor']=='*' and client.calls[1][1]['cursor']=='next'
    assert client.calls[0][1]['per-page']==100 and client.calls[0][1]['sort']=='cited_by_count:desc'
    assert 'sensitive-token' not in (tmp_path/'papers.json').read_text()

def test_add_papers_outside_cap_and_not_found(tmp_path, capsys):
    client=Fake([{'meta': {'count': 4, 'next_cursor': 'n'}, 'results': [work()]},
                 {'results': [work(8, publication_year=1990)]}, {'results': []}, {'results': [institution()]}])
    result=a.fetch(recipe(max_papers=1, add_papers=['W8', '10.1234/absent']), tmp_path, client)
    assert len(result['works'])==2 and result['works'][1]['added'] is True
    assert 'not found' in capsys.readouterr().out.lower()
    assert 'doi:' in client.calls[2][1]['filter']

def response(data):
    class Response(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *args): self.close()
    return Response(json.dumps(data).encode())

def test_retry_and_secret_errors(monkeypatch):
    calls=[]; sleeps=[]
    def open_url(req, timeout):
        calls.append(req.full_url)
        if len(calls)<3: raise urllib.error.HTTPError(req.full_url, 429, '', {}, io.BytesIO(b'key=sensitive-token'))
        return response({'meta': {}})
    c=a.Client('sensitive-token', open_url, sleeps.append)
    assert c.get('works')=={'meta': {}} and len(sleeps)==2
    assert all(url.startswith('https://api.openalex.org/') for url in calls)
    with pytest.raises(a.AtlasError): c.get('https://elsewhere.invalid/works')

@pytest.mark.parametrize('status,body,code', [(403,b'<html>proxy denied</html>',3), (401,b'{"error":"bad key"}',5), (403,b'{"error":"bad key"}',5)])
def test_check_codes(tmp_path, monkeypatch, capsys, status, body, code):
    monkeypatch.setenv('OPENALEX_API_KEY','sensitive-token')
    def fail(req, timeout): raise urllib.error.HTTPError(req.full_url,status,'sensitive-token',{},io.BytesIO(body))
    assert a.check(tmp_path, a.Client('sensitive-token', fail, lambda _: None))==code
    output=capsys.readouterr().out
    assert 'sensitive-token' not in output and len(output.strip().splitlines())==1

def test_check_missing_ok_and_dns(tmp_path, monkeypatch):
    monkeypatch.delenv('OPENALEX_API_KEY', raising=False)
    assert a.check(tmp_path)==4
    assert a.check(tmp_path, a.Client('k', lambda *args, **kwargs: response({})))==0
    def fail(*args, **kwargs): raise urllib.error.URLError('DNS k')
    assert a.check(tmp_path, a.Client('k', fail))==3

def test_retry_limit_and_redirect():
    calls=[]
    def fail(req, timeout):
        calls.append(1); raise urllib.error.HTTPError(req.full_url, 503, 'secret', {}, io.BytesIO(b'secret'))
    with pytest.raises(a.AtlasError): a.Client('secret', fail, lambda _: None).get('works')
    assert len(calls)==5
    handler=a.SafeRedirect()
    with pytest.raises(a.AtlasError): handler.redirect_request(None,None,302,'',{},'https://elsewhere.invalid/?api_key=secret')

def test_build_offline_escape_and_search_mismatch(tmp_path, monkeypatch):
    r=recipe(title='Reefs </script><img src=x onerror=alert(1)>', contact='javascript:alert(1)')
    data=bundle(r, [work(display_name='</script><script>alert(1)</script>')]); (tmp_path/'papers.json').write_text(json.dumps(data))
    monkeypatch.setattr(a.Client,'get',lambda *args: pytest.fail('build went online'))
    out=tmp_path/'atlas.html'; a.build(r,tmp_path,out)
    page=out.read_text()
    assert '&lt;/script&gt;' in page and '<img src=x' not in page
    assert 'Spotted a mistake?' not in page
    assert '<script src=' not in page and '<link rel="stylesheet"' not in page
    assert '\\u003c/script' in page
    assert 'fetch(' not in (ASSETS/'app.js').read_text()
    with pytest.raises(a.AtlasError, match='Collect them again'): a.build(recipe(search=['other']), tmp_path,out)

@pytest.mark.parametrize('contact,expected', [('help@example.org', True), ('https://example.org/contact?q=1&x=2',True), ('http://example.org',False), ('x@x',False)])
def test_contact(tmp_path, contact, expected):
    r=recipe(contact=contact); (tmp_path/'papers.json').write_text(json.dumps(bundle(r)))
    out=tmp_path/'atlas.html'; a.build(r,tmp_path,out)
    assert ('Spotted a mistake?' in out.read_text()) is expected


def test_resume_after_network_failure(tmp_path):
    class Interrupted(Fake):
        def get(self,path,params=None):
            if len(self.calls)==1: raise a.AtlasError('Network interrupted.',3)
            return super().get(path,params)
    c=Interrupted([{'meta':{'count':2,'next_cursor':'next'},'results':[work()]}])
    with pytest.raises(a.AtlasError): a.fetch(recipe(),tmp_path,c)
    state=json.loads((tmp_path/'fetch-state.json').read_text())
    assert state['cursor']=='next' and len(state['works'])==1
    c=Fake([{'meta':{'count':2,'next_cursor':None},'results':[work(2)]},{'results':[institution()]}])
    result=a.fetch(recipe(),tmp_path,c)
    assert c.calls[0][1]['cursor']=='next' and len(result['works'])==2


def test_key_file_precedence_and_never_in_outputs(tmp_path,monkeypatch,capsys):
    monkeypatch.chdir(tmp_path);monkeypatch.delenv('OPENALEX_API_KEY',raising=False)
    (tmp_path/'openalex-key.txt').write_text('sensitive-token')
    r=recipe(search=['sensitive-token'])
    c=Fake([{'meta':{'count':1}},{'meta':{'count':1}},
            {'group_by':[{'key':'F1','key_display_name':'sensitive-token','count':1}]}, {'group_by':[]}])
    a.count(r,c)
    assert 'sensitive-token' not in capsys.readouterr().out
    (tmp_path/'papers.json').write_text(json.dumps(bundle(recipe(),[work(display_name='sensitive-token') ])))
    a.sample(recipe(),tmp_path)
    assert 'sensitive-token' not in capsys.readouterr().out
    a.build(recipe(),tmp_path,tmp_path/'sensitive-token.html')
    assert 'sensitive-token' not in capsys.readouterr().out
    assert 'sensitive-token' not in (tmp_path/'sensitive-token.html').read_text()


def test_cap_report_includes_search_hits_also_explicitly_added(tmp_path,capsys):
    r=recipe(max_papers=1,add_papers=['W1'])
    data=bundle(r,[work(added=True)]);data['total_matching']=8
    (tmp_path/'papers.json').write_text(json.dumps(data))
    out=tmp_path/'out.html';a.build(r,tmp_path,out)
    assert 'down to 99 citations' in capsys.readouterr().out
    assert '"search_kept":1' in out.read_text()


def test_online_sample_uses_sample_without_cursor(tmp_path):
    c=Fake([{'results':[work()]},{'results':[work(2)]}])
    a.sample(recipe(),tmp_path,c)
    assert c.calls[1][1]['sample']==20 and c.calls[1][1]['seed']==7 and 'cursor' not in c.calls[1][1]

@pytest.mark.parametrize('mutation', [
    lambda d: d['works'][0]['authorships'][0]['author'].update(id=[]),
    lambda d: d['works'][0]['primary_topic'].update(display_name={}),
    lambda d: d['works'][0]['primary_location'].update(source='bad'),
    lambda d: d['works'][0].update(fwci=float('nan')),
    lambda d: d['institutions'][0].update(lineage=[3]),
    lambda d: d['works'][0]['authorships'][0]['institutions'][0].update(id={}),
])
def test_nested_load_validation(tmp_path,mutation):
    data=bundle();mutation(data);p=tmp_path/'bad.json';p.write_text(json.dumps(data))
    with pytest.raises(a.AtlasError): a.load_papers(p)


def test_invalid_contact_is_omitted():
    assert a.contact_html('https://[bad')==''


def test_completed_fetch_can_refresh(tmp_path):
    r=recipe(max_papers=1)
    replies=[{'meta':{'count':1,'next_cursor':None},'results':[work()]},{'results':[institution()]}]
    a.fetch(r,tmp_path,Fake(replies))
    fresh=Fake([{'meta':{'count':1,'next_cursor':None},'results':[work(cited_by_count=500)]},{'results':[institution()]}])
    assert a.fetch(r,tmp_path,fresh)['works'][0]['cited_by_count']==500


def test_cli_load_and_build_without_key(tmp_path):
    import os,subprocess,sys
    script=Path(a.__file__).resolve()
    env={k:v for k,v in os.environ.items() if k!='OPENALEX_API_KEY'}
    def run(*args):
        return subprocess.run([sys.executable,str(script),*map(str,args)],cwd=tmp_path,env=env,capture_output=True,text=True)
    (tmp_path/'input.json').write_text(json.dumps(bundle()))
    (tmp_path/'recipe.json').write_text(json.dumps(recipe()))
    assert run('load','input.json').returncode==0
    result=run('build','recipe.json','--out','atlas.html')
    assert result.returncode==0 and '2 papers; 1 institutions; 1 people; 1 countries.' in result.stdout
    assert (tmp_path/'atlas.html').is_file()


def test_json_proxy_403_is_network_blocked(tmp_path):
    def fail(req,timeout):
        raise urllib.error.HTTPError(req.full_url,403,'Forbidden',{},io.BytesIO(b'{"message":"Blocked by proxy"}'))
    assert a.check(tmp_path,a.Client('sensitive-token',fail))==3

@pytest.mark.parametrize('where',['fwci','latitude','longitude','cited_by_count'])
def test_enormous_numbers_fail_as_plain_validation_errors(tmp_path,where):
    data=bundle()
    if where in ('fwci','cited_by_count'): data['works'][0][where]=10**1000
    else: data['institutions'][0]['geo'][where]=10**1000
    p=tmp_path/'oversized.json';p.write_text(json.dumps(data))
    with pytest.raises(a.AtlasError): a.load_papers(p)


def test_contact_email_cannot_smuggle_a_query():
    assert a.contact_html('help@example.org?body=hello')==''
    assert a.contact_html('help..desk@example.org')==''
    assert 'mailto:help%3Fdesk@example.org' in a.contact_html('help?desk@example.org')


def missing(req, timeout):
    raise urllib.error.HTTPError(req.full_url,404,'',{},io.BytesIO(b'{"error":"not found"}'))

def test_check_tests_the_network_before_asking_for_a_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv('OPENALEX_API_KEY', raising=False)
    monkeypatch.chdir(tmp_path)
    def blocked(req, timeout): raise urllib.error.URLError('blocked')
    assert a.check(tmp_path, a.Client('', blocked))==3
    assert a.check(tmp_path, a.Client('', lambda *args, **kw: response({})))==4
    seen=[]
    def ok(req, timeout): seen.append(req.full_url); return response({})
    a.check(tmp_path, a.Client('', ok))
    assert 'api_key' not in seen[0]

def test_requests_only_the_fields_we_keep(tmp_path):
    c=Fake([{'meta': {'count': 1, 'next_cursor': None}, 'results': [work()]}, {'results': [work(8)]}, {'results': [institution()]}])
    a.fetch(recipe(add_papers=['W8']), tmp_path, c)
    for call in c.calls[:2]:
        assert 'authorships' in call[1]['select'] and 'abstract_inverted_index' not in call[1]['select']
    assert 'lineage' in c.calls[2][1]['select']

def test_deleted_and_merged_institutions_do_not_stop_the_run(tmp_path, capsys):
    w=work(); w['authorships'][0]['institutions']=[{'id':'https://openalex.org/I1'},{'id':'https://openalex.org/I2'},{'id':'https://openalex.org/I3'}]
    class Some(Fake):
        def get(self, path, params=None):
            if path.endswith('/I2'): raise a.AtlasError('gone', a.NOT_FOUND)
            if path.endswith('/I3'): return institution('https://openalex.org/I33', display_name='Merged University')
            return super().get(path, params)
    c=Some([{'meta': {'count': 1, 'next_cursor': None}, 'results': [w]}, {'results': [institution('https://openalex.org/I1')]}, {'results': [institution('https://openalex.org/I33')]}])
    result=a.fetch(recipe(), tmp_path, c)
    byid={i['id'].rsplit('/',1)[-1]:i for i in result['institutions']}
    assert byid['I3']['display_name']=='Merged University' and 'I2' not in byid
    assert '1 institution' in capsys.readouterr().out
    a.build(recipe(), tmp_path, tmp_path/'x.html')
    assert '"I2"' not in (tmp_path/'x.html').read_text()

def test_client_marks_404():
    with pytest.raises(a.AtlasError) as e: a.Client('k', missing).get('institutions/I9')
    assert e.value.code==a.NOT_FOUND

def test_link_round_trips_without_private_settings(capsys):
    import base64
    r=recipe(title='Récifs', contact='me@example.org', expect_people=['Someone'])
    url=a.collect_link(r)
    page, encoded=url.split('&check=')[0].split('#recipe=')
    assert page.startswith('https://') and '=' not in encoded
    value=json.loads(base64.urlsafe_b64decode(encoded+'='*(-len(encoded)%4)))
    assert value['title']=='Récifs' and 'contact' not in value and 'expect_people' not in value
    assert a.search_settings(a.validate_recipe(value))==a.search_settings(r)


def test_topics_listing_stays_short(capsys):
    topic=lambda n: {'id': f'https://openalex.org/T{n}', 'display_name': f'Topic {n}'}
    works=[work(i, display_name='Long title '*30, primary_topic=topic(1)) for i in range(1,13)]+[work(99, display_name='Lone stray '*30, primary_topic=topic(2))]
    a.topics(bundle(works=works))
    lines=capsys.readouterr().out.splitlines()
    assert lines[0]=='T1 | Topic 1 | 12 papers' and sum(l.startswith('  ') for l in lines)==3
    assert any(l.startswith('T2 | Topic 2 | 1 | Lone stray') for l in lines)
    assert max(map(len,lines))<160


def test_organisation_flag_survives_collection():
    w=work(); w['authorships'][0]['author']['type']='organization'
    assert a.slim_work(w)['authorships'][0]['author']['type']=='organization'


def test_report_shows_how_much_of_an_expected_person_is_there(tmp_path, capsys):
    a.atomic_json(tmp_path/'papers.json', bundle(recipe(expect_people=['Researcher One'])))
    a.build(recipe(expect_people=['Researcher One']), tmp_path, tmp_path/'x.html')
    out=capsys.readouterr().out
    assert 'Researcher One: 2 papers' in out and 'Reef study 1' in out

def test_errors_say_what_to_do(tmp_path, monkeypatch, capsys):
    (tmp_path/'r.json').write_text(json.dumps(recipe()))
    def run(*args):
        code=a.main([*map(str,args),'--work',str(tmp_path/'w')]); return code, capsys.readouterr().out
    code,out=run('build',tmp_path/'r.json'); assert code and 'No papers yet' in out
    code,out=run('build',tmp_path/'nothing.json'); assert code and 'nothing.json' in out
    (tmp_path/'p.json').write_text(json.dumps(bundle()))
    (tmp_path/'w').write_text('a file in the way')
    code,out=run('load',tmp_path/'p.json'); assert code and 'write' in out.lower()

def test_used_up_allowance_is_explained():
    def busy(req, timeout): raise urllib.error.HTTPError(req.full_url,429,'',{},io.BytesIO(b'{"error":"limit"}'))
    with pytest.raises(a.AtlasError) as e: a.Client('k', busy, lambda _: None).get('works')
    assert 'allowance' in str(e.value)

def test_link_carries_a_check_and_skips_defaults():
    url=a.collect_link(recipe())
    encoded,check=url.split('#recipe=')[1].split('&check=')
    assert check==a.link_check(encoded) and a.link_check(encoded)!=a.link_check(encoded[:-1]+('A' if encoded[-1]!='A' else 'B'))
    assert len(url)<260


def test_commas_inside_numbers_stay():
    assert a.clean_phrase('50,000  generations, "yeast"')=='50,000 generations yeast'

def test_page_counts_only_papers_the_search_missed(tmp_path):
    r=recipe(add_papers=['W1','W9'])
    data=bundle(r,[work(1,added=True),work(2),work(9,added=True)])
    a.atomic_json(tmp_path/'papers.json',data); a.build(r,tmp_path,tmp_path/'x.html')
    assert '"added_by_hand":1' in (tmp_path/'x.html').read_text()

def test_page_does_not_count_an_added_paper_that_was_dropped(tmp_path):
    r=recipe(add_papers=['W8','W9'],drop_papers=['W9'])
    data={**bundle(r,[work(1),work(8,added=True),work(9,added=True)]),'total_matching':1}
    a.atomic_json(tmp_path/'papers.json',data); a.build(r,tmp_path,tmp_path/'x.html')
    assert '"added_by_hand":1' in (tmp_path/'x.html').read_text()

def test_last_author_leads_is_on_or_off():
    assert recipe()['last_author_leads'] is False and recipe(last_author_leads=True)['last_author_leads'] is True
    with pytest.raises(a.AtlasError): recipe(last_author_leads='yes')

def test_report_says_where_an_expected_person_ranks(tmp_path, capsys):
    r=recipe(expect_people=['Researcher One'],last_author_leads=True)
    a.atomic_json(tmp_path/'papers.json',bundle(r)); a.build(r,tmp_path,tmp_path/'x.html')
    assert 'number 1 of 1 by citations' in capsys.readouterr().out

def test_link_leaves_out_settings_the_collector_does_not_use():
    assert a.collect_link(recipe(last_author_leads=True))==a.collect_link(recipe())

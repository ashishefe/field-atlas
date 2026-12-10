import copy
import itertools
import pytest
from counting import merge_people, merge_works, filter_corpus, assemble, unify_cities, pack_public
from test_atlas import recipe, work, institution


def authors(*names):
    return [{'author': {'id': aid, 'display_name': name, 'orcid': orcid}, 'institutions': [{'id':'I1'}]} for aid,name,orcid in names]

def test_people_compatible_names_and_group_guards():
    works=[work(1,authorships=authors(('A1','Robin Test', 'same'),('A9','Other Writer',None))),
           work(2,authorships=authors(('A2','R Test','same'),('A9','Other Writer',None))),
           work(3,authorships=authors(('A3','Riley Test','same'),('A9','Other Writer',None)))]
    _,report=merge_people(works)
    assert report['people_merged']==1
    works[1]['authorships'][0]['author']['orcid']='different'
    assert merge_people(works)[1]['people_merged']==0


def test_missing_author_record_cannot_bridge_distinct_authors():
    rows=[work(1,display_name='Long coral reef heat study',authorships=authors(('A1','First Writer',None))),
          work(2,display_name='Long coral reef heat study',authorships=[]),
          work(3,display_name='Long coral reef heat study',authorships=authors(('A2','Other Person',None)))]
    for permutation in itertools.permutations(rows):
        assert len(merge_works(list(permutation))[0])==2


def test_distinct_journal_dois_and_commentary_stay_apart():
    rows=[work(1,display_name='Coral reef response to extreme heat',doi='10.1234/a'),
          work(2,display_name='Coral reef response to extreme heat',doi='10.1234/b'),
          work(3,display_name='Comment on coral reef response to extreme heat')]
    assert len(merge_works(rows)[0])==3


def test_filters_and_added_overrides():
    rows=[work(),work(2,primary_topic=None),work(3,added=True,publication_year=1990),work(4,added=True)]
    atlas,ps,c=assemble(rows,{'I1':institution()},recipe(drop_topics=['T1','none'],drop_papers=['W4']), '2026-12-10',4)
    assert [p['id'] for p in ps]==['W3']
    assert c['recipe_drops']=={'topics':2,'papers':1}
    assert atlas['meta']['first_year']==1990


def test_groups_one_per_paper_and_other_topics():
    rows=[work(),work(2,primary_topic={'id':'T2','display_name':'Other subject'}),work(3,primary_topic=None)]
    atlas,ps,_=assemble(rows,{'I1':institution()},recipe(topic_groups={'Heat':['T1']}),'2026-12-10',3)
    assert [p['t'] for p in ps]==[[0],[-1],[-1]]
    assert [t['papers'] for t in atlas['themes']]==[1,2]
    assert sum(t['papers'] for t in atlas['themes'])==3


def test_top_ten_topics():
    rows=[work(i,primary_topic={'id':f'T{i}','display_name':f'Subject {i:02d}'}) for i in range(12)]
    atlas,ps,_=assemble(rows,{'I1':institution()},recipe(),'2026-12-10',12)
    assert len(atlas['themes'])==11 and atlas['themes'][-1]['papers']==2


def test_cities_alias_accents_and_distance():
    insts={str(i):institution(str(i),country_code='US',geo={'city':city,'region':region,'latitude':lat,'longitude':lng}) for i,(city,region,lat,lng) in enumerate([
        ('Portland','Maine',43.6,-70.2),('Portland','Oregon',45.5,-122.6),('Montréal','Quebec',45.5,-73.5),('Montreal','Quebec',45.5,-73.5),('Montreal','Quebec',45.5,-73.5),('Mangalore',None,12.9,74.8),('Mangaluru',None,12.9,74.8),('Mangaluru',None,12.9,74.8)])}
    original=copy.deepcopy(insts)
    result=unify_cities(insts)
    assert result['0']['geo']['city']=='Portland, Maine' and result['1']['geo']['city']=='Portland, Oregon'
    assert result['2']['geo']['city']=='Montreal' and result['5']['geo']['city']=='Mangaluru'
    assert insts==original


@pytest.mark.parametrize('citations,n,expected', [(499,1,0),(500,10,1),(500,11,0)])
def test_people_single_paper_rule(citations,n,expected):
    row=work(cited_by_count=citations,authorships=authors(*[(f'A{i}',f'Writer {i}',None) for i in range(n)]))
    atlas,ps,_=assemble([row],{'I1':institution()},recipe(),'2026-12-10',1)
    assert len(atlas['people'])==(n if expected else 0)


def test_paper_versions_max_citations_and_latest_home():
    a=work(1,display_name='A long coral reef study',publication_year=2024,cited_by_count=400)
    b=work(2,display_name='A long coral reef study',publication_year=2025,cited_by_count=200,primary_location={'source': {'id':'S2','type':'repository','display_name':'Archive'}})
    papers,report=merge_works([a,b])
    assert len(papers)==1 and papers[0]['cited_by_count']==400 and papers[0]['id']==a['id']


def test_fractional_shares_and_pack():
    au=authors(('A1','Researcher One',None));au[0]['institutions'].append({'id':'I2'})
    rows=[work(1,authorships=au),work(2,authorships=au)]
    atlas,ps,c=assemble(rows,{'I1':institution(),'I2':institution('I2',display_name='Other University')},recipe(),'2026-12-10',2)
    assert sum(h['citations'] for h in atlas['hubs'])==197
    assert atlas['people'][0]['citations']==197
    packed,wire=pack_public(atlas,ps)
    assert 'origin' not in packed['meta']['paper_columns'] and len(wire)==2


@pytest.mark.parametrize('title', ['Decision letter for "Reef growth"', 'Review for "Reef growth"', 'Author response for "Reef growth"',
    'Author response: Reef growth', 'Decision letter: Reef growth', 'Editorial evaluation: Reef growth', 'Faculty Opinions recommendation of Reef growth.',
    'Data from: Reef growth', 'Dataset for: Reef growth', 'Meeting Abstracts from the 5th Reef Conference'])
def test_letters_and_data_records_are_not_papers(title):
    from counting import filter_corpus
    assert filter_corpus([work(display_name=title)])[0]==[]


@pytest.mark.parametrize('title', ['Reviewing reef growth', 'Review for policymakers of reef growth', 'Data from reefs show growth', 'Decisions about reefs'])
def test_ordinary_titles_survive_the_letter_rule(title):
    from counting import filter_corpus
    assert len(filter_corpus([work(display_name=title)])[0])==1


def test_grant_and_journal_names_lose_html_codes():
    w=work(awards=[{'id':'G1','display_name':'Evolution of &quot;arrive and survive&quot; &amp; more','funder_id':'F1','funder_display_name':'Fund'}])
    w['primary_location']['source']['display_name']='Science &amp; Reefs'
    _,papers,_=assemble([w],{'I1':institution()},recipe(),'2026-12-10',1)
    assert papers[0]['aw'][0]['name']=='Evolution of "arrive and survive" & more'
    assert papers[0]['source']=='Science & Reefs'


def author(i, name, orcid=None, **kw):
    return {'author': {'id': i, 'display_name': name, 'orcid': orcid, **kw}, 'institutions': [{'id': 'I1'}]}


def test_two_authors_of_one_paper_stay_two_people():
    w=work(authorships=[author('A1','Wei Wang','X'), author('A2','Wei Wang','Y'), author('A3','Other Writer')])
    assert merge_people([w])[1]['people_merged']==0


def test_vowel_marks_keep_indian_names_apart():
    rows=[work(1,authorships=[author('A1','किरण शर्मा'),author('A3','Other Writer')]),
          work(2,authorships=[author('A2','करण शर्मा'),author('A3','Other Writer')])]
    assert merge_people(rows)[1]['people_merged']==0
    from counting import normalise
    assert normalise('किरण शर्मा')!=normalise('करण शर्मा') and len(normalise('किरण शर्मा').split())==2
    assert normalise('José Müller')=='jose muller'


def test_same_name_needs_a_shared_city_or_family():
    from counting import group_same_name_hubs
    def inst(i, city, lineage=None, name='Presidency University'):
        return institution(i, display_name=name, country_code='IN', lineage=lineage or [i], geo={'city': city, 'latitude': 1, 'longitude': 1})
    def group(*rows):
        table={r['id']: r for r in rows}
        return group_same_name_hubs({i: i for i in table}, table, set(table))[0]
    assert group(inst('I1','Kolkata'),inst('I2','Bengaluru'))=={'I1':'I1','I2':'I2'}
    assert group(inst('I1','Kolkata'),inst('I2','Kolkata'))=={'I1':'I1','I2':'I1'}
    assert group(inst('I1','Kolkata'),inst('I2','Bengaluru',['I2','I1']))=={'I1':'I1','I2':'I1'}


def test_parent_without_a_name_does_not_stop_the_build():
    from counting import rollup_institutions
    assert rollup_institutions({'I1': institution('I1',lineage=['I1','I2']),'I2': institution('I2',display_name=None)})[0]


def test_editions_of_a_book_stay_apart():
    book=dict(type='book',display_name='Handbook of Coral Reef Ecology')
    rows=[work(1,publication_year=2018,doi='10.1234/a',**book),work(2,publication_year=2025,doi='10.1234/b',**book)]
    assert len(merge_works(rows)[0])==2


def test_tied_home_prefers_a_university_then_the_first_listed():
    from counting import assign_homes
    table={'I1': institution('I1',type='funder'),'I5': institution('I5'),'I7': institution('I7')}
    def home(*ids):
        w=work(authorships=[{'author': {'id':'A1','display_name':'One Person'},'institutions': [{'id': i} for i in ids]}])
        return assign_homes([w],{i: i for i in table},table)[0]['A1']
    assert home('I1','I7','I5')=='I7'
    assert home('I5','I7')=='I5'


def test_books_without_a_listed_source_count():
    book=work(type='book',doi='10.1234/book',primary_location={'source': None})
    assert len(filter_corpus([book])[0])==1
    assert filter_corpus([work(type='preprint',primary_location={'source': None})])[0]==[]


def test_letters_with_strokes_fold_to_plain_ones():
    from counting import normalise
    assert normalise('Łukasz Sørensen Đặng')=='lukasz sorensen dang'


def test_one_recent_paper_does_not_move_a_person():
    from counting import assign_homes
    def on(year, *ids): return work(publication_year=year,authorships=[{'author': {'id':'A1','display_name':'One Person'},'institutions': [{'id': i} for i in ids]}])
    assert assign_homes([on(2016,'I9'),on(2017,'I9'),on(2018,'I9'),on(2024,'I1'),on(2024,'I1'),on(2026,'I2')],{})[0]['A1']=='I1'
    assert assign_homes([on(2024,'I1'),on(2026,'I2')],{})[0]['A1']=='I2'


def test_proceedings_volumes_are_not_papers_but_books_are():
    from counting import filter_corpus
    rows = [work(id=f'W{i}', type='book', doi=f'10.1/{i}', primary_location=None, display_name=t) for i, t in enumerate([
        'Proceedings of the Twenty-Eighth International Joint Conference on Artificial Intelligence',
        'The Fifth International Conference on Distributed Artificial Intelligence', 'Automation Anxiety: Why and How to Save Work'])]
    assert [w['id'] for w in filter_corpus(rows)[0]] == ['W2']


def test_the_main_city_keeps_its_plain_name():
    from counting import unify_cities
    ny = {f"N{i}": {"id": f"N{i}", "display_name": "x", "country_code": "US", "geo": {"city": "New York", "region": "New York", "latitude": 40.7, "longitude": -74.0}} for i in range(5)}
    ny["N5"] = {"id": "N5", "display_name": "x", "country_code": "US", "geo": {"city": "New York", "region": None, "latitude": 40.7, "longitude": -74.0}}
    far = {"F": {"id": "F", "display_name": "x", "country_code": "US", "geo": {"city": "New York", "region": "Texas", "latitude": 32.1, "longitude": -95.7}}}
    cities = {k: v["geo"]["city"] for k, v in unify_cities({**ny, **far}).items()}
    assert cities["F"] == "New York, Texas" and {cities[k] for k in ny} == {"New York"}


def test_papers_led_are_those_signed_last():
    from counting import assemble
    a, b, c = ('A1', 'Robin Leader', None), ('A2', 'Student Writer', None), ('A3', 'Reef Research Consortium', None)
    rows = [work(1, authorships=authors(b, a)), work(2, display_name='Other coral heat', authorships=authors(b, a)),
            work(3, display_name='Alone with corals', authorships=authors(a)), work(4, display_name='Signed by a body', authorships=authors(a, b, c)),
            work(5, display_name='Cut short at a hundred', authorships=authors(b, a), is_authors_truncated=True)]
    atlas, papers, _ = assemble(rows, {'I1': institution()}, recipe(last_author_leads=True), '2026-12-10', 5)
    led = {p['name']: sorted(papers[i]['id'] for i in p['led']) for p in atlas['people']}
    assert led == {'Robin Leader': ['W1', 'W2'], 'Student Writer': []}
    assert atlas['meta']['last_author_leads'] is True
    plain, _, _ = assemble(rows, {'I1': institution()}, recipe(), '2026-12-10', 5)
    assert all('led' not in p for p in plain['people'])


def test_a_last_author_without_a_profile_leads_nothing_for_others():
    from counting import assemble
    rows = [work(i, display_name=f'Coral heat {w}', authorships=authors(('A1', 'Robin Middle', None)) * 1 + [{'author': {'id': None, 'display_name': 'Unknown Head'}, 'institutions': []}]) for i, w in [(1, 'one'), (2, 'two')]]
    atlas, _, _ = assemble(rows, {'I1': institution()}, recipe(last_author_leads=True), '2026-12-10', 2)
    assert atlas['people'][0]['led'] == []


def test_two_editions_of_one_paper_are_one_paper_led():
    from counting import assemble
    b, a = ('A2', 'Student Writer', None), ('A1', 'Robin Leader', None)
    rows = [work(i, display_name='Coral reef response to extreme heat', doi=f'10.1234/{i}', authorships=authors(b, a)) for i in (1, 2)]
    atlas, papers, _ = assemble(rows, {'I1': institution()}, recipe(last_author_leads=True), '2026-12-10', 2)
    assert len(papers) == 2
    assert [len(p['led']) for p in atlas['people'] if p['name'] == 'Robin Leader'] == [1]

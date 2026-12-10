from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'skill/field-atlas/assets'
def run_js(tmp_path,code):
    path=tmp_path/'assertions.js';path.write_text(code)
    result=subprocess.run(['node','tests/ui-harness.js',str(path)],cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0,result.stderr

def test_citation_default_and_papers_control(tmp_path):
    run_js(tmp_path, """
      papers=[{h:['U','V'],c:100},{h:['U'],c:10}];
      const h=hubStats({id:'U'},[0,1]);
      assert.equal(h.citations,60);
      assert.equal(rankMetric(h),60);
      papers=[{h:['U'],c:1},{h:['U'],c:1},{h:['U'],c:90}];filtered=[0,1,2];
      assert.equal(rankPeople([{id:'a',papers:[0,1],citations:2},{id:'b',papers:[2],citations:90}])[0].id,'b');
      nodes.rank.value='papers';
      assert.equal(rankMetric(h),2);
      assert.equal(rankPeople([{id:'a',papers:[0,1],citations:2},{id:'b',papers:[2],citations:90}])[0].id,'a');
    """)
    html=(ASSETS / 'page.html').read_text()
    assert 'id="rank"' in html and 'Ranked by' in html
    assert 'Bigger circles draw more citations' in html

def test_accent_case_search_hub_paper_and_person(tmp_path):
    run_js(tmp_path, """
      atlas={meta:{first_year:2016,last_year:2026}};
      personById={A:{name:'Réne Writer'}}; hubById={U:{name:'Université de Paris'}};
      nodes.search.value='WRITER';
      assert.equal(matches({title:'Robots',a:['A'],h:['U'],y:2025,t:[]}),true);
      nodes.search.value='UNIVERSITE';
      assert.equal(matches({title:'Robots',a:[],h:['U'],y:2025,t:[]}),true);
      nodes.search.value='economie';
      assert.equal(matches({title:'Économie and robots',a:[],h:[],y:2025,t:[]}),true);
      assert.equal(foldSearch('Réne Writer'),'rene writer');
    """)

def test_singular_rows_papers_and_shared_counts(tmp_path):
    run_js(tmp_path, """
      const hub=hubButton({id:'U',name:'Hub',citations:1,raw:1});
      assert.match(hub,/1 citation</); assert.match(hub,/1 paper</);
      papers=[{h:['U'],c:1}];filtered=[0];
      const person=personRow({id:'A',name:'Author',papers:[0],citations:1});
      assert.match(person,/1 citation</); assert.match(person,/1 paper</);
      papers=[{id:'P',title:'Study',y:2026,c:1}];
      assert.match(paperList([0]),/1 citation</);
      assert.equal(quantity(0,'paper'),'0 papers');
      assert.equal(quantity(1,'person','people'),'1 person');
    """)

def test_choices_appear_only_when_they_matter(tmp_path):
    run_js(tmp_path, """
      $('more-choices').hidden=true;
      showChoices();assert.equal(choiceCount(),0);assert.equal(nodes['start-over'].hidden,true);
      assert.equal(nodes['country-text'].textContent,'anywhere');assert.equal(nodes['more-toggle'].textContent,'More choices');
      nodes.country.value='IN'; nodes.theme.value='0'; nodes.search.value=' robots ';
      nodes.time.value='5'; nodes.notable.checked=true;
      showChoices(); assert.equal(choiceCount(),5); assert.equal(nodes['start-over'].hidden,false);
      assert.equal(nodes['more-toggle'].textContent,'More choices (2 on)');
      atlas={hubs:[{country_code:'IN',city:'Pune',papers:[0]},{country_code:'IN',city:'Delhi',papers:[1]},{country_code:'SG',city:'Singapore',papers:[2]}]};
      nodes.country.value='';updateCities();assert.equal(nodes['city-part'].hidden,true);
      nodes.country.value='IN';updateCities();assert.equal(nodes['city-part'].hidden,false);
      nodes.country.value='SG';updateCities();assert.equal(nodes['city-part'].hidden,true);
    """)
    html=(ASSETS / 'page.html').read_text()
    assert '<span id="city-part" hidden>' in html and '<div id="more-choices" hidden>' in html

def test_search_matches_word_starts_and_initials_and_opens_the_right_list(tmp_path):
    run_js(tmp_path, """
      assert.equal(startsWord('Robin Test','mit'),false);assert.equal(startsWord('Test, Robin','robin'),true);
      assert.equal(hubMatches('Massachusetts Institute of Technology','mit'),true);
      assert.equal(hubMatches('London School of Economics and Political Science','lse'),true);
      assert.equal(hubMatches('Harvard University','mit'),false);
      atlas={hubs:[{name:'Massachusetts Institute of Technology'},{name:'Stanford University'}],people:[{name:'Robin Example'},{name:'Mit Person'}]};
      assert.equal(viewForSearch('mit'),'hubs');assert.equal(viewForSearch('example'),'people');
      assert.equal(viewForSearch('stanf'),'hubs');assert.equal(viewForSearch('wage polarization'),'papers');
    """)

def test_concentration_row_panel_and_plain_tooltips(tmp_path):
    run_js(tmp_path, """
      papers=[{title:'Leading paper',h:['U','V'],a:['A'],c:90,t:[]},{title:'Other paper',h:['U'],a:['B'],c:5,t:[]}];
      atlas={author_names:{A:'First Researcher',B:'Other Researcher'},themes:[]};
      const h=hubStats({id:'U',name:'Hub',children:[],people:[]},[0,1]);
      assert.equal(h.topPaperShare,.9);assert.equal(h.topPerson.name,'First Researcher');assert.equal(h.topPerson.share,.9);
      assert.match(hubButton(h),/90% from one paper/);assert.equal(hubButton({...h,topPaperShare:.2}).includes('one paper'),false);
      viewHubs=[h];hubById={U:h};openHub('U',false);
      assert.match(nodes['panel-content'].innerHTML,/90% of them come from one paper/);
      assert.match(nodes['panel-content'].innerHTML,/Leading paper/);
      assert.match(nodes['panel-content'].innerHTML,/Most belong to papers by First Researcher/);
      const zero=hubStats({id:'Z'},[]);assert.equal(zero.topPaperShare,0);
    """)

def test_people_totals_and_ranking_follow_all_active_paper_filters(tmp_path):
    run_js(tmp_path, """
      atlas={meta:{first_year:2016,last_year:2026}};
      hubById={U:{country_code:'IN',city:'Pune'},V:{country_code:'US',city:'Boston'}};
      papers=[{id:'W2991532994',title:'Robots',y:2019,h:['V'],a:['A'],t:[0],n:true,c:1090},
              {id:'W7118352593',title:'AI',y:2026,h:['U'],a:['B'],t:[1],n:false,c:2},
              {id:'new',title:'AI',y:2026,h:['U'],a:['A'],t:[1],n:true,c:1}];
      const people=[{id:'A',name:'First',papers:[0,2],citations:1091},{id:'B',name:'Other',papers:[1],citations:2}];
      const refresh=()=>{filtered=papers.map((p,i)=>matches(p)?i:-1).filter(i=>i>=0);};
      refresh();assert.equal(rankPeople(people)[0].id,'A');
      nodes.time.value='5';refresh();assert.equal(rankPeople(people)[0].id,'B');
      assert.match(personRow(people[0]),/1 citation<small>1 paper/);
      nodes.time.value='all';nodes.theme.value='1';refresh();assert.equal(rankPeople(people)[0].id,'B');
      nodes.theme.value='';nodes.country.value='IN';refresh();assert.equal(rankPeople(people)[0].id,'B');
      nodes.country.value='';nodes.city.value='Pune';refresh();assert.equal(rankPeople(people)[0].id,'B');
      nodes.city.value='';nodes.notable.checked=true;nodes.time.value='5';refresh();
      assert.equal(rankPeople(people).length,1);assert.equal(rankPeople(people)[0].id,'A');
      personById={A:{...people[0],funders:{},coauthors:[],awards:[]}};openPerson('A',false);
      assert.match(nodes['panel-content'].innerHTML,/1,091 citations across 2 papers in this atlas/);
      assert.match(nodes['panel-content'].innerHTML,/1 paper with 1 citation fits your choices/);
    """)

def test_map_area_tracks_value_relative_to_largest_hub_and_big_circles_draw_first(tmp_path):
    run_js(tmp_path, """
      const hubs=[{id:'small',citations:1},{id:'large',citations:10000},{id:'medium',citations:2500}];
      assert.equal(markerHubs(hubs).map(h=>h.id).join(','),'large,medium,small');
      assert.equal(markerRadius(0),3);assert.equal(markerRadius(10000),28);
      assert.equal(markerRadius(2500),15.5);
      assert.ok(markerRadius(1)<3.3);
      assert.equal(hubs[0].id,'small');
    """)
    js=(ASSETS/'app.js').read_text()
    assert 'for(const h of markerHubs(viewHubs))' in js
    assert 'radius:markerRadius(rankMetric(h))' in js
    assert 'fillOpacity:.3' in js

def test_one_researcher_message_includes_exact_seventy_percent(tmp_path):
    run_js(tmp_path, """
      atlas={author_names:{A:'Seven Paper Author'},themes:[]};
      papers=Array.from({length:10},(_,i)=>({title:'Paper '+i,h:['U','V','W'],a:[i<7?'A':'B'],c:1,t:[]}));
      const h=hubStats({id:'U',name:'Hub',children:[],people:[]},papers.map((p,i)=>i));
      viewHubs=[h];hubById={U:h};openHub('U',false);
      assert.match(nodes['panel-content'].innerHTML,/Most belong to papers by Seven Paper Author/);
    """)


def test_storage_and_history_failures_are_harmless(tmp_path):
    run_js(tmp_path,"""
      history.replaceState=()=>{throw Error('sandbox history')};
      localStorage.setItem=()=>{throw Error('sandbox storage')};
      setDark(true);writeAddress();
      assert.equal(nodes.dark.title,'');
    """)


def test_inline_page_resources_and_malicious_data(tmp_path):
    import json,re
    from html.parser import HTMLParser
    import atlas as a
    from test_atlas import recipe,bundle,work
    r=recipe(title='A <title> & "quote"',description='</script><img src=https://evil.invalid/x>',topic_groups={'Heat <img onerror=x>':['T1']})
    (tmp_path/'papers.json').write_text(json.dumps(bundle(r,[work(display_name='</script><img src=https://evil.invalid/x>') ])))
    out=a.build(r,tmp_path,tmp_path/'check.html');text=out.read_text()
    class Loads(HTMLParser):
        def handle_starttag(self,tag,attrs):
            attrs=dict(attrs)
            if tag in ['script','img','iframe','object','link']:
                for key in ['src','href','data']:
                    if key in attrs: assert attrs[key].startswith(('data:','#')),(tag,attrs)
    Loads().feed(text)
    assert '<title>A &lt;title&gt; &amp; &quot;quote&quot;</title>' in text
    match=re.search(r'<script id="atlas-data" type="application/json">([\s\S]*?)</script>',text)
    assert match and '<' not in match[1]
    assert json.loads(match[1])['atlas']['meta']['title']==r['title']
    assert all(url.startswith(('data:','#')) for url in re.findall(r'url\([\"\']?([^\)\"\']+)',(ASSETS/'leaflet.css').read_text()))
    assert "connect-src 'none'" in text and 'noscript' in text


def test_full_bootstrap_with_sandboxed_storage_and_history(tmp_path):
    import json
    import atlas as a
    from test_atlas import recipe,work,institution
    from counting import assemble,pack_public
    atlas,papers,_=assemble([work(),work(2)],{'I1':institution()},recipe(),'2026-12-10',2)
    atlas['meta'].update(authorships_truncated=0,lowest_citations=98)
    packed,rows=pack_public(atlas,papers)
    data=json.dumps({'atlas':packed,'papers':rows})
    code=r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert/strict');
const nodes={};
const node=id=>nodes[id]??=( {value:'',checked:false,textContent:'',innerHTML:'',hidden:false,options:[],
  classList:{toggle(){},contains(){return false},add(){}},setAttribute(){},getAttribute(){return ''},
  replaceChildren(...items){this.options=items.flatMap(i=>i.items||[i]);},addEventListener(){}} );
node('time').value='all';node('rank').value='citations';node('atlas-data').textContent=DATA;
const context=vm.createContext({console,URL,URLSearchParams,setTimeout,clearTimeout,window:{},
  location:{search:'',pathname:'/atlas.html',hash:''}, history:{replaceState(){throw Error('blocked')}},
  localStorage:{getItem(){throw Error('blocked')},setItem(){throw Error('blocked')}},
  getComputedStyle:()=>({getPropertyValue:()=>''}),Option:function(text,value){return {textContent:text,value};},
  document:{getElementById:node,documentElement:{dataset:{}},body:node('body'),addEventListener(){},querySelectorAll:()=>[],
    createElement:()=>({items:[],append(...items){this.items.push(...items)}})},
  fetch:()=>{throw Error('network request')}});
vm.runInContext(fs.readFileSync('skill/field-atlas/assets/app.js','utf8'),context);
assert.equal(nodes.status.textContent,'2 papers, 1 institution');
assert.match(nodes.list.innerHTML,/Reef University/);assert.match(nodes['counting-content'].innerHTML,/in their title or abstract/);
assert.equal(nodes['count-people'].textContent,'1');
console.log('bootstrap passed');
'''.replace('DATA',json.dumps(data))
    result=subprocess.run(['node','-e',code],cwd=ROOT,capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_explicit_addition_without_known_year_shows_in_all_years(tmp_path):
    run_js(tmp_path,"""
      atlas={meta:{first_year:2016,last_year:2026}};
      const paper={id:'W1',title:'Study',y:null,a:[],h:[],t:[],n:false};
      assert.equal(matches(paper),true);
      nodes.time.value='5';assert.equal(matches(paper),false);
    """)


LEADERS="""
  atlas={meta:{first_year:2016,last_year:2026,last_author_leads:true},hubs:[],people:[],themes:[]};
  papers=[{id:'p0',y:2018,c:500,h:['U'],a:['S','L'],t:[]},{id:'p1',y:2020,c:1,h:['U'],a:['S','L'],t:[]},{id:'p2',y:2025,c:1,h:['U'],a:['L','M'],t:[]},{id:'p3',y:2026,c:9,h:['U'],a:['L','M'],t:[]},{id:'p4',y:2026,c:0,h:['U'],a:['S','L'],t:[]}];
  atlas.people=[{id:'S',name:'Sam Student',home:'U',papers:[0,1,4],led:[]},{id:'L',name:'Lee Head',home:'U',papers:[0,1,2,3,4],led:[0,1,4]},{id:'M',name:'Mo Head',home:'U',papers:[2,3],led:[2,3]}];
  for(const p of atlas.people){p.funders={};p.coauthors=[];p.awards=[];p.citations=1;personById[p.id]=p;}
  const U={id:'U',name:'Reef University',country_code:'IN',country:'India',people:['S','L','M'],papers:[0,1,2,3,4],children:[]};atlas.hubs=[U];hubById.U=U;
  view='people';nodes.who={...nodes.who,value:'leaders'};
"""

def test_group_leaders_come_first_and_can_be_switched_off(tmp_path):
    run_js(tmp_path,LEADERS+"""
      render();assert.equal(viewPeople.map(p=>p.id).join(),'L,M');
      assert.match(nodes.list.innerHTML,/3 papers led<small>of 5 here, latest 2026/);
      assert.equal(nodes['who-part'].hidden,false);assert.equal(nodes['rank-part'].hidden,true);
      nodes.who.value='everyone';render();assert.equal(viewPeople.length,3);assert.equal(nodes['rank-part'].hidden,false);
    """)

def test_search_looks_through_everyone(tmp_path):
    run_js(tmp_path,LEADERS+"""
      nodes.search.value='Student';render();assert.equal(viewPeople[0].id,'S');assert.equal(nodes['who-part'].hidden,true);
    """)

def test_years_filter_counts_only_papers_led_in_those_years(tmp_path):
    run_js(tmp_path,LEADERS+"""
      nodes.time.value='5';render();assert.equal(viewPeople.map(p=>p.id).join(),'M,L');
    """)

def test_institution_and_person_panels_name_the_leaders(tmp_path):
    run_js(tmp_path,LEADERS+"""
      render();openHub('U',false);const html=nodes['panel-content'].innerHTML;
      assert.ok(html.indexOf('Likely group leaders')<html.lastIndexOf('Lee Head'));assert.ok(html.indexOf('Other people')<html.indexOf('Sam Student'));
      openPerson('L',false);assert.match(nodes['panel-content'].innerHTML,/last author on 3 of these papers, most recently in 2026/);
    """)

def test_without_the_setting_nothing_changes(tmp_path):
    run_js(tmp_path,LEADERS+"""
      atlas.meta.last_author_leads=false;render();assert.equal(viewPeople.length,3);assert.equal(nodes['who-part'].hidden,true);
    """)

def test_city_search_finds_people_there_under_old_and_new_names(tmp_path):
    run_js(tmp_path,LEADERS+"""
      U.city='Bengaluru';
      for(const q of ['Bangalore','Bengaluru']){
        nodes.search.value=q;render();
        assert.equal(viewHubs.length,1,q);assert.equal(viewPeople.map(p=>p.id).join(),'L,M',q);
        assert.equal(nodes['who-part'].hidden,false);assert.equal(viewForSearch(foldSearch(q)),'hubs');
      }
      nodes.search.value='Chennai';render();assert.equal(viewHubs.length,0);
      U.city='Pune';U.campuses=[{city:'Mumbai',papers:[0]}];nodes.search.value='Bombay';render();assert.equal(viewHubs.length,1);
    """)

def test_a_city_that_begins_someones_name_keeps_the_leaders(tmp_path):
    run_js(tmp_path,LEADERS+"""
      U.city='Pune';personById.S.name='Puneeth Student';
      const ids=q=>{nodes.search.value=q;render();return viewPeople.map(p=>p.id).join();};
      assert.equal(ids('Pune'),'L,M');assert.equal(nodes['who-part'].hidden,false);
      assert.equal(ids('Puneeth')[0],'S');assert.equal(nodes['who-part'].hidden,true);
      personById.S.name='Sam Pune';assert.equal(ids('Pune'),'S,L,M');
    """)

def test_place_search_takes_long_initials_and_place_names_together(tmp_path):
    run_js(tmp_path,"""
      const j={name:'Jawaharlal Nehru Centre for Advanced Scientific Research',city:'Bengaluru',country:'India'};
      for(const q of ['jncasr','jncasr bangalore','bengaluru india','nehru india'])assert.ok(placeMatches(j,q),q);
      const i={name:'Indian Institute of Science Education and Research Pune',city:'Pune',country:'India'};
      for(const q of ['iiser pune','pune india','iiser'])assert.ok(placeMatches(i,q),q);
      for(const q of ['iiser mohali','science bangalore'])assert.ok(!placeMatches(i,q),q);
      assert.ok(placeMatches({name:'Cooper Union',city:'New York, NY',country:'United States'},'new york'));
    """)

def test_topic_words_do_not_match_the_start_of_a_city(tmp_path):
    run_js(tmp_path,"""
      assert.ok(!placeMatches({name:'University of Utah',city:'Salt Lake City'},'salt'));
      assert.ok(!placeMatches({name:'University of Miami',city:'Coral Gables'},'coral'));
      assert.ok(placeMatches({name:'University of Utah',city:'Salt Lake City'},'salt lake city'));
    """)

def test_leader_rows_handle_missing_years_and_panels(tmp_path):
    run_js(tmp_path,LEADERS+"""
      for(const p of papers)p.y=null;render();
      assert.match(nodes.list.innerHTML,/<small>of 5 here<\\/small>/);openPerson('L',false);
      assert.doesNotMatch(nodes['panel-content'].innerHTML,/most recently in/);
      openHub('U',false);assert.match(nodes['panel-content'].innerHTML,/of 5 in this atlas/);
    """)

def test_usual_country_names_work_after_a_city(tmp_path):
    run_js(tmp_path,"""
      const at=(city,country,country_code)=>({name:'Some University',city,country,country_code});
      for(const [h,q] of [[at('Boston','United States','US'),'Boston, USA'],[at('Oxford','United Kingdom','GB'),'Oxford, UK'],[at('Edinburgh','United Kingdom','GB'),'Edinburgh, Scotland'],
        [at('Utrecht','The Netherlands','NL'),'Utrecht, Netherlands'],[at('Utrecht','The Netherlands','NL'),'Utrecht, The Netherlands'],[at('Prague','Czechia','CZ'),'Prague, Czech Republic'],
        [at('Istanbul','Türkiye','TR'),'Istanbul, Turkey'],[at('Washington','United States','US'),'Washington, D.C.'],[at('Washington','United States','US'),'Washington DC'],[at('Boston','United States','US'),'Some University, USA']])
        assert.ok(placeMatches(h,foldSearch(q)),q);
      assert.ok(!placeMatches(at('Cambridge','United States','US'),foldSearch('Cambridge, UK')));
    """)

PLACES=LEADERS+"""
  const V={id:'V',name:'Coral Institute',city:'Leeds',country:'United Kingdom',country_code:'GB',people:['M'],papers:[2,3],children:[]};
  U.city='Pune';atlas.hubs.push(V);hubById.V=V;personById.M.home='V';for(const i of [2,3])papers[i].h=['U','V'];
"""

def test_a_city_search_lists_only_leaders_based_there(tmp_path):
    run_js(tmp_path,PLACES+"""
      const ids=q=>{nodes.search.value=q;render();return viewPeople.map(p=>p.id).join();};
      assert.equal(ids('Pune'),'L');assert.equal(ids('Leeds'),'M');assert.equal(ids('Reef University'),'L');
      papers[0].title='Coral heat';assert.equal(ids('coral'),'M,L');
    """)

def test_mixed_lists_are_called_people(tmp_path):
    run_js(tmp_path,LEADERS+"""
      U.city='Pune';personById.S.name='Sam Pune';listLimit=1;nodes.search.value='Pune';render();
      assert.match(nodes.list.innerHTML,/Show 2 more people/);
      personById.S.name='Sam Student';render();assert.match(nodes.list.innerHTML,/Show 1 more group leaders/);
    """)

def test_panel_totals_say_when_choices_narrow_them(tmp_path):
    run_js(tmp_path,LEADERS+"""
      nodes.time.value='5';render();openHub('U',false);
      assert.match(nodes['panel-content'].innerHTML,/of 3 that fit your choices/);
      assert.doesNotMatch(nodes['panel-content'].innerHTML,/in this atlas/);
    """)

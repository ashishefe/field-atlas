import json
import re
import subprocess
from pathlib import Path
import atlas as a
from test_atlas import ASSETS, recipe, work, institution


def run_js(code, stdin=None):
    result=subprocess.run(['node','-e',code],input=stdin,text=True,capture_output=True)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


def core():
    return re.search(r'<script id="collector-core">([\s\S]*?)</script>',(ASSETS/'collect.html').read_text())[1]


def test_slim_python_js_parity():
    fixture=json.loads((Path(__file__).parent/'fixtures/openalex.json').read_text())
    code=core()+ '\nconst fs=require("fs");const x=JSON.parse(fs.readFileSync(0,"utf8")); console.log(JSON.stringify({works:x.works.map(slimWork),institutions:x.institutions.map(slimInstitution)}));'
    result=run_js(code,json.dumps(fixture))
    assert result=={'works':[a.slim_work(w) for w in fixture['works']], 'institutions':[a.slim_institution(i) for i in fixture['institutions']]}


def test_filter_and_validation_python_js_parity():
    values=[{'title':'Reefs','search':['coral \"reef\",:| heat','bleaching'],'only_fields':['Medicine','11']},
            {'title':'Reefs','search':['reef'],'search_in':'title','from_year':2016,'to_year':2026},
            {'title':'Reefs','search':[]}, {'title':'Reefs','search':['x'],'max_papers':10001},
            {'title':'Reefs','search':['x'],'drop_topics':['none']}, {'title':'Reefs','search':['x'],'only_fields':['bad']}]
    expected=[]
    for value in values:
        try: expected.append(a.build_filter(a.validate_recipe(value)))
        except a.AtlasError: expected.append('invalid')
    code=core()+'\nconst fs=require("fs"); console.log(JSON.stringify(JSON.parse(fs.readFileSync(0,"utf8")).map(v=>{try{return buildFilter(validateRecipe(v))}catch(_){return "invalid"}})));'
    assert run_js(code,json.dumps(values))==expected


def test_collect_csp_no_storage_and_key_in_memory():
    page=(ASSETS/'collect.html').read_text()
    assert 'name="referrer" content="no-referrer"' in page
    assert "connect-src https://api.openalex.org" in page and "redirect: 'follow'" not in page
    assert 'localStorage' not in page and 'sessionStorage' not in page
    assert 'Now add this file to your chat.' in page and '25 MB' in page


def test_collect_fetch_parity_with_cap_additions_and_lineage(tmp_path):
    import copy
    from test_atlas import Fake
    r=recipe(max_papers=2,add_papers=['W1','W9','10.1234/missing'])
    replies=[{'meta':{'count':7,'next_cursor':'n'},'results':[work(),work(2),work(3)]},
             {'results':[work(1),work(9,publication_year=1990)]},{'results':[]},
             {'results':[institution(lineage=['I1','I2'])]},{'results':[institution('I2')]}]
    expected=a.fetch(r,tmp_path,Fake(copy.deepcopy(replies)))
    code=core()+'''\nconst fs=require('fs');const x=JSON.parse(fs.readFileSync(0,'utf8'));let calls=[];
    const request=async(url,opts)=>{calls.push([url,opts]);return {ok:true,status:200,json:async()=>x.replies.shift()};};
    collectPapers(x.recipe,'sensitive-token',()=>{},request,async()=>{}).then(result=>console.log(JSON.stringify({result,calls}))).catch(e=>{console.error(e);process.exitCode=1});'''
    actual=run_js(code,json.dumps({'recipe':r,'replies':replies}))
    actual['result']['fetched_on']=expected['fetched_on']
    assert actual['result']==expected
    assert len(actual['calls'])==5
    assert all(v[1]['referrerPolicy']=='no-referrer' for v in actual['calls'])
    assert 'sensitive-token' not in json.dumps(actual['result'])


def test_collector_retries_and_never_echoes_raw_error():
    code=core()+'''\n(async()=>{let n=0,waits=[];const request=async()=>{n++;return n<5?{ok:false,status:503}:{ok:true,status:200,json:async()=>({ok:true})};};
    const result=await api('works',{},'secret',request,async ms=>waits.push(ms));
    let error='';try{await api('works',{},'secret',async()=>{throw Error('secret')})}catch(e){error=e.message}
    console.log(JSON.stringify({n,waits,result,error}));})();'''
    actual=run_js(code)
    assert actual['n']==5 and len(actual['waits'])==4 and 'secret' not in actual['error']


def test_hash_recipe_and_inline_errors_keep_input():
    import base64
    value={'title':'Récifs','search':['reef']}
    encoded=base64.urlsafe_b64encode(json.dumps(value,ensure_ascii=False).encode()).decode().rstrip('=')
    page=(ASSETS/'collect.html').read_text()
    ui=re.findall(r'<script>([\s\S]*?)</script>',page)[0]
    setup='''const nodes={};const byNode=id=>nodes[id]??={value:'',textContent:'',disabled:false};
    const document={getElementById:byNode,};
    const location={hash:HASH};'''.replace('HASH',json.dumps('#recipe='+encoded+'&check='+a.link_check(encoded)))
    code=setup+core()+ui+'''\n(async()=>{const initial=JSON.parse(nodes.recipe.value);nodes.recipe.value='{bad json';await nodes['collect-form'].onsubmit({preventDefault(){}});console.log(JSON.stringify({initial,input:nodes.recipe.value,error:nodes.error.textContent}));})();'''
    result=run_js(code)
    assert result['initial']==value and result['input']=='{bad json'
    assert 'not valid JSON' in result['error'] and '\n' not in result['error']


def test_select_matches_python_and_lost_institutions_are_tolerated():
    code=core()+"""
    const gone={ok:false,status:404}, ok=body=>({ok:true,status:200,json:async()=>body});
    const request=async url=>url.includes('/works')?ok({meta:{count:1,next_cursor:null},results:[{id:'https://openalex.org/W1',authorships:[{author:{},institutions:[{id:'https://openalex.org/I2'},{id:'https://openalex.org/I3'}]}]}]})
      :url.includes('/I2')?gone:url.includes('/I3')?ok({id:'https://openalex.org/I33',display_name:'Merged',lineage:[]}):ok({results:[]});
    collectPapers(validateRecipe({title:'x',search:['reef']}),'k',()=>{},request,async()=>{}).then(r=>console.log(JSON.stringify({works:SELECT_WORKS,inst:SELECT_INSTITUTIONS,got:r.institutions.map(i=>[i.id,i.display_name])})));"""
    result=run_js(code)
    assert result['works']==a.SELECT_WORKS and result['inst']==a.SELECT_INSTITUTIONS
    assert result['got']==[['https://openalex.org/I3','Merged']]


def test_recipe_is_described_in_words():
    code=core()+"""console.log(JSON.stringify(describe(validateRecipe({title:'x',search:['coral reef','coral bleaching','reef fish'],from_year:2016,to_year:2026,only_fields:['Medicine']}))))"""
    assert run_js(code)=='Papers from 2016 to 2026 that mention “coral reef”, “coral bleaching” or “reef fish” in their title or abstract, within Medicine. Up to 5,000 papers, the most cited first.'


def test_link_check_matches_python_and_catches_a_miscopied_letter():
    encoded=a.collect_link(a.validate_recipe({'title':'Récifs','search':['reef']})).split('#recipe=')[1].split('&check=')[0]
    assert run_js(core()+f"console.log(JSON.stringify(linkCheck({json.dumps(encoded)})))")==a.link_check(encoded)
    page=(ASSETS/'collect.html').read_text(); ui=re.findall(r'<script>([\s\S]*?)</script>',page)[0]
    def error(hash):
        return run_js("const nodes={};const byNode=id=>nodes[id]??={value:'',textContent:''};const document={getElementById:byNode};const location={hash:"+json.dumps(hash)+"};"+core()+ui+"\nconsole.log(JSON.stringify(nodes.error?.textContent||''));")
    good='#recipe='+encoded+'&check='+a.link_check(encoded)
    assert error(good)=='' and 'changed' in error(good.replace(encoded,encoded[:12]+('x' if encoded[12]!='x' else 'y')+encoded[13:]))


def test_commas_inside_numbers_stay():
    assert run_js(core()+"console.log(JSON.stringify(cleanPhrase('50,000  generations, \"yeast\"')))")=='50,000 generations yeast'


def test_collector_accepts_the_group_leader_setting():
    assert run_js(core()+"console.log(JSON.stringify(validateRecipe({title:'T',search:['reef'],last_author_leads:true}).last_author_leads))") is True

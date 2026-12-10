#!/usr/bin/env python3
"""Collect OpenAlex records and build an offline Field Atlas. Standard library only."""
import argparse
import base64
import html
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from pathlib import Path

from counting import assemble, compatible_names, doi_key, name_parts, pack_public, short

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
FIELDS = dict(zip(map(str, range(11, 37)), [
    'Agricultural and Biological Sciences', 'Arts and Humanities', 'Biochemistry, Genetics and Molecular Biology',
    'Business, Management and Accounting', 'Chemical Engineering', 'Chemistry', 'Computer Science', 'Decision Sciences',
    'Earth and Planetary Sciences', 'Economics, Econometrics and Finance', 'Energy', 'Engineering', 'Environmental Science',
    'Immunology and Microbiology', 'Materials Science', 'Mathematics', 'Medicine', 'Neuroscience', 'Nursing',
    'Pharmacology, Toxicology and Pharmaceutics', 'Physics and Astronomy', 'Psychology', 'Social Sciences', 'Veterinary', 'Dentistry', 'Health Professions']))
# The page that collects papers in a person's own browser, when this machine cannot reach OpenAlex.
COLLECT_PAGE = 'https://lfe.econforeverybody.com/experiments/field-atlas/collect'
NOT_FOUND = 44
STALE = 'These papers were collected with different search settings. Collect them again: run fetch, or make a new link and ask for the new file.'
SEARCH_KEYS = ('search', 'search_in', 'from_year', 'to_year', 'only_fields', 'max_papers', 'add_papers')
WORK_KEYS = ('id', 'doi', 'display_name', 'publication_year', 'type', 'cited_by_count', 'is_retracted', 'fwci')
SOURCE_KEYS = ('id', 'display_name', 'type', 'host_organization')
AUTHOR_KEYS = ('id', 'display_name', 'orcid', 'type')
AWARD_KEYS = ('id', 'display_name', 'funder_award_id', 'funder_id')
GEO_KEYS = ('city', 'region', 'country', 'latitude', 'longitude')

INSTITUTION_KEYS = ('id', 'display_name', 'country_code', 'type')
SELECT_WORKS = ','.join(WORK_KEYS+('citation_normalized_percentile', 'primary_location', 'primary_topic', 'authorships', 'funders', 'awards', 'is_authors_truncated'))
SELECT_INSTITUTIONS = ','.join(INSTITUTION_KEYS+('lineage', 'geo'))


class AtlasError(Exception):
    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def clean_phrase(value):
    # A comma inside a number ("50,000 generations") is part of the phrase.
    value = re.sub(r'["|:]|(?<!\d),|,(?!\d)', '', value)
    return re.sub(r'\s+', ' ', value).strip()


def validate_recipe(value):
    if not isinstance(value, dict):
        raise AtlasError('The recipe must be a JSON object.')
    defaults = {'description': '', 'search_in': 'title_and_abstract', 'from_year': date.today().year-10,
                'to_year': date.today().year, 'max_papers': 5000, 'only_fields': [], 'add_papers': [],
                'expect_people': [], 'drop_topics': [], 'drop_papers': [], 'topic_groups': {}, 'contact': '', 'last_author_leads': False}
    if set(value)-set(defaults)-{'title', 'search'}:
        raise AtlasError('The recipe contains an unknown setting; use only the documented recipe keys.')
    r = {**defaults, **value}
    for key in ('title', 'description', 'contact', 'search_in'):
        if not isinstance(r.get(key), str) or (key=='title' and not r[key].strip()):
            raise AtlasError(f'{key} must be text'+(' and cannot be empty.' if key=='title' else '.'))
    for key in ('search', 'only_fields', 'add_papers', 'expect_people', 'drop_topics', 'drop_papers'):
        if not isinstance(r.get(key), list) or any(not isinstance(x,str) or not x.strip() for x in r[key]):
            raise AtlasError(f'{key} must be a list of nonempty text values.')
    if not r['search'] or any(not clean_phrase(x) for x in r['search']):
        raise AtlasError('search must contain at least one nonempty search phrase.')
    r['search'] = list(dict.fromkeys(clean_phrase(x) for x in r['search']))
    if r['search_in'] not in ('title', 'title_and_abstract'):
        raise AtlasError('search_in must be title or title_and_abstract.')
    for key in ('from_year', 'to_year'):
        if type(r[key]) is not int or not 1 <= r[key] <= 9999:
            raise AtlasError(f'{key} must be a whole year between 1 and 9999.')
    if type(r['last_author_leads']) is not bool:
        raise AtlasError('last_author_leads must be true or false.')
    if r['from_year'] > r['to_year']:
        raise AtlasError('from_year must be no later than to_year.')
    if type(r['max_papers']) is not int or not 1 <= r['max_papers'] <= 10000:
        raise AtlasError('max_papers must be a whole number from 1 to 10000.')
    names = {name.casefold(): fid for fid, name in FIELDS.items()}
    fields = [names.get(v.strip().casefold(), v.strip()) for v in r['only_fields']]
    if any(v not in FIELDS for v in fields):
        raise AtlasError('only_fields must use one of the 26 OpenAlex field names or IDs (11 through 36).')
    r['only_fields'] = sorted(set(fields), key=int)
    for key, pattern in [('drop_topics', r'(T\d+|none)'), ('drop_papers', r'W\d+')]:
        r[key] = list(dict.fromkeys(short(v.strip()) for v in r[key]))
        if any(not re.fullmatch(pattern,v) for v in r[key]):
            raise AtlasError(f'{key} contains an invalid OpenAlex ID.')
    additions = []
    for value in r['add_papers']:
        value = value.strip()
        if re.fullmatch(r'(https://openalex.org/)?W\d+', value):
            additions.append(short(value))
        elif re.fullmatch(r'10\.\d{4,9}/[^\s|,]+', doi_key(value)):
            additions.append(doi_key(value))
        else:
            raise AtlasError('add_papers must contain DOIs or OpenAlex W IDs.')
    r['add_papers'] = list(dict.fromkeys(additions))
    groups = r['topic_groups']
    if not isinstance(groups, dict):
        raise AtlasError('topic_groups must map group names to lists of topic IDs.')
    seen = set()
    for label, ids in groups.items():
        if not isinstance(label,str) or not label.strip() or label in ('Other', 'Other topics') or not isinstance(ids,list) or any(not isinstance(t,str) or not re.fullmatch(r'(T\d+|none)',t) for t in ids):
            raise AtlasError('Each topic group needs a name and a list of topic IDs; Other topics is reserved.')
        if seen.intersection(ids):
            raise AtlasError('A topic can belong to only one topic group.')
        seen.update(ids)
    return r


def search_settings(recipe):
    return {key: recipe[key] for key in SEARCH_KEYS}


def build_filter(recipe):
    phrases = ' OR '.join('"'+clean_phrase(p)+'"' for p in recipe['search'])
    value = f'{recipe["search_in"]}.search:{phrases},publication_year:{recipe["from_year"]}-{recipe["to_year"]}'
    if recipe['only_fields']:
        value += ',primary_topic.field.id:'+'|'.join(recipe['only_fields'])
    return value


def pick(obj, keys):
    return {key: (obj or {}).get(key) for key in keys}


def slim_work(w):
    result = pick(w, WORK_KEYS)
    result['citation_normalized_percentile'] = pick(w.get('citation_normalized_percentile'), ('is_in_top_1_percent',))
    result['primary_location'] = {'source': pick((w.get('primary_location') or {}).get('source'), SOURCE_KEYS)}
    result['primary_topic'] = pick(w.get('primary_topic'), ('id', 'display_name'))
    result['authorships'] = [{'author': pick(a.get('author'), AUTHOR_KEYS), 'institutions': [pick(i, ('id',)) for i in a.get('institutions') or []]} for a in w.get('authorships') or []]
    result['funders'] = [pick(f, ('id', 'display_name')) for f in w.get('funders') or []]
    result['awards'] = [pick(award, AWARD_KEYS) for award in w.get('awards') or []]
    result['is_authors_truncated'] = w.get('is_authors_truncated') is True
    if w.get('added') is True:
        result['added'] = True
    return result


def slim_institution(i):
    return {**pick(i, INSTITUTION_KEYS), 'lineage': i.get('lineage') or [], 'geo': pick(i.get('geo'), GEO_KEYS)}


def redact(value, key):
    if not key:
        return value
    if isinstance(value, str):
        return value.replace(key, '[key removed]')
    if isinstance(value, list):
        return [redact(v,key) for v in value]
    if isinstance(value, dict):
        return {redact(k,key): redact(v,key) for k,v in value.items()}
    return value


def read_key(work):
    value = os.environ.get('OPENALEX_API_KEY', '').strip()
    if value:
        return value
    for path in (work/'openalex-key.txt', Path.cwd()/'openalex-key.txt'):
        if path.is_file():
            value = path.read_text().strip()
            if value:
                return value
    return ''


def atomic_json(path, data, key=''):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix+'.tmp')
    temp.write_text(json.dumps(redact(data,key), ensure_ascii=False, separators=(',', ':'), allow_nan=False))
    temp.replace(path)


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        if target.scheme!='https' or target.netloc!='api.openalex.org':
            raise AtlasError('OpenAlex redirected to a different host; the request was stopped.', 3)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class Client:
    def __init__(self, key, opener=None, sleep=time.sleep):
        self.key = key
        self.open = opener or urllib.request.build_opener(SafeRedirect()).open
        self.sleep = sleep

    def get(self, path, params=None, keyless=False):
        if not re.fullmatch(r'(works|institutions)(/[WI]\d+)?', path):
            raise AtlasError('Only OpenAlex works and institutions can be requested.')
        if not self.key and not keyless:
            raise AtlasError('Add an OpenAlex key in OPENALEX_API_KEY or openalex-key.txt.', 4)
        query = {**(params or {}), **({'api_key': self.key} if self.key else {})}
        url = 'https://api.openalex.org/'+path+'?'+urllib.parse.urlencode(query)
        for attempt in range(5):
            try:
                req = urllib.request.Request(url, headers={'Accept':'application/json', 'User-Agent':'FieldAtlas/1'})
                with self.open(req, timeout=45) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                body = error.read()
                try:
                    parsed = json.loads(body)
                    api_error = isinstance(parsed,dict) and bool({'error','message'} & set(parsed))
                    if re.search(r'\b(proxy|gateway)\b', json.dumps(parsed), re.I):
                        api_error = False
                except (ValueError, UnicodeError):
                    api_error = False
                if error.code in (401,403):
                    if api_error:
                        raise AtlasError('OpenAlex rejected the key; check it in your OpenAlex settings.', 5) from None
                    raise AtlasError('This machine cannot reach OpenAlex; a network or proxy blocked it.', 3) from None
                if error.code==404:
                    raise AtlasError('OpenAlex has no such record.', NOT_FOUND) from None
                if error.code==429 or 500<=error.code<600:
                    if attempt<4:
                        self.sleep(2**attempt)
                        continue
                    if error.code==429: raise AtlasError('OpenAlex refused more requests. The key may have used up its free allowance for today; try again tomorrow.', 5) from None
                    raise AtlasError('OpenAlex is busy; try this command again later.', 3) from None
                raise AtlasError('OpenAlex could not return these records; check the recipe and try again.') from None
            except (urllib.error.URLError, TimeoutError, OSError):
                raise AtlasError('This machine cannot reach OpenAlex; check the network or use the collector page.', 3) from None
            except (ValueError, UnicodeError):
                raise AtlasError('OpenAlex returned unreadable data; try again later.', 3) from None


def check(work, client=None):
    client = client or Client(read_key(work))
    try:
        # Without a key, still find out whether the network is open: that decides what to ask the person for.
        client.get('works', {'per-page': 1, 'select': 'id'}, keyless=True)
    except AtlasError as error:
        print(str(error))
        return error.code
    if not client.key:
        print('OpenAlex is reachable, but there is no key. Put one in OPENALEX_API_KEY or openalex-key.txt.')
        return 4
    print('OpenAlex is reachable and the key is accepted.')
    return 0


def batches(values, size=50):
    for i in range(0,len(values),size):
        yield values[i:i+size]


def addition_filters(recipe):
    for prefix, values in [('ids.openalex:', [p for p in recipe['add_papers'] if p.startswith('W')]), ('doi:', [p for p in recipe['add_papers'] if not p.startswith('W')])]:
        for batch in batches(values):
            yield prefix+'|'.join(batch)


def missing_additions(recipe, works):
    found = {short(w['id']) for w in works} | {doi_key(w.get('doi')) for w in works}
    return [p for p in recipe['add_papers'] if p not in found]


def fetch(recipe, work, client):
    work.mkdir(parents=True, exist_ok=True)
    checkpoint = work/'fetch-state.json'
    state = {'search': search_settings(recipe), 'fetched_on': date.today().isoformat(), 'cursor': '*', 'total_matching': 0, 'works': [], 'institutions': [], 'search_done': False, 'add_done': False}
    if checkpoint.exists():
        saved = json.loads(checkpoint.read_text())
        if saved.get('search')==state['search'] and not saved.get('complete'):
            state = saved
            print('Resuming the saved collection.')
    def save():
        atomic_json(checkpoint, state, client.key)
    seen = {w['id'] for w in state['works']}
    cursors = set()
    while not state['search_done']:
        cursor = state['cursor']
        if cursor in cursors:
            raise AtlasError('OpenAlex repeated a page; try the collection again.')
        cursors.add(cursor)
        response = client.get('works', {'filter': build_filter(recipe), 'sort': 'cited_by_count:desc', 'per-page': 100, 'cursor': cursor, 'select': SELECT_WORKS})
        state['total_matching'] = response['meta']['count']
        for w in response['results']:
            if len(state['works'])>=recipe['max_papers']:
                break
            if w['id'] not in seen:
                state['works'].append(slim_work(w)); seen.add(w['id'])
        state['cursor'] = response['meta'].get('next_cursor')
        state['search_done'] = not state['cursor'] or not response['results'] or len(state['works'])>=recipe['max_papers']
        save()
        print(f'Collected {len(state["works"])} of {state["total_matching"]} matching papers.')
    if not state['add_done']:
        for query in addition_filters(recipe):
            response = client.get('works', {'filter': query, 'per-page': 100, 'select': SELECT_WORKS})
            for raw in response['results']:
                w = slim_work({**raw, 'added': True})
                if w['id'] in seen:
                    next(p for p in state['works'] if p['id']==w['id'])['added'] = True
                else:
                    state['works'].append(w); seen.add(w['id'])
            save()
        state['add_done'] = True
        save()
    institutions = {i['id']: i for i in state['institutions']}
    needed = {i['id'] for w in state['works'] for a in w.get('authorships', []) for i in a.get('institutions', []) if i.get('id')}
    unavailable = set()
    while True:
        needed.update(p for inst in institutions.values() for p in inst.get('lineage') or [])
        missing = sorted(needed-set(institutions)-unavailable)
        if not missing:
            break
        for batch in batches(missing):
            response = client.get('institutions', {'filter': 'ids.openalex:'+'|'.join(short(i) for i in batch), 'per-page': 100, 'select': SELECT_INSTITUTIONS})
            for inst in response['results']:
                institutions[inst['id']] = slim_institution(inst)
            for iid in batch:
                if iid not in institutions:
                    # OpenAlex sends a merged institution's old ID to its new record, and has none for a deleted one.
                    try:
                        inst = client.get('institutions/'+short(iid), {'select': SELECT_INSTITUTIONS})
                        institutions[iid] = slim_institution({**inst, 'id': iid})
                    except AtlasError as error:
                        if error.code != NOT_FOUND:
                            raise
                        unavailable.add(iid)
            state['institutions'] = list(institutions.values()); save()
            print(f'Collected {len(institutions)} institutions.')
    result = {key: state[key] for key in ('fetched_on','search','total_matching','works','institutions')}
    result = {'format':'field-atlas-papers', 'version':1, **result}
    result = redact(result,client.key)
    atomic_json(work/'papers.json',result,client.key)
    state['complete'] = True
    save()
    for value in missing_additions(recipe,result['works']):
        print('Added paper not found under this ID (it may be in under another DOI): '+redact(value, client.key))
    if unavailable:
        print(f'OpenAlex no longer has {len(unavailable)} institution{"" if len(unavailable)==1 else "s"} named on these papers; they are left out.')
    truncated = sum(w['is_authors_truncated'] for w in result['works'])
    print(f'Saved papers.json. OpenAlex cut the author list short on {truncated} papers.')
    return result


def load_papers(path):
    if not path.exists():
        raise AtlasError(f'No papers yet: {path.name} is missing from {path.parent}. Collect the papers first, with fetch or with the link and load.')
    try:
        data = json.loads(path.read_text())
        expected = {'format','version','fetched_on','search','total_matching','works','institutions'}
        if not isinstance(data,dict) or set(data)!=expected or data['format']!='field-atlas-papers' or type(data['version']) is not int or data['version']!=1:
            raise ValueError()
        date.fromisoformat(data['fetched_on'])
        if not isinstance(data['search'],dict) or set(data['search'])!=set(SEARCH_KEYS):
            raise ValueError()
        r = validate_recipe({'title':'Loaded field', **data['search']})
        data['search'] = search_settings(r)
        if type(data['total_matching']) is not int or not 0 <= data['total_matching'] <= 2**53-1:
            raise ValueError()
        if not isinstance(data['works'],list) or not isinstance(data['institutions'],list):
            raise ValueError()
        def object_list(value):
            if not isinstance(value,list) or any(not isinstance(v,dict) for v in value):
                raise ValueError()
        def text_fields(obj, fields):
            if obj is None:
                return
            if not isinstance(obj,dict) or any(obj.get(k) is not None and not isinstance(obj[k],str) for k in fields):
                raise ValueError()
        for w in data['works']:
            if not isinstance(w,dict) or not re.fullmatch(r'(https://openalex.org/)?W\d+',w.get('id','')):
                raise ValueError()
            for key in ('display_name','doi','type'):
                if w.get(key) is not None and not isinstance(w[key],str): raise ValueError()
            for key in ('cited_by_count','publication_year'):
                limit = 9999 if key=='publication_year' else 2**53-1
                if w.get(key) is not None and (type(w[key]) is not int or not 0 <= w[key] <= limit): raise ValueError()
            if w.get('fwci') is not None and (type(w['fwci']) not in (int,float) or not math.isfinite(w['fwci']) or w['fwci']<0): raise ValueError()
            for key in ('added','is_authors_truncated','is_retracted'):
                if w.get(key) is not None and type(w[key]) is not bool: raise ValueError()
            text_fields(w.get('primary_topic'), ('id','display_name'))
            location = w.get('primary_location')
            if location is not None and not isinstance(location,dict): raise ValueError()
            text_fields((location or {}).get('source'), SOURCE_KEYS)
            percentile = w.get('citation_normalized_percentile')
            if percentile is not None and (not isinstance(percentile,dict) or percentile.get('is_in_top_1_percent') is not None and type(percentile['is_in_top_1_percent']) is not bool): raise ValueError()
            object_list(w.get('authorships',[]))
            object_list(w.get('funders',[])); object_list(w.get('awards',[]))
            for au in w.get('authorships',[]):
                if not isinstance(au.get('author'),dict): raise ValueError()
                text_fields(au['author'],AUTHOR_KEYS)
                object_list(au.get('institutions',[]))
                for inst in au.get('institutions',[]): text_fields(inst,('id',))
            for funder in w.get('funders',[]): text_fields(funder,('id','display_name'))
            for award in w.get('awards',[]): text_fields(award,AWARD_KEYS)
            slim_work(w)
        for inst in data['institutions']:
            if not isinstance(inst,dict) or not re.fullmatch(r'(https://openalex.org/)?I\d+',inst.get('id','')): raise ValueError()
            text_fields(inst,('id','display_name','country_code','type'))
            if not isinstance(inst.get('lineage',[]),list) or any(not isinstance(v,str) or not re.fullmatch(r'(https://openalex.org/)?I\d+',v) for v in inst.get('lineage',[])): raise ValueError()
            geo = inst.get('geo') or {}
            if not isinstance(geo,dict): raise ValueError()
            text_fields(geo,('city','region','country'))
            for key, limit in [('latitude',90),('longitude',180)]:
                v = geo.get(key)
                if v is not None and (type(v) not in (int,float) or not math.isfinite(v) or abs(v)>limit): raise ValueError()
        data['works'] = [slim_work(w) for w in data['works']]
        data['institutions'] = [slim_institution(i) for i in data['institutions']]
        return data
    except (OSError, ValueError, TypeError, OverflowError, AttributeError, KeyError, AtlasError):
        raise AtlasError('This is not a valid Field Atlas papers file; collect the papers again.') from None


def script_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<','\\u003c').replace('\u2028','\\u2028').replace('\u2029','\\u2029')


def safe_script(text):
    return re.sub(r'</script', r'<\\/script', text, flags=re.I)


def contact_html(contact):
    local, _, domain = contact.rpartition('@')
    label = r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?'
    email = (0 < len(local) <= 64 and len(contact) <= 254 and
             re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+",local) and
             not local.startswith('.') and not local.endswith('.') and '..' not in local and
             re.fullmatch(label+r'(?:\.'+label+r')+',domain))
    if email:
        link = 'mailto:'+urllib.parse.quote(contact,safe='@.')
    else:
        try:
            parsed = urllib.parse.urlsplit(contact)
            parsed.port
        except ValueError:
            return ''
        if parsed.scheme!='https' or not parsed.hostname or parsed.username or re.search(r'[\s\x00-\x1f]',contact):
            return ''
        link = contact
    return '<details id="error-report"><summary>Spotted a mistake?</summary><p>Tell us which person, institution or paper needs a correction: <a href="'+html.escape(link,quote=True)+'">send a correction</a>.</p></details>'


def build(recipe, work, out=None):
    data = load_papers(work/'papers.json')
    if data['search'] != search_settings(recipe):
        raise AtlasError(STALE)
    key = read_key(work)
    recipe, data = redact(recipe,key), redact(data,key)
    atlas, papers, counting = assemble(data['works'], {i['id']:i for i in data['institutions']}, recipe, data['fetched_on'], data['total_matching'])
    # Search rows precede additions, including requested papers already in the search.
    search_works = data['works'][:min(data['total_matching'], recipe['max_papers'])]
    atlas['meta']['search_kept'] = len(search_works)
    atlas['meta']['added_by_hand'] = sum(w['id'].rsplit('/',1)[-1] not in recipe['drop_papers'] for w in data['works'][len(search_works):])
    atlas['meta']['authorships_truncated'] = sum(w.get('is_authors_truncated',False) for w in data['works'])
    lowest = min((w.get('cited_by_count') or 0 for w in search_works),default=0)
    atlas['meta']['lowest_citations'] = lowest
    packed, rows = pack_public(atlas,papers)
    replacements = {'TITLE': html.escape(recipe['title'],quote=True), 'DESCRIPTION': html.escape(recipe['description'],quote=True),
                    'CONTACT': contact_html(recipe['contact']), 'DATA': script_json({'atlas':packed,'papers':rows}),
                    'WORLD': script_json(json.loads((ASSETS/'world.geojson').read_text())),
                    'STYLE': (ASSETS/'style.css').read_text(), 'LEAFLET_CSS': (ASSETS/'leaflet.css').read_text(),
                    'LEAFLET_JS': safe_script((ASSETS/'leaflet.js').read_text()), 'APP': safe_script((ASSETS/'app.js').read_text())}
    page = (ASSETS/'page.html').read_text()
    page = re.sub(r'\{\{([A-Z_]+)\}\}',lambda m: replacements[m[1]],page)
    page = redact(page,key)
    out = Path(out) if out else Path(re.sub(r'[^a-z0-9]+','-',recipe['title'].casefold()).strip('-') or 'field-atlas').with_suffix('.html')
    out.parent.mkdir(parents=True,exist_ok=True)
    temp = out.with_suffix(out.suffix+'.tmp'); temp.write_text(page); temp.replace(out)
    countries = {h['country_code'] for h in atlas['hubs'] if h['country_code']}
    print(f'{len(papers)} papers; {len(atlas["hubs"])} institutions; {len(atlas["people"])} people; {len(countries)} countries.')
    for label, items in [('Top institutions', atlas['hubs']), ('Top people', atlas['people'])]:
        print(label+':')
        for item in items[:10]:
            print(f'  {item["name"]}: {item["citations"]:g} citations')
    print(f'People merged: {counting["people_merged"]}. Papers without an institution: {counting["papers_without_institutions"]}.')
    print(f'OpenAlex cut the author list short on {atlas["meta"]["authorships_truncated"]} papers.')
    leaders = [p['id'] for p in sorted(atlas['people'],key=lambda p: (-len(p.get('led') or []),-sum(papers[i]['c'] for i in p.get('led') or []),p['id'])) if len(p.get('led') or [])>=2]
    if leaders:
        names = {p['id']: p['name'] for p in atlas['people']}
        print(f'Likely group leaders (last author on two or more papers): {len(leaders)}. First ten: '+', '.join(names[i] for i in leaders[:10]))
    for expected in recipe['expect_people']:
        people = [p for p in atlas['people'] if compatible_names(expected,p['name'])]
        matches = [p['name'] for p in people]
        surname = (name_parts(expected) or (None,))[0]
        near = [p['name'] for p in atlas['people'] if surname and (name_parts(p['name']) or (None,))[0]==surname]
        for p in people:
            led = leaders.index(p['id'])+1 if p['id'] in leaders else 0
            place = f' Number {led} of {len(leaders)} likely group leaders, by papers led.' if led else ' Not among the likely group leaders.' if recipe['last_author_leads'] else ''
            print(f'{p["name"]}: {len(p["papers"])} papers, {p["citations"]:g} citations, number {atlas["people"].index(p)+1} of {len(atlas["people"])} by citations.{place} Most cited here:')
            for paper in sorted((papers[i] for i in p['papers']),key=lambda w: -w['c'])[:3]: print(f'  {paper["y"]} {cut(paper["title"],100)}')
        if not matches: print(f'{expected}: '+('not found'+('; surname matches: '+', '.join(near) if near else '')))
    print('Search cap: '+(f'hit; kept the most cited search papers, down to {lowest} citations.' if atlas['meta']['cap_hit'] else 'not hit.'))
    for value in missing_additions(recipe,data['works']): print('Added paper not found under this ID (it may be in under another DOI): '+value)
    print(f'Wrote {redact(out.name,key)} ({out.stat().st_size:,} bytes).')
    return out


def topics(data, key=''):
    data = redact(data,key)
    grouped = {}
    for w in data['works']:
        t = w.get('primary_topic') or {}
        key = short(t.get('id')) or 'none'
        grouped.setdefault(key, {'name': t.get('display_name') or 'No topic', 'works': []})['works'].append(w)
    ordered = sorted(grouped.items(),key=lambda row: (-len(row[1]['works']),row[0]))
    cited = lambda works: sorted(works,key=lambda w: -(w.get('cited_by_count') or 0))
    for tid, group in ordered:
        if len(group['works'])>=10:
            print(f'{tid} | {group["name"]} | {len(group["works"])} papers')
            for w in cited(group['works'])[:3]: print('  '+cut(w.get('display_name'),100))
    print('Topics with fewer than 10 papers (topic | name | papers | an example):')
    for tid, group in ordered:
        if len(group['works'])<10:
            print(f'{tid} | {cut(group["name"],45)} | {len(group["works"])} | {cut(cited(group["works"])[0].get("display_name"),70)}')
    print('Most cited papers (up to 150):')
    for w in cited(data['works'])[:150]:
        print(f'{short(w["id"])} | {w.get("publication_year")} | {w.get("cited_by_count") or 0} citations | {short((w.get("primary_topic") or {}).get("id")) or "none"} | {cut(w.get("display_name"),100)}')


def cut(text, size):
    text = text or '(Untitled)'
    return text if len(text)<=size else text[:size-1].rstrip()+'…'


def print_works(works, key=''):
    for w in redact(works,key):
        t = w.get('primary_topic') or {}
        print(f'{short(w["id"])} | {w.get("publication_year")} | {w.get("cited_by_count") or 0} citations | {short(t.get("id")) or "none"} {t.get("display_name") or "No topic"} | {w.get("display_name") or "(Untitled)"}')


def sample(recipe, work, client=None):
    key = client.key if client else read_key(work)
    if (work/'papers.json').exists():
        import random
        data = load_papers(work/'papers.json')
        if data['search']!=search_settings(recipe): raise AtlasError(STALE)
        works = data['works']
        top = sorted(works,key=lambda w: -(w.get('cited_by_count') or 0))[:20]
        chosen = random.Random(7).sample(works,min(20,len(works)))
    else:
        client = client or Client(read_key(work))
        top = client.get('works',{'filter':build_filter(recipe),'sort':'cited_by_count:desc','per-page':20,'select':SELECT_WORKS})['results']
        chosen = client.get('works',{'filter':build_filter(recipe),'sample':20,'seed':7,'per-page':20,'select':SELECT_WORKS})['results']
    print('Most cited:'); print_works(top,key)
    print('Random sample (seed 7):'); print_works(chosen,key)


def count(recipe, client):
    base = build_filter(recipe)
    response = client.get('works',{'filter':base,'per-page':1,'select':'id'})
    print(f'Total matching papers: {response["meta"]["count"]}')
    for phrase in recipe['search']:
        response = client.get('works',{'filter':build_filter({**recipe,'search':[phrase]}),'per-page':1,'select':'id'})
        print(redact(f'{phrase}: {response["meta"]["count"]}',client.key))
    for grouping in ('primary_topic.field.id','primary_topic.id'):
        response = client.get('works',{'filter':base,'group_by':grouping,'per-page':200})
        print(grouping+' (top 25):')
        for group in sorted(response.get('group_by',[]),key=lambda g: -g['count'])[:25]:
            print(redact(f'{short(group["key"])} | {group.get("key_display_name") or "Unnamed"} | {group["count"]}',client.key))


def link_check(text):
    """A short fingerprint (FNV-1a), so the page notices when a link was miscopied into the chat."""
    value = 0x811c9dc5
    for byte in text.encode():
        value = (value^byte)*0x01000193 & 0xffffffff
    return f'{value:08x}'


def collect_link(recipe):
    usual = {'search_in': 'title_and_abstract', 'only_fields': [], 'add_papers': [], 'max_papers': 5000}
    settings = {'title': recipe['title'], **{k: v for k, v in search_settings(recipe).items() if usual.get(k)!=v}}
    encoded = base64.urlsafe_b64encode(json.dumps(settings, ensure_ascii=False, separators=(',', ':')).encode()).decode().rstrip('=')
    return COLLECT_PAGE+'#recipe='+encoded+'&check='+link_check(encoded)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Collect research records or build an offline field atlas.')
    parser.add_argument('command',choices=['check','link','count','sample','fetch','load','topics','build'])
    parser.add_argument('file',nargs='?')
    parser.add_argument('--work',type=Path,default=Path('atlas-work'))
    parser.add_argument('--out',type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command=='check': return check(args.work)
        if not args.file: raise AtlasError('Give this command a recipe file, or a papers file for load.')
        if args.command=='load':
            data = load_papers(Path(args.file))
            atomic_json(args.work/'papers.json',data,read_key(args.work))
            print('Loaded papers.json. The file is ready to build.'); return 0
        if not Path(args.file).is_file(): raise AtlasError(f'There is no file called {args.file} here. Give its full path.')
        recipe = validate_recipe(json.loads(Path(args.file).read_text()))
        if args.command=='link': print(collect_link(recipe))
        elif args.command=='build': build(recipe,args.work,args.out)
        elif args.command=='topics': topics(load_papers(args.work/'papers.json'),read_key(args.work))
        elif args.command=='sample': sample(recipe,args.work)
        else:
            client = Client(read_key(args.work))
            if args.command=='count': count(recipe,client)
            else: fetch(recipe,args.work,client)
        return 0
    except AtlasError as error:
        print(str(error)); return error.code
    except OSError as error:
        print(f'Cannot read or write {error.filename or "a file"}. Put --work and --out in a folder you can write to.'); return 2
    except (ValueError, TypeError, KeyError, AttributeError):
        print('The input or saved collection could not be read; check the JSON file and try again.'); return 2


if __name__=='__main__':
    sys.exit(main())

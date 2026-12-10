"""Pure counting rules. Inputs are never mutated; every merge has an audit row."""
import copy
import html
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher

STOPWORDS = set('a an the and or of in on at to for with by from'.split())
BLOCKED_PARENTS = [r'\bsystem\b', r'\bministry\b', r'\bgovernment of\b',
                   r'\buniversities of\b', r'\bassociation\b', r'\bcouncil\b', r'\bacademy of sciences\b']

# Umbrella bodies do not own the research of all their members.
ROLLUP = {'protected_ids': ['https://openalex.org/I1283280774'],
 'blocked_name_patterns': ['\\bsystem\\b',
                           '\\bministry\\b',
                           '\\bgovernment of\\b',
                           '\\buniversities of\\b',
                           '\\bassociation\\b',
                           '\\bcouncil\\b',
                           '\\bacademy of sciences\\b',
                           '\\bcentre national de la recherche scientifique\\b',
                           '\\bfrench national cent(re|er) for scientific research\\b',
                           '^University of London$',
                           '\\bmax planck (society|gesellschaft)\\b',
                           '\\b(board|trust|federation|federacja|group of institutions|group of '
                           'colleges|higher learning)\\b',
                           '\\bminist[eè]re\\b',
                           '\\bdepartment of (defense|education)\\b',
                           '\\bdepartment of\\b',
                           '\\bgovernment\\b'],
 'blocked_parent_ids': ['https://openalex.org/I4210105918',
                        'https://openalex.org/I124357947',
                        'https://openalex.org/I1286959531',
                        'https://openalex.org/I203339264',
                        'https://openalex.org/I592451',
                        'https://openalex.org/I49663120',
                        'https://openalex.org/I4405292468',
                        'https://openalex.org/I4405265935',
                        'https://openalex.org/I4387152882',
                        'https://openalex.org/I4390039241',
                        'https://openalex.org/I4210141039',
                        'https://openalex.org/I4210132746']}
# These networks have fellows who work at other institutions. They are fixed exclusions; a recipe cannot change them.
NETWORK_BODIES = [{'id': 'https://openalex.org/I1321305853', 'display_name': 'National Bureau of Economic Research'},
 {'id': 'https://openalex.org/I4210140326', 'display_name': 'Centre for Economic Policy Research'},
 {'id': 'https://openalex.org/I197518295', 'display_name': 'IZA - Institute of Labor Economics'},
 {'id': 'https://openalex.org/I4405290357', 'display_name': 'CESifo'},
 {'id': 'https://openalex.org/I109736498',
  'display_name': 'Canadian Institute for Advanced Research'}]


# Unicode does not split these letters into a plain letter and an accent.
FOLD = str.maketrans({'.': '', "'": '', '’': '', 'ł': 'l', 'ø': 'o', 'đ': 'd', 'ı': 'i', 'æ': 'ae', 'œ': 'oe'})


def normalise(text, stopwords=False):
    text = unicodedata.normalize('NFKD', text or '').casefold()
    text = text.translate(FOLD)
    # Accents on Latin, Greek and Cyrillic letters go. Vowel signs in scripts such as Devanagari are letters and stay.
    words = ''.join(c if c.isalnum() or unicodedata.category(c)[0] == 'M' else ' ' for c in text if not '\u0300' <= c <= '\u036f').split()
    return ' '.join(w for w in words if not stopwords or w not in STOPWORDS)


# OpenAlex lists peer-review letters and data files under the titles of the papers they belong to.
LETTERS = re.compile(r'(decision letter|author response|editorial evaluation|elife assessment|reviewer report)\b|review for\s*["“‘\']|faculty opinions recommendation', re.I)
DATA_FILES = re.compile(r'(data from|dataset for|data for):', re.I)
PROCEEDINGS = re.compile(r'^(the )?proceedings of\b|\binternational (joint )?(conference|symposium|workshop|congress) on\b', re.I)
ABSTRACT_BOOKS = re.compile(r'(meeting abstracts|book of abstracts|abstracts from the)\b', re.I)


def filter_corpus(works):
    """Assign one exclusion reason per raw record, before version merging."""
    kept, reasons = [], Counter()
    repository = r'\b(zenodo|figshare|dataverse|mendeley data|osf|open science framework|ieee dataport)\b'
    for work in works:
        source = (work.get('primary_location') or {}).get('source') or {}
        name = normalise(source.get('display_name'))
        kind, title = work.get('type'), normalise(work.get('display_name'))
        raw = (work.get('display_name') or '').strip()
        if work.get('is_retracted') or kind in {'retraction', 'retracted'} or re.match(r'^(retraction|retracted)\b', title):
            reasons['retracted'] += 1
        elif kind == 'peer-review' or re.search(r'\bpublons\b', name) or re.match(r'^peer review\b', title) or LETTERS.match(raw):
            reasons['peer_review'] += 1
        elif kind in {'erratum', 'correction'} or re.match(r'^(correction|erratum|corrigendum)\b', title):
            reasons['correction'] += 1
        elif kind in {'study-registration', 'trial-registration'} or re.search(r'\b(aea randomized controlled trials|rct registry|clinicaltrials|trial registry|trial registration)\b', name):
            reasons['registration'] += 1
        elif kind == 'paratext' or ABSTRACT_BOOKS.match(raw) or (kind == 'book' and PROCEEDINGS.search(raw)):
            reasons['paratext'] += 1
        elif work.get('type') == 'dataset' or DATA_FILES.match(raw):
            reasons['dataset'] += 1
        elif re.search(repository, name):
            reasons['data_repository'] += 1
        elif not (source.get('id') or name) and not (kind == 'book' and work.get('doi')):
            reasons['no_source'] += 1
        else:
            kept.append(work)
    return kept, {'records_dropped': sum(reasons.values()),
                  'records_dropped_by_reason': {r: reasons[r] for r in ('retracted', 'peer_review', 'correction', 'registration', 'paratext', 'dataset', 'data_repository', 'no_source')},
                  'records_after_filter': len(kept)}


def doi_key(value):
    return re.sub(r'^(https?://(dx\.)?doi\.org/|doi:)', '', (value or '').strip().casefold())


def author_ids(paper):
    return {a['author']['id'] for a in paper.get('authorships', []) if a.get('author', {}).get('id')}


def institution_ids(paper, mapping):
    return {mapping.get(i['id'], i['id']) for a in paper.get('authorships', [])
            for i in a.get('institutions', []) if i.get('id') and mapping.get(i['id'], i['id']) is not None}


def funding_records(paper):
    records = list(paper.get('funders') or [])
    for award in paper.get('awards') or []:
        funder = award.get('funder')
        if isinstance(funder, dict):
            records.append(funder)
        elif award.get('funder_id'):
            records.append({'id': award['funder_id'], 'display_name': award.get('funder_display_name', '')})
    return records


def organisation_author(author):
    name = normalise(author.get('display_name'))
    return (author.get('type') in {'institution', 'organization', 'organisation'} or
            bool(re.search(r'^statistics\b|\b(directorate|commission|department|ministry|university|institute|bureau|council|foundation|consortium|association|agency|organisation|organization|publishing|oecd|unesco)\b|\b(bank of|monetary fund|b[u]dget office|regional office|world bank|(?:central|reserve) bank|federal reserve bank|bank for international settlements|research centre|research center)\b', name)))


def name_parts(name):
    # Fold German transliterations only for names, not paper titles.
    words = normalise(name).replace('ae', 'a').replace('oe', 'o').replace('ue', 'u').split()
    raw = (name or '').split()
    if len(words) < 2:
        return None
    # Preserve explicit surname-first names with the surname capitalised.
    if raw and raw[0].isupper() and sum(c.isalpha() for c in raw[0]) > 1 and not all(w.isupper() for w in raw):
        return words[0], words[1:]
    return words[-1], words[:-1]


def compatible_names(left, right):
    a, b = name_parts(left), name_parts(right)
    if not a or not b or a[0] != b[0]:
        return False
    return all(x == y if len(x) > 1 and len(y) > 1 else x[0] == y[0]
               for x, y in zip(a[1], b[1]))


def merge_people(works):
    """Resolve profiles with ORCID or name-plus-coauthor evidence; preserve an audit."""
    profiles, coauthors, organisations = defaultdict(list), defaultdict(set), {}
    bylines = defaultdict(set)
    titles_by_author, orcids_by_author = defaultdict(set), defaultdict(set)
    for work in works:
        people = []
        for auth in work.get('authorships', []):
            author = auth.get('author') or {}
            aid = author.get('id')
            if not aid:
                continue
            if organisation_author(author):
                organisations[aid] = author.get('display_name')
            else:
                profiles[aid].append(author)
                title = title_key(work.get('display_name'))
                if title:
                    titles_by_author[aid].add(title)
                for value in [author.get('orcid'), *(author.get('observed_orcids') or [])]:
                    if value:
                        orcids_by_author[aid].add(str(value).rstrip('/').rsplit('/', 1)[-1].upper())
                people.append(aid)
        for aid in people:
            coauthors[aid].update(set(people) - {aid})
            bylines[aid].add(id(work))
    parent = {aid: aid for aid in profiles}
    audit = []
    identity_members = {aid: {aid} for aid in profiles}
    def root(aid):
        while parent[aid] != aid:
            parent[aid] = parent[parent[aid]]
            aid = parent[aid]
        return aid
    def join(a, b, reason):
        left, right = sorted((root(a), root(b)))
        # Two names on one paper are two people.
        if left != right and not (set().union(*(bylines[x] for x in identity_members[left])) & set().union(*(bylines[y] for y in identity_members[right]))) and all(
                not (orcids_by_author[x] and orcids_by_author[y] and
                     orcids_by_author[x] != orcids_by_author[y]) or
                bool(titles_by_author[x] & titles_by_author[y])
                for x in identity_members[left] for y in identity_members[right]) and all(compatible_names(x.get('display_name'), y.get('display_name'))
                for a in identity_members[left] for b in identity_members[right] for x in profiles[a] for y in profiles[b]):
            parent[right] = left
            identity_members[left].update(identity_members.pop(right))
            audit.append({'left': a, 'right': b, 'reason': reason})
    orcids, names = defaultdict(set), defaultdict(set)
    for aid, variants in sorted(profiles.items()):
        for author in variants:
            for value in [author.get('orcid'), *(author.get('observed_orcids') or [])]:
                if not value:
                    continue
                key = str(value).rstrip('/').rsplit('/', 1)[-1].upper()
                for other in sorted(orcids[key]):
                    join(aid, other, 'shared ORCID; compatible surname and given names')
                orcids[key].add(aid)
            parts = name_parts(author.get('display_name'))
            if parts:
                names[(parts[0], parts[1][0][0])].add(aid)
    # Coauthor identities can resolve after an earlier name group was visited.
    changed = True
    while changed:
        before = len(audit)
        for members in names.values():
            members = sorted(members)
            for i, aid in enumerate(members):
                for other in members[:i]:
                    if root(aid) != root(other) and ({root(c) for c in coauthors[aid]} - {root(aid), root(other)}) & ({root(c) for c in coauthors[other]} - {root(aid), root(other)}):
                        join(aid, other, 'compatible surname and given names; shared coauthor')
        changed = len(audit) > before
    grouped = defaultdict(list)
    for aid, variants in profiles.items():
        grouped[root(aid)].extend(variants)
    canonical = {}
    for aid, variants in grouped.items():
        def fullness(author):
            parts = name_parts(author.get('display_name'))
            given = parts[1] if parts else []
            return (bool(given and len(given[0]) > 1), sum(len(w) for w in given if len(w) > 1),
                    len(given), author.get('display_name') or '')
        full = copy.deepcopy(max(variants, key=fullness))
        full['id'] = aid
        full['orcid'] = next((a['orcid'] for a in variants if a.get('orcid')), None)
        canonical[aid] = full
    result = copy.deepcopy(works)
    for work in result:
        auths, unknown = {}, []
        for auth in work.get('authorships', []):
            aid = (auth.get('author') or {}).get('id')
            if aid in organisations:
                auth['author']['id'] = None
                unknown.append(auth)
            elif aid in parent:
                target = root(aid)
                auth['author'] = copy.deepcopy(canonical[target])
                if target in auths:
                    by_id = {i['id']: i for i in auths[target].get('institutions', []) if i.get('id')}
                    by_id.update({i['id']: i for i in auth.get('institutions', []) if i.get('id')})
                    auths[target]['institutions'] = list(by_id.values())
                    auths[target]['last'] = auths[target].get('last') or auth.get('last')
                else:
                    auths[target] = auth
            else:
                unknown.append(auth)
        work['authorships'] = list(auths.values()) + unknown
    for row in audit:
        row['canonical'] = root(row['left'])
        row['name'] = canonical[row['canonical']].get('display_name')
    return result, {'people_merged': len(profiles) - len(grouped), 'people_merges': audit,
                    'organisation_authors_dropped': len(organisations),
                    'organisation_authors': [{'id': k, 'name': v} for k, v in sorted(organisations.items())]}


def title_key(value):
    return re.sub(r'\blabour\b', 'labor', normalise(value, True))


def surnames(work):
    return {normalise(a.get('author', {}).get('display_name')).split()[-1]
            for a in work.get('authorships', [])
            if normalise(a.get('author', {}).get('display_name')) and not organisation_author(a.get('author', {}))}


def doi_stem(value):
    match = re.match(r'^(10\.\d{4,9}/)([a-z]+)', doi_key(value))
    return ''.join(match.groups()) if match else None


def title_only_match(left, right):
    title = title_key(left.get('display_name'))
    if 'book' in {left.get('type'), right.get('type')}:
        return False
    if len(title.split()) <= 3 or title != title_key(right.get('display_name')):
        return False
    a, b = left.get('publication_year'), right.get('publication_year')
    if not a or not b or abs(a-b) > 1:
        return False
    # Named authors are evidence even when OpenAlex omitted their IDs.
    names_a, names_b = surnames(left), surnames(right)
    if names_a and names_b and names_a != names_b:
        return False
    sa = (left.get('primary_location') or {}).get('source') or {}
    sb = (right.get('primary_location') or {}).get('source') or {}
    sources_a = {sa.get('id'), normalise(sa.get('display_name')), sa.get('host_organization')}
    sources_b = {sb.get('id'), normalise(sb.get('display_name')), sb.get('host_organization')}
    shared_source = bool((sources_a & sources_b) - {None, ''})
    stem_a, stem_b = doi_stem(left.get('doi')), doi_stem(right.get('doi'))
    return shared_source or bool(stem_a and stem_a == stem_b)


def token_similarity(left, right):
    """Token-set similarity: punctuation/order/repeated tokens do not inflate differences."""
    a, b = set(left.split()), set(right.split())
    common = a & b
    if not common:
        return 0.
    full_a, full_b = ' '.join(sorted(a)), ' '.join(sorted(b))
    # A generic short title must not absorb longer studies by the same surname.
    if min(len(full_a), len(full_b)) / max(len(full_a), len(full_b)) < .8:
        return 0.
    shared = ' '.join(sorted(common))
    x = ' '.join(sorted(common) + sorted(a - b))
    y = ' '.join(sorted(common) + sorted(b - a))
    best = 0.
    for left, right in ((x, y), (shared, x), (shared, y)):
        matcher = SequenceMatcher(None, left, right)
        # Both checks are upper bounds; they cannot discard a qualifying match.
        if matcher.real_quick_ratio() >= .92 and matcher.quick_ratio() >= .92:
            best = max(best, matcher.ratio())
    return best


def version_kind(work):
    # Use the full normalized title: stopwords carry meaning in "Correction to".
    title = normalise(work.get('display_name'))
    if work.get('type') in {'erratum', 'correction', 'peer-review'}:
        return work['type']
    for pattern, kind in [(r'^(correction to|erratum|corrigendum)\b', 'erratum'),
                          (r'^(discussion of|comments? on|reply to|response to)\b', 'commentary'),
                          (r'\b(study protocol|review protocol|protocol for)\b', 'protocol'),
                          (r'\beditorial\b', 'editorial')]:
        if re.search(pattern, title):
            return kind
    return 'main'


def compatible_versions(left, right):
    return (version_kind(left) == version_kind(right) and
            {left.get('type'), right.get('type')} != {'book', 'book-chapter'})


def author_overlap(left, right):
    def signatures(work):
        return [(a.get('author', {}).get('id'), name_parts(a.get('author', {}).get('display_name')))
                for a in work.get('authorships', []) if not organisation_author(a.get('author', {}))]
    a, b = signatures(left), signatures(right)
    if not a or not b:
        return False
    edges = [[j for j, (bid, bn) in enumerate(b)
              if (aid and aid == bid) or (an and bn and an[0] == bn[0] and an[1][0][0] == bn[1][0][0])]
             for aid, an in a]
    matched = {}
    def match(i, seen):
        for j in edges[i]:
            if j not in seen:
                seen.add(j)
                if j not in matched or match(matched[j], seen):
                    matched[j] = i
                    return True
        return False
    return sum(match(i, set()) for i in range(len(a))) * 2 >= min(len(a), len(b))


def fuzzy_content_compatible(left, right):
    def words(work):
        return {re.sub(r'(ization|izing|ized|ize)$', 'ize', w) for w in title_key(work.get('display_name')).split()}
    a, b = words(left), words(right)
    return not (a - b and b - a)


def merge_works(works):
    paper_names = [surnames(w) for w in works]
    parent = list(range(len(works)))
    members = {i: [i] for i in parent}
    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    def union(i, j):
        a, b = root(i), root(j)
        if a != b:
            parent[b] = a
            members[a].extend(members.pop(b))
    def safe_group(i, j):
        def pair_safe(a, b):
            left, right = works[a], works[b]
            if paper_names[a] and paper_names[b] and not paper_names[a] & paper_names[b]:
                return False
            if not compatible_versions(left, right):
                return False
            sa = (left.get('primary_location') or {}).get('source') or {}
            sb = (right.get('primary_location') or {}).get('source') or {}
            da, db = doi_key(left.get('doi')), doi_key(right.get('doi'))
            return not (sa.get('type') == sb.get('type') == 'journal' and da and db and da != db)
        return all(pair_safe(a, b) for a in members[root(i)] for b in members[root(j)])
    dois, titles, ids = {}, defaultdict(list), {}
    additional = []
    for i, w in enumerate(works):
        if w.get('id') in ids:
            union(i, ids[w['id']])
        elif w.get('id'):
            ids[w['id']] = i
        doi = doi_key(w.get('doi'))
        if doi:
            if doi in dois and safe_group(i, dois[doi]):
                union(i, dois[doi])
            dois[doi] = i
        title = title_key(w.get('display_name'))
        if title:
            authors = author_ids(w)
            for j in titles[title]:
                if not compatible_versions(w, works[j]):
                    continue
                years = w.get('publication_year'), works[j].get('publication_year')
                if w.get('type') == works[j].get('type') == 'book' and (None in years or abs(years[0]-years[1]) > 1):
                    continue
                other = author_ids(works[j])
                if authors & other and safe_group(i, j):
                    union(i, j)
                elif (not authors or not other) and safe_group(i, j) and all(
                        bool(author_ids(works[a]) & author_ids(works[b])) or title_only_match(works[a], works[b])
                        for a in members[root(i)] for b in members[root(j)]):
                    if root(i) != root(j):
                        additional.append({'left': works[j]['id'], 'right': w['id'],
                                           'reason': 'matching non-generic title, nearby years and source/DOI stem; missing identified authors', 'similarity': 1.})
                    union(i, j)
            titles[title].append(i)
    # Surname buckets avoid comparing every title against the whole corpus.
    by_surname = defaultdict(list)
    keys = [title_key(w.get('display_name')) for w in works]
    for i, work in enumerate(works):
        names = surnames(work)
        candidates = sorted({j for name in names for j in by_surname[name]})
        for j in candidates:
            if not keys[i] or not keys[j] or keys[i] == keys[j] or root(i) == root(j) or not safe_group(i, j):
                continue
            # Every member must remain compatible. A preprint cannot bridge
            # two journal studies or bypass numeric/type guards indirectly.
            def pair_compatible(a, b):
                left, right = works[a], works[b]
                if not compatible_versions(left, right) or 'book' in {left.get('type'), right.get('type')}:
                    return False
                source_a = (left.get('primary_location') or {}).get('source') or {}
                source_b = (right.get('primary_location') or {}).get('source') or {}
                doi_a, doi_b = doi_key(left.get('doi')), doi_key(right.get('doi'))
                if source_a.get('type') == source_b.get('type') == 'journal' and doi_a and doi_b and doi_a != doi_b:
                    return False
                numbers_a, numbers_b = set(re.findall(r'\d+', keys[a])), set(re.findall(r'\d+', keys[b]))
                return (not (numbers_a and numbers_b and numbers_a != numbers_b) and
                        author_overlap(left, right) and fuzzy_content_compatible(left, right))
            if not all(pair_compatible(a, b) for a in members[root(i)] for b in members[root(j)]):
                continue
            score = token_similarity(keys[i], keys[j])
            if score >= .92:
                union(i, j)
                additional.append({'left': works[j]['id'], 'right': work['id'],
                                   'reason': 'similar title; at least half the smaller author list overlaps; no conflicting content words', 'similarity': round(score, 6)})
        for name in names:
            by_surname[name].append(i)
    groups = defaultdict(list)
    for i, w in enumerate(works):
        groups[root(i)].append(w)
    papers, audit = [], []
    def preference(w):
        source = (w.get('primary_location') or {}).get('source') or {}
        journal = w.get('type') == 'article' and source.get('type') == 'journal'
        published = w.get('type') == 'article'
        return (journal, published, bool(author_ids(w)), w.get('publication_year') or 0, w.get('cited_by_count') or 0, w.get('id') or '')
    for group in groups.values():
        keep = copy.deepcopy(max(group, key=preference))
        if not author_ids(keep) and any(author_ids(w) for w in group):
            keep['authorships'] = copy.deepcopy(max(group, key=lambda w: len(author_ids(w))).get('authorships', []))
        keep['cited_by_count'] = max(w.get('cited_by_count') or 0 for w in group)
        keep['version_ids'] = sorted({w['id'] for w in group if w.get('id')})
        keep['added'] = any(w.get('added') for w in group)
        # The preferred version supplies affiliations and the publication date.
        # Preserve funding evidence from all versions without adding citation counts.
        for field in ('funders', 'awards'):
            unique = {}
            for w in group:
                for item in w.get(field) or []:
                    import json
                    unique[json.dumps(item, sort_keys=True)] = item
            keep[field] = list(unique.values())
        papers.append(keep)
        if len(group) > 1:
            audit.append({'kept': keep['id'], 'versions': keep['version_ids'], 'title': keep.get('display_name')})
    papers.sort(key=lambda w: w.get('id', ''))
    return papers, {'papers_merged': len(works) - len(papers), 'paper_merges': audit,
                    'additional_paper_merges': additional, 'additional_paper_merge_count': len(additional)}


def rollup_institutions(institutions, config=None):
    config = config if config is not None else {'rollup': ROLLUP, 'network_bodies': NETWORK_BODIES}
    rules = config.get('rollup', config)
    networks = {n['id'] for n in config.get('network_bodies', [])}
    protected = set(rules.get('protected_ids', []))
    blocked = set(rules.get('blocked_parent_ids', []))
    patterns = rules.get('blocked_name_patterns', BLOCKED_PARENTS)
    mapping, examples, missing, ambiguous = {}, [], set(), []
    def allowed(i):
        return (i.get('type') in {'education', 'government', 'facility'} and
                not any(re.search(p, i.get('display_name') or '', re.I) for p in patterns))
    def eligible_parents(iid):
        candidates = set()
        for pid in institutions[iid].get('lineage') or []:
            if pid == iid:
                continue
            if pid not in institutions:
                missing.add(pid)
            elif pid not in networks and pid not in blocked and allowed(institutions[pid]):
                parent_inst = institutions[pid]
                child = institutions[iid]
                # Preserve a campus's location for internship searches.
                if child.get('type') == 'education' and parent_inst.get('type') != 'education':
                    continue
                if child.get('country_code') and parent_inst.get('country_code') and child['country_code'] != parent_inst['country_code']:
                    continue
                city = (child.get('geo') or {}).get('city')
                parent_city = (parent_inst.get('geo') or {}).get('city')
                if city and parent_city and city != parent_city:
                    continue
                candidates.add(pid)
        return candidates
    for iid, institution in sorted(institutions.items()):
        candidates = eligible_parents(iid)
        # Lineage is an unordered set, not a child-to-root sequence. Select roots
        # by ancestry. Prefer education roots over national research bodies.
        education = {p for p in candidates if institutions[p].get('type') == 'education'}
        if education:
            candidates = education
        roots = {p for p in candidates if not ((set(institutions[p].get('lineage') or []) - {p}) & candidates)}
        target = iid
        if iid not in protected and len(roots) == 1:
            target = next(iter(roots))
        elif iid not in protected and len(roots) > 1:
            ambiguous.append({'child_id': iid, 'child': institution.get('display_name', iid),
                              'candidate_ids': sorted(roots), 'reason': 'Multiple eligible roots; kept separate'})
        if iid in networks:
            target = None
        mapping[iid] = target
        if target is not None and target != iid:
            examples.append({'child_id': iid, 'child': institution.get('display_name', iid),
                             'parent_id': target, 'parent': institutions[target].get('display_name', target)})
    return mapping, {'institutions_rolled_up': len(examples), 'institution_rollups': examples,
                     'missing_parents': sorted(missing), 'ambiguous_parents': ambiguous}


def group_same_name_hubs(mapping, institutions, observed):
    groups = defaultdict(list)
    for iid in sorted({mapping.get(i, i) for i in observed} - {None}):
        inst = institutions.get(iid, {})
        name, country = normalise(inst.get('display_name')), inst.get('country_code')
        if name and country:
            groups[(name, country)].append(iid)
    targets, campuses, audit = {}, {}, []
    def related(a, b):
        one, two = institutions[a], institutions[b]
        city, other = (normalise((i.get('geo') or {}).get('city')) for i in (one, two))
        return bool(city and city == other) or a in (two.get('lineage') or []) or b in (one.get('lineage') or [])
    # A shared name is not enough: Presidency University in Kolkata and in Bengaluru are unrelated.
    families = []
    for (_, country), ids in groups.items():
        while ids:
            family, ids = [ids[0]], ids[1:]
            while near := [i for i in ids if any(related(i, j) for j in family)]:
                family += near
                ids = [i for i in ids if i not in near]
            families.append((country, sorted(family)))
    for country, ids in families:
        target = min(ids)
        for iid in ids:
            targets[iid] = target
        if len(ids) > 1:
            campuses[target] = [{'id': iid, 'name': institutions[iid]['display_name'],
                **{k: (institutions[iid].get('geo') or {}).get(k) for k in ('city', 'latitude', 'longitude')}} for iid in ids]
            audit.append({'name': institutions[target]['display_name'], 'country_code': country,
                          'kept': target, 'members': ids, 'campuses': campuses[target]})
    return {iid: targets.get(target, target) for iid, target in mapping.items()}, campuses, audit


def assign_homes(papers, mapping, institutions=None):
    history, listed = defaultdict(list), defaultdict(dict)
    original_affiliations = defaultdict(set)
    for w in papers:
        per_author = defaultdict(set)
        for a in w.get('authorships', []):
            aid = a.get('author', {}).get('id')
            if aid:
                original_affiliations[aid].update(i['id'] for i in a.get('institutions', []) if i.get('id'))
                for i in a.get('institutions', []):
                    target = mapping.get(i.get('id'), i.get('id'))
                    listed[aid].setdefault((w.get('publication_year') or 0, target), len(listed[aid]))
                per_author[aid].update(mapping.get(i['id'], i['id']) for i in a.get('institutions', []) if i.get('id') and mapping.get(i['id'], i['id']) is not None)
        for aid, insts in per_author.items():
            history[aid].append((w.get('publication_year') or 0, insts))
    homes, multiple = {}, 0
    for aid, rows in history.items():
        everywhere = Counter(i for _, ids in rows for i in ids)
        if not everywhere:
            homes[aid] = None
            continue
        multiple += len(everywhere) > 1
        # The last three years of their papers here: one recent paper should not move a person.
        latest = max(year for year, ids in rows if ids)
        recent = [(year, ids) for year, ids in rows if ids and year > latest-3]
        frequency = Counter(i for _, ids in recent for i in ids)
        last = {i: max(year for year, ids in recent if i in ids) for i in frequency}
        homes[aid] = min(frequency, key=lambda i: (-frequency[i], -last[i], -everywhere[i], ((institutions or {}).get(i) or {}).get('type') != 'education', listed[aid][(last[i], i)], i))
    return homes, {'authors_multiple_affiliations': sum(len(ids) > 1 for ids in original_affiliations.values()),
                   'authors_multiple_rolled_affiliations': multiple,
                   'authors_without_home': sum(i is None for i in homes.values())}


def fractional_counts(papers, mapping):
    counts = defaultdict(lambda: {'fractional': 0., 'raw': 0, 'citations': 0.})
    for w in papers:
        ids = institution_ids(w, mapping)
        for iid in ids:
            counts[iid]['fractional'] += 1 / len(ids)
            counts[iid]['raw'] += 1
            counts[iid]['citations'] += (w.get('cited_by_count') or 0) / len(ids)
    return dict(counts)


def funder_key(record):
    return record.get('id') or 'name:' + normalise(record.get('display_name'))


def merge_funders(records):
    by_id = defaultdict(list)
    for r in records:
        if r.get('id') or normalise(r.get('display_name')):
            by_id[funder_key(r)].append(r)
    # Match every known name alias after consolidating each ID.
    parent = {key: key for key in by_id}
    def root(k):
        if parent[k] != k:
            parent[k] = root(parent[k])
        return parent[k]
    names = {}
    for key, rows in sorted(by_id.items()):
        for r in rows:
            name = normalise(r.get('display_name'))
            if name:
                if name in names:
                    a, b = sorted([root(key), root(names[name])])
                    parent[b] = a
                names[name] = key
    merged, mapping, audit = {}, {}, []
    for key, rows in sorted(by_id.items()):
        target = root(key)
        mapping[key] = target
        canonical = merged.setdefault(target, {'id': target, 'display_name': rows[0].get('display_name') or target, 'aliases': []})
        canonical['aliases'] = sorted(set(canonical['aliases']) | {r.get('display_name') for r in rows if r.get('display_name')})
        if key != target:
            audit.append({'from': key, 'to': target, 'name': rows[0].get('display_name')})
    return list(merged.values()), mapping, {'funders_merged': len(by_id) - len(merged), 'funder_merges': audit}


def is_notable(paper, threshold=10):
    citations = paper.get('cited_by_count') or 0
    percentile = paper.get('citation_normalized_percentile') or {}
    top = isinstance(percentile, dict) and percentile.get('is_in_top_1_percent') is True
    fwci = paper.get('fwci')
    return bool((top and citations >= 50) or
                (isinstance(fwci, (int, float)) and fwci >= threshold and citations >= 20))


def short(value):
    return value.rsplit('/', 1)[-1] if value else value


def unify_cities(institutions):
    """Fold accents within a country; distinguish distant namesakes with regions."""
    import math
    institutions = copy.deepcopy(institutions)
    aliases = {'mangalore': 'mangaluru', 'tiruchchirappalli': 'tiruchirappalli'}
    groups = defaultdict(list)
    for inst in institutions.values():
        city = (inst.get('geo') or {}).get('city')
        if city and inst.get('country_code'):
            key = aliases.get(normalise(city), normalise(city))
            groups[(inst['country_code'], key)].append(inst)
    def distance(a, b):
        ga, gb = a['geo'], b['geo']
        if any(g.get(k) is None for g in [ga, gb] for k in ['latitude', 'longitude']):
            return 0
        la, lb = map(math.radians, [ga['latitude'], gb['latitude']])
        dl = math.radians(gb['latitude']-ga['latitude'])
        dn = math.radians(gb['longitude']-ga['longitude'])
        return 12742 * math.asin(min(1, math.sqrt(math.sin(dl/2)**2 + math.cos(la)*math.cos(lb)*math.sin(dn/2)**2)))
    for rows in groups.values():
        common = min(Counter(r['geo']['city'] for r in rows).items(), key=lambda x: (-x[1], x[0]))[0]
        split = any(distance(a, b)>100 for i, a in enumerate(rows) for b in rows[:i])
        regions = Counter(r['geo'].get('region') for r in rows if r['geo'].get('region'))
        # The main city keeps its plain name: one far namesake should not give "New York, New York".
        main = next((region for region, n in regions.items() if n >= .75 * sum(regions.values())), None)
        for inst in rows:
            region = inst['geo'].get('region')
            inst['geo']['city'] = common + (', '+region if split and region and region != main else '')
    return institutions


def filter_recipe(works, recipe):
    reasons = Counter()
    kept = []
    for work in works:
        topic = short((work.get('primary_topic') or {}).get('id')) or 'none'
        if short(work['id']) in recipe['drop_papers']:
            reasons['papers'] += 1
        elif not work.get('added') and topic in recipe['drop_topics']:
            reasons['topics'] += 1
        elif not work.get('added') and not recipe['from_year'] <= (work.get('publication_year') or 0) <= recipe['to_year']:
            reasons['years'] += 1
        else:
            kept.append(work)
    return kept, dict(reasons)


def topic_labels(papers, groups):
    counts = Counter(short((p.get('primary_topic') or {}).get('id')) or 'none' for p in papers)
    names = {short((p.get('primary_topic') or {}).get('id')) or 'none': (p.get('primary_topic') or {}).get('display_name') or 'No topic' for p in papers}
    if groups:
        labels = list(groups)
        indices = {tid: i for i, ids in enumerate(groups.values()) for tid in ids}
    else:
        top = sorted(counts, key=lambda tid: (-counts[tid], names[tid], tid))[:10]
        labels = [names[t] for t in top]
        indices = {tid: i for i, tid in enumerate(top)}
    for p in papers:
        p['themes'] = [indices.get(short((p.get('primary_topic') or {}).get('id')) or 'none', -1)]
    summary = Counter(p['themes'][0] for p in papers)
    return [{'label': label, 'description': '', 'papers': summary[i]} for i, label in enumerate(labels)] + [{'label': 'Other', 'description': '', 'papers': summary[-1]}]


def assemble(works, institutions, recipe, fetched_on, total_matching):
    from datetime import date
    works, drops = filter_recipe(works, recipe)
    # OpenAlex deletes some institutions but leaves their IDs on papers.
    works = [{**w, 'authorships': [{**a, 'institutions': [i for i in a.get('institutions') or [] if i.get('id') in institutions]}
                                   for a in w.get('authorships') or []]} for w in works]
    retained, exclusions = filter_corpus(works)
    # Mark who signed last before people merge, which moves authors without a profile to the end.
    for w in retained:
        for i, auth in enumerate(w['authorships']):
            auth['last'] = 0 < i == len(w['authorships'])-1 and not w.get('is_authors_truncated')
    retained, people_report = merge_people(retained)
    papers, counting = merge_works(retained)
    counting.update(people_report)
    counting.update(exclusions)
    themes = topic_labels(papers, recipe['topic_groups'])
    institutions = unify_cities(institutions)
    mapping, rollups = rollup_institutions(institutions)
    observed = {i['id'] for p in papers for a in p.get('authorships', []) for i in a.get('institutions', []) if i.get('id')}
    campus_mapping = dict(mapping)
    mapping, campuses, grouped = group_same_name_hubs(mapping, institutions, observed)
    counting['same_name_hub_groups'] = grouped
    rollups['institution_rollups'] = [r for r in rollups['institution_rollups'] if r['child_id'] in observed]
    rollups['institutions_rolled_up'] = len(rollups['institution_rollups'])
    for row in rollups['institution_rollups']:
        row['parent_id'] = mapping.get(row['parent_id'], row['parent_id'])
        row['parent'] = institutions[row['parent_id']]['display_name']
    counting.update(rollups)
    homes, report = assign_homes(papers, mapping, institutions)
    counting.update(report)
    counting['network_bodies'] = [{'id': n['id'], 'name': n['display_name'], 'papers': sum(any(i.get('id')==n['id'] for a in p.get('authorships', []) for i in a.get('institutions', [])) for p in papers)} for n in NETWORK_BODIES]
    counts = fractional_counts(papers, mapping)
    funders, funder_mapping, report = merge_funders([r for p in papers for r in funding_records(p)])
    counting.update(report)
    authors, people_rows, hub_papers, compact = {}, {}, defaultdict(list), []
    for ix, p in enumerate(papers):
        ids, hubs = author_ids(p), institution_ids(p, mapping)
        fs = {funder_mapping[funder_key(f)] for f in funding_records(p) if funder_key(f) in funder_mapping}
        awards = {}
        for award in p.get('awards') or []:
            name = award.get('display_name') or award.get('funder_award_id') or award.get('id')
            if name:
                key = short(award.get('id') or award.get('funder_award_id') or str(name))
                awards[key] = {'id': key, 'name': html.unescape(str(name)), 'funder': short(award.get('funder_id'))}
        compact.append({'id': short(p['id']), 'title': p.get('display_name') or '(Untitled)', 'y': p.get('publication_year'), 'c': p.get('cited_by_count') or 0,
                        'doi': p.get('doi'), 'h': sorted(short(h) for h in hubs), 'a': sorted(short(a) for a in ids), 't': p['themes'], 'n': is_notable(p),
                        'f': sorted(short(f) for f in fs), 'aw': list(awards.values()), 'source': html.unescape(((p.get('primary_location') or {}).get('source') or {}).get('display_name') or '') or None})
        for h in hubs:
            hub_papers[h].append(ix)
        for auth in p.get('authorships', []):
            author = auth.get('author') or {}
            if author.get('id'):
                authors[author['id']] = author
        leads = {a['author']['id'] for a in p.get('authorships', []) if a.get('last') and (a.get('author') or {}).get('id')}
        for aid in ids:
            row = people_rows.setdefault(aid, {'papers': [], 'led': [], 'led_titles': set(), 'eligible_single': False, 'fractional': 0., 'citations': 0, 'funders': Counter(), 'coauthors': Counter(), 'awards': Counter(), 'award_details': {}})
            row['papers'].append(ix)
            # Two editions of one paper, such as the German and English ones, count once.
            title = title_key(p.get('display_name')) or ix
            if aid in leads and title not in row['led_titles']:
                row['led_titles'].add(title)
                row['led'].append(ix)
            row['eligible_single'] |= compact[-1]['c'] >= 500 and len(p.get('authorships', [])) <= 10
            row['fractional'] += 1/len(ids)
            row['citations'] += compact[-1]['c']
            row['funders'].update(fs)
            row['awards'].update(awards.keys())
            row['award_details'].update(awards)
            row['coauthors'].update(ids-{aid})
    people = []
    for aid, row in people_rows.items():
        if len(row['papers']) < 2 and not row['eligible_single']:
            continue
        people.append({'id': short(aid), 'name': authors[aid].get('display_name') or short(aid), 'orcid': authors[aid].get('orcid'), 'home': short(homes.get(aid)),
                       'papers': row['papers'], **({'led': row['led']} if recipe['last_author_leads'] else {}), 'fractional': round(row['fractional'], 6), 'citations': row['citations'], 'notable': row['citations']>=1000,
                       'funders': {short(f): n for f, n in row['funders'].items()}, 'awards': [{**row['award_details'][a], 'papers': n} for a, n in row['awards'].most_common()],
                       'coauthors': [{'id': short(a), 'name': authors.get(a, {}).get('display_name') or short(a), 'papers': n} for a, n in sorted(row['coauthors'].items(), key=lambda x: (-x[1], x[0]))[:8]]})
    people.sort(key=lambda p: (-p['citations'], -len(p['papers']), p['id']))
    hubs = []
    for iid, count in counts.items():
        inst = institutions.get(iid, {})
        geo = inst.get('geo') or {}
        indices = hub_papers[iid]
        top, share = max(((ix, compact[ix]['c']/len(compact[ix]['h'])) for ix in indices), key=lambda x: (x[1], -x[0]), default=(None,0))
        hubs.append({'id': short(iid), 'name': inst.get('display_name') or short(iid), 'city': geo.get('city'), 'country': geo.get('country') or inst.get('country_code'), 'country_code': inst.get('country_code'),
                     'lat': geo.get('latitude'), 'lng': geo.get('longitude'), 'fractional': round(count['fractional'],6), 'raw': count['raw'], 'citations': round(count['citations'],6), 'papers': indices,
                     'top_paper': top, 'top_paper_share': share/count['citations'] if count['citations'] else 0,
                     'children': [{'id': short(r['child_id']), 'name': r['child']} for r in rollups['institution_rollups'] if r['parent_id']==iid],
                     **({'campuses': [{**c, 'id': short(c['id']), 'papers': [ix for ix in indices if c['id'] in institution_ids(papers[ix], campus_mapping)]} for c in campuses[iid]]} if iid in campuses else {}),
                     'people': [p['id'] for p in people if p['home']==short(iid)]})
    hubs.sort(key=lambda h: (-h['citations'], -h['fractional'], h['id']))
    counting.update({'works_before_dedupe': len(works), 'papers_after_dedupe': len(papers), 'people_total': len(people_rows), 'people_listed': len(people), 'people_dropped_below_two': len(people_rows)-len(people),
                     'papers_without_institutions': sum(not p['h'] for p in compact), 'hubs_without_coordinates': sum(h['lat'] is None or h['lng'] is None for h in hubs),
                     'papers_with_funders': sum(bool(p['f']) for p in compact), 'notable_papers': sum(p['n'] for p in compact), 'recipe_drops': drops,
                     'authorships_truncated': sum(w.get('is_authors_truncated') is True for w in works)})
    meta = {'title': recipe['title'], 'description': recipe['description'], 'status': 'ready', 'data_date': fetched_on, 'build_date': date.today().isoformat(),
            'first_year': min([recipe['from_year']]+[p['y'] for p in compact if isinstance(p['y'], int)]), 'last_year': max([recipe['to_year']]+[p['y'] for p in compact if isinstance(p['y'], int)]),
            'search': {k: recipe[k] for k in ('search', 'search_in', 'from_year', 'to_year', 'only_fields', 'max_papers', 'add_papers')},
            'total_matching': total_matching, 'search_kept': sum(not w.get('added') for w in works), 'cap_hit': total_matching > recipe['max_papers'],
            'drop_topics': len(recipe['drop_topics']), 'drop_papers': len(recipe['drop_papers']), 'grouped': bool(recipe['topic_groups']), 'last_author_leads': recipe['last_author_leads']}
    return {'meta': meta, 'hubs': hubs, 'people': people, 'themes': themes, 'funders': [{**f, 'id': short(f['id'])} for f in funders], 'counting': counting,
            'author_names': {short(aid): a.get('display_name') or short(aid) for aid, a in sorted(authors.items())}}, compact, counting


PAPER_COLUMNS = ['id', 'title', 'y', 'c', 'doi', 'h', 'a', 't', 'n', 'f', 'aw', 'source']


def pack_public(atlas, papers):
    atlas = copy.deepcopy(atlas)
    names = atlas.pop('author_names', {})
    aids = sorted(names)
    hids = sorted(h['id'] for h in atlas.get('hubs', []))
    sources = sorted({p['source'] for p in papers if p.get('source')})
    ai, hi, si = ({v: i for i, v in enumerate(values)} for values in (aids, hids, sources))
    atlas['meta'].update({'author_ids': aids, 'author_names': [names[a] for a in aids], 'hub_ids': hids, 'sources': sources, 'paper_columns': PAPER_COLUMNS, 'coauthor_columns': ['author', 'papers']})
    for person in atlas['people']:
        person['coauthors'] = [[ai[c['id']], c['papers']] for c in person['coauthors']]
    rows = []
    for paper in papers:
        row = {**paper, 'doi': doi_key(paper.get('doi')) or None, 'source': si.get(paper.get('source')), 'a': [ai[a] for a in paper['a']], 'h': [hi[h] for h in paper['h']]}
        rows.append([row.get(k) for k in PAPER_COLUMNS])
    return atlas, rows

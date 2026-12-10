'use strict';
const $ = id => document.getElementById(id);
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt = n => Number(n || 0).toLocaleString(undefined, {maximumFractionDigits:2});
const quantity = (n, singular, plural = singular + 's') => `${fmt(n)} ${Number(n) === 1 ? singular : plural}`;
const round = n => fmt(n >= 10 ? Math.round(n) : Math.round(n*10)/10);
const folded = new Map();
const foldSearch = text => {
  const key=String(text || '');
  if(!folded.has(key))folded.set(key,key.normalize('NFKD').toLowerCase().replace(/[łøđıæœ]/g,c=>({ł:'l',ø:'o',đ:'d',ı:'i',æ:'ae',œ:'oe'}[c])).replace(/[\u0300-\u036f]/g,'').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu,' ').trim());
  return folded.get(key);
};
// Search matches start at a word boundary.
const startsWord = (text, query) => ` ${foldSearch(text)}`.includes(` ${query}`);
const wholeWord = (text, query) => ` ${foldSearch(text)} `.includes(` ${query} `);
// "mit", "lse" and "nyu" find institutions by their initials.
const initials = name => String(name || '').split(/[\s,-]+/).filter(w=>/^\p{Lu}/u.test(w)).map(w=>foldSearch(w)[0]).join('');
const hubMatches = (name, query) => startsWord(name,query) || (/^[a-z]{3,6}$/.test(query) && initials(name).startsWith(query));
// Cities answer to their older names too.
const FORMER = {bengaluru:'Bangalore',mumbai:'Bombay',kolkata:'Calcutta',chennai:'Madras',pune:'Poona',mysuru:'Mysore',mangaluru:'Mangalore',puducherry:'Pondicherry',
  thiruvananthapuram:'Trivandrum',kochi:'Cochin',gurugram:'Gurgaon',vadodara:'Baroda',varanasi:'Benares',prayagraj:'Allahabad',kozhikode:'Calicut',beijing:'Peking',guangzhou:'Canton',
  yangon:'Rangoon','ho chi minh city':'Saigon',kyiv:'Kiev',odesa:'Odessa',kharkiv:'Kharkov',lviv:'Lvov'};
const COUNTRY = {US:['USA','US','U.S.A.','U.S.','America'],GB:['UK','U.K.','Great Britain','Britain','England','Scotland','Wales','Northern Ireland'],CZ:['Czech Republic'],TR:['Turkey'],KR:['Korea'],AE:['UAE']};
const cityNames = city => {
  const name=foldSearch(String(city || '').split(',')[0]);
  return [...new Set([foldSearch(city),name,foldSearch(FORMER[name]),...(name==='washington' ? ['washington dc','washington d c'] : [])])].filter(Boolean).sort((a,b)=>b.length-a.length);
};
// "Boston, USA" is asked as "boston", and "Utrecht, Netherlands" as "utrecht", for places in that country.
const withoutCountry = (h, query) => {
  const full=foldSearch(h.country);
  for(const name of [full,full.replace(/^the /,''),...(COUNTRY[h.country_code] || []).map(foldSearch)].sort((a,b)=>b.length-a.length))
    if(name && query.endsWith(' '+name))return query.slice(0,-name.length-1).replace(/ the$/,'');
  return query;
};
// Only whole city names count, so "salt" does not bring in Salt Lake City. "IISER Pune" works too.
const cityMatches = (h, query) => Boolean(h) && Boolean(query) && [...new Set([query,withoutCountry(h,query)])].some(asked=>
  [h,...(h.campuses || [])].some(place=>cityNames(place.city).some(city=>{
    if(!wholeWord(asked,city))return false;
    const rest=` ${asked} `.replace(` ${city} `,' ').trim();
    return !rest || hubMatches(h.name,rest);
  })));
const placeMatches = (h, query) => Boolean(h) && Boolean(query) && (hubMatches(h.name,query) || hubMatches(h.name,withoutCountry(h,query)) || cityMatches(h,query));
const oa = id => `https://openalex.org/${encodeURIComponent(id)}`;
const fundingLabel = 'Funders named on their papers. This is past funding, not a list of open calls.';
let atlas, papers = [], hubById = {}, personById = {}, funderById = {}, map, markers, selected, filtered = [], viewHubs = [];
const PAGE = 20;
let listLimit = PAGE, view = 'hubs', viewChosen = false;
function themeName(t) {
  const label = t === -1 ? 'Other' : atlas.themes[t]?.plain || atlas.themes[t]?.label || 'Other';
  return label === 'Other' ? 'Other topics' : label;
}
const THE = new Set(['United States','United Kingdom','Netherlands','Philippines','United Arab Emirates','Czech Republic','Dominican Republic','Maldives','Bahamas','Gambia','Cayman Islands']);
const inSentence = country => THE.has(country) ? 'the '+country : country;
function setDark(dark) {
  document.body.classList.toggle('dark', dark);
  const accent=getComputedStyle(document.body).getPropertyValue('--accent').trim();
  if(markers)markers.eachLayer(layer=>layer.setStyle({color:accent,fillColor:accent}));
  $('dark').setAttribute('aria-label', `Switch to ${dark ? 'light' : 'dark'} mode`);
  $('dark').title = $('dark').getAttribute('aria-label');
  try { localStorage.setItem('field-atlas-dark', dark ? '1' : '0'); } catch (_) {}
}
// Follow a host site that owns the theme through data-theme on the root element.
const hostTheme = document.documentElement?.dataset?.theme !== undefined;
if (hostTheme) {
  $('dark').hidden = true;
  new MutationObserver(() => { const accent=getComputedStyle(document.body).getPropertyValue('--accent').trim(); if(markers)markers.eachLayer(layer=>layer.setStyle({color:accent,fillColor:accent})); })
    .observe(document.documentElement, {attributes:true, attributeFilter:['data-theme']});
} else {
  try { setDark(localStorage.getItem('field-atlas-dark') === '1'); } catch (_) {}
  $('dark').onclick = () => setDark(!document.body.classList.contains('dark'));
}
function closePanel() {
  const old = selected; selected = null; $('panel').hidden = true;
  if (map) setTimeout(() => map.invalidateSize(), 0);
  const button = old && document.querySelector(`[data-${old.kind}="${CSS.escape(old.id)}"]`);
  (button || document.querySelector('[data-view][aria-pressed=true]'))?.focus({preventScroll:!button});
}
$('close').onclick = closePanel;
document.addEventListener('keydown', e => { if (e.key === 'Escape' && selected) closePanel(); });
function options(id, groups, label) {
  const current = $(id).value, fill=items=>items.map(([value, name]) => new Option(name, value));
  $(id).replaceChildren(new Option(label, ''), ...groups.flatMap(([title, items]) => {
    if(!title) return fill(items);
    const group=document.createElement('optgroup');group.label=title;group.append(...fill(items));return [group];
  }));
  $(id).value = groups.some(([, items]) => items.some(([v]) => v === current)) ? current : '';
}
function paperCounts(key) {
  const sets=new Map();
  for(const h of atlas.hubs)for(const [name,indices] of key(h)){if(!name)continue;if(!sets.has(name))sets.set(name,new Set());for(const i of indices)sets.get(name).add(i);}
  return [...sets].map(([name,set])=>[name,set.size]);
}
function updateCities() {
  const country = $('country').value;
  const cities = country ? paperCounts(h => h.country_code!==country ? [] : h.campuses?.map(c=>[c.city,c.papers]) || [[h.city,h.papers]]) : [];
  cities.sort((a,b)=>a[0].localeCompare(b[0]));
  const top=cities.slice().sort((a,b)=>b[1]-a[1] || a[0].localeCompare(b[0])).slice(0,8);
  const named=items=>items.map(([c])=>[c,c]);
  options('city', cities.length>12 ? [['Most papers',named(top)],['All cities',named(cities)]] : [['',named(cities)]], 'any city');
  // The city question only makes sense once a country is chosen and has more than one city.
  $('city-part').hidden = cities.length<2;
}
const WORLD = [[-48,-168],[72,180]];
function initMap() {
  if (!window.L) { $('map').textContent = 'Map library unavailable. Use the hub list below.'; return; }
  map = L.map('map', {worldCopyJump:false, zoomSnap:.1, minZoom:0, maxZoom:15, zoomControl:true, attributionControl:false,  scrollWheelZoom:false});
  map.fitBounds(WORLD);
  const credit=L.control.attribution({prefix:false}).addTo(map);
  map.createPane('hubs').style.zIndex=450;
  markers = L.layerGroup().addTo(map);
  const geo=JSON.parse($('atlas-world').textContent);
  L.geoJSON(geo, {interactive:false, style:{color:'#8d999f',weight:.6,fillColor:'#b3bdb7',fillOpacity:.22}}).addTo(map);
  credit.addAttribution('Map: Natural Earth');
  markers.bringToFront?.();
}
const between=(sorted,share)=>sorted[Math.round((sorted.length-1)*share)];
function zoomToChoice() {
  if(!map) return;
  const places=viewHubs.filter(h=>h.lat!=null && h.lng!=null);
  if(!$('country').value || !places.length) { map.fitBounds(WORLD,{animate:false}); return; }
  // Leave out the furthest few, so one distant campus does not shrink the whole country.
  const trim=places.length>20 ? .02 : 0, lats=places.map(h=>h.lat).sort((a,b)=>a-b), lngs=places.map(h=>h.lng).sort((a,b)=>a-b);
  map.fitBounds([[between(lats,trim),between(lngs,trim)],[between(lats,1-trim),between(lngs,1-trim)]],{padding:[45,45],maxZoom:$('city').value ? 5.5 : 7,animate:false});
}
function choiceCount() {
  return [$('country').value, $('city').value, $('theme').value !== '', $('time').value !== 'all',
    $('notable').checked, $('search').value.trim()].filter(Boolean).length;
}
function showChoices() {
  const chosen=id=>$(id).selectedOptions?.[0]?.textContent || '';
  $('country-text').textContent=$('country').value ? inSentence(chosen('country')) : 'anywhere';
  for(const id of ['city','theme','time','rank'])$(`${id}-text`).textContent=chosen(id);
  const hidden=[$('time').value !== 'all', $('notable').checked].filter(Boolean).length;
  const open=!$('more-choices').hidden;
  $('more-toggle').setAttribute('aria-expanded',String(open));
  $('more-toggle').textContent=open ? 'Fewer choices' : hidden ? `More choices (${hidden} on)` : 'More choices';
  $('start-over').hidden=choiceCount()===0;
}
// The address remembers the choices, so a reload keeps them and a link can open on one country.
const ADDRESS = {country:'country', city:'city', theme:'topic', time:'years', search:'find', rank:'rank', who:'people'};
function writeAddress() {
  const q=new URLSearchParams();
  for(const [id,key] of Object.entries(ADDRESS)) { const v=$(id).value.trim();if(v && v!=='all' && v!=='citations' && v!=='leaders' && (id!=='who' || atlas.meta.last_author_leads))q.set(key,v); }
  if($('notable').checked)q.set('standout','1');
  if(view!=='hubs')q.set('list',view);
  const text=q.toString();try { history.replaceState(null,'',(text ? '?'+text : location.pathname)+location.hash); } catch (_) {}
}
function readAddress() {
  const q=new URLSearchParams(location.search), pick=id=>{
    const v=q.get(ADDRESS[id]);
    if(v && [...$(id).options].some(o=>o.value===v)) $(id).value=v; else $(id).selectedIndex=0;
  };
  pick('country');updateCities();pick('city');pick('theme');pick('time');pick('rank');pick('who');
  $('search').value=q.get('find') || '';
  $('notable').checked=q.get('standout')==='1';
  $('more-choices').hidden=!($('notable').checked || $('time').value!=='all');
  const list=q.get('list');
  if(['hubs','people','papers'].includes(list)) { view=list;viewChosen=true; } else view=viewForSearch(foldSearch($('search').value));
}
function resetList() { listLimit = PAGE; }
// Typing a person's name opens People, an institution's name opens Institutions, anything else opens Papers.
function viewForSearch(query) {
  if(query.length<3) return 'hubs';
  if(atlas.hubs.some(h=>wholeWord(h.name,query) || (hubMatches(h.name,query) && !startsWord(h.name,query)))) return 'hubs';
  if(atlas.people.some(p=>wholeWord(p.name,query))) return 'people';
  if(atlas.hubs.some(h=>placeMatches(h,query))) return 'hubs';
  return atlas.people.some(p=>startsWord(p.name,query)) ? 'people' : 'papers';
}
function controls() {
  const names = new Map(atlas.hubs.filter(h=>h.country_code).map(h=>[h.country_code,h.country || h.country_code]));
  const countries = paperCounts(h=>[[h.country_code,h.papers]]);
  const named = items => items.map(([code])=>[code,names.get(code)]);
  options('country', [['Most papers',named(countries.slice().sort((a,b)=>b[1]-a[1]).slice(0,8))],
    ['All countries',named(countries).sort((a,b)=>a[1].localeCompare(b[1]))]], 'anywhere');
  options('theme', [['',atlas.themes.map((t,i)=>[t.label === 'Other' ? '-1' : String(i), themeName(t.label === 'Other' ? -1 : i)])]], 'any topic');
  updateCities();
  let typing;
  $('filters').addEventListener('submit', e => e.preventDefault());
  $('filters').addEventListener('input', e => {
    resetList();
    if(e.target.id==='search') {
      clearTimeout(typing);
      typing=setTimeout(()=>{
        const query=foldSearch($('search').value);
        if(!viewChosen) view=viewForSearch(query);
        render();
      },150);
      return;
    }
    if(e.target.id==='country') { $('city').value='';updateCities(); }
    const empty=!viewHubs.length;
    render();
    if(e.target.id==='country' || e.target.id==='city' || empty) zoomToChoice();
  });
  $('rank').addEventListener('input', () => { resetList();render(); });
  $('who').addEventListener('input', () => { resetList();render(); });
  $('filters').addEventListener('reset', () => setTimeout(() => {
    resetList();view='hubs';viewChosen=false;updateCities();render();zoomToChoice();$('country').focus();
  }, 0));
  $('more-toggle').onclick=()=>{ $('more-choices').hidden=!$('more-choices').hidden;showChoices(); };
  for(const button of document.querySelectorAll('[data-view]'))button.onclick=()=>{ view=button.dataset.view;viewChosen=true;resetList();renderList(); };
}
function matches(p) {
  const time=$('time').value, theme=$('theme').value, query=foldSearch($('search').value);
  const first = time === 'all' ? atlas.meta.first_year : atlas.meta.last_year - Number(time) + 1;
  if((p.y == null ? time !== 'all' : p.y < first || p.y > atlas.meta.last_year) || ($('notable').checked && !p.n)) return false;
  if(theme !== '' && !p.t.includes(Number(theme))) return false;
  if(query && !startsWord(p.title,query) && !p.h.some(h=>placeMatches(hubById[h],query)) && !p.a.some(a=>startsWord(personById[a]?.name || atlas.author_names?.[a],query))) return false;
  return true;
}
function geoMatch(h) {
  const country=$('country').value;
  return (!country || h.country_code===country) && (!$('city').value || h.city===$('city').value || h.campuses?.some(c=>c.city===$('city').value));
}
function hubPaperInPlace(h, index) {
  const city=$('city').value;
  return !city || !h.campuses || h.campuses.some(c=>c.city===city &&
    c.papers.includes(index));
}
function hubStats(h, indices) {
  const ps=indices.map(i=>papers[i]), byPerson=new Map();
  let citations=0, topPaper=null, topContribution=0;
  for(const i of indices) {
    const p=papers[i], share=p.c/p.h.length;citations+=share;
    if(topPaper===null || share>topContribution){topPaper=i;topContribution=share;}
    for(const a of new Set(p.a || []))byPerson.set(a,(byPerson.get(a)||0)+share);
  }
  const [id, contribution]=[...byPerson].sort((a,b)=>b[1]-a[1] || a[0].localeCompare(b[0]))[0] || [];
  const campus=h.campuses?.find(c=>c.city===$('city').value);
  return {...h, ...(campus ? {city:campus.city,lat:campus.latitude,lng:campus.longitude}:{}), visiblePapers:indices, raw:ps.length, fractional:ps.reduce((sum,p)=>sum+1/p.h.length,0), citations,
    topPaper,topPaperShare:citations?topContribution/citations:0,
    topPerson:id?{id,name:atlas?.author_names?.[id] || personById[id]?.name || id,share:citations?contribution/citations:0}:null};
}
// Area is proportional to value relative to the largest visible hub, so MIT stands out but small hubs stay visible.
let markerMax=1, markerSpan=25;
function markerRadius(value) { return 3+markerSpan*Math.sqrt(Math.max(0,value)/markerMax); }
function markerHubs(hubs) { markerMax=Math.max(1,...hubs.map(rankMetric)); return hubs.slice().sort((a,b)=>markerRadius(rankMetric(b))-markerRadius(rankMetric(a)) || rankMetric(b)-rankMetric(a) || a.id.localeCompare(b.id)); }
function rankMetric(h) { return $('rank').value === 'papers' ? h.raw : h.citations; }
function activePersonIndices() {
  const geoActive=$('city').value || $('country').value;
  return new Set(filtered.filter(i=>!geoActive || papers[i].h.some(id=>hubById[id] && geoMatch(hubById[id]) && hubPaperInPlace(hubById[id],i))));
}
function personStats(p, matching=activePersonIndices()) {
  const visiblePapers=p.papers.filter(i=>matching.has(i) && (!p.id || !papers[i].a || papers[i].a.includes(p.id)));
  return {...p,visiblePapers,visibleCitations:visiblePapers.reduce((sum,i)=>sum+papers[i].c,0)};
}
// In fields where the head of the group signs last, two such papers make a likely group leader.
const leads = p => (p.led || []).length>=2;
// A search for someone by name looks through everyone. A search for a place keeps the leaders.
const canChooseLeaders = () => {
  const query=foldSearch($('search').value);
  return Boolean(atlas?.meta?.last_author_leads) && (!query || atlas.hubs.some(h=>placeMatches(h,query)) || !atlas.people.some(p=>startsWord(p.name,query)));
};
const leadersOnly = () => $('who').value!=='everyone' && canChooseLeaders();
function rankLeaders(people) {
  const matching=activePersonIndices(), cites=p=>p.visibleLed.reduce((sum,i)=>sum+papers[i].c,0);
  return people.filter(leads).map(p=>({...personStats(p,matching),visibleLed:p.led.filter(i=>matching.has(i))})).filter(p=>p.visibleLed.length)
    .sort((a,b)=>b.visibleLed.length-a.visibleLed.length || cites(b)-cites(a) || a.id.localeCompare(b.id));
}
const latest = indices => Math.max(...indices.map(i=>papers[i].y || 0));
function rankPeople(people) {
  const matching=activePersonIndices();
  return people.map(p=>personStats(p,matching)).filter(p=>p.visiblePapers.length).sort((a,b)=>(
    $('rank').value==='papers' ? b.visiblePapers.length-a.visiblePapers.length : b.visibleCitations-a.visibleCitations)
    || b.visibleCitations-a.visibleCitations || a.id.localeCompare(b.id));
}
const percent = share => Math.round(100*(share || 0));
const placeName = h => esc([h.city,h.country].filter(Boolean).join(', ') || 'Place not recorded');
// Say it only when it changes how to read the number.
const onePaper = h => h.raw>1 && h.topPaperShare>=.5 ? `${percent(h.topPaperShare)}% from one paper` : '';
function hubButton(h) {
  return `<li class="row"><div><button type="button" data-hub="${esc(h.id)}">${esc(h.name)}</button><small>${placeName(h)}</small></div><span class="numbers">${round(h.citations)} ${round(h.citations)==='1'?'citation':'citations'}<small>${[quantity(h.raw,'paper'),onePaper(h)].filter(Boolean).join(', ')}</small></span></li>`;
}
let viewPeople=[], viewPapers=[];
function render() {
  showChoices();
  const query=foldSearch($('search').value), geoActive=$('city').value || $('country').value;
  filtered = papers.map((p,i)=>matches(p)?i:-1).filter(i=>i>=0);
  const set=new Set(filtered);
  viewHubs = atlas.hubs.filter(geoMatch).map(h=>hubStats(h,h.papers.filter(i=>set.has(i) && papers[i].h.includes(h.id) && hubPaperInPlace(h,i)))).filter(h=>h.raw).sort((a,b)=>rankMetric(b)-rankMetric(a) || a.id.localeCompare(b.id));
  const inPlace=new Set(viewHubs.flatMap(h=>h.visiblePapers));
  viewPapers=filtered.filter(i=>!geoActive || inPlace.has(i));
  // In a country or city, list the people who work there, not their co-authors elsewhere.
  viewPeople=(leadersOnly() ? rankLeaders : rankPeople)(atlas.people.filter(p=>!geoActive || (hubById[p.home] && geoMatch(hubById[p.home]))));
  if(query) {
    if(leadersOnly()) {
      // A search for a city or an institution lists the leaders based there, not those who write with them.
      const there=viewHubs.some(h=>cityMatches(h,query)) || (viewHubs.some(h=>placeMatches(h,query)) && !papers.some(p=>startsWord(p.title,query)));
      if(there)viewPeople=viewPeople.filter(p=>placeMatches(hubById[p.home],query) || wholeWord(p.name,query));
      const listed=new Set(viewPeople.map(p=>p.id));
      viewPeople=[...rankPeople(atlas.people.filter(p=>!listed.has(p.id) && wholeWord(p.name,query) && (!geoActive || (hubById[p.home] && geoMatch(hubById[p.home]))))),...viewPeople];
    }
    // Exact hits first: searching "Harvard" puts Harvard above the places its co-authors work.
    const first=(items,hit)=>[...items.filter(hit),...items.filter(x=>!hit(x))];
    viewHubs=first(viewHubs,h=>placeMatches(h,query));
    viewPeople=first(viewPeople,p=>startsWord(p.name,query) || placeMatches(hubById[p.home],query));
  }
  $('status').textContent=`${quantity(viewPapers.length,'paper')}, ${quantity(viewHubs.length,'institution')}`;
  $('map-note').textContent=`Bigger circles ${$('rank').value==='papers' ? 'publish more papers' : 'draw more citations'}. Click one to see its people and papers.`;
  if(markers) {
    markers.clearLayers();
    markerSpan=($('map').clientWidth<600 ? 13 : 25)*($('rank').value==='papers' && !$('country').value ? .5 : 1);
    const accent=getComputedStyle(document.body).getPropertyValue('--accent').trim();
    for(const h of markerHubs(viewHubs)) {
      if(h.lat == null || h.lng == null) continue;
      const circle=L.circleMarker([h.lat,h.lng],{radius:markerRadius(rankMetric(h)),weight:.7,color:accent,fillColor:accent,fillOpacity:.3,pane:'hubs',className:'hub-marker'}).addTo(markers);
      const tip=document.createElement('span');tip.textContent=`${h.name}: ${quantity(h.raw,'paper')}, ${round(h.citations)} citations`;circle.bindTooltip(tip);
      circle.on('click',()=>openHub(h.id));
      const el=circle.getElement(); if(el){el.setAttribute('role','button');el.setAttribute('aria-label',tip.textContent);el.setAttribute('tabindex','-1');}
    }
  }
  renderList();
  if(selected) selected.kind==='hub'?openHub(selected.id,false):openPerson(selected.id,false);
}
function renderList() {
  writeAddress();
  $('count-hubs').textContent=fmt(viewHubs.length);$('count-people').textContent=fmt(viewPeople.length);$('count-papers').textContent=fmt(viewPapers.length);
  for(const button of document.querySelectorAll('[data-view]'))button.setAttribute('aria-pressed',String(button.dataset.view===view));
  const choosable=view==='people' && canChooseLeaders();
  $('who-part').hidden=!choosable;$('who-text').textContent=$('who').value==='everyone' ? 'everyone' : 'likely group leaders';
  $('who-order').textContent=leadersOnly() && !$('search').value.trim() ? ', most papers led first' : '';
  $('rank-part').hidden=view==='papers' || (choosable && leadersOnly());
  const all={hubs:viewHubs,people:viewPeople,papers:viewPapers.slice().sort((a,b)=>papers[b].c-papers[a].c)}[view], shown=all.slice(0,listLimit);
  const noun={hubs:'institutions',people:choosable && leadersOnly() && viewPeople.every(p=>p.visibleLed) ? 'group leaders' : 'people',papers:'papers'}[view];
  if(!all.length) { $('list').innerHTML=`<p class="empty">No ${noun} here. ${noun==='group leaders' ? 'Show everyone, or try a wider choice above.' : 'Try a wider choice above, or look under another heading.'}</p>`;return; }
  $('list').innerHTML=(view==='papers' ? paperList(shown) : `<ol class="rows">${shown.map(x=>view==='hubs' ? hubButton(x) : personRow(x)).join('')}</ol>`)
    + (all.length>listLimit ? `<button type="button" class="more" id="more-rows">Show ${Math.min(40,all.length-listLimit)} more ${noun}</button>` : '');
  if($('more-rows')) $('more-rows').onclick=()=>{ const from=listLimit;listLimit+=40;renderList();$('list').querySelectorAll('li button, li a')[from]?.focus(); };
}
function personRow(p, inPanel = false) {
  p=p.visiblePapers ? p : personStats(p);
  return `<li class="row"><div><button type="button" data-person="${esc(p.id)}">${esc(p.name)}</button>${selected?.kind==='hub' && selected.id===p.home && inPanel ? '' : `<small>${esc(hubById[p.home]?.name || 'Institution not recorded')}</small>`}</div><span class="numbers">${p.visibleLed ? `${quantity(p.visibleLed.length,'paper')} led<small>of ${fmt(p.visiblePapers.length)} ${!inPanel ? 'here' : choiceCount() ? 'that fit your choices' : 'in this atlas'}${latest(p.visibleLed) ? `, latest ${latest(p.visibleLed)}` : ''}</small>` : `${quantity(p.visibleCitations,'citation')}<small>${quantity(p.visiblePapers.length,'paper')}</small>`}</span></li>`;
}
function paperList(indices) {
  return `<ol class="paper-list">${indices.map(i=>papers[i]).sort((a,b)=>b.c-a.c).map(p=>{
    const doi=(p.doi || '').replace(/^(https?:\/\/(dx\.)?doi\.org\/|doi:)/i,'');
    const link=doi ? 'https://doi.org/'+encodeURI(doi).replace(/["<>]/g,'') : oa(p.id);
    return `<li><a href="${esc(link)}" target="_blank" rel="noopener">${esc(p.title)}</a><small>${esc(p.y)} · ${quantity(p.c,'citation')}${p.n?' · Standout':''}${p.source?' · '+esc(p.source):''}</small></li>`;
  }).join('')}</ol>`;
}
function showPanel(content, focus) {
  $('panel').hidden=false;$('panel-content').innerHTML=content;
  if(map) setTimeout(()=>map.invalidateSize(),0);
  if(focus){$('close').focus({preventScroll:true});const rect=$('panel').getBoundingClientRect();if(innerWidth<801 || rect.bottom<0 || rect.top>innerHeight)$('panel').scrollIntoView({block:'start',behavior:'instant'});}
}
function firstFew(items, n, draw, noun) {
  const rest=items.slice(n);
  return draw(items.slice(0,n)) + (rest.length ? `<details class="rest"><summary>${fmt(rest.length)} more ${noun}</summary>${draw(rest)}</details>` : '');
}
const rows = people => `<ol class="rows">${people.map(p=>personRow(p,true)).join('')}</ol>`;
function openHub(id, focus=true) {
  const original=hubById[id];if(!original)return;selected={kind:'hub',id};
  const h=viewHubs.find(h=>h.id===id) || hubStats(original,[]);
  const set=new Set(h.visiblePapers), people=original.people.map(id=>personById[id]).filter(p=>p && p.papers.some(i=>set.has(i)));
  if(!set.size) {
    showPanel(`<h2>${esc(h.name)}</h2><p class="muted">${placeName(h)}</p><p>Nothing from here fits your choices above.</p>`,focus);
    return;
  }
  const themes=new Map();for(const i of set)for(const t of papers[i].t)themes.set(themeName(t),(themes.get(themeName(t))||0)+1);
  const top=h.topPaper!==null ? papers[h.topPaper] : null, ranked=rankPeople(people), heads=atlas.meta?.last_author_leads ? rankLeaders(people) : [], led=new Set(heads.map(p=>p.id)), others=ranked.filter(p=>!led.has(p.id)), best=h.visiblePapers.slice().sort((a,b)=>papers[b].c-papers[a].c);
  const oneAuthor=(h.topPerson?.share ?? 0)+1e-12>=.7 && h.raw>1;
  const units=[...(h.campuses || []).map(c=>[c.name,c.city].filter(Boolean).join(', ')),...h.children.map(c=>c.name)];
  showPanel(`<h2>${esc(h.name)}</h2><p class="muted">${placeName(h)}</p>
<p>${round(h.citations)} citations across ${quantity(h.raw,'paper')}${choiceCount() ? ', with your choices above' : ''}.${top && onePaper(h) ? ` ${percent(h.topPaperShare)}% of them come from one paper, “${esc(top.title)}”.` : ''}${oneAuthor ? ` Most belong to papers by ${esc(h.topPerson.name)}.` : ''}</p>
${heads.length ? `<h3>Likely group leaders</h3>${firstFew(heads,8,rows,'group leaders')}${others.length ? `<h3>Other people</h3>${firstFew(others,5,rows,'people')}` : ''}` : `<h3>People</h3>${ranked.length ? firstFew(ranked,8,rows,'people') : `<p>${original.people.length ? 'Nobody listed here has a paper that fits your choices.' : 'Nobody in our list of people works here, going by their papers.'}</p>`}`}
<h3>Most cited papers</h3>${firstFew(best,5,paperList,'papers')}
${themes.size ? `<h3>Topics</h3><p>${[...themes].sort((a,b)=>b[1]-a[1]).map(([t,n])=>`${esc(t)} (${fmt(n)})`).join(', ')}</p>` : ''}
${units.length ? `<details class="rest"><summary>What we count as part of it</summary><ul>${units.map(u=>`<li>${esc(u)}</li>`).join('')}</ul></details>` : ''}
<p><a href="${oa(id)}" target="_blank" rel="noopener">See it on OpenAlex</a></p>`,focus);
}
function openPerson(id, focus=true) {
  const p=personById[id];if(!p)return;selected={kind:'person',id};const home=hubById[p.home];
  const grants=p.awards || [], visible=personStats(p), total=p.papers.length;
  const funders=Object.entries(p.funders).sort((a,b)=>b[1]-a[1]);
  const coauthor=a=>`<li>${personById[a.id]?`<button type="button" data-person="${esc(a.id)}">${esc(a.name)}</button>`:esc(a.name)}, ${quantity(a.papers,'paper')} together</li>`;
  showPanel(`<h2>${esc(p.name)}</h2><p>${home?`<button type="button" data-hub="${esc(home.id)}">${esc(home.name)}</button><br>${placeName(home)}`:'Institution not recorded'}</p>
<p>${quantity(p.citations,'citation')} across ${quantity(total,'paper')} in this atlas.${visible.visiblePapers.length<total ? ` ${quantity(visible.visiblePapers.length,'paper')} with ${quantity(visible.visibleCitations,'citation')} ${visible.visiblePapers.length===1?'fits':'fit'} your choices above.` : ''}</p>
${p.led?.length ? `<p>They are the last author on ${fmt(p.led.length)} of these papers${latest(p.led) ? `, most recently in ${latest(p.led)}` : ''}.${leads(p) ? ' In this field that often means they lead the group.' : ''}</p>` : ''}
<h3>Papers</h3>${visible.visiblePapers.length ? firstFew(visible.visiblePapers.slice().sort((a,b)=>papers[b].c-papers[a].c),8,paperList,'papers') : '<p>No papers match your choices.</p>'}
${p.coauthors.length ? `<h3>Writes with</h3><ul>${p.coauthors.map(coauthor).join('')}</ul>` : ''}
<h3>Who has funded the work</h3>${funders.length?`<p class="muted">${fundingLabel}</p><ul>${funders.map(([f,n])=>`<li>${esc(funderById[f]?.display_name || f)}, ${quantity(n,'paper')}</li>`).join('')}</ul>`:'<p>These papers name no funder in OpenAlex. They may still have had one.</p>'}${grants.length?`<details class="rest"><summary>Grants named</summary><ul>${grants.map(g=>`<li>${esc(g.name)}, ${quantity(g.papers,'paper')}</li>`).join('')}</ul></details>`:''}
<p><a href="${oa(id)}" target="_blank" rel="noopener">See them on OpenAlex</a></p>`,focus);
}
document.addEventListener('click', e => {const h=e.target.closest('[data-hub]'), p=e.target.closest('[data-person]');if(h)openHub(h.dataset.hub);else if(p)openPerson(p.dataset.person);});
function countingText() {
  const c=atlas.counting, m=atlas.meta, s=m.search;
  const quoted=s.search.map(p=>`“${esc(p)}”`), phrases=quoted.length<2?quoted.join(''):quoted.slice(0,-1).join(', ')+' or '+quoted.at(-1);
  const rules=`<details class="rest"><summary>The exact rules, for anyone checking the work</summary>
<p>We exclude retractions, peer reviews, corrections, study or trial registrations, paratext, datasets, data repositories and records without a source, except books with a DOI. Explicitly added papers bypass the year and topic exclusions; paper exclusions still apply.</p>
<p>A shared DOI joins compatible versions. Matching titles need an overlapping author ID. Without identified authors, a title needs more than three content words, years within one year and a shared source, publisher or DOI stem. Conflicting named authors and book volumes stay separate. Similar titles need 92% token similarity, at least 80% length coverage, at least half the smaller author list overlapping and no conflicting content words. Conflicting numbers, commentary, protocols, book/chapter pairs and distinct journal DOIs stay separate. Each guard applies to every member of a merged group. Journal articles take priority; citations use the largest version count.</p>
<p>Institutions split each paper and its citations equally among distinct eligible institutions. Filters keep these original shares. Child units join one eligible lineage root in the same recorded city and country. Umbrella bodies are blocked. Ambiguous joint units stay separate. Hubs with the same name and country join when they share a city or one belongs to the other; their panels retain campus locations. Five networks whose fellows work at other institutions (NBER, CEPR, IZA, CESifo and CIFAR) receive no share and cannot be a home.</p>
<p>Two names on one paper never merge. Otherwise names merge through shared ORCID with compatible surnames and given names, or compatible names plus a shared coauthor. Full given names must agree; initials can match full names. Different ORCIDs block merging unless the profiles share a paper title. Organisation authors are excluded. Each person receives full paper citations and has one home: the most frequent eligible institution in the three years ending with their latest paper here. On a tie we take the most recent, then the most frequent in all their papers here, then a university, then the one listed first on the paper. This estimate may be out of date.</p>
<p>A standout paper needs the OpenAlex top-1% flag and at least 50 citations, or a field-weighted citation impact of at least 10 and at least 20 citations. Funding records show past support and may be incomplete.</p>
<p>${quantity(m.authorships_truncated,'record')} had author lists truncated by OpenAlex at 100 authors. Missing authors can affect institutions and people. ${quantity(c.papers_without_institutions,'paper')} had no eligible institution. ${quantity(c.records_dropped,'source record')} failed the source rules. Topic counts assign exactly one topic to each paper.</p></details>`;
  const dropped=[m.drop_topics && quantity(m.drop_topics,'topic'), m.drop_papers && quantity(m.drop_papers,'single paper')].filter(Boolean).join(' and ');
  $('counting-content').innerHTML=`<p>A program made these counts. Use them to find people and places. Citations alone cannot tell you whose work is good.</p>
<dl><dt>Which papers</dt><dd>Papers from ${esc(s.from_year)} to ${esc(s.to_year)} in OpenAlex, a free index of research, that mention ${phrases} in their ${s.search_in==='title'?'title':'title or abstract'}. ${s.only_fields?.length?`We searched ${fmt(s.only_fields.length)} of OpenAlex’s 26 broad subjects. `:''}${quantity(m.total_matching,'record')} matched.${m.cap_hit?` We took the ${fmt(s.max_papers)} most cited, so papers with fewer than ${quantity(m.lowest_citations,'citation')} may be missing, and recent work suffers most.`:''}${m.added_by_hand?` We added ${quantity(m.added_by_hand,'paper')} by hand that the search missed.`:''}${dropped?` An AI model left out ${dropped} that did not belong.`:''} After we removed records that are not papers and joined duplicates, ${quantity(c.papers_after_dedupe,'paper')} remained. Some good papers will be missing, and a few strays will have got in.</dd>
<dt>One paper, several versions</dt><dd>A working paper and its journal article count once, with the higher of the two citation counts.</dd>
<dt>Institutions</dt><dd>When a paper’s authors come from four institutions, each gets a quarter of its citations, so an institution can have half a citation. A national body such as France’s CNRS appears as one place, at its head office, though its laboratories are spread across the country. ${quantity(c.papers_without_institutions,'paper')} ${c.papers_without_institutions===1?'names':'name'} no institution we can place, so ${c.papers_without_institutions===1?'it appears':'they appear'} in the list of papers and not on the map.</dd>
<dt>People</dt><dd>Each author gets a paper’s full citation count. We list anyone with two papers here, or one with at least 500 citations and no more than 10 authors. Their institution is the one named most often on their papers here from the last three years they published, so it can be out of date. Many people have more than one; we show one.</dd>
${m.last_author_leads?`<dt>Group leaders</dt><dd>In this field the head of a research group usually signs a paper last. So we call anyone who is the last author on two or more papers here a likely group leader. It is a guess. It misses people who have just started a group, or who sign elsewhere in the list, and it includes some who lead no group. Check the person’s own website before you write to them.</dd>\n`:''}<dt>Topics</dt><dd>${m.grouped?'OpenAlex gave each paper a topic. An AI model grouped those topics and named the groups.':'OpenAlex gave each paper a topic. We show the ten biggest.'} Each paper has one topic.</dd>
<dt>Date</dt><dd>We took the data from OpenAlex on ${esc(m.data_date)}.</dd></dl>`+rules;
}
(async()=>{
  try {
    ({atlas,papers}=JSON.parse($('atlas-data').textContent));
    if(atlas.meta.paper_columns)papers=papers.map(row=>{const p=Object.fromEntries(atlas.meta.paper_columns.map((k,i)=>[k,row[i]]));p.source=atlas.meta.sources[p.source] || null;return p;});
    if(atlas.meta.hub_ids)for(const p of papers)p.h=p.h.map(i=>atlas.meta.hub_ids[i]);
    if(atlas.meta.author_ids){atlas.author_names=Object.fromEntries(atlas.meta.author_ids.map((id,i)=>[id,atlas.meta.author_names[i]]));for(const p of papers)p.a=p.a.map(i=>atlas.meta.author_ids[i]);}
    if(atlas.meta.coauthor_columns)for(const p of atlas.people)p.coauthors=p.coauthors.map(row=>{
      const co=Object.fromEntries(atlas.meta.coauthor_columns.map((k,i)=>[k,row[i]]));
      if(co.author!==undefined){co.id=atlas.meta.author_ids[co.author];co.name=atlas.author_names[co.id];}
      return co;
    });
    document.title=atlas.meta.title;
    $('atlas-title').textContent=atlas.meta.title;
    if(atlas.meta.description)$('atlas-intro').textContent=atlas.meta.description;
    countingText();
    if(atlas.meta.status!=='ready') {
      $('status').classList.add('error');$('status').textContent=atlas.meta.message || 'Data not loaded. The first OpenAlex pull is pending.';
      $('list').innerHTML='<p class="empty">No data loaded.</p>';
      for(const el of $('filters').elements)el.disabled=true;
      initMap(); return;
    }
    hubById=Object.fromEntries(atlas.hubs.map(h=>[h.id,h]));personById=Object.fromEntries(atlas.people.map(p=>[p.id,p]));funderById=Object.fromEntries(atlas.funders.map(f=>[f.id,f]));
    initMap();controls();readAddress();render();zoomToChoice();
  } catch(error) {
    $('status').classList.add('error');$('status').textContent=error.message;
    $('list').innerHTML='<p class="empty">The atlas data did not load. Try reloading the page.</p>';
  }
})();

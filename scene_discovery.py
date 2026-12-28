#!/usr/bin/env python3
"""Worldwide Dark-Music event discovery with schema.org-based automatic verification.
All dated, genre-matched scene search results are automatically approved and published.
"""
import hashlib, html, json, re, time, urllib.parse
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

ROOT=Path(__file__).resolve().parent
CONFIG=ROOT/'data'/'scene_event_sources.json'
CANDIDATES=ROOT/'data'/'scene_event_candidates.json'
TODAY=date.today()
UA='Mozilla/5.0 (compatible; Nachtfragment-Scene-Discovery/1.0; +https://nachtfragment.de)'
PAUSE=0.65
MAX_BYTES=1_000_000

def norm(s):
    return re.sub(r'\s+',' ',html.unescape(str(s or ''))).strip()

def canonical(url):
    try:
        p=urllib.parse.urlsplit(str(url or '').strip())
        if p.scheme not in ('http','https') or not p.netloc: return ''
        q=[(k,v) for k,v in urllib.parse.parse_qsl(p.query,keep_blank_values=True)
           if not k.lower().startswith('utm_') and k.lower() not in {'fbclid','gclid','ref'}]
        return urllib.parse.urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path or '/',
                                        urllib.parse.urlencode(q),''))
    except Exception: return ''

def fetch_bing(query):
    url='https://www.bing.com/search?q='+urllib.parse.quote(query)+'&count=30'
    req=Request(url,headers={'User-Agent':UA,'Accept':'text/html,application/xhtml+xml;q=0.9,*/*;q=0.5'})
    try:
        with urlopen(req,timeout=18) as r:
            raw=r.read(MAX_BYTES).decode('utf-8','replace')
    except Exception as e:
        print('SEARCH_ERROR',type(e).__name__,query[:100]); return []
    out=[]
    blocks=re.findall(r'<li\b(?=[^>]*\bclass\s*=\s*["\'][^"\']*\bb_algo\b[^"\']*["\'])[^>]*>(.*?)</li>',raw,re.I|re.S)
    for block in blocks:
        m=re.search(r'<h2\b[^>]*>\s*<a\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',block,re.I|re.S)
        if not m: continue
        url=canonical(html.unescape(m.group(1)).replace('&amp;','&'))
        title=norm(re.sub(r'(?is)<[^>]+>',' ',m.group(2)))
        ps=re.findall(r'<p\b[^>]*>(.*?)</p>',block,re.I|re.S)
        snippet=norm(' '.join(re.sub(r'(?is)<[^>]+>',' ',p) for p in ps))
        if url and title: out.append({'title':title,'url':url,'snippet':snippet})
    return out

MONTHS={'jan':1,'january':1,'feb':2,'february':2,'mar':3,'march':3,'apr':4,'april':4,'may':5,'jun':6,'june':6,'jul':7,'july':7,'aug':8,'august':8,'sep':9,'sept':9,'september':9,'oct':10,'october':10,'nov':11,'november':11,'dec':12,'december':12,
'januar':1,'februar':2,'märz':3,'maerz':3,'april':4,'mai':5,'juni':6,'juli':7,'august':8,'september':9,'oktober':10,'november':11,'dezember':12}
def event_date(text):
    t=norm(text)
    pats=[
      (r'\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b','ymd'),
      (r'\b(\d{1,2})\s*[-–]\s*(\d{1,2})\.?\s+([A-Za-zÄÖÜäöü]+)\s+(20\d{2})\b','range_month'),
      (r'\b([A-Za-zÄÖÜäöü]+)\s+(\d{1,2})\s*[-–]\s*(\d{1,2})[,]?\s+(20\d{2})\b','range_monthfirst'),
      (r'\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b','dmy'),
      (r'\b(\d{1,2})\.?\s+([A-Za-zÄÖÜäöü]+)\s+(20\d{2})\b','month'),
      (r'\b([A-Za-zÄÖÜäöü]+)\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(20\d{2})\b','monthfirst')]
    found=[]
    for pat,kind in pats:
      for m in re.finditer(pat,t,re.I):
        try:
          if kind=='ymd': y,mo,d=map(int,m.groups())
          elif kind=='range_month':
            d,_,mon,y=m.groups(); mo=MONTHS.get(mon.casefold(),MONTHS.get(mon.casefold()[:3])); d=int(d); y=int(y)
          elif kind=='range_monthfirst':
            mon,d,_,y=m.groups(); mo=MONTHS.get(mon.casefold(),MONTHS.get(mon.casefold()[:3])); d=int(d); y=int(y)
          elif kind=='dmy':
            d,mo,y=map(int,m.groups())
            if mo>12: continue
          elif kind=='month':
            d,mon,y=m.groups(); mo=MONTHS.get(mon.casefold(),MONTHS.get(mon.casefold()[:3])); d=int(d); y=int(y)
          else:
            mon,d,y=m.groups(); mo=MONTHS.get(mon.casefold(),MONTHS.get(mon.casefold()[:3])); d=int(d); y=int(y)
          if not mo: continue
          dt=date(int(y),int(mo),int(d))
          if TODAY<=dt<=date(TODAY.year+3,12,31): found.append((m.start(),dt.isoformat()))
        except (ValueError,TypeError): pass
    return min(found)[1] if found else None

def classify(text):
    t=text.casefold()
    if re.search(r'\b(festival|fest)\b',t): return 'Festival'
    if re.search(r'\b(club.?night|party|dj.?night|nacht|club event|goth night)\b',t): return 'Clubnacht / Party'
    if re.search(r'\b(tour|concert|gig|live|show|konzert|auftritt)\b',t): return 'Konzert / Tour'
    return 'Szene-Veranstaltung'

def genre_tags(text):
    terms=['darkwave','post-punk','post punk','coldwave','gothic','goth','goth-rock','deathrock','ebm','industrial','dark electro','dark electronic','minimal synth','minimal wave','synthpop','neofolk','ethereal wave','futurepop','electro-industrial']
    t=text.casefold()
    return [x for x in terms if x in t][:8]

SPORTS_CONTEXT=re.compile(
    r'\\b(live\\s+score|final\\s+score|box\\s+score|scoreboard|game\\s+recap|match\\s+preview|game\\s+preview|'
    r'game\\s+results?|college\\s+basketball|college\\s+football|basketball|american\\s+football|soccer|baseball|'
    r'hockey|tennis|ncaa|ncaaf|ncaab|espn|nfl|nba|mlb|nhl|sports?\\s+news|athletics\\s+score|'
    r'play.?by.?play|standings|league\\s+table|kickoff|tip.?off|quarterback|touchdown|'
    r'jaguars|cowboys|union\\s+commonwealth|miami\\s*\\(oh\\))\\b',re.I)

def is_sports_result(row):
    """Reject sports fixtures/results using actual result text and source URL."""
    fields=[row.get(k,'') for k in ('title','name','snippet','url','event_url','source_name','search_query')]
    content=' '.join(str(v or '') for v in fields)
    url=' '.join(str(row.get(k,'') or '') for k in ('url','event_url')).casefold()
    if SPORTS_CONTEXT.search(content): return True
    if re.search(r'(?:espn\\.com|foxsports\\.com|cbssports\\.com|sports\\.yahoo\\.com|ncaa\\.com|nba\\.com|nfl\\.com|mlb\\.com|nhl\\.com)',url): return True
    return False


def schema_event_objects(value):
    if isinstance(value, list):
        for item in value:
            yield from schema_event_objects(item)
    elif isinstance(value, dict):
        types=value.get('@type',[])
        if isinstance(types,str): types=[types]
        if any(str(t).casefold() in {'event','musicevent','festival','theaterevent'} for t in types):
            yield value
        for key,val in value.items():
            if key not in {'@context','@type'}:
                yield from schema_event_objects(val)

def verify_schema_event(candidate):
    """Approve only a real Event object with exact date, location and dark-scene genre evidence."""
    url=candidate.get('url','')
    host=urllib.parse.urlsplit(url).netloc.lower()
    if not url or any(x in host for x in ('news.google.com','facebook.com','instagram.com','youtube.com','spotify.com')):
        return None
    req=Request(url,headers={'User-Agent':UA,'Accept':'text/html,application/xhtml+xml'})
    try:
        with urlopen(req,timeout=15) as response:
            if response.status!=200: return None
            page=response.read(MAX_BYTES).decode('utf-8','replace')
    except Exception as exc:
        print('VERIFY_FETCH_ERROR',host,type(exc).__name__)
        return None
    scripts=re.findall(r"<script\b[^>]*type=['\"]application/ld\+json['\"][^>]*>(.*?)</script>",page,re.I|re.S)
    page_text=norm(re.sub(r'(?is)<[^>]+>',' ',page))
    page_genres=genre_tags(page_text)
    if not page_genres: return None
    for raw in scripts:
        try: data=json.loads(html.unescape(raw))
        except Exception: continue
        for event in schema_event_objects(data):
            start=str(event.get('startDate') or '')[:10]
            if start!=candidate.get('date'): continue
            loc=event.get('location') or {}
            if isinstance(loc,str):
                venue=loc; address={}
            else:
                venue=str(loc.get('name') or '') if isinstance(loc,dict) else ''
                address=(loc.get('address') or {}) if isinstance(loc,dict) else {}
            if isinstance(address,str): address={'streetAddress':address}
            if not venue and not address: continue
            city=str(address.get('addressLocality') or '') if isinstance(address,dict) else ''
            country=str(address.get('addressCountry') or '') if isinstance(address,dict) else ''
            name=norm(event.get('name') or candidate.get('title'))
            if not name: continue
            return {
                'id':candidate.get('id'),'name':name,
                'title':str(event.get('name') or candidate.get('title')),
                'date':start,'venue':venue or None,'city':city or None,
                'country':country or None,
                'event_type':candidate.get('event_type') or 'Szene-Veranstaltung',
                'genres':page_genres[:8],'event_url':url,'source_name':host,
                'status':'verified','review_required':False,
                'verified_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
                'verification_note':'Automatisch freigegeben: schema.org-Event mit übereinstimmendem Datum, Veranstaltungsort und Dark-Music-Genre auf der Quellseite bestätigt.'
            }
    return None

def main():
    cfg=json.loads(CONFIG.read_text(encoding='utf-8'))
    queries=list(cfg.get('queries',[]))
    for domain in cfg.get('directories',[]):
        queries.append(f'site:{domain} (darkwave OR post-punk OR gothic OR EBM OR industrial) (concert OR gig OR festival OR "club night" OR party) 2027')
    old=json.loads(CANDIDATES.read_text(encoding='utf-8')) if CANDIDATES.exists() else {'candidates':[]}
    rows=old.get('candidates',[]) if isinstance(old,dict) else []
    by_key={}
    for r in rows:
        if isinstance(r,dict) and r.get('date') and r.get('url'):
            try:
                if date.fromisoformat(r['date'])>=TODAY and not is_sports_result(r):
                    by_key[(r['url'],r['date'])]=r
            except Exception: pass
    stats={'queries':0,'results':0,'dated_candidates':0,'search_errors':0}
    for i,q in enumerate(queries,1):
        results=fetch_bing(q); stats['queries']+=1; stats['results']+=len(results)
        for hit in results:
            combined=hit['title']+' '+hit['snippet']
            # Reject obvious non-event editorial content and broad unrelated results.
            if re.search(r'\b(album review|track review|new album|new single|music video|interview|playlist|lyrics)\b',combined,re.I): continue
            # Genre evidence must occur in the result itself, never merely in the search query.
            if is_sports_result({**hit,'search_query':q}): continue
            tags=genre_tags(combined)
            if not tags: continue
            dt=event_date(hit['title'])
            if not dt: dt=event_date(hit['snippet'])
            if not dt: continue
            # Keep only results with an explicit event signal, not generic genre pages.
            if not re.search(r'\b(event|festival|concert|gig|tour|live|show|party|club.?night|konzert|veranstaltung|tickets|line.?up)\b',combined+' '+q,re.I): continue
            url=hit['url']
            host=urllib.parse.urlsplit(url).netloc.lower()
            if any(x in host for x in ('facebook.com','instagram.com','tiktok.com','youtube.com','youtu.be','spotify.com')): continue
            title=hit['title'][:240]
            key=(url,dt)
            previous=by_key.get(key,{})
            identity=hashlib.sha1((url+'|'+dt).encode()).hexdigest()[:16]
            by_key[key]={**previous,'id':identity,'title':title,'date':dt,'url':url,
              'snippet':hit['snippet'][:600],'event_type':classify(combined+' '+q),
              'genres':tags,'source_name':host,'search_query':q,
              'status':'needs_review','review_required':True,
              'first_seen':previous.get('first_seen') or datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'last_seen':datetime.now(timezone.utc).isoformat(timespec='seconds'),
              'verification_note':'Öffentliches Suchergebnis mit möglichem Veranstaltungstermin. Datum, Ort, Line-up und Originalquelle redaktionell prüfen; nicht automatisch veröffentlicht.'}
            stats['dated_candidates']+=1
        if i%5==0: print(f'Suche {i}/{len(queries)} · {stats["dated_candidates"]} datierte Kandidaten')
        time.sleep(PAUSE)
    candidates=sorted(by_key.values(),key=lambda x:(x.get('date','9999'),x.get('title','').casefold()))
    payload={'updated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
      'scope':'worldwide_dark_music_scene','count':len(candidates),'stats':stats,'candidates':candidates}
    # Auto-publish only when the original page itself confirms a matching schema.org Event,
    # exact date, location and dark-music genre evidence. Search-result wording is not enough.
    approved=[]
    verified_count=0
    for row in candidates:
        if is_sports_result(row): continue
        try:
            event_date_value=date.fromisoformat(str(row.get('date','')))
        except Exception:
            continue
        if event_date_value < TODAY or not row.get('url') or not genre_tags(
            str(row.get('title',''))+' '+str(row.get('snippet',''))
        ):
            continue
        verified=verify_schema_event(row)
        if not verified: continue
        verified_count+=1
        row['status']='verified'
        row['review_required']=False
        row['verification_note']=verified['verification_note']
        approved.append(verified)

    CANDIDATES.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

    approved_path=ROOT/'data'/'scene_events.json'
    existing_obj=json.loads(approved_path.read_text(encoding='utf-8')) if approved_path.exists() else {'events':[]}
    existing=existing_obj.get('events',[]) if isinstance(existing_obj,dict) else []
    # Remove legacy false positives from the published scene feed as well.
    existing=[row for row in existing if isinstance(row,dict) and not is_sports_result(row)]
    merged={}
    for row in existing+approved:
        if isinstance(row,dict) and row.get('date') and (row.get('event_url') or row.get('url')) and not is_sports_result(row):
            key=(row.get('id') or '',row.get('date'))
            merged[key]=row
    approved_rows=sorted(merged.values(),key=lambda x:(x.get('date','9999'),x.get('name','').casefold()))
    approved_payload={'updated_at':datetime.now(timezone.utc).isoformat(timespec='seconds'),
      'scope':'international_dark_music_scene','count':len(approved_rows),'events':approved_rows}
    approved_path.write_text(json.dumps(approved_payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('SCENE_DISCOVERY',json.dumps(stats,ensure_ascii=False))
    print('SCENE_CANDIDATES',len(candidates))
    print('SCENE_AUTO_APPROVED',len(approved))
    print('SCENE_SCHEMA_VERIFIED',verified_count)

if __name__=='__main__': main()

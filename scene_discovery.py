#!/usr/bin/env python3
"""Broad, worldwide Dark-Music scene event discovery.
Search results are research candidates only. Nothing is auto-published.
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
      (r'\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b','dmy'),
      (r'\b(\d{1,2})\.?\s+([A-Za-zÄÖÜäöü]+)\s+(20\d{2})\b','month'),
      (r'\b([A-Za-zÄÖÜäöü]+)\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(20\d{2})\b','monthfirst')]
    found=[]
    for pat,kind in pats:
      for m in re.finditer(pat,t,re.I):
        try:
          if kind=='ymd': y,mo,d=map(int,m.groups())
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
                if date.fromisoformat(r['date'])>=TODAY: by_key[(r['url'],r['date'])]=r
            except Exception: pass
    stats={'queries':0,'results':0,'dated_candidates':0,'search_errors':0}
    for i,q in enumerate(queries,1):
        results=fetch_bing(q); stats['queries']+=1; stats['results']+=len(results)
        for hit in results:
            combined=hit['title']+' '+hit['snippet']
            # Reject obvious non-event editorial content and broad unrelated results.
            if re.search(r'\b(album review|track review|new album|new single|music video|interview|playlist|lyrics)\b',combined,re.I): continue
            tags=genre_tags(combined+' '+q)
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
    CANDIDATES.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('SCENE_DISCOVERY',json.dumps(stats,ensure_ascii=False))
    print('SCENE_CANDIDATES',len(candidates))

if __name__=='__main__': main()

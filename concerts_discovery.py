#!/usr/bin/env python3
"""Nachtfragment concert discovery from public artist/source pages, Schema.org, iCalendar feeds, public HTML search and publicly indexed Facebook events.
No API keys. Candidates require an explicit future event date and matching artist.
Only candidates with sufficient evidence are automatically published; others remain for review.
"""
import hashlib, html, json, os, re, sys, time, urllib.parse, xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
ARTISTS_FILE = ROOT / 'data' / 'artists.json'
CHARTS_FILE = ROOT / 'data' / 'music-charts.json'
SOURCES_FILE = ROOT / 'data' / 'concert_sources.json'
CANDIDATES_FILE = ROOT / 'data' / 'concert_candidates.json'
CONCERTS_FILE = ROOT / 'concerts.json'
STATUS_FILE = ROOT / 'data' / 'concerts_status.json'
TODAY = date.fromisoformat(os.getenv('NACHTFRAGMENT_TODAY', date.today().isoformat()))
UA = 'Mozilla/5.0 (compatible; Nachtfragment-Concert-Discovery/5.8; +https://nachtfragment.de)'
MAX_ARTISTS = max(0, int(os.getenv('CONCERTS_MAX_ARTISTS', '65') or '65'))
MAX_PAGES = max(1, int(os.getenv('CONCERTS_MAX_PAGE_CHECKS', '180') or '120'))
PAUSE = max(0.0, float(os.getenv('CONCERTS_QUERY_PAUSE', '0.7') or '0.7'))
MAX_BYTES = 1_500_000
RSS_PER_ARTIST = max(1, int(os.getenv('CONCERTS_RSS_RESULTS', '18') or '18'))
RSS_ENABLED = os.getenv('CONCERTS_RSS_ENABLED', '0').strip().lower() not in {'0','false','no'}
EVENT_WORDS = re.compile(r'\b(live|concert|gig|show|tour|festival|konzert|auftritt|termine|tourdates|tour dates|tickets|supporting|upcoming dates|live dates|on stage|doors open)\b', re.I)
REVIEW_OR_RELEASE = re.compile(r'\b(review|live review|concert review|album review|track review|premiere|new single|new album|new ep|releases? (?:new |a |their )?(?:single|album|ep)|release date|music video|official video|remix|interview|conversation with|album stream|track-by-track)\b', re.I)
PAST_EVENT = re.compile(r'\b(20(?:19|20|21|22|23|24|25)|past dates|last night|last week|last month|yesterday|reviewed live)\b', re.I)
# News words that strongly indicate non-music meanings of ambiguous artist names.
NON_MUSIC_CONTEXT = re.compile(r'\b(customs? seizes?|customs? officials?|customs? officers?|customs? authorities?|border (control|officials?|police)|cannabis|marijuana|drug seizure|seized .*?(drug|cannabis|marijuana)|ghana revenue authority|tax authority|import duties|smuggling|contraband)\b', re.I)

# Sports results and fixtures are never concert events, even when a search result contains a future date.
SPORTS_CONTEXT = re.compile(r'\b(live\s+score|final\s+score|box\s+score|scoreboard|game\s+recap|match\s+preview|game\s+preview|game\s+results?|college\s+basketball|college\s+football|basketball|american\s+football|soccer|baseball|hockey|tennis|ncaa|ncaaf|ncaab|espn|athletics\s+score|sports?\s+news)\b', re.I)

def is_sports_result(row):
    """Reject sports fixtures/results using title, snippet, publisher and URL evidence."""
    if not isinstance(row, dict):
        return False
    url = ' '.join(str(row.get(k) or '') for k in ('url', 'source_url')).casefold()
    host = urlsplit(canonical_url(row.get('url') or row.get('source_url'))).netloc.lower()
    if host == 'espn.com' or host.endswith('.espn.com'):
        return True
    content = ' '.join(str(row.get(k) or '') for k in ('title', 'snippet', 'source_name', 'source', 'search_query'))
    if SPORTS_CONTEXT.search(content) or SPORTS_CONTEXT.search(url):
        return True
    if re.search(r'\bvs\.?\s+', content, re.I) and re.search(r'\b(score|game|match|basketball|football|soccer|baseball|hockey|ncaa|espn)\b', content + ' ' + url, re.I):
        return True
    return False
TRACKING = {'fbclid', 'gclid', 'mc_cid', 'mc_eid', 'ref', 'referrer'}
SKIP_NAME = re.compile(r'newcomer|linkliste|weblinks|rezension|review|top\s*50|zwischen darkwave|playlist|porträt|portrait', re.I)

def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def load_json(path, default):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError): return default

def save_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)

def rows_from(obj, keys):
    if isinstance(obj, list): return obj
    if isinstance(obj, dict):
        for k in keys:
            if isinstance(obj.get(k), list): return obj[k]
    return []

def canonical_url(value):
    try:
        p = urlsplit(str(value or '').strip())
        if p.scheme not in ('http', 'https') or not p.netloc: return ''
        q = [(k,v) for k,v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in TRACKING]
        return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path or '/', urlencode(q), ''))
    except Exception: return ''

def norm(value):
    return re.sub(r'[^\w]+', ' ', html.unescape(str(value or '')).casefold(), flags=re.UNICODE).strip()

def mentioned(name, text):
    a, t = norm(name), norm(text)
    return bool(a and t and re.search(r'(?<!\w)' + re.escape(a).replace(r'\ ', r'\s+') + r'(?!\w)', t))

def load_artists():
    result, seen = [], set()
    for row in rows_from(load_json(ARTISTS_FILE, {}), ('artists','bands','acts','items')):
        if isinstance(row, str): name, page = row.strip(), ''
        elif isinstance(row, dict):
            name = str(row.get('name') or row.get('artist') or row.get('title') or '').strip()
            page = str(row.get('nachtfragment_url') or row.get('url') or row.get('website') or '').strip()
        else: continue
        if not name or len(name) > 100 or SKIP_NAME.search(name): continue
        # Remove repeated page-title suffixes such as "Sotiria Sotiria – Porträt".
        name = re.sub(r'\s*[–-]\s*(Porträt|Portrait|Playlist|Linkliste).*$','',name,flags=re.I).strip()
        words = name.split()
        if len(words) >= 4 and len(set(w.casefold() for w in words)) <= 2:
            # Only collapse clear duplicate pairs, e.g. "Deus Ex Lumina Deus Ex Lumina".
            half = len(words)//2
            if len(words) % 2 == 0 and [w.casefold() for w in words[:half]] == [w.casefold() for w in words[half:]]:
                name = ' '.join(words[:half])
        key = name.casefold()
        if key not in seen:
            result.append({'name': name, 'page': canonical_url(page)})
            seen.add(key)

    # Chart artists are an additional discovery pool for live dates. They are
    # searched for public event announcements, but chart/release entries are
    # never converted into concert records themselves.
    chart_obj = load_json(CHARTS_FILE, {})
    chart_tracks = rows_from(chart_obj, ('tracks', 'artists', 'items'))
    chart_added = 0
    for track in chart_tracks:
        if not isinstance(track, dict):
            continue
        name = str(track.get('artist') or track.get('name') or '').strip()
        if not name or len(name) > 100 or SKIP_NAME.search(name):
            continue
        key = name.casefold()
        if key in seen:
            continue
        result.append({'name': name, 'page': '', 'discovery_source': 'nachtfragment_music_charts'})
        seen.add(key)
        chart_added += 1
    print(f'Chart-Erweiterung: {chart_added} zusätzliche Künstler aus data/music-charts.json geladen.')
    return result

def load_sources():
    """Load actual public event pages only. Search references and URL templates are handled separately."""
    out=[]
    for row in rows_from(load_json(SOURCES_FILE, {}), ('sources','venues','clubs','organizers','festivals','pages','items')):
        if isinstance(row, str):
            url, name, artists, enabled, kind = row, row, [], True, 'event_page'
        elif isinstance(row, dict):
            if row.get('enabled', True) is False:
                continue
            kind = str(row.get('type') or 'event_page').casefold()
            # Artist search templates are used to construct targeted RSS searches, not fetched as event pages.
            if row.get('url_template') or kind in {'artist_search', 'search_reference'}:
                continue
            if kind not in {'event_search', 'event_calendar', 'event_page', 'venue_calendar', 'organizer_calendar', 'festival_calendar', 'scene_source', 'calendar_feed'}:
                continue
            url = row.get('url') or row.get('website') or row.get('calendar_url') or row.get('events_url') or ''
            name = str(row.get('name') or row.get('title') or url)
            a = row.get('artists') or row.get('artist') or []
            artists = [a] if isinstance(a, str) else a if isinstance(a, list) else []
        else:
            continue
        url=canonical_url(url)
        if url:
            out.append({'url':url,'name':name,'artists':[str(x) for x in artists if x],
                        'resolve_original_event_links':bool(row.get('resolve_original_event_links', False)) if isinstance(row, dict) else False})
    return out


def load_festival_sources():
    """Use verified festival entries in the Nachtfragment directory as lineup cross-check pages."""
    data = load_json(ROOT / 'data' / 'nachtfragment.json', [])
    out = []
    seen = set()
    for row in data if isinstance(data, list) else []:
        if not isinstance(row, dict):
            continue
        kinds = row.get('type') or []
        if isinstance(kinds, str):
            kinds = [kinds]
        categories = row.get('categories') or []
        if isinstance(categories, str):
            categories = [categories]
        is_festival = (
            str(row.get('record_type') or '').casefold() == 'festival'
            or any('festival' in str(x).casefold() for x in kinds)
            or any('festival' in str(x).casefold() for x in categories)
        )
        if not is_festival:
            continue
        url = canonical_url(row.get('source_url') or row.get('url') or row.get('website'))
        if not url or url in seen:
            continue
        name = str(row.get('name') or 'Nachtfragment Festival-Eintrag').strip()
        out.append({'url': url, 'name': name, 'artists': [], 'kind': 'festival_directory'})
        seen.add(url)
    print(f'Festival-Abgleich: {len(out)} Festival-/Line-up-Seiten aus data/nachtfragment.json geladen.')
    return out


def load_artist_search_domains():
    """Read configured artist-search URL templates (e.g. Songkick/Bandsintown)."""
    domains=[]
    for row in rows_from(load_json(SOURCES_FILE, {}), ('sources','items')):
        if not isinstance(row, dict) or row.get('enabled', True) is False:
            continue
        template=str(row.get('url_template') or '').strip()
        if not template or str(row.get('type') or '').casefold() != 'artist_search':
            continue
        sample=template.replace('{artist}', 'nachtfragment-test')
        host=urlsplit(sample).netloc.lower()
        if host and host not in domains:
            domains.append(host.removeprefix('www.'))
    return domains

def fetch(url):
    req=Request(url, headers={'User-Agent':UA,'Accept':'text/html,application/xhtml+xml;q=0.9,*/*;q=0.5'})
    try:
        with urlopen(req, timeout=18) as r:
            final=r.geturl(); typ=(r.headers.get('Content-Type') or '').lower()
            raw=r.read(MAX_BYTES).decode('utf-8','replace')
            if 'html' not in typ and 'xhtml' not in typ and 'calendar' not in typ and not final.lower().endswith(('.ics','.ical')):
                return {'ok':False,'reason':'unsupported_content:'+typ[:70],'url':final}
            return {'ok':True,'reason':'ok','url':final,'content_type':typ,'raw':raw}
    except HTTPError as e: return {'ok':False,'reason':f'http_{e.code}','url':url}
    except URLError as e: return {'ok':False,'reason':'url_error:'+str(getattr(e,'reason',e))[:100],'url':url}
    except Exception as e: return {'ok':False,'reason':type(e).__name__+':'+str(e)[:100],'url':url}

def unfold_ical_lines(raw):
    """Unfold RFC 5545 continuation lines and return property/value pairs."""
    text = raw.replace('\r\n', '\n').replace('\r', '\n')
    physical = text.split('\n')
    logical = []
    for line in physical:
        if line.startswith((' ', '\t')) and logical:
            logical[-1] += line[1:]
        else:
            logical.append(line)
    return logical

def ical_unescape(value):
    return (value or '').replace(r'\n', ' ').replace(r'\N', ' ').replace(r'\,', ',').replace(r'\;', ';').replace(r'\\', '\\').strip()

def parse_ical_events(raw):
    """Read public .ics feeds without external packages; retain only VEVENT fields."""
    events=[]; current=None
    for line in unfold_ical_lines(raw):
        if line.strip().upper() == 'BEGIN:VEVENT':
            current={}; continue
        if line.strip().upper() == 'END:VEVENT':
            if current: events.append(current)
            current=None; continue
        if current is None or ':' not in line: continue
        left,value=line.split(':',1)
        key=left.split(';',1)[0].upper()
        if key in {'SUMMARY','DTSTART','DTEND','URL','LOCATION','DESCRIPTION','UID'}:
            current[key]=ical_unescape(value)
    return events

def parse_ical_date(value):
    value=(value or '').strip()
    if not value: return None
    # RFC5545 date-only and UTC/local datetime forms.
    m=re.match(r'^(\d{4})(\d{2})(\d{2})',value)
    if not m: return None
    try: return valid_date(f'{m.group(1)}-{m.group(2)}-{m.group(3)}')
    except Exception: return None

def jsonld_objects(raw):
    blocks=re.findall(r'(?is)<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script\s*>',raw)
    out=[]
    for b in blocks:
        try:
            x=json.loads(html.unescape(b).strip()); out.extend(x if isinstance(x,list) else [x])
        except (json.JSONDecodeError, TypeError): pass
    return out

def events_in(obj):
    if isinstance(obj,dict):
        typ=obj.get('@type'); types=typ if isinstance(typ,list) else [typ]
        if any(str(t).casefold()=='event' for t in types): yield obj
        for v in obj.values():
            if isinstance(v,(dict,list)): yield from events_in(v)
    elif isinstance(obj,list):
        for v in obj: yield from events_in(v)

def valid_date(value):
    try:
        d=date.fromisoformat(str(value or '')[:10])
        return d.isoformat() if TODAY <= d <= date(TODAY.year+3,12,31) else None
    except ValueError: return None

def venue_city(event):
    loc=event.get('location') or {}
    if isinstance(loc,list): loc=loc[0] if loc else {}
    if not isinstance(loc,dict): return None,None
    addr=loc.get('address') or {}
    city=addr.get('addressLocality') if isinstance(addr,dict) else None
    return (str(loc.get('name')).strip() if loc.get('name') else None, str(city).strip() if city else None)

def performer_names(event):
    p=event.get('performer') or event.get('performers') or []
    if isinstance(p,dict): p=[p]
    return ' '.join(str(x.get('name') or '') if isinstance(x,dict) else str(x) for x in p if isinstance(x,(dict,str)))

class EventCardParser(__import__('html.parser').parser.HTMLParser):
    """Collect article/list/event-card text and links from ordinary HTML calendars."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]; self.blocks=[]; self.active=[]
    def handle_starttag(self, tag, attrs):
        attrs=dict(attrs); cls=(attrs.get('class') or '').casefold(); ident=(attrs.get('id') or '').casefold()
        is_block = tag in {'article','li'} or (tag in {'div','section'} and re.search(r'event[-_ ]?(?:card|item|entry)|gig[-_ ]?(?:card|item|entry)|concert[-_ ]?(?:card|item|entry)|listing[-_ ]?(?:item|entry)|termin[-_ ]?(?:card|item|entry)|veranstaltung[-_ ]?(?:card|item|entry)', cls+' '+ident))
        if is_block:
            item={'tag':tag,'depth':len(self.stack),'text':[],'links':[]}
            self.active.append(item)
        if tag=='a' and attrs.get('href'):
            for item in self.active:
                item['links'].append(attrs['href'])
        self.stack.append(tag)
    def handle_endtag(self, tag):
        if self.stack:
            # Close the most recent matching tag, tolerating malformed markup.
            idx=next((i for i in range(len(self.stack)-1,-1,-1) if self.stack[i]==tag),None)
            if idx is not None: self.stack=self.stack[:idx]
        for item in list(self.active):
            if item['tag']==tag and item['depth']>=len(self.stack):
                text=' '.join(' '.join(item['text']).split())
                if text: self.blocks.append({'text':text,'links':item['links'][:]})
                self.active.remove(item)
    def handle_data(self, data):
        if data.strip():
            for item in self.active: item['text'].append(data.strip())

def date_from_text(text):
    """Extract explicit future dates from event-card text; never use publication dates."""
    t=html.unescape(text or '')
    patterns=[r'\b(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})\b',
              r'\b(\d{1,2})[.](\d{1,2})[.](20\d{2})\b',
              r'\b(\d{1,2})\s+(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(20\d{2})\b',
              r'\b(\d{1,2})\.?\s+(Januar|Februar|März|Maerz|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s+(20\d{2})\b']
    months={'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12,
            'januar':1,'februar':2,'märz':3,'maerz':3,'april':4,'mai':5,'juni':6,'juli':7,'august':8,'september':9,'oktober':10,'november':11,'dezember':12}
    for i,pat in enumerate(patterns):
        m=re.search(pat,t,re.I)
        if not m: continue
        try:
            if i==0: y,mo,d=map(int,m.groups())
            elif i==1: d,mo,y=map(int,m.groups())
            else: d,mon,y=m.groups(); mo=months[mon[:3].casefold()] if i==2 else months[mon.casefold()]; d=int(d); y=int(y)
            value=date(int(y),int(mo),int(d)).isoformat()
            return valid_date(value)
        except (ValueError,KeyError): pass
    return None

def extract_html_event_cards(raw, base_url, artists, resolve_original_event_links=False):
    parser=EventCardParser()
    try: parser.feed(raw)
    except Exception: pass
    out=[]
    for block in parser.blocks:
        text=block['text']
        if not EVENT_WORDS.search(text): continue
        dt=date_from_text(text)
        if not dt: continue
        artist=next((a['name'] for a in artists if mentioned(a['name'],text)),None)
        if not artist: continue
        title=text[:220]
        links=[]
        for href in block['links']:
            u=canonical_url(urljoin(base_url,html.unescape(href)))
            if u and urlsplit(u).netloc.lower()==urlsplit(base_url).netloc.lower() and u not in links: links.append(u)
        event_url=next((u for u in links if u.rstrip('/')!=base_url.rstrip('/')),base_url)
        # For selected aggregator sources, follow the linked event article and prefer
        # its concrete venue, organiser or ticket page over the aggregator article.
        if resolve_original_event_links and event_url.rstrip('/')!=base_url.rstrip('/'):
            event_url=preferred_event_url(event_url,artist,title) or event_url
        # Keep the whole card as evidence; venue/city are deliberately not guessed.
        out.append({'artist':artist,'date':dt,'title':title,'url':event_url,'snippet':text[:600]})
    # De-duplicate overlapping article/li/div wrappers.
    unique={}
    for row in out:
        # Collapse nested wrappers for the same artist/date on the same source page.
        unique[(row['artist'].casefold(),row['date'],canonical_url(base_url),canonical_url(row['url']))]=row
    return list(unique.values())

def make_id(artist,url,dt,title):
    return hashlib.sha1(f'{norm(artist)}|{canonical_url(url)}|{dt}|{norm(title)}'.encode()).hexdigest()[:16]

def discover_event_links(raw, base_url, artist_name):
    """Find likely official/tour/calendar links on Nachtfragment artist pages."""
    links=[]
    for m in re.finditer(r'(?is)<a\b([^>]*)href=["\']([^"\']+)["\']([^>]*)>(.*?)</a\s*>', raw):
        attrs=(m.group(1) or '')+' '+(m.group(3) or '')
        href=html.unescape(m.group(2)).strip()
        label=re.sub(r'(?s)<[^>]+>',' ',m.group(4))
        label=re.sub(r'\s+',' ',html.unescape(label)).strip()
        url=canonical_url(urljoin(base_url,href))
        if not url or urlsplit(url).netloc.lower().endswith('nachtfragment.de'):
            continue
        host=urlsplit(url).netloc.lower()
        if any(x in host for x in ('facebook.com','instagram.com','tiktok.com','youtube.com','youtu.be','spotify.com','soundcloud.com','bandcamp.com','apple.com','x.com','twitter.com')):
            continue
        clue=(label+' '+href+' '+attrs).casefold()
        if re.search(r'official|website|homepage|tour|live dates|concert|gig|shows|events|calendar|termine|konzert|veranstaltung|auftritt',clue):
            links.append({'url':url,'name':artist_name+' – entdeckte Terminseite','artists':[artist_name],'kind':'discovered_artist_link'})
    return links

def fetch_text(url, accept='application/rss+xml, application/xml, text/xml, text/html;q=0.8, */*;q=0.5'):
    req=Request(url, headers={'User-Agent':UA,'Accept':accept})
    try:
        with urlopen(req, timeout=18) as r:
            return {'ok':True,'url':r.geturl(),'raw':r.read(MAX_BYTES).decode('utf-8','replace')}
    except Exception as e:
        return {'ok':False,'url':url,'reason':type(e).__name__+':'+str(e)[:100]}

def resolve_google_news_url(url):
    """Resolve a Google News RSS URL to an original publisher URL when possible."""
    original = canonical_url(url)
    if not original or 'news.google.com' not in urlsplit(original).netloc.lower():
        return original

    result = fetch_text(original, 'text/html,application/xhtml+xml,*/*;q=0.8')
    if not result.get('ok'):
        return original
    final_url = canonical_url(result.get('url', ''))
    if final_url and 'news.google.com' not in urlsplit(final_url).netloc.lower():
        return final_url

    raw = html.unescape(result.get('raw', ''))
    candidates = []
    patterns = [
        r"(?is)<meta[^>]+http-equiv=[\"']?refresh[\"']?[^>]+content=[\"'][^\"']*url=([^\"']+)",
        r"(?is)<link[^>]+rel=[\"'][^\"']*canonical[^\"']*[\"'][^>]+href=[\"']([^\"']+)",
        r"(?is)<meta[^>]+property=[\"']og:url[\"'][^>]+content=[\"']([^\"']+)",
        r"(?is)(?:window\.location(?:\.href)?|location\.href)\s*=\s*[\"']([^\"']+)",
        r"(?is)[\"'](?:url|targetUrl|articleUrl|originalUrl)[\"']\s*:\s*[\"'](https?[^\"']+)",
        r"(?is)data-n-au=[\"']([^\"']+)[\"']",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, raw):
            value = match.group(1).replace(r"\/", "/").replace("&amp;", "&").strip()
            value = urllib.parse.unquote(value)
            if value.startswith("//"):
                value = "https:" + value
            value = canonical_url(urljoin(final_url or original, value))
            if value:
                candidates.append(value)

    for match in re.finditer(r"(?is)<a\b[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", raw):
        href = html.unescape(match.group(1)).replace(r"\/", "/")
        label = re.sub(r"(?s)<[^>]+>", " ", html.unescape(match.group(2)))
        label = re.sub(r"\s+", " ", label).strip().lower()
        value = canonical_url(urljoin(final_url or original, href))
        if value and "news.google.com" not in urlsplit(value).netloc.lower():
            if any(word in label for word in ("read more", "full story", "original", "website",
                                               "tickets", "event", "bandsintown", "songkick", "concert")):
                candidates.append(value)

    blocked_hosts = ("google.com", "gstatic.com", "googleusercontent.com", "facebook.com",
                     "instagram.com", "tiktok.com", "youtube.com", "youtu.be", "spotify.com",
                     "soundcloud.com", "bandcamp.com", "apple.com", "x.com", "twitter.com")
    useful = []
    for value in candidates:
        parts = urlsplit(value)
        host = parts.netloc.lower().split(":")[0]
        if parts.scheme not in ("http", "https") or not host:
            continue
        if any(host == item or host.endswith("." + item) for item in blocked_hosts):
            continue
        if not parts.path.strip("/"):
            continue
        useful.append(value)
    useful = list(dict.fromkeys(useful))
    markers = ("/e/", "/event", "/events/", "/concert", "/gig", "/show", "/tour",
               "/tickets", "/artist/", "/artists/")
    useful.sort(key=lambda value: (
        0 if any(marker in urlsplit(value).path.lower() for marker in markers) else 1,
        len(urlsplit(value).path)
    ))
    return useful[0] if useful else original


def preferred_event_url(source_url, artist_name, event_title):
    """Prefer the artist, venue, festival or concrete ticket page over PR/news articles."""
    source_url = canonical_url(source_url)
    if not source_url:
        return ''
    source_host = urlsplit(source_url).netloc.lower().removeprefix('www.')
    source_path = urlsplit(source_url).path.casefold()
    # Direct event/calendar pages are already the preferred destination.
    if re.search(r'/(events?|gigs?|shows?|tour|termine|konzerte|calendar|line-?up)(/|$)', source_path):
        return source_url
    result = fetch_text(source_url, 'text/html,application/xhtml+xml,*/*;q=0.8')
    if not result.get('ok'):
        return source_url
    raw = html.unescape(result.get('raw', ''))
    blocked = ('facebook.com','instagram.com','tiktok.com','youtube.com','youtu.be',
               'spotify.com','soundcloud.com','bandcamp.com','apple.com','x.com','twitter.com')
    ticket_hosts = ('ticketmaster.','eventbrite.','dice.fm','ticketweb.','eventim.',
                    'seetickets.','ticket.io','universe.com','ra.co')
    event_markers = ('/event','/events','/gig','/gigs','/show','/shows','/concert',
                     '/konzert','/tickets','/tour','/live','/calendar','/termine')
    candidates = []
    for match in re.finditer(r'(?is)<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', raw):
        href = html.unescape(match.group(1)).strip()
        label = re.sub(r'(?s)<[^>]+>', ' ', html.unescape(match.group(2)))
        label = re.sub(r'\s+', ' ', label).strip()
        link = canonical_url(urljoin(result.get('url') or source_url, href))
        if not link:
            continue
        parts = urlsplit(link)
        host = parts.netloc.lower().removeprefix('www.')
        if host == source_host or any(host == x or host.endswith('.' + x) for x in blocked):
            continue
        if host.endswith('google.com') or host.endswith('bing.com'):
            continue
        clue = (label + ' ' + parts.path).casefold()
        eventish = any(marker in parts.path.casefold() for marker in event_markers)
        ticketish = any(hint in host for hint in ticket_hosts)
        artist_match = bool(artist_name and mentioned(artist_name, label + ' ' + link))
        title_words = [w for w in re.findall(r'[a-z0-9]{4,}', event_title.casefold()) if w not in {'live','tour','concert','konzert','tickets'}]
        title_match = sum(1 for w in title_words if w in clue) >= min(2, len(title_words)) if title_words else False
        label_event = bool(re.search(r'\b(tickets?|event|veranstaltung|konzert|concert|gig|live|tour|line.?up|dates)\b', clue, re.I))
        if not (eventish or ticketish or (label_event and (artist_match or title_match))):
            continue
        score = (100 if eventish else 0) + (80 if artist_match else 0) + (60 if title_match else 0) + (45 if ticketish else 0) + (25 if label_event else 0)
        candidates.append((score, link))
    if not candidates:
        return source_url
    candidates.sort(key=lambda item: (-item[0], len(item[1])))
    return candidates[0][1]

def parse_rss_date(text):
    """Extract an explicit event date from result text; never use RSS publication date as gig date."""
    text=html.unescape(re.sub(r'<[^>]+>',' ',str(text or '')))
    candidates=[]
    patterns=[
        (r'\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b','ymd'),
        (r'\b(\d{1,2})[./-](\d{1,2})[./-](20\d{2})\b','dmy'),
    ]
    for pattern,kind in patterns:
        for m in re.finditer(pattern,text):
            parts=list(map(int,m.groups()))
            possibilities=[]
            if kind=='ymd':
                possibilities=[(parts[0],parts[1],parts[2])]
            else:
                # Accept both European DD/MM/YYYY and US MM/DD/YYYY when unambiguous.
                a,b,y=parts
                possibilities=[(y,b,a)]
                if a <= 12 and b > 12:
                    possibilities=[(y,a,b)]
            for y,mo,d in possibilities:
                try:
                    dt=date(y,mo,d)
                    if TODAY <= dt <= date(TODAY.year+3,12,31): candidates.append((m.start(),dt.isoformat()))
                except ValueError: pass
    # Month-name dates, e.g. Oct 24, 2026 / 24 October 2026.
    months={'jan':1,'january':1,'feb':2,'february':2,'mar':3,'march':3,'apr':4,'april':4,'may':5,'jun':6,'june':6,'jul':7,'july':7,'aug':8,'august':8,'sep':9,'sept':9,'september':9,'oct':10,'october':10,'nov':11,'november':11,'dec':12,'december':12}
    for m in re.finditer(r'\b([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?[,]?\s+(20\d{2})\b',text):
        mo=months.get(m.group(1).lower())
        if mo:
            try:
                dt=date(int(m.group(3)),mo,int(m.group(2)))
                if TODAY <= dt <= date(TODAY.year+3,12,31): candidates.append((m.start(),dt.isoformat()))
            except ValueError: pass
    for m in re.finditer(r'\b(\d{1,2})\s+([A-Za-z]{3,9})\.?[,]?\s+(20\d{2})\b',text):
        mo=months.get(m.group(2).lower())
        if mo:
            try:
                dt=date(int(m.group(3)),mo,int(m.group(1)))
                if TODAY <= dt <= date(TODAY.year+3,12,31): candidates.append((m.start(),dt.isoformat()))
            except ValueError: pass
    # German month names commonly appear in Facebook event snippets.
    german_months={'jan':1,'januar':1,'feb':2,'februar':2,'mär':3,'märz':3,'maerz':3,
        'apr':4,'april':4,'mai':5,'jun':6,'juni':6,'jul':7,'juli':7,'aug':8,'august':8,
        'sep':9,'sept':9,'september':9,'okt':10,'oktober':10,'nov':11,'november':11,
        'dez':12,'dezember':12}
    for m in re.finditer(r'\\b(\\d{1,2})\\.?\\s+(Jan(?:uar)?|Feb(?:ruar)?|Mär(?:z)?|Maerz|Apr(?:il)?|Mai|Jun(?:i)?|Jul(?:i)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Okt(?:ober)?|Nov(?:ember)?|Dez(?:ember)?)\\.?[,]?\\s+(20\\d{2})\\b',text,re.I):
        month=german_months.get(m.group(2).casefold()[:4]) or german_months.get(m.group(2).casefold()[:3])
        if month:
            try:
                dt=date(int(m.group(3)),month,int(m.group(1)))
                if TODAY <= dt <= date(TODAY.year+3,12,31): candidates.append((m.start(),dt.isoformat()))
            except ValueError: pass
    return min(candidates)[1] if candidates else None


def extract_rss_venue_city(title, artist_name):
    """Conservative extraction from headlines like 'Artist Berlin Tickets, Venue Oct 24, 2026 - Bandsintown'.
    Extracted fields are clues only; candidates still require editorial review.
    """
    text = html.unescape(re.sub(r'\s+', ' ', str(title or ''))).strip()
    if artist_name and text.casefold().startswith(artist_name.casefold()):
        text = text[len(artist_name):].strip(" \t–-:|")
    months = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
    m = re.search(r'^\s*(?P<city>[^,]{2,50}?)\s+Tickets?\s*,\s*(?P<venue>.+?)\s+' + months + r'\s+\d{1,2}\s*,?\s*20\d{2}\b', text, re.I)
    if not m:
        return None, None
    city = re.sub(r'\s+', ' ', m.group('city')).strip(" -–|")
    venue = re.sub(r'\s+', ' ', m.group('venue')).strip(" -–|")
    if not city or not venue or len(city) > 50 or len(venue) > 100:
        return None, None
    return venue, city

def deduplicate_candidates(rows):
    """Merge duplicate RSS records even when only one row has venue/city parsed."""
    merged = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        artist = norm(row.get('artist'))
        event_date = str(row.get('date') or '')
        title = norm(row.get('title'))
        # Venue/city are deliberately excluded from the identity key: an older
        # duplicate may have these fields empty while a newer headline reveals them.
        key = (artist, event_date, title)
        if key not in merged:
            merged[key] = row
            continue
        old = merged[key]
        old_url = canonical_url(old.get('url', ''))
        new_url = canonical_url(row.get('url', ''))
        old_google = 'news.google.com' in urlsplit(old_url).netloc.lower()
        new_google = 'news.google.com' in urlsplit(new_url).netloc.lower()
        if old_google and new_url and not new_google:
            old['url'] = new_url
        for field in ('venue', 'city', 'source_name', 'source_url', 'snippet', 'search_query'):
            if not old.get(field) and row.get(field):
                old[field] = row[field]
        if old.get('status') in (None, '', 'needs_review') and row.get('status') not in (None, ''):
            old['status'] = row['status']
        old['first_seen'] = min(str(old.get('first_seen') or '9999'), str(row.get('first_seen') or '9999'))
        old['last_seen'] = max(str(old.get('last_seen') or ''), str(row.get('last_seen') or ''))
        merged[key] = old
    return list(merged.values())

def google_news_rss_url(query):
    q=urllib.parse.quote(query)
    return f'https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en'

def rss_items(raw):
    try: root=ET.fromstring(raw)
    except ET.ParseError: return []
    out=[]
    for item in root.findall('.//item'):
        title=(item.findtext('title') or '').strip()
        link=(item.findtext('link') or '').strip()
        desc=item.findtext('description') or ''
        source_el=item.find('source')
        source_name=(source_el.text or '').strip() if source_el is not None else ''
        source_url=canonical_url(source_el.get('url')) if source_el is not None else ''
        if title and link:
            out.append({
                'title':html.unescape(title),
                'url':canonical_url(link),
                'description':html.unescape(desc),
                'source_name':html.unescape(source_name),
                'source_url':source_url
            })
    return out


def bing_html_items(raw):
    """Extract organic results from Bing's public HTML page (not its RSS endpoint)."""
    out=[]
    # Bing marks organic result containers with the b_algo class.
    blocks=re.findall(
        r'<li\b(?=[^>]*\bclass\s*=\s*["\'][^"\']*\bb_algo\b[^"\']*["\'])[^>]*>(.*?)</li>',
        raw or '', re.I | re.S
    )
    for block in blocks:
        match=re.search(
            r'<h2\b[^>]*>\s*<a\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>',
            block, re.I | re.S
        )
        if not match:
            continue
        link=html.unescape(match.group(1).replace('&amp;','&')).strip()
        title=re.sub(r'(?is)<[^>]+>', ' ', match.group(2))
        title=re.sub(r'\s+', ' ', html.unescape(title)).strip()
        paragraphs=re.findall(r'<p\b[^>]*>(.*?)</p>', block, re.I | re.S)
        description=' '.join(re.sub(r'(?is)<[^>]+>', ' ', p) for p in paragraphs)
        description=re.sub(r'\s+', ' ', html.unescape(description)).strip()
        link=canonical_url(link)
        if title and link:
            out.append({'title':title,'url':link,'description':description,
                        'source_name':'Bing – öffentliche Websuche','source_url':link})
    return out


def search_artist_rss(artist, search_domains=None):
    """Use public Google News RSS without an API key. Do not filter by publication date:
    an older article can announce a future concert, and after:TODAY was excluding useful results.
    """
    if not RSS_ENABLED: return [], 0, 0, 0
    name=artist['name']
    # Mix event-focused queries with known ticket/listing domains. Keep the artist name
    # quoted so common names (e.g. Customs) are less likely to return unrelated news.
    queries=[
        f'"{name}" ("tour dates" OR "upcoming shows" OR "live dates" OR tickets)',
        f'"{name}" (concert OR gig OR festival OR tour) (2026 OR 2027)',
        f'"{name}" (Konzert OR Tour OR Festival OR Tickets OR Live)',
    ]
    # Add one separate search for every configured artist-search service. The previous
    # combined OR query often returned generic results and did not reliably search both sites.
    for domain in (search_domains or ['songkick.com', 'bandsintown.com']):
        queries.append(f'site:{domain} "{name}" (concert OR tour OR tickets OR events)')
    found=[]; seen=set(); feeds_ok=0; feed_errors=0
    for query in queries:
        result=fetch_text(google_news_rss_url(query), 'application/rss+xml, application/xml, text/xml, */*;q=0.5')
        if result['ok']:
            feeds_ok += 1
            parsed = rss_items(result['raw'])
            for item in parsed:
                key=item['url'] or item['title']
                if key not in seen:
                    item['query']=query; found.append(item); seen.add(key)
        else:
            feed_errors += 1
        time.sleep(min(PAUSE,0.4))
    return found[:RSS_PER_ARTIST], feeds_ok, feed_errors, len(queries)



def search_public_facebook_events(artist):
    """Search several public Bing HTML-indexed Facebook event queries.
    Only public event URLs are retained; all hits stay review-only.
    """
    name=artist['name']
    # Use separate queries: Facebook event pages are inconsistently indexed and
    # one large boolean query tends to suppress useful results.
    queries=[
        f'site:facebook.com/events "{name}"',
        f'site:m.facebook.com/events "{name}"',
        f'site:facebook.com/events "{name}" (concert OR gig OR live OR show OR tour)',
        f'site:facebook.com/events "{name}" (Konzert OR Festival OR Veranstaltung OR Club)',
    ]
    found=[]; seen=set(); errors=0; items_seen=0
    for query in queries:
        # Use Bing's regular HTML search page. The RSS endpoint is deliberately not used.
        url='https://www.bing.com/search?q='+urllib.parse.quote(query)+'&count=50'
        result=fetch_text(url, 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.5')
        if not result.get('ok'):
            errors += 1
            continue
        items=bing_html_items(result.get('raw',''))
        items_seen += len(items)
        for item in items:
            link=canonical_url(item.get('url'))
            host=urlsplit(link).netloc.lower().removeprefix('www.')
            if host not in {'facebook.com','m.facebook.com'}:
                continue
            path=urlsplit(link).path.lower()
            # Keep event pages, not Facebook profiles, groups or generic search pages.
            if not re.match(r'^/events?/\d+', path):
                continue
            combined=' '.join((item.get('title',''), re.sub(r'(?s)<[^>]+>',' ',item.get('description',''))))
            if not mentioned(name, combined):
                continue
            if not EVENT_WORDS.search(combined) and not re.search(r'\\b(event|veranstaltung)\\b', combined, re.I):
                continue
            if REVIEW_OR_RELEASE.search(item.get('title','')) or NON_MUSIC_CONTEXT.search(combined):
                continue
            dt=parse_rss_date(combined)
            if not dt:
                continue
            # Strip common tracking/query parameters; canonical_url already removes fbclid.
            key=(link,dt)
            if key in seen:
                continue
            seen.add(key)
            found.append({
                'artist':name,'date':dt,'title':item.get('title','')[:220],
                'url':link,'snippet':re.sub(r'\\s+',' ',re.sub(r'(?s)<[^>]+>',' ',item.get('description',''))).strip()[:600],
                'source_name':'Facebook – öffentlich auffindbare Veranstaltung',
                'source_url':link,'search_query':query
            })
        if PAUSE: time.sleep(min(PAUSE,0.35))
    return found, len(queries), errors, items_seen


def publishable_candidate(row):
    """Automatic mode: publish every future dated event with a name and source URL."""
    if not isinstance(row, dict):
        return False
    dt = valid_date(row.get('date'))
    if not dt or dt != row.get('date'):
        return False
    artist = str(row.get('artist') or '').strip()
    title = str(row.get('title') or '').strip()
    url = canonical_url(row.get('url'))
    if is_sports_result(row):
        return False
    return bool(artist and title and url and urlsplit(url).scheme in ('http', 'https'))


def publish_concerts(candidates, stamp):
    """Automatically publish every future dated candidate and preserve all existing dated events."""
    existing_obj = load_json(CONCERTS_FILE, {'events': []})
    existing = rows_from(existing_obj, ('events',))
    events_by_key = {}

    def key_for(row):
        return (norm(row.get('artist')), str(row.get('date') or ''), norm(row.get('title')))

    # Keep all existing dated entries and automatically mark them as approved.
    for row in existing:
        if not isinstance(row, dict) or not valid_date(row.get('date')) or is_sports_result(row):
            continue
        key = key_for(row)
        if all(key):
            row = {**row, 'status': 'verified', 'review_required': False}
            events_by_key[key] = row

    published_now = 0
    for row in candidates:
        if not publishable_candidate(row):
            continue
        key = key_for(row)
        if not all(key):
            continue
        event = {
            'id': str(row.get('id') or make_id(row['artist'], row['url'], row['date'], row['title'])),
            'artist': str(row['artist']).strip(),
            'date': row['date'],
            'title': str(row['title']).strip(),
            'url': canonical_url(row.get('url')),
            'venue': str(row.get('venue') or '').strip() or None,
            'city': str(row.get('city') or '').strip() or None,
            'source': str(row.get('source_name') or (
                'Nachtfragment Festival-Line-up-Abgleich'
                if row.get('source_type') in ('public_festival_crosscheck_schema_event',
                                              'public_festival_crosscheck_html_card')
                else 'Nachtfragment Künstler-/Veranstaltungsseite'
                if row.get('source_type') == 'public_schema_org_event'
                else 'Öffentliche Konzertmeldung')),
            'status': 'verified',
            'review_required': False,
            'verified_at': stamp,
        }
        if key not in events_by_key:
            published_now += 1
        # Refresh matching events with newer source data, but do not overwrite unrelated events.
        events_by_key[key] = {**events_by_key.get(key, {}), **event}

    events = sorted(events_by_key.values(), key=lambda x: (str(x.get('date') or '9999'),
                                                           str(x.get('artist') or '').casefold()))
    save_json(CONCERTS_FILE, {'updated_at': stamp, 'source': 'Nachtfragment Concert Discovery',
                              'count': len(events), 'events': events})
    print(f'Automatische Veröffentlichung: {published_now} neue Termine; {len(events)} Termine insgesamt.')


def main():
    artists=load_artists()
    if MAX_ARTISTS: artists=artists[:MAX_ARTISTS]
    sources=load_sources()
    festival_sources=load_festival_sources()
    search_domains=load_artist_search_domains()
    # Nachtfragment artist profile pages are directory entries, not concert sources.
    # Keep their artist names in the discovery pool, but only fetch external calendars,
    # configured public event sources, and festival lineup pages.
    pages=[]
    for s in festival_sources: pages.append(s)
    for s in sources: pages.append({'url':s['url'],'name':s['name'],'artists':s['artists'],'kind':'public_source',
                                    'resolve_original_event_links':s.get('resolve_original_event_links',False)})
    unique=[]; seen=set()
    for p in pages:
        if p['url'] not in seen: unique.append(p); seen.add(p['url'])
    pages=unique[:MAX_PAGES]
    print(f'Konfiguration: Künstler={len(artists)} öffentliche_Zusatzquellen={len(sources)} Festival-Abgleichsseiten={len(festival_sources)} Suchdomains={search_domains or ["songkick.com", "bandsintown.com"]} Seiten={len(pages)} RSS={RSS_ENABLED} API_Key=False')
    old=load_json(CANDIDATES_FILE, {'candidates':[]})
    old_rows=old.get('candidates',[]) if isinstance(old,dict) else old if isinstance(old,list) else []
    status_obj=load_json(STATUS_FILE, {'statuses':{}})
    statuses=status_obj.get('statuses',{}) if isinstance(status_obj,dict) else {}
    if not isinstance(statuses,dict): statuses={}
    # Remove known false positives and expired RSS candidates. Keep current/future candidates for editorial review.
    bad_ids={'c8ba5648f1de96fa','ae2fc94b7c61ac8d','413541aaf8af59fd','5357e2e135ac7882','108f755e43ad48a6','9f711f589d88a560','c61b4d6fe3cd8912','eaa8c5cacc7ced9c','67f725f10aa02f82'}
    by_id={}
    for r in old_rows:
        if not isinstance(r,dict) or not r.get('id') or r.get('id') in bad_ids:
            continue
        # Expired events are removed from the review queue for every source type,
        # not only RSS. Known noisy calendars stay excluded until their parser is fixed.
        if not valid_date(r.get('date')) or is_sports_result(r):
            continue
        source_url = str(r.get('source_url') or r.get('url') or '').lower()
        source_name = str(r.get('source_name') or '').casefold()
        if 'catastrophe-ballet.com' in source_url or 'catastrophe ballet' in source_name:
            continue
        if r.get('source_type') == 'public_google_news_rss':
            old_text=str(r.get('artist',''))+' '+str(r.get('title',''))+' '+str(r.get('snippet',''))
            if NON_MUSIC_CONTEXT.search(old_text):
                continue
            if not valid_date(r.get('date')):
                continue
        by_id[r['id']]=r
    stats={'pages_attempted':0,'pages_ok':0,'page_errors':0,'schema_events_seen':0,'accepted':0,'rejected_no_artist_match':0,'rejected_no_future_date':0,'rss_queries':0,'rss_feeds_ok':0,'rss_feed_errors':0,'rss_items_seen':0,'rss_rejected_no_artist_match':0,'rss_rejected_no_date':0,'rss_rejected_no_event_word':0,'rss_rejected_non_music_context':0,'html_event_cards_seen':0,'ical_feeds_ok':0,'ical_events_seen':0,'ical_candidates':0,'facebook_queries':0,'facebook_search_errors':0,'facebook_search_items_seen':0,'facebook_events_seen':0,'facebook_candidates':0,'festival_pages_checked':0,'festival_lineup_matches':0}
    # Keep a few real examples of RSS rejections in the Actions log, so filters can be tuned from evidence.
    rejection_samples = {'no_artist_match': [], 'no_event_word': [], 'no_date': [], 'non_music_context': []}
    def remember_rejection(reason, artist_name, item, combined):
        samples = rejection_samples[reason]
        if len(samples) >= 3:
            return
        samples.append({'artist': artist_name, 'title': re.sub(r'\s+', ' ', item.get('title', '')).strip()[:180],
                        'snippet': re.sub(r'\s+', ' ', re.sub(r'(?s)<[^>]+>', ' ', item.get('description', ''))).strip()[:220],
                        'url': item.get('url', '')})
    page_index=0
    while page_index < len(pages) and page_index < MAX_PAGES:
        p=pages[page_index]
        n=page_index+1
        page_index += 1
        result=fetch(p['url']); stats['pages_attempted']+=1
        if not result['ok']:
            stats['page_errors']+=1; print(f"  FEHLER {n}/{len(pages)} {p['url']}: {result['reason']}"); continue
        raw=result['raw']; final=canonical_url(result['url']) or p['url']; found=[]
        is_festival_page = p.get('kind') == 'festival_directory'
        if is_festival_page:
            stats['festival_pages_checked'] += 1
        if p.get('kind') == 'calendar_feed' or 'calendar' in result.get('content_type','') or final.lower().endswith(('.ics','.ical')):
            feed_events=parse_ical_events(raw); stats['ical_feeds_ok']+=1; stats['ical_events_seen']+=len(feed_events)
            for ev in feed_events:
                summary=ev.get('SUMMARY',''); desc=ev.get('DESCRIPTION',''); combined=summary+' '+desc
                artist=next((a['name'] for a in artists if mentioned(a['name'],combined)),None)
                if not artist: continue
                dt=parse_ical_date(ev.get('DTSTART',''))
                if not dt: continue
                event_url=canonical_url(ev.get('URL') or final) or final
                location=ev.get('LOCATION','').strip(); venue=location or None; city=None
                cid=make_id(artist,event_url,dt,summary); prev=by_id.get(cid,{}); stamp=now_iso()
                by_id[cid]={**prev,'id':cid,'artist':artist,'date':dt,'title':summary or f'{artist} – Konzert','url':event_url,
                    'snippet':desc[:500],'venue':venue or prev.get('venue'),'city':city or prev.get('city'),'score':18,
                    'status':statuses.get(cid,prev.get('status','needs_review')),'first_seen':prev.get('first_seen') or stamp,'last_seen':stamp,
                    'source_type':'public_ical_event','review_required':True,'candidate_type':'calendar_feed_event',
                    'page_evidence_checked':True,'event_startdate_evidence':True,'source_name':p['name'],'source_url':final,
                    'verification_note':'Termin aus öffentlichem iCalendar-Feed; Veranstalter-/Venue-Seite vor Veröffentlichung prüfen.'}
                stats['ical_candidates']+=1
            print(f"  OK {n}/{len(pages)} {p['url']} | iCalendar-Termine: {len(feed_events)} | passende Künstler: {stats['ical_candidates']}")
            if PAUSE: time.sleep(PAUSE)
            continue
        for obj in jsonld_objects(raw): found.extend(events_in(obj))
        stats['pages_ok']+=1; stats['schema_events_seen']+=len(found)
        for ev in found:
            title=html.unescape(str(ev.get('name') or ev.get('headline') or '')).strip()
            performer=performer_names(ev)
            # Prefer explicit performer metadata. If it exists but does not match, do not
            # infer the act from generic title words (important for names such as Customs).
            if performer.strip():
                artist=next((a['name'] for a in artists if mentioned(a['name'], performer)),None)
                if not artist:
                    artist=next((str(a) for a in p.get('artists',[]) if mentioned(str(a), performer)),None)
            else:
                artist=next((a['name'] for a in artists if mentioned(a['name'], title) and re.search(r'\b(live|concert|gig|show|tour|festival|konzert|auftritt)\b', title, re.I)),None)
                if not artist:
                    artist=next((str(a) for a in p.get('artists',[]) if mentioned(str(a), title) and re.search(r'\b(live|concert|gig|show|tour|festival|konzert|auftritt)\b', title, re.I)),None)
            if not artist:
                stats['rejected_no_artist_match']+=1; continue
            dt=valid_date(ev.get('startDate'))
            if not dt:
                stats['rejected_no_future_date']+=1; continue
            venue,city=venue_city(ev); cid=make_id(artist,final,dt,title); prev=by_id.get(cid,{}); stamp=now_iso()
            by_id[cid]={**prev,'id':cid,'artist':artist,'date':dt,'title':title or f'{artist} – Konzert','url':final,
                'snippet':performer or p['name'],'venue':venue or prev.get('venue'),'city':city or prev.get('city'),'score':20,
                'status':statuses.get(cid,prev.get('status','needs_review')),'first_seen':prev.get('first_seen') or stamp,'last_seen':stamp,
                'source_type':'public_festival_crosscheck_schema_event' if is_festival_page else 'public_schema_org_event',
                'review_required':True,'candidate_type':'festival_lineup_crosscheck' if is_festival_page else 'structured_event',
                'page_evidence_checked':True,'event_startdate_evidence':True,
                'source_name':p['name'],'source_url':final,
                'verification_note':'Künstlername und Festivaltermin auf einer im Nachtfragment-Verzeichnis geführten Festival-Seite gefunden; als Recherchehinweis gespeichert, nicht automatisch veröffentlicht.' if is_festival_page else prev.get('verification_note')}
            stats['accepted']+=1
            if is_festival_page:
                stats['festival_lineup_matches'] += 1
        html_cards=extract_html_event_cards(raw, final, artists, p.get('resolve_original_event_links',False))
        for card in html_cards:
            artist=card['artist']; dt=card['date']; title=card['title']; event_url=card['url']
            cid=make_id(artist,event_url,dt,title); prev=by_id.get(cid,{}); stamp=now_iso()
            by_id[cid]={**prev,'id':cid,'artist':artist,'date':dt,'title':title,'url':event_url,
                'snippet':card['snippet'],'venue':prev.get('venue'),'city':prev.get('city'),'score':12,
                'status':statuses.get(cid,prev.get('status','needs_review')),'first_seen':prev.get('first_seen') or stamp,'last_seen':stamp,
                'source_type':'public_festival_crosscheck_html_card' if is_festival_page else 'public_html_event_card',
                'review_required':True,'candidate_type':'festival_lineup_crosscheck' if is_festival_page else 'html_event_card',
                'page_evidence_checked':True,'event_startdate_evidence':True,'source_name':p['name'],
                'source_url':final,'verification_note':'Künstlername und Festivaltermin auf einer im Nachtfragment-Verzeichnis geführten Festival-Seite gefunden; als Recherchehinweis gespeichert, nicht automatisch veröffentlicht.' if is_festival_page else 'Datum und Künstlername auf öffentlicher Kalenderseite gefunden; Veranstaltungsort/Stadt noch manuell prüfen.'}
            stats['accepted']+=1
            if is_festival_page:
                stats['festival_lineup_matches'] += 1
        stats['html_event_cards_seen'] = stats.get('html_event_cards_seen',0)+len(html_cards)
        print(f"  OK {n}/{len(pages)} {p['url']} | Schema.org-Events: {len(found)} | HTML-Eventkarten: {len(html_cards)}" + (' | Festival-Line-up-Abgleich' if is_festival_page else ''))
        if PAUSE: time.sleep(PAUSE)
    # Search public news RSS for event announcements. A result is only kept when the
    # artist is explicitly named, the headline/snippet signals a live event, and an
    # explicit future event date is present. RSS publication date is never treated as gig date.
    if RSS_ENABLED:
        for ai, artist in enumerate(artists, 1):
            items, feeds_ok, feed_errors, queries_run=search_artist_rss(artist, search_domains)
            stats['rss_queries'] += queries_run
            stats['rss_feeds_ok'] += feeds_ok
            stats['rss_feed_errors'] += feed_errors
            stats['rss_items_seen'] += len(items)
            for item in items:
                combined=item['title']+' '+re.sub(r'(?s)<[^>]+>',' ',item['description'])
                if not mentioned(artist['name'], combined):
                    stats['rejected_no_artist_match'] += 1
                    stats['rss_rejected_no_artist_match'] += 1
                    remember_rejection('no_artist_match', artist['name'], item, combined)
                    continue
                # Reject obvious non-music news, especially the band name 'Customs' used as a noun.
                if NON_MUSIC_CONTEXT.search(combined):
                    stats['rss_rejected_non_music_context'] += 1
                    remember_rejection('non_music_context', artist['name'], item, combined)
                    continue
                if not EVENT_WORDS.search(combined):
                    stats['rss_rejected_no_event_word'] += 1
                    remember_rejection('no_event_word', artist['name'], item, combined)
                    continue
                # Reviews, interviews and release announcements are not upcoming concert listings,
                # even if their headlines contain words such as “live” or “show”.
                if REVIEW_OR_RELEASE.search(item['title']):
                    stats['rss_rejected_no_event_word'] += 1
                    remember_rejection('no_event_word', artist['name'], item, combined)
                    continue
                # Reject headlines explicitly tied to past years. The date parser below
                # only accepts future dates, but an unrelated future number in a snippet
                # must not rescue a clearly historical concert review.
                if PAST_EVENT.search(item['title']):
                    stats['rss_rejected_no_date'] += 1
                    remember_rejection('no_date', artist['name'], item, combined)
                    continue
                dt=parse_rss_date(combined)
                if not dt:
                    stats['rss_rejected_no_date'] += 1
                    remember_rejection('no_date', artist['name'], item, combined)
                    continue
                url=item['url']
                # Resolve Google News links when possible. If they remain on Google,
                # preserve the publisher source URL/name separately.
                if url and 'news.google.com' in urlsplit(url).netloc.lower():
                    url = resolve_google_news_url(url)
                # If the search result is a news/PR article, follow its direct
                # artist, venue, festival or concrete ticket link when available.
                url = preferred_event_url(url, artist['name'], item['title'])
                title=item['title']
                guessed_venue, guessed_city = extract_rss_venue_city(title, artist['name'])
                cid=make_id(artist['name'],url,dt,title); prev=by_id.get(cid,{}); stamp=now_iso()
                by_id[cid]={**prev,'id':cid,'artist':artist['name'],'date':dt,'title':title,
                    'url':url,'snippet':re.sub(r'\s+',' ',re.sub(r'(?s)<[^>]+>',' ',item['description'])).strip()[:500],
                    'venue':prev.get('venue') or guessed_venue,'city':prev.get('city') or guessed_city,'score':15,
                    'status':statuses.get(cid,prev.get('status','needs_review')),
                    'first_seen':prev.get('first_seen') or stamp,'last_seen':stamp,
                    'source_type':'public_google_news_rss','review_required':True,
                    'candidate_type':'rss_event_announcement','page_evidence_checked':False,
                    'event_startdate_evidence':True,'search_query':item.get('query',''),
                    'source_name':item.get('source_name',''),
                    'source_url':item.get('source_url','')}
                stats['accepted'] += 1
            if ai % 10 == 0: print(f'  RSS-Suche: {ai}/{len(artists)} Künstler geprüft')

    # Public Facebook events: search engine indexing only; all hits remain review-only.
    facebook_enabled = os.getenv('FACEBOOK_EVENTS_ENABLED', '1').strip().lower() not in {'0','false','no'}
    if facebook_enabled:
        for ai, artist in enumerate(artists, 1):
            found, searched, errors, items_seen = search_public_facebook_events(artist)
            stats['facebook_queries'] += searched
            stats['facebook_search_errors'] += errors
            stats['facebook_search_items_seen'] += items_seen
            stats['facebook_events_seen'] += len(found)
            for item in found:
                cid=make_id(artist['name'],item['url'],item['date'],item['title'])
                prev=by_id.get(cid,{})
                stamp=now_iso()
                by_id[cid]={**prev,'id':cid,'artist':artist['name'],'date':item['date'],
                    'title':item['title'],'url':item['url'],'snippet':item['snippet'],
                    'score':12,'status':statuses.get(cid,prev.get('status','needs_review')),
                    'first_seen':prev.get('first_seen') or stamp,'last_seen':stamp,
                    'source_type':'public_facebook_event_search','candidate_type':'facebook_public_event',
                    'review_required':True,'page_evidence_checked':False,
                    'event_startdate_evidence':True,'source_name':item['source_name'],
                    'source_url':item['source_url'],'search_query':item['search_query'],
                    'verification_note':'Öffentlich indexierte Facebook-Veranstaltung; vor Veröffentlichung Datum, Veranstaltungsort und öffentliche Erreichbarkeit direkt prüfen. Keine automatische Veröffentlichung.'}
                stats['facebook_candidates'] += 1
            if ai % 10 == 0:
                print(f'  Facebook-Eventsuche: {ai}/{len(artists)} Künstler geprüft')
            if PAUSE: time.sleep(min(PAUSE,0.5))

    stamp=now_iso()
    print(f"Festival-Abgleich Ergebnis: {stats['festival_pages_checked']} Seiten geprüft, {stats['festival_lineup_matches']} Künstler-/Termin-Treffer als redaktionelle Recherchehinweise.")
    rows=deduplicate_candidates(list(by_id.values()))
    rejected_sports = sum(1 for row in rows if is_sports_result(row))
    rows = [row for row in rows if not is_sports_result(row)]
    stats['rejected_sports_results'] = rejected_sports
    rows=sorted(rows,key=lambda x:(x.get('date') or '9999',str(x.get('artist','')).casefold()))
    save_json(CANDIDATES_FILE,{'updated_at':stamp,'count':len(rows),'candidates':rows})
    save_json(STATUS_FILE,{'updated_at':stamp,'statuses':statuses})
    publish_concerts(rows, stamp)
    print('Diagnose:',json.dumps(stats,ensure_ascii=False))
    print('RSS-Ablehnungsbeispiele:', json.dumps(rejection_samples, ensure_ascii=False))
    print(f'{len(rows)} Kandidaten gespeichert.')
    review_only = sum(1 for row in rows if not publishable_candidate(row))
    print(f'{review_only} Kandidaten bleiben zur Prüfung; HTML-Kalenderkarten ohne Venue/Stadt werden nicht automatisch veröffentlicht.')
    if not pages: print('HINWEIS: Keine Webseiten konfiguriert. Öffentliche Club-/Veranstalterkalender in data/concert_sources.json ergänzen.')

if __name__=='__main__':
    try: main()
    except Exception as exc:
        print(f'FATAL concerts_discovery.py: {type(exc).__name__}: {exc}',file=sys.stderr); raise SystemExit(1)

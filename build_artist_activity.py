#!/usr/bin/env python3
"""Build the shared artist-page feed from confirmed concerts and approved news."""
from __future__ import annotations
import json, re
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from discover_artist_videos import bandcamp_embed

ROOT=Path(__file__).resolve().parent
ARTISTS_FILE=ROOT/"data"/"artists.json"
CONCERTS_FILE=ROOT/"concerts.json"
APPROVED_NEWS_FILE=ROOT/"data"/"artist-news.json"
YOUTUBE_FILE=ROOT/"data"/"artist-youtube-latest.json"
VIDEOS_FILE=ROOT/"data"/"artist-videos.json"
VIDEO_CANDIDATES_FILE=ROOT/"data"/"artist-video-candidates.json"
OUTPUT_FILE=ROOT/"data"/"artist-activity.json"
ALLOWED_STATUSES={"confirmed","date_confirmed","lineup_announced","date_confirmed_lineup_pending"}
SKIP_NAME=re.compile(r"newcomer|linkliste|weblinks|rezension|review|top\s*50|zwischen darkwave|bands|magazine|verzeichnis",re.I)

def load_json(path,default=None):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except (OSError,json.JSONDecodeError): return default if default is not None else {}

def clean_name(value):
    name=re.sub(r"\s*[–-]\s*(Porträt|Portrait|Playlist|Linkliste).*$","",value,flags=re.I).strip()
    words=name.split()
    if len(words)>=2 and len(words)%2==0:
        half=len(words)//2
        if [w.casefold() for w in words[:half]]==[w.casefold() for w in words[half:]]: name=" ".join(words[:half])
    return name

def norm(value):
    return " ".join(re.findall(r"[^\W_]+",str(value or "").casefold(),flags=re.UNICODE))

def artist_slug(url):
    try: path=urlsplit(url).path.rstrip("/")
    except ValueError: return None
    match=re.fullmatch(r"/index\.php/artists/([a-z0-9-]+)",path,flags=re.I)
    return match.group(1).casefold() if match else None

def load_artists():
    result={}
    for row in load_json(ARTISTS_FILE,{}).get("artists",[]):
        if not isinstance(row,dict): continue
        url=str(row.get("nachtfragment_url") or row.get("url") or "").strip()
        slug=artist_slug(url)
        name=clean_name(str(row.get("name") or row.get("artist") or "").strip())
        if slug=="nctrl-music": name="N/CTRL"
        if slug=="ghostbells": name="ghostbells"
        if slug=="ist-ist": name="IST IST"
        if slug and name and not SKIP_NAME.search(name):
            result.setdefault(slug,{"name":name,"url":url,"events":[],"news":[]})
    return result

def matches_artist(name,event):
    haystack=norm(" ".join(str(event.get(k) or "") for k in ("artist","title")))
    needle=norm(name)
    return bool(needle and re.search(r"(?<![\w])"+re.escape(needle)+r"(?![\w])",haystack,flags=re.UNICODE))

def valid_video_url(platform,url):
    try:
        parsed=urlsplit(str(url or ""));host=(parsed.hostname or "").lower().removeprefix("www.");path=parsed.path or "";query=parsed.query
    except ValueError:
        return False
    if parsed.scheme!="https": return False
    if platform=="youtube":
        return host in {"youtube.com","m.youtube.com","youtu.be"} and bool(re.search(r"/(?:embed|shorts|live)/[A-Za-z0-9_-]{11}",path) or re.search(r"(?:^|&)v=[A-Za-z0-9_-]{11}(?:&|$)",query) or host=="youtu.be" and re.fullmatch(r"/[A-Za-z0-9_-]{11}",path))
    if platform=="instagram":
        return host=="instagram.com" and bool(re.search(r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+",path))
    if platform=="facebook":
        return host in {"facebook.com","fb.watch"} and bool(re.search(r"/(?:reel|videos?)/[A-Za-z0-9._-]+",path) or re.search(r"/watch/?$",path) and re.search(r"(?:^|&)v=\d+(?:&|$)",query) or re.search(r"/[A-Za-z0-9._-]+/videos/[A-Za-z0-9._-]+",path) or host=="fb.watch" and re.fullmatch(r"/[A-Za-z0-9_-]+/?",path))
    if platform=="bandcamp":
        return host=="bandcamp.com" and bool(re.search(r"/EmbeddedPlayer/(?:track|album)=\d+",path,re.I))
    return False

YOUTUBE_TITLE_CACHE={}

def youtube_oembed_title(url):
    if url in YOUTUBE_TITLE_CACHE:
        return YOUTUBE_TITLE_CACHE[url]
    title=""
    try:
        endpoint="https://www.youtube.com/oembed?format=json&url="+__import__("urllib.parse",fromlist=["quote"]).quote(url,safe="")
        request=Request(endpoint,headers={"User-Agent":"NachtfragmentArtistActivity/1.0"})
        with urlopen(request,timeout=5) as response:
            payload=json.loads(response.read(65536).decode("utf-8","replace"))
        title=str(payload.get("title") or "").strip()
    except Exception:
        title=""
    YOUTUBE_TITLE_CACHE[url]=title
    return title

def main():
    artists=load_artists()
    concert_data=load_json(CONCERTS_FILE,{})
    approved_data=load_json(APPROVED_NEWS_FILE,{"items":[]})
    youtube_data=load_json(YOUTUBE_FILE,{"artists":{}}).get("artists",{})
    curated_videos=load_json(VIDEOS_FILE,{"artists":{}}).get("artists",{})
    video_candidates=load_json(VIDEO_CANDIDATES_FILE,{"items":[]}).get("items",[])
    candidates_by_artist={}
    for item in video_candidates:
        if not isinstance(item,dict) or item.get("status")!="auto_discovered": continue
        slug=str(item.get("artist_slug") or "").casefold()
        if slug in artists: candidates_by_artist.setdefault(slug,[]).append(item)
    verified_channels=load_json(ROOT/"data"/"artist-youtube.json",{"artists":{}}).get("artists",{})
    today=date.today().isoformat()
    seen_events=set()
    for event in concert_data.get("events",[]):
        if not isinstance(event,dict): continue
        event_date=str(event.get("date") or "")[:10]
        status=str(event.get("status") or "").casefold()
        if status not in ALLOWED_STATUSES or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",event_date) or event_date<today: continue
        url=str(event.get("url") or "").strip()
        if not url.startswith(("https://","http://")): continue
        for slug,artist in artists.items():
            if not matches_artist(artist["name"],event): continue
            event_id=str(event.get("id") or f'{slug}-{event_date}-{url}')
            if (slug,event_id) in seen_events: continue
            seen_events.add((slug,event_id))
            artist["events"].append({"id":event_id,"date":event_date,"title":str(event.get("title") or artist["name"]),"venue":str(event.get("venue") or ""),"city":str(event.get("city") or ""),"category":str(event.get("category") or "concert"),"status":status,"url":url,"source":str(event.get("source") or "")})
    seen_news=set()
    for item in approved_data.get("items",[]):
        if not isinstance(item,dict) or str(item.get("status") or "").casefold()!="approved": continue
        slug=str(item.get("artist_slug") or "").casefold()
        if slug not in artists: continue
        url=str(item.get("url") or "").strip()
        if not url.startswith(("https://","http://")): continue
        key=(slug,url.split("?",1)[0])
        if key in seen_news: continue
        seen_news.add(key)
        artists[slug]["news"].append({"id":str(item.get("id") or ""),"title":str(item.get("title") or ""),"summary":str(item.get("summary") or "")[:500],"date":str(item.get("date") or "")[:25],"category":str(item.get("category") or "News"),"publisher":str(item.get("publisher") or item.get("source") or ""),"url":url})
    for slug,artist in artists.items():
        approved_videos=[]
        youtube_video=youtube_data.get(slug)
        if (isinstance(youtube_video,dict)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}",str(youtube_video.get("published_at") or ""))
            and isinstance(verified_channels.get(slug),dict)
            and verified_channels[slug].get("verified") is True):
            approved_videos.append({**youtube_video,"status":"approved","verified_official":True,"platform":"youtube"})
        # Public videos from all supported platforms are displayed automatically only
        # when the exact artist name is present in the result title or description.
        # This avoids unrelated homonyms while requiring no editorial approval.
        for item in candidates_by_artist.get(slug,[]):
            title=str(item.get("title") or "")
            summary=str(item.get("summary") or "")
            source=str(item.get("source") or "")
            # Klangwald charts and other chart-feed embeds are never artist videos.
            if re.search(r"klangwald|die etwas dunkleren charts", " ".join((title,summary,source)), re.I): continue
            # Accept a direct video linked on the artist portrait, or a video whose
            # title/description explicitly names the artist. Do not trust a crawler
            # flag alone for videos embedded on third-party websites.
            direct_artist_page = source in {"Nachtfragment artist page","Artist profile or website linked from Nachtfragment artist page"}
            if not (direct_artist_page or matches_artist(artist["name"],{"artist":title,"title":summary})): continue
            video_url=str(item.get("url") or "").strip()
            platform=str(item.get("platform") or "").casefold()
            if platform not in {"youtube","instagram","facebook","bandcamp"}: continue
            # Bandcamp artist pages link to ordinary /album/ and /track/ URLs.
            # Resolve those public releases to the numeric EmbeddedPlayer URL
            # required by the browser renderer. Keep at most one release per artist.
            if platform=="bandcamp" and not valid_video_url(platform,video_url):
                if any(v.get("platform")=="bandcamp" for v in approved_videos): continue
                video_url=bandcamp_embed(video_url) or ""
            if not valid_video_url(platform,video_url): continue
            if any(v.get("url")==video_url for v in approved_videos): continue
            if any(v.get("platform")==platform for v in approved_videos): continue
            video_item={**item,"url":video_url,"status":"auto_discovered","auto_discovered":True,"verified_official":False}
            if platform=="youtube":
                actual_title=youtube_oembed_title(video_url) or title.strip()
                generic_title=(re.fullmatch(re.escape(artist["name"])+r"\s*[·–-]\s*(?:Youtube|YouTube) Veröffentlichung",actual_title,re.I)
                    or norm(actual_title)==norm(artist["name"]))
                if generic_title:
                    actual_title=""
                if actual_title:
                    video_item["title"]=actual_title
                    video_item["artist_name"]=artist["name"]
                    video_item["display_title"]=artist["name"]+" – "+actual_title
            approved_videos.append(video_item)
        curated=curated_videos.get(slug,[])
        if isinstance(curated,dict):
            curated=[curated]
        if isinstance(curated,list):
            for item in curated:
                if not isinstance(item,dict) or item.get("status")!="approved" or item.get("verified_official") is not True:
                    continue
                video_url=str(item.get("url") or "").strip()
                if not video_url.startswith("https://"):
                    continue
                if any(v.get("url")==video_url for v in approved_videos):
                    continue
                approved_videos.append({**item,"url":video_url})
        if approved_videos:
            approved_videos.sort(key=lambda v:str(v.get("published_at") or v.get("discovered_at") or ""),reverse=True)
            # Keep one item per platform so YouTube and Bandcamp can appear
            # together on the same artist page without duplicating either player.
            selected_videos=[]
            for platform in ("youtube","bandcamp","instagram","facebook"):
                match=next((v for v in approved_videos if str(v.get("platform") or "").casefold()==platform),None)
                if match:
                    selected_videos.append(match)
            artist["videos"]=selected_videos
            artist["video"]=selected_videos[0] if selected_videos else None
        artist["events"].sort(key=lambda x:(x["date"],x["city"],x["title"]))
        artist["news"].sort(key=lambda x:x["date"],reverse=True)
    output={"updated_at":datetime.now(timezone.utc).isoformat(timespec="seconds"),"source":"Nachtfragment published concerts.json + approved artist-news.json + automatically discovered public artist videos","artist_count":len(artists),"event_count":sum(len(a["events"]) for a in artists.values()),"calendar_event_count":len([e for e in concert_data.get("events",[]) if isinstance(e,dict) and str(e.get("date") or "")[:10]>=today]),"news_count":sum(len(a["news"]) for a in artists.values()),"artists":artists}
    OUTPUT_FILE.parent.mkdir(parents=True,exist_ok=True)
    temp=OUTPUT_FILE.with_suffix(".json.tmp")
    temp.write_text(json.dumps(output,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    temp.replace(OUTPUT_FILE)
    print(f"Artist Activity: {len(artists)} Künstlerseiten, {output['event_count']} bestätigte Termine, {output['news_count']} freigegebene News.")

if __name__=="__main__": main()

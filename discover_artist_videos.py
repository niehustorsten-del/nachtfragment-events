#!/usr/bin/env python3
"""Find public artist video links across major platforms for automatic display."""
from __future__ import annotations
import hashlib, html, json, re, time, unicodedata, email.utils
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_plus, urlsplit, parse_qs
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent
ARTISTS=ROOT/"data"/"artists.json"
OUTPUT=ROOT/"data"/"artist-video-candidates.json"
BATCH=30
TIMEOUT=12
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 NachtfragmentVideoDiscovery/1.0"
PLATFORMS={
 "vimeo.com":"vimeo","dailymotion.com":"dailymotion","dai.ly":"dailymotion",
 "tiktok.com":"tiktok","instagram.com":"instagram","facebook.com":"facebook","fb.watch":"facebook",
 "youtube.com":"youtube","youtu.be":"youtube"
}
def load(path,default):
 try:return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,json.JSONDecodeError):return default
def norm(value):
 value=unicodedata.normalize("NFKC",html.unescape(str(value or ""))).casefold()
 value=value.replace("ø","o").replace("æ","ae").replace("œ","oe").replace("ß","ss")
 return " ".join(re.findall(r"[^\W_]+",value,re.UNICODE))
def has_artist(name,text):
 n=norm(name);t=norm(text)
 if not n or not t:return False
 return bool(re.search(r"(?<![\w])"+re.escape(n).replace(r"\ ",r"\s+")+r"(?![\w])",t,re.UNICODE))
def unwrap(url):
 p=urlsplit(url)
 if "bing.com" in (p.hostname or ""):
  q=parse_qs(p.query);v=(q.get("u") or [""])[0]
  if v.startswith("a1"):
   import base64
   try:
    decoded=base64.urlsafe_b64decode(v[2:]+"="*(-len(v[2:])%4)).decode("utf-8","ignore")
    if decoded.startswith(("http://","https://")):return decoded
   except Exception:pass
 return url
def platform_video(url):
 url=unwrap(html.unescape(str(url or "")).strip())
 try:p=urlsplit(url)
 except ValueError:return None
 host=(p.hostname or "").lower().removeprefix("www.")
 platform=next((v for d,v in PLATFORMS.items() if host==d or host.endswith("."+d)),None)
 if not platform:return None
 path=p.path or "/"
 patterns={
  "vimeo":r"/(?:video/)?(\d+)/?$",
  "dailymotion":r"/video/([A-Za-z0-9]+)/?$",
  "tiktok":r"/@[^/]+/video/(\d+)/?$",
  "instagram":r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)/?$",
  "facebook":r"/(?:watch/?|reel/|videos/\d+|[^/]+/videos/\d+)",
  "youtube":r"/(?:watch|shorts/[^/]+|embed/[^/]+|live/[^/]+)"
 }
 if platform=="facebook":
  valid=bool(re.search(patterns[platform],path,re.I) or host=="fb.watch" and len(path.strip("/"))>3 or p.path=="/watch" and parse_qs(p.query).get("v"))
 elif platform=="youtube":
  valid=bool((host=="youtu.be" and len(path.strip("/"))>=6) or (re.search(patterns[platform],path,re.I) and (path!="/watch" or parse_qs(p.query).get("v"))))
 else: valid=bool(re.search(patterns[platform],path,re.I))
 if not valid:return None
 # Drop tracking parameters but preserve Facebook's video id.
 query=""
 if platform in {"facebook","youtube"} and parse_qs(p.query).get("v"):query="v="+parse_qs(p.query)["v"][0]
 clean=p._replace(scheme="https",netloc=host,path=path,query=query,fragment="").geturl()
 return platform,clean
def search(name):
 query=f'"{name}" (site:vimeo.com OR site:dailymotion.com OR site:dai.ly OR site:tiktok.com OR site:instagram.com OR site:facebook.com OR site:fb.watch OR site:youtube.com OR site:youtu.be) (video OR official OR music)'
 url="https://www.bing.com/search?format=rss&q="+quote_plus(query)
 req=Request(url,headers={"User-Agent":UA,"Accept":"application/rss+xml,application/xml,text/xml"})
 with urlopen(req,timeout=TIMEOUT) as response:raw=response.read(1500000)
 root=ET.fromstring(raw);rows=[]
 for node in root.iter():
  if node.tag.rsplit("}",1)[-1].lower()!="item":continue
  vals={}
  for child in list(node):
   vals[child.tag.rsplit("}",1)[-1].lower()]=(child.text or "").strip()
  rows.append({"url":vals.get("link",""),"title":html.unescape(vals.get("title","")),"summary":html.unescape(re.sub(r"<[^>]+>"," ",vals.get("description",""))),"date_text":vals.get("pubdate","")})
 return rows
def parse_date(value):
 if not value:return ""
 try:
  d=email.utils.parsedate_to_datetime(value)
  if d.tzinfo is None:d=d.replace(tzinfo=timezone.utc)
  return d.date().isoformat()
 except Exception:return ""
def main():
 data=load(ARTISTS,{"artists":[]});all_artists=data.get("artists",[])
 valid=[]
 for row in all_artists:
  if not isinstance(row,dict):continue
  name=str(row.get("name") or "").strip()
  match=re.search(r"/index\.php/artists/([a-z0-9-]+)/?$",urlsplit(str(row.get("nachtfragment_url") or "")).path,re.I)
  if name and match:valid.append({"name":name,"slug":match.group(1).lower(),"page":row.get("nachtfragment_url","")})
 old=load(OUTPUT,{"items":[]});items=old.get("items",[]) if isinstance(old,dict) else []
 by_url={(str(x.get("artist_slug")),str(x.get("url"))):x for x in items if isinstance(x,dict) and x.get("url")}
 start=int(old.get("next_index",0) or 0)%max(1,len(valid))
 batch=valid[start:start+BATCH]
 if len(batch)<BATCH and start+BATCH>len(valid):batch+=valid[:BATCH-len(batch)]
 checked=0;added=0;errors=0
 for idx,artist in enumerate(batch,1):
  try:
   results=search(artist["name"]);checked+=len(results)
   for row in results:
    hit=platform_video(row.get("url"))
    if not hit:continue
    platform,url=hit
    title=row.get("title","").strip()
    summary=row.get("summary","").strip()[:500]
    # Keep only results whose title or description explicitly identifies this artist.
    # Search-engine query matching alone is not reliable enough for automatic display.
    if not (has_artist(artist["name"],title) or has_artist(artist["name"],summary)):
     continue
    key=(artist["slug"],url)
    if key in by_url:continue
    item={
     "id":hashlib.sha256((artist["slug"]+"|"+url).encode()).hexdigest()[:20],
     "artist_slug":artist["slug"],"artist_name":artist["name"],
     "title":title[:300] or "Video gefunden",
     "summary":summary,"platform":platform,"url":url,
     "published_at":parse_date(row.get("date_text","")),
     "source":"Bing public video search",
     "status":"auto_discovered","verified_official":False,
     "discovered_at":datetime.now(timezone.utc).isoformat(timespec="seconds")
    }
    by_url[key]=item;added+=1
  except Exception as exc:
   errors+=1;print(f"VIDEO_SEARCH_ERROR {artist['slug']}: {type(exc).__name__}: {str(exc)[:180]}",flush=True)
  if idx%5==0:print(f"VIDEO_SEARCH_PROGRESS {idx}/{len(batch)} candidates={added}",flush=True)
  time.sleep(0.35)
 merged=sorted(by_url.values(),key=lambda x:(x.get("discovered_at",""),x.get("artist_name","")),reverse=True)[:3000]
 now=datetime.now(timezone.utc).isoformat(timespec="seconds")
 payload={
  "updated_at":now,"artist_count":len(valid),"checked_artists":len(batch),
  "search_next_index":(start+len(batch))%max(1,len(valid)),
  "search_batch_size":BATCH,"checked_results":checked,"added_candidates":added,
  "candidate_count":len(merged),"approval_required":False,
  "policy":"Public videos from supported platforms are automatically displayed when the exact artist name appears in the title or description. No editorial approval is required; official status is not asserted.",
  "platforms":["youtube","vimeo","dailymotion","tiktok","instagram","facebook"],
  "items":merged
 }
 tmp=OUTPUT.with_suffix(".json.tmp");tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");tmp.replace(OUTPUT)
 print(f"VIDEO_SEARCH_DONE artists={len(batch)} checked={checked} added={added} total_candidates={len(merged)} errors={errors}",flush=True)
if __name__=="__main__":main()

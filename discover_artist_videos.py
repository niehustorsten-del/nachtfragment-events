#!/usr/bin/env python3
"""Discover videos by following links published on Nachtfragment artist pages and their linked official websites."""
from __future__ import annotations
import hashlib, html, json, re, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qs
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parent
ARTISTS=ROOT/"data"/"artists.json"
OUTPUT=ROOT/"data"/"artist-video-candidates.json"
BATCH=50
TIMEOUT=12
UA="Mozilla/5.0 (compatible; NachtfragmentArtistVideoBot/3.0; +https://nachtfragment.de)"
PLATFORMS={"youtube.com":"youtube","youtu.be":"youtube","instagram.com":"instagram","facebook.com":"facebook","fb.watch":"facebook","bandcamp.com":"bandcamp"}
SOCIAL_HOSTS=set(PLATFORMS)
SKIP_HOSTS={"google.com","bing.com","duckduckgo.com","nachtfragment.de","linktr.ee","beacons.ai","spotify.com","soundcloud.com","apple.com","music.apple.com","wikipedia.org"}
def load(path,default):
 try:return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,json.JSONDecodeError):return default
def host(url):
 try:return (urlsplit(url).hostname or "").lower().removeprefix("www.")
 except ValueError:return ""
def platform_url(raw,base=""):
 raw=html.unescape(str(raw or "")).strip()
 if not raw:return None
 u=urljoin(base,raw) if base else raw
 try:p=urlsplit(u)
 except ValueError:return None
 h=host(u)
 try:q=parse_qs(urlsplit(u).query);path=urlsplit(u).path or "/"
 except ValueError:return None
 if h=="facebook.com" and path.rstrip("/").endswith("/plugins/video.php") and q.get("href"):return platform_url(q["href"][0])
 platform=next((v for d,v in PLATFORMS.items() if h==d or h.endswith("."+d)),None)
 if not platform or p.scheme not in ("http","https"):return None
 path=p.path or "/"; q=parse_qs(p.query)
 valid=False
 if platform=="youtube":valid=(h=="youtu.be" and len(path.strip("/"))>=6) or bool(re.search(r"/(?:watch|shorts/[^/]+|embed/[^/]+|live/[^/]+)",path,re.I) and (path!="/watch" or q.get("v")))
 elif platform=="instagram":valid=bool(re.search(r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+",path))
 elif platform=="facebook":valid=bool(re.search(r"/(?:reel|videos?)/[A-Za-z0-9._-]+",path,re.I) or re.search(r"/watch/?$",path,re.I) and bool(q.get("v")) or re.search(r"/[^/]+/videos/[A-Za-z0-9._-]+",path,re.I) or h=="fb.watch" and len(path.strip("/"))>3)
 elif platform=="bandcamp":valid=bool(re.search(r"/EmbeddedPlayer/(?:track|album)=\d+",path,re.I))
 if not valid:return None
 return platform,urlunsplit(("https",p.netloc,path,p.query,""))
def video_identity(platform,url):
 try:
  p=urlsplit(str(url or ""));host=(p.hostname or "").lower().removeprefix("www.");path=p.path or "/";q=parse_qs(p.query)
 except ValueError:return None
 if platform=="youtube":
  m=re.search(r"/(?:embed|shorts|live)/([A-Za-z0-9_-]{11})",path)
  vid=m.group(1) if m else (q.get("v") or [None])[0]
  if not vid and host=="youtu.be":vid=path.strip("/").split("/")[0]
  return ("youtube",vid) if vid else None
 if platform=="instagram":
  m=re.search(r"/(?:reel|reels|p|tv)/([A-Za-z0-9_-]+)",path,re.I)
  return ("instagram",m.group(1)) if m else None
 if platform=="facebook":
  m=re.search(r"/(?:reel|videos?)/([A-Za-z0-9._-]+)",path,re.I) or re.search(r"/[^/]+/videos/([A-Za-z0-9._-]+)",path,re.I)
  vid=m.group(1) if m else (q.get("v") or [None])[0]
  if not vid and host=="fb.watch":vid=path.strip("/")
  return ("facebook",vid) if vid else None
 if platform=="bandcamp":
  m=re.search(r"/EmbeddedPlayer/(track|album)=(\\d+)",path,re.I)
  return ("bandcamp",m.group(1).lower(),m.group(2)) if m else None
 return None
class PageLinks(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.links=[];self.meta=[];self.title=False;self.title_text=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag in ("a","iframe","video","source","embed") and (a.get("href") or a.get("src")):self.links.append(a.get("href") or a.get("src"))
  if tag=="meta" and a.get("content"):self.meta.append((str(a.get("property") or a.get("name") or "").lower(),a["content"]))
  if tag=="title":self.title=True
 def handle_endtag(self,tag):
  if tag=="title":self.title=False
 def handle_data(self,data):
  if self.title:self.title_text.append(data)
def fetch_page(url):
 req=Request(url,headers={"User-Agent":UA,"Accept":"text/html,application/xhtml+xml,*/*","Accept-Language":"en,en-US;q=0.8"})
 with urlopen(req,timeout=TIMEOUT) as response:
  final=response.geturl();raw=response.read(1800000).decode("utf-8","replace")
 parser=PageLinks();parser.feed(raw);parser.raw=raw
 return final,parser
def bandcamp_embed(raw_url,base=""):
 url=urljoin(base,raw_url) if base else raw_url
 try:path=urlsplit(url).path.lower()
 except ValueError:return None
 kind="track" if "/track/" in path else "album" if "/album/" in path else ""
 if not kind:return None
 try:final,parser=fetch_page(url);raw=getattr(parser,"raw","")
 except Exception:return None
 direct=re.search(r"/EmbeddedPlayer/(track|album)=(\d+)",raw,re.I)
 if direct:return "https://bandcamp.com/EmbeddedPlayer/"+direct.group(1).lower()+"="+direct.group(2)+"/size=large/bgcol=333333/linkcol=0f91ff/tracklist=false/artwork=small/transparent=true/"
 key=kind+"_id"
 match=re.search(r'"'+key+r'"\s*:\s*"?(\d+)',raw,re.I)
 if not match:return None
 return "https://bandcamp.com/EmbeddedPlayer/"+kind+"="+match.group(1)+"/size=large/bgcol=333333/linkcol=0f91ff/tracklist=false/artwork=small/transparent=true/"
def profile_url(raw,base=""):
 raw=html.unescape(str(raw or "")).strip()
 if not raw:return None
 u=urljoin(base,raw) if base else raw
 try:p=urlsplit(u)
 except ValueError:return None
 h=host(u);path=p.path or "/"
 if p.scheme not in ("http","https"):return None
 if h.endswith("youtube.com") and re.search(r"/(?:@[^/]+|channel/|c/|user/)",path,re.I):return ("youtube",urlunsplit(("https",p.netloc,path.rstrip("/")+"/videos","","")))
 if h.endswith("instagram.com") and re.fullmatch(r"/[A-Za-z0-9._]+/?",path) and path.strip("/") not in {"p","reel","reels","explore","accounts"}:return ("instagram",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("facebook.com") and re.fullmatch(r"/[A-Za-z0-9.\-_]+/?",path) and path.strip("/") not in {"watch","login","share","plugins"}:return ("facebook",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("bandcamp.com") and h.count(".")>=2:return ("bandcamp",urlunsplit(("https",p.netloc,path,"","")))
 return None
def video_links(url,parser):
 found=[];bandcamp_checked=0
 if host(url).endswith("bandcamp.com") and re.search(r"/(?:track|album)/[^/]+",urlsplit(url).path,re.I):
  embed=bandcamp_embed(url)
  if embed:found.append(("bandcamp",embed))
 for raw in parser.links:
  hit=platform_url(raw,url)
  if hit:found.append(hit);continue
  target=urljoin(url,html.unescape(str(raw or "")))
  if host(target).endswith("bandcamp.com") and re.search(r"/(?:track|album)/[^/]+",urlsplit(target).path,re.I) and bandcamp_checked<20:
   bandcamp_checked+=1;embed=bandcamp_embed(target)
   if embed:found.append(("bandcamp",embed))
 raw_html=getattr(parser,"raw","")
 patterns={
  "instagram":r"https?://(?:www\.)?instagram\.com/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+",
  "facebook":r"https?://(?:www\.)?facebook\.com/(?:watch/\?v=\d+|reel/[A-Za-z0-9._-]+|[A-Za-z0-9._-]+/videos/[A-Za-z0-9._-]+)|https?://fb\.watch/[A-Za-z0-9_-]+",
 }
 for platform,pattern in patterns.items():
  for match in re.findall(pattern,raw_html,re.I):
   hit=platform_url(match,url)
   if hit:found.append(hit)
 for key,value in parser.meta:
  if key in {"og:video","og:video:url","twitter:player","twitter:player:stream"}:
   hit=platform_url(value,url)
   if hit:found.append(hit)
 unique=[];seen=set()
 for platform,link in found:
  if link not in seen:seen.add(link);unique.append((platform,link))
 return unique
def main():
 rows=load(ARTISTS,{}).get("artists",[])
 valid=[]
 for row in rows:
  if not isinstance(row,dict):continue
  name=str(row.get("name") or "").strip();page=str(row.get("nachtfragment_url") or row.get("url") or "")
  m=re.search(r"/index\.php/artists/([a-z0-9-]+)/?$",urlsplit(page).path,re.I)
  if name and m:valid.append({"name":name,"slug":m.group(1).lower(),"page":page})
 old=load(OUTPUT,{"items":[]});items=old.get("items",[])
 by_url={(str(x.get("artist_slug")),str(x.get("url"))):x for x in items if isinstance(x,dict) and x.get("url") and x.get("discovery_method")=="official-link-crawl" and x.get("platform") in {"youtube","instagram","facebook","bandcamp"}}
 start=int(old.get("next_index",0) or 0)%max(1,len(valid))
 batch=valid[start:start+BATCH]
 if len(batch)<BATCH and valid:batch+=valid[:BATCH-len(batch)]
 checked=0;added=0;errors=0
 for i,artist in enumerate(batch,1):
  try:
   final,parser=fetch_page(artist["page"])
   # Follow only outbound links that are actually published on this artist's Nachtfragment portrait.
   manual_page_video_ids=set()
   external=[]
   for raw in parser.links:
    target=urljoin(final,raw);h=host(target)
    if not h or h in SKIP_HOSTS or h.endswith(".nachtfragment.de"):continue
    hit=platform_url(target)
    if hit:
     platform,link=hit
     identity=video_identity(platform,link)
     if identity:manual_page_video_ids.add(identity)
     continue
    profile=profile_url(target)
    if profile:
     external.append(profile[1])
     if profile[0]=="bandcamp" and urlsplit(profile[1]).path.strip("/")=="":external.append(profile[1].rstrip("/")+"/music")
    elif h not in SOCIAL_HOSTS:external.append(target)
   # Remove stale crawler entries for videos already embedded by the Nachtfragment editor.
   if manual_page_video_ids:
    by_url={key:item for key,item in by_url.items() if key[0]!=artist["slug"] or video_identity(str(item.get("platform") or ""),str(item.get("url") or "")) not in manual_page_video_ids}
   # Follow artist profiles as well as official websites. Public profile pages may expose their video permalinks or embeds.
   # Bandcamp artist profiles are prioritized and both the landing page and /music listing are checked.
   external=sorted(dict.fromkeys(external),key=lambda u:(0 if host(u).endswith("bandcamp.com") else 1,u))
   seen_pages=set()
   for website in external[:24]:
    h=host(website)
    parsed_site=urlsplit(website)
    page_key=(h,parsed_site.path.rstrip("/") if h.endswith("bandcamp.com") else h)
    if not h or page_key in seen_pages:continue
    seen_pages.add(page_key)
    try:
     site_url,site_parser=fetch_page(website);checked+=1
     title=" ".join(site_parser.title_text).strip() or (artist["name"]+" · Artist profile")
     for platform,link in video_links(site_url,site_parser):
      if video_identity(platform,link) in manual_page_video_ids:continue
      key=(artist["slug"],link)
      if key in by_url:continue
      by_url[key]={"id":hashlib.sha256((artist["slug"]+"|"+link).encode()).hexdigest()[:20],"artist_slug":artist["slug"],"artist_name":artist["name"],"title":title[:300],"summary":"Öffentlicher Video- oder Bandcamp-Player auf einem Künstlerprofil oder einer Website, die direkt im Nachtfragment-Künstlerporträt verlinkt ist.","platform":platform,"url":link,"published_at":"","source":"Artist profile or website linked from Nachtfragment artist page","discovery_method":"official-link-crawl","artist_match":True,"status":"auto_discovered","verified_official":False,"discovered_at":datetime.now(timezone.utc).isoformat(timespec="seconds")};added+=1
    except Exception as exc:
     errors+=1;print(f"LINKED_SITE_ERROR {artist['slug']} {h}: {type(exc).__name__}",flush=True)
  except Exception as exc:
   errors+=1;print(f"ARTIST_PAGE_ERROR {artist['slug']}: {type(exc).__name__}: {str(exc)[:120]}",flush=True)
  if i%5==0:print(f"LINK_CRAWL_PROGRESS {i}/{len(batch)} videos_added={added}",flush=True)
  time.sleep(0.2)
 merged=sorted(by_url.values(),key=lambda x:x.get("discovered_at",""),reverse=True)[:10000]
 now=datetime.now(timezone.utc).isoformat(timespec="seconds")
 payload={"updated_at":now,"artist_count":len(valid),"checked_artists":len(batch),"next_index":(start+len(batch))%max(1,len(valid)),"search_batch_size":BATCH,"checked_linked_sites":checked,"added_candidates":added,"candidate_count":len(merged),"approval_required":False,"policy":"YouTube, Instagram, Facebook and Bandcamp videos/releases are discovered from links published on Nachtfragment artist portraits and linked official artist profiles. Bandcamp artist pages and linked releases are crawled. No editorial approval is required.","platforms":["youtube","instagram","facebook","bandcamp"],"items":merged}
 tmp=OUTPUT.with_suffix(".json.tmp");tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");tmp.replace(OUTPUT)
 print(f"VIDEO_LINK_CRAWL_DONE artists={len(batch)} linked_sites={checked} added={added} total={len(merged)} errors={errors}",flush=True)
if __name__=="__main__":main()

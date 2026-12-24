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
BATCH=30
TIMEOUT=12
UA="Mozilla/5.0 (compatible; NachtfragmentArtistVideoBot/3.0; +https://nachtfragment.de)"
PLATFORMS={"youtube.com":"youtube","youtu.be":"youtube","vimeo.com":"vimeo","dailymotion.com":"dailymotion","dai.ly":"dailymotion","tiktok.com":"tiktok","instagram.com":"instagram","facebook.com":"facebook","fb.watch":"facebook","bandcamp.com":"bandcamp"}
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
 platform=next((v for d,v in PLATFORMS.items() if h==d or h.endswith("."+d)),None)
 if not platform or p.scheme not in ("http","https"):return None
 path=p.path or "/"; q=parse_qs(p.query)
 valid=False
 if platform=="youtube":valid=(h=="youtu.be" and len(path.strip("/"))>=6) or bool(re.search(r"/(?:watch|shorts/[^/]+|embed/[^/]+|live/[^/]+)",path,re.I) and (path!="/watch" or q.get("v")))
 elif platform=="vimeo":valid=bool(re.search(r"/(?:video/)?\d+/?$",path))
 elif platform=="dailymotion":valid=bool(re.search(r"/video/[A-Za-z0-9]+/?$",path) or h=="dai.ly" and len(path.strip("/"))>3)
 elif platform=="tiktok":valid=bool(re.search(r"/@[^/]+/video/\d+",path))
 elif platform=="instagram":valid=bool(re.search(r"/(?:reel|reels|p|tv)/[A-Za-z0-9_-]+",path))
 elif platform=="facebook":valid=bool(re.search(r"/(?:reel|videos?)/[A-Za-z0-9._-]+",path,re.I) or re.search(r"/watch/?$",path,re.I) and bool(q.get("v")) or re.search(r"/[^/]+/videos/[A-Za-z0-9._-]+",path,re.I) or h=="fb.watch" and len(path.strip("/"))>3)
 elif platform=="bandcamp":valid=bool(re.search(r"/EmbeddedPlayer/(?:track|album)=\d+",path,re.I))
 if not valid:return None
 return platform,urlunsplit(("https",p.netloc,path,p.query,""))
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
 parser=PageLinks();parser.feed(raw)
 return final,parser
def profile_url(raw,base=""):
 raw=html.unescape(str(raw or "")).strip()
 if not raw:return None
 u=urljoin(base,raw) if base else raw
 try:p=urlsplit(u)
 except ValueError:return None
 h=host(u);path=p.path or "/"
 if p.scheme not in ("http","https"):return None
 if h.endswith("youtube.com") and re.search(r"/(?:@[^/]+|channel/|c/|user/)",path,re.I):return ("youtube",urlunsplit(("https",p.netloc,path.rstrip("/")+"/videos","","")))
 if h.endswith("vimeo.com") and path.strip("/") and not re.search(r"/(?:video|showcase)/",path,re.I):return ("vimeo",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("tiktok.com") and re.fullmatch(r"/@[^/]+/?",path):return ("tiktok",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("instagram.com") and re.fullmatch(r"/[A-Za-z0-9._]+/?",path) and path.strip("/") not in {"p","reel","reels","explore","accounts"}:return ("instagram",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("facebook.com") and re.fullmatch(r"/[A-Za-z0-9.\-_]+/?",path) and path.strip("/") not in {"watch","login","share","plugins"}:return ("facebook",urlunsplit(("https",p.netloc,path,"","")))
 if h.endswith("bandcamp.com") and (h.count(".")>=2 or path.strip("/")):return ("bandcamp",urlunsplit(("https",p.netloc,path,"","")))
 return None

def video_links(url,parser):
 found=[]
 for raw in parser.links:
  hit=platform_url(raw,url)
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
 by_url={(str(x.get("artist_slug")),str(x.get("url"))):x for x in items if isinstance(x,dict) and x.get("url") and x.get("discovery_method")=="official-link-crawl"}
 start=int(old.get("next_index",0) or 0)%max(1,len(valid))
 batch=valid[start:start+BATCH]
 if len(batch)<BATCH and valid:batch+=valid[:BATCH-len(batch)]
 checked=0;added=0;errors=0
 for i,artist in enumerate(batch,1):
  try:
   final,parser=fetch_page(artist["page"])
   # Follow only outbound links that are actually published on this artist's Nachtfragment portrait.
   external=[]
   for raw in parser.links:
    target=urljoin(final,raw);h=host(target)
    if not h or h in SKIP_HOSTS or h.endswith(".nachtfragment.de"):continue
    hit=platform_url(target)
    if hit:
     platform,link=hit
     key=(artist["slug"],link)
     if key not in by_url:
      title=artist["name"]+" · "+platform.capitalize()+" Veröffentlichung"
      by_url[key]={"id":hashlib.sha256((artist["slug"]+"|"+link).encode()).hexdigest()[:20],"artist_slug":artist["slug"],"artist_name":artist["name"],"title":title,"summary":"Direkt auf dem Nachtfragment-Künstlerporträt verlinkt.","platform":platform,"url":link,"published_at":"","source":"Nachtfragment artist page","discovery_method":"official-link-crawl","artist_match":True,"status":"auto_discovered","verified_official":False,"discovered_at":datetime.now(timezone.utc).isoformat(timespec="seconds")};added+=1
     continue
    profile=profile_url(target)
    if profile:external.append(profile[1])
    elif h not in SOCIAL_HOSTS:external.append(target)
   # Follow artist profiles as well as official websites. Public profile pages may expose their video permalinks or embeds.
   seen_domains=set()
   for website in external[:12]:
    h=host(website)
    if not h or h in seen_domains:continue
    seen_domains.add(h)
    try:
     site_url,site_parser=fetch_page(website);checked+=1
     title=" ".join(site_parser.title_text).strip() or (artist["name"]+" · Artist profile")
     for platform,link in video_links(site_url,site_parser):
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
 payload={"updated_at":now,"artist_count":len(valid),"checked_artists":len(batch),"next_index":(start+len(batch))%max(1,len(valid)),"search_batch_size":BATCH,"checked_linked_sites":checked,"added_candidates":added,"candidate_count":len(merged),"approval_required":False,"policy":"Videos are discovered by following links published on Nachtfragment artist portraits and the websites directly linked there. No search-engine scraping and no editorial approval are required.","platforms":["youtube","vimeo","dailymotion","tiktok","instagram","facebook","bandcamp"],"items":merged}
 tmp=OUTPUT.with_suffix(".json.tmp");tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");tmp.replace(OUTPUT)
 print(f"VIDEO_LINK_CRAWL_DONE artists={len(batch)} linked_sites={checked} added={added} total={len(merged)} errors={errors}",flush=True)
if __name__=="__main__":main()

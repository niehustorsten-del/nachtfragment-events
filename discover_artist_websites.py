#!/usr/bin/env python3
"""Discover and verify official artist websites; record public RSS/Atom feeds.

No login, API key, or external search-service account is required. Search results
are only leads: a domain is stored as official only after its public homepage
mentions the artist and has music-related context. Existing verified entries
are retained and rechecked.
"""
from __future__ import annotations
import html, json, re, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote_plus, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent
ARTISTS=ROOT/"data"/"artists.json"
OUTPUT=ROOT/"data"/"artist-websites.json"
UA="Mozilla/5.0 (compatible; NachtfragmentWebsiteDiscovery/1.0; +https://nachtfragment.de)"
TIMEOUT=10
MAX_ARTISTS=0
BLOCKED={
 "facebook.com","instagram.com","threads.net","x.com","twitter.com","tiktok.com",
 "youtube.com","youtu.be","bandcamp.com","soundcloud.com","spotify.com",
 "music.apple.com","discogs.com","last.fm","linktr.ee","beacons.ai",
 "wikipedia.org","nachtfragment.de"
}
MUSIC=re.compile(r"\b(music|band|artist|official|discography|tour|concert|release|album|single|darkwave|gothic|post.?punk|industrial|ebm|synth|coldwave|new wave)\b",re.I)

def load(path,default):
 try: return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,json.JSONDecodeError): return default

def host(url):
 try: return (urlsplit(url).hostname or "").lower().removeprefix("www.")
 except ValueError: return ""

def canonical(url):
 url=html.unescape(str(url or "")).strip()
 if url.startswith("//"): url="https:"+url
 p=urlsplit(url)
 if p.scheme not in ("http","https") or not p.hostname: return ""
 h=host(url)
 if any(h==d or h.endswith("."+d) for d in BLOCKED): return ""
 return urlunsplit((p.scheme,p.netloc,p.path or "/", "", ""))

class SearchParser(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True); self.items=[]; self.href=""; self.text=[]; self.in_h3=False
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=="h3": self.in_h3=True
  if tag=="a" and a.get("href","").startswith(("http://","https://")):
   self.href=a["href"]; self.text=[]
 def handle_data(self,data):
  if self.href: self.text.append(data)
 def handle_endtag(self,tag):
  if tag=="a" and self.href:
   title=" ".join(" ".join(self.text).split())
   if title: self.items.append((self.href,title))
   self.href=""; self.text=[]
  if tag=="h3": self.in_h3=False

class FeedParser(HTMLParser):
 def __init__(self):
  super().__init__(); self.feeds=[]
 def handle_starttag(self,tag,attrs):
  if tag=="link":
   a=dict(attrs); typ=(a.get("type") or "").lower()
   if "rss" in typ or "atom" in typ:
    self.feeds.append(a.get("href",""))

def fetch(url,accept="text/html,application/xhtml+xml,*/*",limit=1500000):
 req=Request(url,headers={"User-Agent":UA,"Accept":accept})
 with urlopen(req,timeout=TIMEOUT) as r:
  final=r.geturl(); data=r.read(limit)
 return final,data.decode("utf-8","replace")

def search(name):
 q=quote_plus('"'+name+'" official website band')
 endpoints=[
  ("Google",f"https://www.google.com/search?q={q}&num=10"),
  ("Bing",f"https://www.bing.com/search?q={q}&count=10"),
 ]
 for engine,url in endpoints:
  try:
   _,raw=fetch(url)
   p=SearchParser(); p.feed(raw)
   results=[]
   for href,title in p.items:
    u=canonical(href)
    if not u: continue
    h=host(u)
    if h and not any(x[0]==h for x in results): results.append((h,u,title,engine))
   if results:
    print(f"WEBSITE_SEARCH_OK artist={name} engine={engine} results={len(results)}",flush=True)
    return results[:10]
   print(f"WEBSITE_SEARCH_EMPTY artist={name} engine={engine}",flush=True)
  except Exception as e:
   print(f"WEBSITE_SEARCH_ERROR artist={name} engine={engine} error={type(e).__name__}",flush=True)
 return []

def verify(name,url):
 try:
  final,raw=fetch(url)
  title=re.search(r"<title[^>]*>(.*?)</title>",raw,re.I|re.S)
  title=html.unescape(re.sub(r"<[^>]+>"," ",title.group(1))).strip() if title else ""
  text=html.unescape(re.sub(r"<script\b.*?</script>|<style\b.*?</style>"," ",raw,flags=re.I|re.S))
  text=re.sub(r"<[^>]+>"," ",text)
  text=" ".join(text.split())[:30000]
  if not re.search(r"(?<!\w)"+re.escape(name)+r"(?!\w)",text,re.I): return None
  context=bool(MUSIC.search(title+" "+text[:12000]))
  if not context: return None
  parser=FeedParser(); parser.feed(raw)
  feeds=[]
  for f in parser.feeds:
   u=canonical(urljoin(final,f))
   if u and host(u)==host(final): feeds.append(u)
  for suffix in ("/feed/","/feed","/rss.xml","/feed.xml","/atom.xml"):
   u=canonical(urljoin(final,suffix))
   if u and host(u)==host(final) and u not in feeds: feeds.append(u)
  return {"url":final,"domain":host(final),"title":title[:250],"verified":True,
          "verification":"artist-name-and-music-context","feeds":feeds[:8]}
 except Exception as e:
  print(f"WEBSITE_VERIFY_ERROR url={url[:100]} error={type(e).__name__}",flush=True)
  return None

def main():
 data=load(ARTISTS,{}); artists=data.get("artists",[]) if isinstance(data,dict) else []
 old=load(OUTPUT,{"artists":{}})
 oldmap=old.get("artists",{}) if isinstance(old,dict) else {}
 now=datetime.now(timezone.utc).isoformat(timespec="seconds")
 rows=[x for x in artists if isinstance(x,dict)]
 if MAX_ARTISTS: rows=rows[:MAX_ARTISTS]
 found=0; checked=0; result={}
 for i,row in enumerate(rows,1):
  name=str(row.get("name") or row.get("artist") or "").strip()
  page=str(row.get("nachtfragment_url") or row.get("url") or "")
  m=re.search(r"/index\.php/artists/([a-z0-9-]+)/?$",urlsplit(page).path,re.I)
  if not name or not m: continue
  slug=m.group(1).lower()
  previous=oldmap.get(slug,{}) if isinstance(oldmap,dict) else {}
  candidates=[]
  # Explicitly supplied website fields take precedence, but are still verified.
  for key in ("official_website","website","website_url"):
   if row.get(key): candidates.append((host(str(row[key])),canonical(str(row[key])),name,"artist-data"))
  # Recheck prior official site, then discover new domains.
  if previous.get("url"): candidates.append((host(previous["url"]),canonical(previous["url"]),name,"previously-verified"))
  if not candidates: candidates=search(name)
  selected=None
  for _,url,_,engine in candidates[:8]:
   if not url: continue
   checked+=1
   verified=verify(name,url)
   if verified:
    verified.update({"artist":name,"artist_slug":slug,"discovered_by":engine,"checked_at":now})
    selected=verified; found+=1; break
  if selected:
   result[slug]=selected
   print(f"WEBSITE_VERIFIED [{i}/{len(rows)}] {name}: {selected['domain']} feeds={len(selected['feeds'])}",flush=True)
  elif previous.get("url") and previous.get("verified"):
   # Keep a prior verified domain through temporary outages; it will be retried next run.
   previous["last_check_at"]=now
   result[slug]=previous
   print(f"WEBSITE_RETAINED [{i}/{len(rows)}] {name}: {previous.get('domain','')}",flush=True)
  else:
   print(f"WEBSITE_NOT_FOUND [{i}/{len(rows)}] {name}",flush=True)
  time.sleep(0.15)
 payload={"updated_at":now,"artist_count":len(result),"checked_candidates":checked,
          "description":"Verified official artist websites and same-domain public RSS/Atom feeds.",
          "artists":result}
 tmp=OUTPUT.with_suffix(".json.tmp")
 tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
 tmp.replace(OUTPUT)
 print(f"WEBSITE_DISCOVERY_DONE artists={len(rows)} verified={found} retained={len(result)-found} checked={checked}",flush=True)

if __name__=="__main__": main()

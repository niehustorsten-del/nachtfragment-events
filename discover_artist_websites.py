#!/usr/bin/env python3
"""Discover official artist sites and crawl their public news/release/live pages."""
from __future__ import annotations
import html, json, re, time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parent
ARTISTS=ROOT/"data"/"artists.json"
OUTPUT=ROOT/"data"/"artist-websites.json"
UA="Mozilla/5.0 (compatible; NachtfragmentBot/2.0; +https://nachtfragment.de)"
TIMEOUT=10
BATCH_SIZE=30
BLOCKED={"facebook.com","instagram.com","threads.net","x.com","twitter.com","tiktok.com","youtube.com","youtu.be","bandcamp.com","soundcloud.com","spotify.com","music.apple.com","discogs.com","last.fm","linktr.ee","beacons.ai","wikipedia.org","nachtfragment.de","google.com","bing.com","duckduckgo.com","mojeek.com"}
MUSIC=re.compile(r"\b(music|band|artist|discography|tour|concert|release|album|single|darkwave|gothic|post.?punk|industrial|ebm|synth|coldwave|new wave|official)\b",re.I)
NEWS_LINK=re.compile(r"(news|blog|journal|updates?|releases?|discography|tour|dates|live|concert|events?|media|press)",re.I)

def load(path,default):
 try:return json.loads(path.read_text(encoding="utf-8"))
 except (OSError,json.JSONDecodeError):return default

def host(url):
 try:return (urlsplit(url).hostname or "").lower().removeprefix("www.")
 except ValueError:return ""

def canonical(raw,base=""):
 raw=html.unescape(str(raw or "")).strip()
 if not raw:return ""
 if raw.startswith("//"):raw="https:"+raw
 if base:raw=urljoin(base,raw)
 p=urlsplit(raw)
 if p.scheme not in ("http","https") or not p.hostname:return ""
 h=host(raw)
 q=parse_qs(p.query)
 if h.endswith("bing.com") and q.get("u"):
  v=q["u"][0]
  if v.startswith("a1"):
   import base64
   try:
    decoded=base64.urlsafe_b64decode(v[2:]+"="*(-len(v[2:])%4)).decode("utf-8","ignore")
    if decoded.startswith(("http://","https://")):return canonical(decoded)
   except Exception:pass
 if h.endswith("google.com") and p.path=="/url":
  target=q.get("q") or q.get("url")
  if target:return canonical(target[0])
 if h.endswith("duckduckgo.com") and p.path.startswith("/l/"):
  target=q.get("uddg")
  if target:return canonical(unquote(target[0]))
 if any(h==d or h.endswith("."+d) for d in BLOCKED):return ""
 return urlunsplit((p.scheme,p.netloc,p.path or "/", "", ""))

def fetch(url,accept="text/html,application/xhtml+xml,*/*",limit=1800000):
 req=Request(url,headers={"User-Agent":UA,"Accept":accept,"Accept-Language":"en-US,en;q=0.8,de;q=0.6"})
 with urlopen(req,timeout=TIMEOUT) as r:
  return r.geturl(),r.read(limit).decode("utf-8","replace")

class LinkParser(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.links=[];self.href="";self.text=[];self.skip=0
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag in ("script","style","noscript"):self.skip+=1
  if tag=="a":self.href=a.get("href","");self.text=[]
 def handle_data(self,data):
  if self.href and not self.skip:self.text.append(data)
 def handle_endtag(self,tag):
  if tag=="a" and self.href:
   self.links.append((self.href," ".join(" ".join(self.text).split())))
   self.href="";self.text=[]
  if tag in ("script","style","noscript") and self.skip:self.skip-=1

class SearchParser(HTMLParser):
 def __init__(self):
  super().__init__(convert_charrefs=True);self.links=[];self.href="";self.text=[]
 def handle_starttag(self,tag,attrs):
  if tag=="a":
   self.href=dict(attrs).get("href","");self.text=[]
 def handle_data(self,data):
  if self.href:self.text.append(data)
 def handle_endtag(self,tag):
  if tag=="a" and self.href:
   title=" ".join(" ".join(self.text).split())
   url=canonical(self.href)
   if url and title and len(title)>2:self.links.append((url,title))
   self.href="";self.text=[]

def search(name):
 q=quote_plus('"'+name+'" official band website')
 # Bing is the primary discovery source: try both its RSS and HTML results
 # before using other engines as fallbacks/supplementary coverage.
 endpoints=[
  ("Bing RSS","https://www.bing.com/search?format=rss&q="+q,"xml"),
  ("Bing HTML","https://www.bing.com/search?q="+q+"&count=10","html"),
 ]
 results=[];seen=set()
 for provider,url,kind in endpoints:
  try:
   _,raw=fetch(url,"application/rss+xml,application/atom+xml,text/html,*/*")
   if kind=="xml":
    root=ET.fromstring(raw)
    rows=[]
    for node in root.iter():
     if node.tag.rsplit("}",1)[-1].lower()=="item":
      vals={c.tag.rsplit("}",1)[-1].lower():(c.text or "") for c in list(node)}
      rows.append((vals.get("link",""),vals.get("title","")))
   else:
    p=SearchParser();p.feed(raw);rows=p.links
   added=0
   for href,title in rows:
    u=canonical(href)
    if not u or host(u) in seen:continue
    seen.add(host(u));results.append((u,title,provider));added+=1
   print(f"WEBSITE_SEARCH provider={provider} results={len(rows)} new_domains={added}",flush=True)
   if len(results)>=12:break
  except Exception as e:print(f"WEBSITE_SEARCH_ERROR provider={provider} error={type(e).__name__}:{str(e)[:90]}",flush=True)
  time.sleep(0.25)
 return results[:16]

def verify(name,url):
 try:
  final,raw=fetch(url)
  title=re.search(r"<title[^>]*>(.*?)</title>",raw,re.I|re.S)
  title=html.unescape(re.sub(r"<[^>]+>"," ",title.group(1))).strip() if title else ""
  text=html.unescape(re.sub(r"<script\b.*?</script>|<style\b.*?</style>"," ",raw,flags=re.I|re.S))
  text=" ".join(re.sub(r"<[^>]+>"," ",text).split())[:50000]
  # Search terms may appear in page metadata, body or title.
  if not re.search(r"(?<!\w)"+re.escape(name)+r"(?!\w)",title+" "+text,re.I):return None
  if not MUSIC.search(title+" "+text[:20000]):return None
  lp=LinkParser();lp.feed(raw)
  links=[];feeds=[]
  for href,label in lp.links:
   u=canonical(href,final)
   if not u or host(u)!=host(final):continue
   if NEWS_LINK.search(label+" "+urlsplit(u).path) and u not in links:links.append(u)
  for m in re.finditer(r'<link\b[^>]*(?:type=["\'][^"\']*(?:rss|atom)[^"\']*["\'])[^>]*>',raw,re.I):
   href=re.search(r'href=["\']([^"\']+)',m.group(0),re.I)
   if href:
    u=canonical(href.group(1),final)
    if u and host(u)==host(final):feeds.append(u)
  for suffix in ("/feed/","/feed","/rss.xml","/feed.xml","/atom.xml"):
   u=canonical(suffix,final)
   if u not in feeds:feeds.append(u)
  return {"url":final,"domain":host(final),"title":title[:250],"verified":True,
   "verification":"artist-name-and-music-context","feeds":feeds[:8],"web_pages":links[:8]}
 except Exception as e:
  print(f"WEBSITE_VERIFY_ERROR url={url[:100]} error={type(e).__name__}",flush=True);return None

def main():
 data=load(ARTISTS,{})
 artists=data.get("artists",[]) if isinstance(data,dict) else []
 old=load(OUTPUT,{"artists":{}});oldmap=old.get("artists",{})
 now=datetime.now(timezone.utc).isoformat(timespec="seconds")
 valid=[]
 for row in artists:
  if not isinstance(row,dict):continue
  page=str(row.get("nachtfragment_url") or row.get("url") or "")
  if re.search(r"/index\\.php/artists/([a-z0-9-]+)/?$",urlsplit(page).path,re.I):valid.append(row)
 cursor=int(old.get("next_index",0) or 0) % max(1,len(valid))
 batch=valid[cursor:cursor+BATCH_SIZE]
 if len(batch)<BATCH_SIZE and valid:batch+=valid[:BATCH_SIZE-len(batch)]
 next_cursor=(cursor+len(batch)) % max(1,len(valid))
 print(f"WEBSITE_BATCH start={cursor} size={len(batch)} total={len(valid)} next={next_cursor}",flush=True)
 result=dict(oldmap);verified=retained=checked=0
 for offset,row in enumerate(batch):
  if not isinstance(row,dict):continue
  name=str(row.get("name") or row.get("artist") or "").strip()
  page=str(row.get("nachtfragment_url") or row.get("url") or "")
  m=re.search(r"/index\.php/artists/([a-z0-9-]+)/?$",urlsplit(page).path,re.I)
  if not name or not m:continue
  slug=m.group(1).lower();previous=oldmap.get(slug,{})
  i=cursor+offset+1
  candidates=[]
  for key in ("official_website","website","website_url"):
   if row.get(key):candidates.append((canonical(row[key]),"artist-data"))
  if previous.get("url"):candidates.append((canonical(previous["url"]),"previously-verified"))
  if not candidates:
   candidates=[(u,provider) for u,_,provider in search(name)]
  selected=None
  for url,provider in candidates:
   if not url:continue
   checked+=1;selected=verify(name,url)
   if selected:
    selected.update({"artist":name,"artist_slug":slug,"discovered_by":provider,"checked_at":now})
    break
  if selected:
   result[slug]=selected;verified+=1
   print(f"WEBSITE_VERIFIED [{i}/{len(artists)}] {name} {selected['domain']} pages={len(selected['web_pages'])} feeds={len(selected['feeds'])}",flush=True)
  elif previous.get("url") and previous.get("verified"):
   previous["last_check_at"]=now;result[slug]=previous;retained+=1
   print(f"WEBSITE_RETAINED [{i}/{len(artists)}] {name}",flush=True)
  else:print(f"WEBSITE_NOT_FOUND [{i}/{len(artists)}] {name}",flush=True)
  time.sleep(0.35)
 payload={"updated_at":now,"artist_count":len(result),"verified_count":verified,"retained_count":retained,"checked_candidates":checked,
  "next_index":next_cursor,"batch_size":BATCH_SIZE,"artist_total":len(valid),
  "description":"Verified official artist websites, public feeds and same-domain news/live pages.","artists":result}
 tmp=OUTPUT.with_suffix(".json.tmp");tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n",encoding="utf-8");tmp.replace(OUTPUT)
 print(f"WEBSITE_DISCOVERY_DONE batch={len(batch)} total_artists={len(valid)} stored_sites={len(result)} verified={verified} retained={retained} checked={checked} next_index={next_cursor}",flush=True)

if __name__=="__main__":main()

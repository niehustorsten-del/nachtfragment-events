/* Nachtfragment – Artist Activity: automatic cross-platform videos + news + concerts */
(() => {
  "use strict";
  const FEED_URL="https://niehustorsten-del.github.io/nachtfragment-events/data/artist-activity.json";
  const match=window.location.pathname.match(/\/index\.php\/artists\/([a-z0-9-]+)\/?$/i);
  if(!match)return;
  const slug=match[1].toLowerCase();
  const esc=(v)=>String(v??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const dateLabel=(iso)=>{
    if(!iso)return "";
    const d=new Date(iso.length===10?iso+"T12:00:00":iso);
    return Number.isNaN(d.getTime())?iso:new Intl.DateTimeFormat("de-DE",{day:"2-digit",month:"long",year:"numeric"}).format(d);
  };
  const mount=document.getElementById("nachtfragment-artist-activity")||document.createElement("div");
  mount.id="nachtfragment-artist-activity";
  if(!document.getElementById("nf-artist-activity-style")){
    const style=document.createElement("style");style.id="nf-artist-activity-style";
    style.textContent=".nf-artist-activity{margin:1.8rem 0 2.2rem;padding:1.25rem 1.4rem;background:#111116;border:1px solid #34303b;border-left:3px solid #8b6a91;color:#e8e3e9}"+
    ".nf-activity-kicker{display:block;font-size:.68rem;letter-spacing:.16em;color:#aa91b0;margin-bottom:.35rem}"+
    ".nf-activity-heading h2{margin:0 0 1rem;font-size:1.35rem;color:#f3edf4}"+
    ".nf-activity-section+.nf-activity-section{margin-top:1.5rem;padding-top:1.25rem;border-top:1px solid #38323e}"+
    ".nf-activity-section h3{margin:0 0 .7rem;color:#d8c4df;font-size:1.05rem}"+
    ".nf-activity-list{list-style:none;margin:0;padding:0}"+
    ".nf-activity-event,.nf-activity-news{display:grid;grid-template-columns:minmax(125px,165px) 1fr;gap:.8rem;padding:.8rem 0;border-top:1px solid #302c35}"+
    ".nf-activity-event time,.nf-activity-news time{font-size:.88rem;color:#c5b1cb}"+
    ".nf-activity-main{display:flex;flex-direction:column;gap:.22rem}"+
    ".nf-activity-main>a{color:#f0e8f2;text-decoration:none;font-weight:600}"+
    ".nf-activity-main>a:hover{color:#c7a5d0;text-decoration:underline}"+
    ".nf-activity-place,.nf-activity-summary{font-size:.9rem;color:#c6c0c9}"+
    ".nf-activity-meta{font-size:.76rem;color:#96909b}"+
    ".nf-activity-foot{margin:1rem 0 0;padding-top:.75rem;border-top:1px solid #302c35;font-size:.76rem;color:#96909b}"+
    ".nf-activity-foot a{color:#b89ac0}"+
    ".nf-artist-video{margin:0 0 1.4rem}"+
    ".nf-artist-video-frame{position:relative;width:100%;aspect-ratio:16/9;background:#080808;overflow:hidden}"+
    ".nf-artist-video-frame iframe{position:absolute;inset:0;width:100%;height:100%;border:0}"+
    ".nf-artist-video-frame.nf-bandcamp-frame{aspect-ratio:auto;height:120px}"+
    ".nf-artist-video-title{display:block;margin-top:.55rem;color:#e8e3e9;font-weight:600}"+
    ".nf-artist-video-date{display:block;margin-top:.2rem;color:#96909b;font-size:.76rem}"+
    "@media(max-width:600px){.nf-activity-event,.nf-activity-news{grid-template-columns:1fr;gap:.25rem}.nf-artist-activity{padding:1rem}}";
    document.head.appendChild(style);
  }
  fetch(FEED_URL+"?v="+Date.now(),{cache:"no-store"})
  .then(r=>{if(!r.ok)throw new Error("Feed nicht erreichbar");return r.json();})
  .then(feed=>{
    const artist=feed.artists&&feed.artists[slug];
    if(!artist){mount.remove();return;}
    const events=Array.isArray(artist.events)?artist.events:[];
    const news=Array.isArray(artist.news)?artist.news:[];
    const videos=(Array.isArray(artist.videos)?artist.videos:(artist.video?[artist.video]:[])).filter(v=>v&& !/(?:klangwald|die etwas dunkleren charts)/i.test([v.title,v.summary,v.source].join(" ")) && ((v.verified_official===true&&v.status==="approved"&&((v.platform==="youtube"&&/^\d{4}-\d{2}-\d{2}$/.test(String(v.published_at||"")))||v.platform!=="youtube"))||(v.status==="auto_discovered"&&v.verified_official===false&&v.auto_discovered===true))).slice(0,1);
    const videoEmbed=(v)=>{
      if(!v||typeof v.url!=="string")return null;
      let u;try{u=new URL(v.url)}catch(_){return null}
      const host=u.hostname.toLowerCase().replace(/^www\./,"");
      let src="",platform="";
      if(host==="youtube.com"||host==="m.youtube.com"||host==="youtu.be"){
        const id=host==="youtu.be"?u.pathname.split("/").filter(Boolean)[0]:(u.searchParams.get("v")||u.pathname.match(/\/(?:embed|shorts)\/([A-Za-z0-9_-]{11})/)?.[1]);
        if(!id||!/^[A-Za-z0-9_-]{11}$/.test(id))return null;
        src="https://www.youtube-nocookie.com/embed/"+id;platform="YouTube";
      }else if(host==="vimeo.com"||host==="player.vimeo.com"){
        const id=u.pathname.match(/\/(?:video\/)?(\d+)/)?.[1];if(!id)return null;
        src="https://player.vimeo.com/video/"+id;platform="Vimeo";
      }else if(host==="dailymotion.com"||host==="dai.ly"){
        const id=host==="dai.ly"?u.pathname.split("/").filter(Boolean)[0]:u.pathname.match(/\/video\/([A-Za-z0-9]+)/)?.[1];if(!id)return null;
        src="https://www.dailymotion.com/embed/video/"+id;platform="Dailymotion";
      }else if(host==="tiktok.com"){
        const id=u.pathname.match(/\/(?:video|embed\/v2)\/(\d+)/)?.[1];if(!id)return null;
        src="https://www.tiktok.com/player/v1/"+id;platform="TikTok";
      }else if(host==="instagram.com"){
        const code=u.pathname.match(/\/(?:reel|p|tv)\/([A-Za-z0-9_-]+)/)?.[1];if(!code)return null;
        const kind=u.pathname.match(/\/(reel|reels|p|tv)\//)?.[1]||"reel";src="https://www.instagram.com/"+kind+"/"+code+"/embed/";platform="Instagram";
      }else if(host==="facebook.com"||host==="fb.watch"){
        const valid=/\/(?:reel|videos?)/i.test(u.pathname)||/\/[A-Za-z0-9._-]+\/videos\//i.test(u.pathname)||/\/watch\/?$/i.test(u.pathname)&&/^\d+$/.test(u.searchParams.get("v")||"")||host==="fb.watch"&&/^\/[A-Za-z0-9_-]+\/?$/.test(u.pathname);
        if(!valid)return null;
        src="https://www.facebook.com/plugins/video.php?href="+encodeURIComponent(u.href)+"&show_text=false";platform="Facebook";
      }else if(host==="bandcamp.com"){
        if(!/\/EmbeddedPlayer\/(?:track|album)=\d+/i.test(u.pathname))return null;
        src=u.href;platform="Bandcamp";
      }else return null;
      return {src,platform};
    };
    const videoBlocks=videos.map(video=>{
      const embed=videoEmbed(video);if(!embed)return "";
      const automatic=video.status==="auto_discovered"&&video.verified_official===false;
      return '<section class="nf-artist-video" aria-label="Automatisch gefundenes Künstlervideo">'+
      '<span class="nf-activity-kicker">'+(automatic?"NACHTFRAGMENT · NEUES ARTIST VIDEO":"NACHTFRAGMENT · ARTIST VIDEO")+'</span>'+
      '<div class="nf-artist-video-frame'+(embed.platform==="Bandcamp"?" nf-bandcamp-frame":"")+'"><iframe src="'+esc(embed.src)+'" title="'+esc(video.title||("Offizielles Video von "+artist.name))+'" loading="lazy" referrerpolicy="strict-origin-when-cross-origin" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe></div>'+
      '<span class="nf-artist-video-title">'+esc(video.title||"Offizielle Veröffentlichung")+'</span>'+
      '<span class="nf-artist-video-date">'+esc(embed.platform)+(video.published_at?" · "+esc(dateLabel(video.published_at)):"")+'</span>'+
      '</section>';
    }).join("");
    if(!videoBlocks&&!events.length&&!news.length){mount.remove();return;}
    const eventRows=events.map(e=>{
      const place=[e.venue,e.city].filter(Boolean).map(esc).join(" · ");
      const kind=e.category==="festival"?"Festival":e.category==="clubnight"?"Clubnacht":"Konzert";
      return '<li class="nf-activity-event"><time datetime="'+esc(e.date)+'">'+esc(dateLabel(e.date))+'</time><div class="nf-activity-main"><a href="'+esc(e.url)+'" target="_blank" rel="noopener noreferrer">'+esc(e.title||artist.name)+'</a>'+(place?'<span class="nf-activity-place">'+place+'</span>':'')+'<span class="nf-activity-meta">'+kind+(e.source?' · Quelle: '+esc(e.source):'')+'</span></div></li>';
    }).join("");
    const newsRows=news.map(n=>{
      const meta=[n.category,n.publisher].filter(Boolean).map(esc).join(" · ");
      return '<li class="nf-activity-news"><time datetime="'+esc(n.date)+'">'+esc(dateLabel(n.date))+'</time><div class="nf-activity-main"><a href="'+esc(n.url)+'" target="_blank" rel="noopener noreferrer">'+esc(n.title)+'</a>'+(n.summary?'<span class="nf-activity-summary">'+esc(n.summary)+'</span>':'')+(meta?'<span class="nf-activity-meta">'+meta+'</span>':'')+'</div></li>';
    }).join("");
    mount.innerHTML='<section class="nf-artist-activity" aria-label="Aktuelle Künstleraktivität">'+
      videoBlocks+
      '<div class="nf-activity-heading"><span class="nf-activity-kicker">NACHTFRAGMENT · ARTIST NEWS</span><h2>Aktuelles</h2></div>'+
      (newsRows?'<div class="nf-activity-section"><h3>News & Veröffentlichungen</h3><ul class="nf-activity-list">'+newsRows+'</ul></div>':'')+
      (eventRows?'<div class="nf-activity-section"><h3>Konzerte & Termine</h3><ul class="nf-activity-list">'+eventRows+'</ul></div>':'')+
      '<p class="nf-activity-foot"><a href="https://niehustorsten-del.github.io/nachtfragment-events/concerts.html">Zum Konzertkalender ↗</a></p></section>';
    const heading=document.querySelector("main h1, .item-page h1, article h1, h1");
    if(heading){
      const anchor=heading.closest(".page-header")||heading;
      anchor.insertAdjacentElement("beforebegin",mount);
    }
  }).catch(err=>console.warn("[Nachtfragment Artist Activity]",err));
})();

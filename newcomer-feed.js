(function () {
  "use strict";
  var mount = document.getElementById("nf-newcomer-feed");
  if (!mount) return;
  var DATA_URL = "https://raw.githubusercontent.com/niehustorsten-del/nachtfragment-events/main/data/newcomers.json";
  var css = [
    "#nf-newcomer-feed{--bg:#090909;--panel:#121212;--text:#eee9e4;--muted:#aaa19a;--line:#302a27;--accent:#b69a83;color:var(--text);background:var(--bg);font-family:inherit;line-height:1.65;width:100%}",
    "#nf-newcomer-feed *{box-sizing:border-box}",
    "#nf-newcomer-feed .nff-wrap{max-width:1160px;margin:auto;padding:30px 18px 55px}",
    "#nf-newcomer-feed .nff-hero{padding:38px 30px;margin-bottom:35px;border:1px solid var(--line);background:linear-gradient(135deg,#1b1512,#0b0b0b 72%)}",
    "#nf-newcomer-feed .nff-kicker{color:var(--accent);font-size:11px;letter-spacing:3px;text-transform:uppercase;margin-bottom:12px}",
    "#nf-newcomer-feed h1{font-size:clamp(30px,5vw,47px);line-height:1.15;margin:0 0 18px;letter-spacing:1px;color:var(--text)}",
    "#nf-newcomer-feed .nff-intro{max-width:900px;color:#d0c8c1;font-size:16px;margin:0}",
    "#nf-newcomer-feed .nff-meta{display:flex;flex-wrap:wrap;gap:9px;margin-top:22px}",
    "#nf-newcomer-feed .nff-meta span{border:1px solid #514238;color:#d2bba8;padding:5px 10px;font-size:11px;letter-spacing:1px;text-transform:uppercase}",
    "#nf-newcomer-feed .nff-year{margin:38px 0 15px;padding-bottom:9px;border-bottom:1px solid var(--line);display:flex;align-items:baseline;gap:14px}",
    "#nf-newcomer-feed .nff-year strong{color:var(--accent);font-size:27px;letter-spacing:2px}",
    "#nf-newcomer-feed .nff-year span{color:var(--muted);font-size:11px;letter-spacing:2px;text-transform:uppercase}",
    "#nf-newcomer-feed .nff-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px}",
    "#nf-newcomer-feed .nff-card{background:var(--panel);border:1px solid var(--line);padding:19px 21px;min-width:0;transition:background .2s,border-color .2s}",
    "#nf-newcomer-feed .nff-card:hover{background:#191614;border-color:#766252}",
    "#nf-newcomer-feed .nff-country{color:var(--muted);font-size:11px;letter-spacing:1.4px;text-transform:uppercase;margin-bottom:5px}",
    "#nf-newcomer-feed .nff-card h3{font-size:19px;line-height:1.3;margin:0 0 5px;color:var(--text)}",
    "#nf-newcomer-feed .nff-genre{color:var(--accent);font-size:11px;letter-spacing:1px;text-transform:uppercase;margin-bottom:10px}",
    "#nf-newcomer-feed .nff-card p{color:#c4bcb5;font-size:13px;margin:0 0 13px}",
    "#nf-newcomer-feed .nff-links{display:flex;flex-wrap:wrap;gap:7px;margin-top:12px}",
    "#nf-newcomer-feed .nff-links a{display:inline-flex;align-items:center;color:#e4d3c4;text-decoration:none;font-size:11px;line-height:1.35;border:1px solid #514238;border-radius:2px;padding:5px 8px;background:#171311}",
    "#nf-newcomer-feed .nff-links a:hover{color:#fff;border-color:#b69a83;background:#211b17}",
    "#nf-newcomer-feed .nff-footer{margin-top:42px;padding:21px 23px;border:1px solid var(--line);background:#101010;color:var(--muted);font-size:13px}",
    "#nf-newcomer-feed .nff-footer strong{color:var(--accent)}",
    "#nf-newcomer-feed .nff-error{padding:18px;border:1px solid #76534a;color:#e3c2b7;background:#1a100e}",
    "@media(max-width:680px){#nf-newcomer-feed .nff-wrap{padding:20px 12px 40px}#nf-newcomer-feed .nff-hero{padding:26px 19px}#nf-newcomer-feed .nff-grid{grid-template-columns:1fr}#nf-newcomer-feed .nff-card{padding:17px}}"
  ].join("\n");
  var style = document.createElement("style");
  style.textContent = css;
  document.head.appendChild(style);

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function safeUrl(value) {
    try { var u = new URL(value); return u.protocol === "https:" ? u.href : ""; }
    catch (e) { return ""; }
  }
  function linkLabel(url) {
    try {
      var u = new URL(url);
      var host = u.hostname.replace(/^www\./, "").toLowerCase();
      var path = u.pathname.replace(/\/$/, "");
      var last = path.split("/").filter(Boolean).pop() || "";
      if (host.indexOf("youtube.com") >= 0 || host.indexOf("youtu.be") >= 0) {
        if (u.searchParams.has("list") && path.indexOf("/watch") >= 0) return "YouTube · Video + Playlist";
        if (path === "/playlist" || u.searchParams.has("list")) return "YouTube · Playlist";
        if (path === "/watch" || host === "youtu.be") return "YouTube · Video";
        if (path.indexOf("/@") === 0) return "YouTube · " + path.slice(1);
        if (path.indexOf("/channel/") === 0 || path.indexOf("/c/") === 0 || path.indexOf("/user/") === 0) return "YouTube · " + last;
        return "YouTube-Kanal";
      }
      if (host.indexOf("instagram.com") >= 0) return "Instagram · @" + last.replace(/^@/, "");
      if (host.indexOf("threads.net") >= 0 || host.indexOf("threads.com") >= 0) return "Threads · @" + last.replace(/^@/, "");
      if (host.indexOf("facebook.com") >= 0) return last === "profile.php" ? "Facebook · Profil" : "Facebook · " + last;
      if (host.indexOf("bandcamp.com") >= 0) return "Bandcamp · " + host.split(".")[0];
      if (host.indexOf("soundcloud.com") >= 0) return "SoundCloud · " + last;
      if (host.indexOf("spotify.com") >= 0) return "Spotify";
      if (host.indexOf("tiktok.com") >= 0) return "TikTok · @" + last.replace(/^@/, "");
      if (host === "x.com" || host.indexOf("twitter.com") >= 0) return "X · @" + last.replace(/^@/, "");
      if (host.indexOf("deutsche-alternative-charts.de") >= 0) return "Deutsche Alternative Charts";
      if (host.indexOf("gewc.de") >= 0) return "GEWC Charts";
      if (host.indexOf("klangwald-charts.de") >= 0) return "Klangwald Charts";
      return host.replace(/^www\./, "");
    } catch (e) { return "Externer Link"; }
  }
  function externalLink(label, url) {
    var href = safeUrl(url);
    return href ? '<a href="' + esc(href) + '" target="_blank" rel="noopener noreferrer">' + esc(label) + ' ↗</a>' : "";
  }
  function render(data) {
    var items = Array.isArray(data.items) ? data.items : [];
    var years = {};
    items.forEach(function (item) {
      var y = Number(item.year);
      if (y >= 2016 && y <= 2026) (years[y] = years[y] || []).push(item);
    });
    var total = items.length;
    var profileCount = items.filter(function (x) { return safeUrl(x.nachtfragment_url); }).length;
    var out = '<div class="nff-wrap"><header class="nff-hero">' +
      '<div class="nff-kicker">Nachtfragment · Dark Music Archive</div>' +
      '<h1>Newcomer 2016–2026</h1>' +
      '<p class="nff-intro">Neue Namen, neue Klänge, neue dunkle Räume. Dieses Verzeichnis verbindet internationale Underground-Projekte mit den Künstlerporträts von Nachtfragment. Zwischen Darkwave, Post-Punk, Coldwave, Gothic, EBM, Industrial und experimenteller Elektronik entstehen Sounds jenseits vertrauter Genregrenzen.</p>' +
      '<div class="nff-meta"><span>' + total + ' Acts</span><span>2016–2026</span><span>' + profileCount + ' Nachtfragment-Porträts</span><span>DIY · Independent · Underground</span></div></header>';

    Object.keys(years).sort().forEach(function (year) {
      out += '<section><div class="nff-year"><strong>' + esc(year) + '</strong><span>Projektgründungen</span></div><div class="nff-grid">';
      years[year].sort(function (a,b) { return String(a.name).localeCompare(String(b.name)); }).forEach(function (item) {
        var genres = Array.isArray(item.genres) ? item.genres.join(" · ") : "";
        var links = "";
        if (safeUrl(item.nachtfragment_url)) {
          links += '<a href="' + esc(safeUrl(item.nachtfragment_url)) + '" target="_self">Nachtfragment-Porträt ↗</a>';
        }
        (Array.isArray(item.external_urls) ? item.external_urls : []).forEach(function (url) {
          links += externalLink(linkLabel(url), url);
        });
        if (!links && safeUrl(item.source_url) && item.source_url !== item.nachtfragment_url) {
          links += externalLink("Quelle", item.source_url);
        }
        out += '<article class="nff-card">' +
          (item.country ? '<div class="nff-country">' + esc(item.country) + '</div>' : '') +
          '<h3>' + esc(item.name) + '</h3>' +
          (genres ? '<div class="nff-genre">' + esc(genres) + '</div>' : '') +
          (item.description ? '<p>' + esc(item.description) + '</p>' : '') +
          (links ? '<div class="nff-links">' + links + '</div>' : '') + '</article>';
      });
      out += '</div></section>';
    });
    out += '<footer class="nff-footer"><strong>Nachtfragment – Willkommen in der Dunkelheit der neuen Klänge.</strong><br>Das Verzeichnis wird automatisch mit passenden Nachtfragment-Künstlerporträts synchronisiert. Neue Einträge werden nur übernommen, wenn der Projektbeginn auf einer veröffentlichten Künstlerseite ausdrücklich mit einem Jahr zwischen 2016 und 2026 belegt ist.</footer></div>';
    mount.innerHTML = out;
  }

  mount.innerHTML = '<div class="nff-wrap">Newcomer-Verzeichnis wird geladen …</div>';
  var DATA_URLS = [
    "https://niehustorsten-del.github.io/nachtfragment-events/data/newcomers.json",
    "https://cdn.jsdelivr.net/gh/niehustorsten-del/nachtfragment-events@main/data/newcomers.json",
    DATA_URL
  ];
  function loadData(index) {
    if (index >= DATA_URLS.length) {
      mount.innerHTML = '<div class="nff-wrap"><div class="nff-error">Das Newcomer-Verzeichnis konnte gerade nicht geladen werden. Bitte später erneut versuchen.</div></div>';
      return;
    }
    fetch(DATA_URLS[index] + "?v=" + Date.now(), {cache:"no-store"})
      .then(function (response) {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then(function (data) {
        if (!data || !Array.isArray(data.items)) throw new Error("Ungültiges Datenformat");
        render(data);
      })
      .catch(function () { loadData(index + 1); });
  }
  loadData(0);
})();
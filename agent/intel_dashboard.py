"""INTEL DASHBOARD - one-page web UI for the competitive intelligence reports.

Reads the CSV/markdown reports produced by `discover` from research/ and shows:
  - Briefing: plain-English "what to make now" summary
  - topic hype radar with opportunity scores + who makes each topic
  - top videos with thumbnails (presets + sortable)
  - competitor channel ranking with topic coverage
  - emergent topics (bigrams + tags)
  - the growth-strategy insights report
Plus a "Run new scan" button that executes discover in the background.

Run:  python main.py intel   ->  http://127.0.0.1:5001
"""
import csv
import logging
import re
import threading
from datetime import datetime

from flask import Flask, jsonify, request

import config

log = logging.getLogger("intel-dashboard")

RESEARCH_DIR = config.BASE_DIR / "research"
app = Flask(__name__)

# background scan state
_scan = {"running": False, "started": None, "error": None, "last_stamp": None}


# ---------------------------------------------------------------------------
# data loading
# ---------------------------------------------------------------------------
_FILE_RE = re.compile(r"^(channels|videos|hype_topics|topics|insights)_(\d{8}_\d{4})\.(csv|md)$")


def _list_scans():
    """Return sorted stamps (newest first) that have at least a videos csv."""
    stamps = set()
    for p in RESEARCH_DIR.glob("*"):
        m = _FILE_RE.match(p.name)
        if m and m.group(1) == "videos":
            stamps.add(m.group(2))
    return sorted(stamps, reverse=True)


def _read_csv(kind, stamp):
    path = RESEARCH_DIR / f"{kind}_{stamp}.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    # convert numerics so the frontend can sort properly
    for r in rows:
        for k, v in r.items():
            if v is None:
                continue
            s = v.strip()
            if re.fullmatch(r"-?\d+", s):
                r[k] = int(s)
            elif re.fullmatch(r"-?\d+\.\d+", s):
                r[k] = float(s)
    return rows


def _read_insights(stamp):
    path = RESEARCH_DIR / f"insights_{stamp}.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


def _stamp_label(stamp):
    try:
        return datetime.strptime(stamp, "%Y%m%d_%H%M").strftime("%d %b %Y, %H:%M")
    except ValueError:
        return stamp


def _tag_video_topics(videos):
    """Attach topics to each video and build topic -> channels map so the UI
    can answer 'who makes this topic'. Prefers the topics persisted by the
    scan (which matched descriptions too); rematches only for old scans."""
    from agent.discover import _entity_patterns, _match_entities
    compiled = _entity_patterns()
    topic_channels = {}
    for r in videos:
        stored = r.get("topics")
        if isinstance(stored, str):
            topics = [t for t in stored.split("; ") if t]
        else:  # pre-upgrade scan without a topics column
            blob = f"{r.get('title', '')} {r.get('tags', '')}".lower()
            topics = _match_entities(compiled, blob)
        r["topics"] = topics
        for t in topics:
            agg = topic_channels.setdefault(t, {})
            ch = agg.setdefault(r.get("channel", ""), {
                "channel": r.get("channel", ""),
                "channel_url": r.get("channel_url", ""),
                "videos": 0, "views_per_day": 0,
            })
            ch["videos"] += 1
            ch["views_per_day"] += r.get("views_per_day", 0) or 0
    # keep top 8 channels per topic, by velocity
    return {
        t: sorted(chans.values(), key=lambda c: -c["views_per_day"])[:8]
        for t, chans in topic_channels.items()
    }


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@app.route("/api/scans")
def api_scans():
    return jsonify([{"stamp": s, "label": _stamp_label(s)} for s in _list_scans()])


@app.route("/api/data/<stamp>")
def api_data(stamp):
    if not re.fullmatch(r"\d{8}_\d{4}", stamp):
        return jsonify({"error": "bad stamp"}), 400
    videos = _read_csv("videos", stamp)
    channels = _read_csv("channels", stamp)
    hype = _read_csv("hype_topics", stamp)
    emergent = _read_csv("topics", stamp)
    topic_channels = _tag_video_topics(videos)

    # previous scan (for trend arrows): topic -> views/day back then.
    # Only compare against a scan from a different day - same-day rescans
    # show meaningless deltas.
    prev_hype, prev_label = {}, ""
    for s in _list_scans():
        if s < stamp and s[:8] != stamp[:8]:
            prev_hype = {r["topic"]: r.get("total_views_per_day", 0)
                         for r in _read_csv("hype_topics", s)}
            prev_label = _stamp_label(s)
            break

    return jsonify({
        "stamp": stamp,
        "label": _stamp_label(stamp),
        "videos": videos,
        "channels": channels,
        "hype": hype,
        "emergent": emergent,
        "topic_channels": topic_channels,
        "prev_hype": prev_hype,
        "prev_label": prev_label,
        "insights_md": _read_insights(stamp),
    })


@app.route("/api/run", methods=["POST"])
def api_run():
    if _scan["running"]:
        return jsonify({"ok": False, "error": "A scan is already running."}), 409
    months = request.json.get("months", config.INTEL_MONTHS) if request.is_json else config.INTEL_MONTHS
    try:
        months = max(1, min(24, int(months)))
    except (TypeError, ValueError):
        months = config.INTEL_MONTHS

    def worker():
        from agent.discover import run_discover
        try:
            run_discover(["--months", str(months)])
            scans = _list_scans()
            _scan["last_stamp"] = scans[0] if scans else None
        except Exception as e:  # surface API/quota errors in the UI
            log.exception("scan failed")
            _scan["error"] = str(e)
        finally:
            _scan["running"] = False

    _scan.update(running=True, error=None,
                 started=datetime.now().strftime("%H:%M:%S"))
    threading.Thread(target=worker, daemon=True).start()
    return jsonify({"ok": True, "months": months})


@app.route("/api/status")
def api_status():
    return jsonify(_scan)


@app.route("/")
def home():
    # served raw (not via Jinja) - the page is full of JS braces
    return PAGE


# ---------------------------------------------------------------------------
# single-page UI
# ---------------------------------------------------------------------------
PAGE = r"""
<!doctype html><html><head><meta charset="utf-8">
<title>Invincible Intel</title>
<script src="https://cdn.jsdelivr.net/npm/marked/marked.min.js"></script>
<style>
 :root{--bg:#0f1220;--panel:#1a1f35;--panel2:#232946;--line:#2a3050;
       --txt:#e8e8f0;--dim:#8a92b8;--acc:#7c9cff;--bar:#5b82f7;
       --hot:#ff6b6b;--warm:#ffb84d;--ok:#5ad18a;--cold:#6b7280}
 *{box-sizing:border-box} a{color:var(--acc);text-decoration:none}
 body{font-family:Segoe UI,Arial;margin:0;background:var(--bg);color:var(--txt)}
 header{display:flex;align-items:center;gap:1rem;flex-wrap:wrap;
        padding:1rem 2rem;background:var(--panel);border-bottom:1px solid var(--line);
        position:sticky;top:0;z-index:10}
 header h1{font-size:1.15rem;margin:0;color:var(--acc)}
 select,input[type=number]{background:var(--panel2);color:var(--txt);
   border:1px solid var(--line);border-radius:8px;padding:.4rem .6rem}
 button{background:var(--acc);color:#0f1220;font-weight:600;border:0;
   border-radius:8px;padding:.45rem 1rem;cursor:pointer}
 button:disabled{opacity:.5;cursor:wait}
 .spin{display:none;color:var(--warm);font-size:.85rem}
 main{padding:1.2rem 2rem;max-width:1500px;margin:0 auto}
 .cards{display:flex;gap:.8rem;flex-wrap:wrap;margin-bottom:1rem}
 .card{background:var(--panel);padding:.8rem 1.4rem;border-radius:12px;min-width:130px}
 .card b{font-size:1.5rem;display:block;color:var(--acc)}
 .card span{font-size:.75rem;color:var(--dim)}
 nav.tabs{display:flex;gap:.4rem;margin:.8rem 0;flex-wrap:wrap}
 nav.tabs button{background:var(--panel);color:var(--dim);font-weight:500}
 nav.tabs button.active{background:var(--acc);color:#0f1220;font-weight:700}
 section{display:none} section.active{display:block}
 table{border-collapse:collapse;width:100%;background:var(--panel);
       border-radius:12px;overflow:hidden;font-size:.88rem}
 th,td{padding:.5rem .7rem;text-align:left;border-bottom:1px solid var(--line);vertical-align:middle}
 th{background:var(--panel2);color:#9db4ff;cursor:pointer;user-select:none;white-space:nowrap}
 th.sorted::after{content:" ▼"} tr:hover{background:var(--panel2)}
 th[title]{text-decoration:underline dotted var(--dim);text-underline-offset:3px}
 td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
 .badge{padding:.15rem .55rem;border-radius:999px;font-size:.72rem;font-weight:700;white-space:nowrap}
 .b-hot{background:#4a1d1d;color:var(--hot)} .b-warm{background:#4a3a1d;color:var(--warm)}
 .b-ok{background:#1d3a28;color:var(--ok)}  .b-cold{background:#252a36;color:var(--cold)}
 img.thumb{width:104px;height:58px;object-fit:cover;border-radius:6px;display:block}
 .controls{display:flex;gap:.6rem;align-items:center;margin:.6rem 0;flex-wrap:wrap}
 .controls input[type=text]{background:var(--panel2);color:var(--txt);border:1px solid var(--line);
   border-radius:8px;padding:.4rem .7rem;width:260px}
 .presets button{background:var(--panel);color:var(--dim);font-weight:500;font-size:.85rem}
 .presets button.active{background:var(--bar);color:#fff;font-weight:600}
 .hint{color:var(--dim);font-size:.8rem;margin:.4rem 0}
 #insights{background:var(--panel);border-radius:12px;padding:1rem 2rem;line-height:1.55}
 #insights table{font-size:.85rem} #insights h1,#insights h2{color:var(--acc)}
 #insights code{background:var(--panel2);padding:.1rem .35rem;border-radius:5px}
 .two{display:grid;grid-template-columns:1fr 1fr;gap:1rem}
 @media(max-width:900px){.two{grid-template-columns:1fr}}
 .err{color:var(--hot);font-size:.85rem}
 /* bar meters: thin, baseline-left, rounded data end */
 .meter{display:inline-block;width:110px;height:8px;background:var(--panel2);
        border-radius:4px;vertical-align:middle;margin-right:.5rem;overflow:hidden}
 .meter i{display:block;height:100%;background:var(--bar);border-radius:0 4px 4px 0;min-width:2px}
 tr.clickable{cursor:pointer}
 tr.detail>td{background:#141830;padding:.7rem 1.1rem}
 .chip{display:inline-block;background:var(--panel2);border-radius:999px;
       padding:.1rem .55rem;font-size:.7rem;color:var(--dim);margin:.12rem .18rem 0 0}
 .panel{background:var(--panel);border-radius:12px;padding:1rem 1.4rem;margin-bottom:1rem}
 .panel h3{margin:.2rem 0 .8rem;color:var(--acc);font-size:1rem}
 .panel .sub{color:var(--dim);font-size:.8rem;margin:-.5rem 0 .8rem}
 .opp{display:flex;gap:1rem;align-items:center;padding:.55rem 0;border-bottom:1px solid var(--line);flex-wrap:wrap}
 .opp:last-child{border-bottom:0}
 .opp .t{min-width:190px;font-weight:600}
 .opp .why{color:var(--dim);font-size:.82rem;flex:1;min-width:260px}
 .grid5{display:grid;grid-template-columns:repeat(auto-fill,minmax(185px,1fr));gap:.8rem}
 .vcard{background:var(--panel2);border-radius:10px;overflow:hidden}
 .vcard img{width:100%;height:102px;object-fit:cover;display:block}
 .vcard .p{padding:.5rem .6rem;font-size:.78rem;line-height:1.35}
 .vcard .p .m{color:var(--dim);font-size:.72rem}
 .tr-up{color:var(--ok);font-weight:700;font-size:.78rem;white-space:nowrap}
 .tr-down{color:var(--hot);font-weight:700;font-size:.78rem;white-space:nowrap}
 .tr-new{color:var(--dim);font-size:.75rem;white-space:nowrap}
 .dvel{color:var(--ok);font-weight:700;cursor:help}
</style></head><body>

<header>
 <h1>🛡️ Invincible Intel</h1>
 <label>Scan: <select id="scanSel"></select></label>
 <label>Window: <input id="months" type="number" min="1" max="24" value="6" style="width:4.2rem"> months</label>
 <button id="runBtn" onclick="runScan()">▶ Run new scan</button>
 <span class="spin" id="spin">⏳ scanning YouTube… this takes ~1-2 min</span>
 <span class="err" id="err"></span>
</header>

<main>
 <div class="cards" id="cards"></div>

 <nav class="tabs" id="tabs">
  <button data-t="briefing" class="active">📋 Briefing</button>
  <button data-t="hype">🔥 Hype radar</button>
  <button data-t="videos">🎬 Top videos</button>
  <button data-t="channels">📺 Channels</button>
  <button data-t="insightsTab">💡 Growth tips</button>
  <button data-t="emergent">🌱 Emergent topics</button>
 </nav>

 <section id="briefing" class="active"></section>

 <section id="hype">
  <div class="hint">Every Invincible topic, scored. <b>Opportunity</b> = views/day ÷ number of
   videos — a high number means lots of demand shared between few videos.
   <b style="color:var(--hot)">Click a row</b> to see exactly which channels make that topic.</div>
  <div id="hypeTable"></div>
 </section>

 <section id="videos">
  <div class="controls presets" id="vidPresets"></div>
  <div class="controls">
   <input type="text" id="vidSearch" placeholder="Filter title / channel…" oninput="renderVideos()">
   <label><input type="checkbox" id="shortsOnly" onchange="renderVideos()"> Shorts only</label>
   <label><input type="checkbox" id="longOnly" onchange="renderVideos()"> Long-form only</label>
   <span class="hint">Click column headers to sort. Showing top 100 of current filter.</span>
  </div>
  <div id="vidTable"></div>
 </section>

 <section id="channels">
  <div class="controls">
   <label><input type="checkbox" id="dedicated" checked onchange="renderChannels()">
     Dedicated competitors only (2+ videos in sample)</label>
   <span class="hint">Score = median views/day of recent uploads × upload activity.
     "deep" = channel's own recent uploads were scanned, not just our sample.</span>
  </div>
  <div id="chTable"></div>
 </section>

 <section id="insightsTab"><div id="insights"></div></section>

 <section id="emergent">
  <div class="hint">Title bigrams + tags the entity dictionary doesn't track yet —
    early signals of new trends and formats.</div>
  <div class="two"><div id="bigrams"></div><div id="tags"></div></div>
 </section>
</main>

<script>
let DATA=null, vidSort={key:'views',dir:-1}, chSort={key:'channel_score',dir:-1};
let openTopics=new Set(), vidPreset='viewed';

const fmt = n => typeof n==='number' ? Math.round(n).toLocaleString() : (n??'');
const esc = s => String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const meter=(v,max)=>`<span class="meter"><i style="width:${max?Math.max(2,Math.round(v/max*100)):0}%"></i></span>`;

function trend(topic, cur){
  if(!DATA.prev_label) return '';
  const prev=DATA.prev_hype[topic];
  if(prev==null || !prev) return `<span class="tr-new" title="not in previous scan">new</span>`;
  const d=Math.round((cur-prev)/prev*100);
  if(Math.abs(d)<10) return `<span class="tr-new" title="vs ${esc(DATA.prev_label)}">≈</span>`;
  return d>0 ? `<span class="tr-up" title="vs ${esc(DATA.prev_label)}">▲ ${d}%</span>`
             : `<span class="tr-down" title="vs ${esc(DATA.prev_label)}">▼ ${Math.abs(d)}%</span>`;
}

function badge(status){
  const s=String(status||'');
  const cls = s.startsWith('MICRO')?'b-hot' : s.startsWith('HEAT')?'b-warm'
            : s.startsWith('STEADY')?'b-ok' : 'b-cold';
  return `<span class="badge ${cls}">${esc(s.split(' (')[0])}</span>`;
}

function table(el, rows, cols, sortState, onSort){
  if(!rows.length){el.innerHTML='<p class="hint">No data in this scan.</p>';return;}
  let h='<table><tr>'+cols.map(c=>
    `<th class="${c.num?'num ':''}${sortState&&sortState.key===c.key?'sorted':''}"
        ${c.tip?`title="${esc(c.tip)}"`:''} onclick="${onSort}('${c.key}')">${c.label}</th>`).join('')+'</tr>';
  for(const r of rows){
    h+='<tr>'+cols.map(c=>`<td class="${c.num?'num':''}">${c.render?c.render(r):esc(r[c.key])}</td>`).join('')+'</tr>';
  }
  el.innerHTML=h+'</table>';
}

function sortRows(rows,s){
  return [...rows].sort((a,b)=>{
    const x=a[s.key]??0, y=b[s.key]??0;
    return (typeof x==='number'&&typeof y==='number' ? x-y
            : String(x).localeCompare(String(y))) * s.dir;
  });
}

// ---- derived data --------------------------------------------------------
function winners(){
  const ranked=[...DATA.videos].sort((a,b)=>(b.views_per_day||0)-(a.views_per_day||0));
  return ranked.slice(0, Math.max(3, Math.floor(ranked.length/4)));
}
function opportunities(){
  return DATA.hype.filter(h=>(h.videos||0)>0)
    .map(h=>({...h, demand:(h.total_views_per_day||0)/h.videos}))
    .map(h=>({...h, oscore:h.demand*(String(h.status).startsWith('MICRO')?2
                                     :String(h.status).startsWith('HEAT')?1.3:1)}))
    .sort((a,b)=>b.oscore-a.oscore);
}
function channelTopicsMap(){
  const m={};
  for(const r of DATA.videos)
    for(const t of (r.topics||[]))
      (m[r.channel]=m[r.channel]||{})[t]=(m[r.channel][t]||0)+1;
  return m;
}

// ---- renderers -----------------------------------------------------------
function renderCards(){
  const v=DATA.videos, hot=DATA.hype.filter(h=>String(h.status).startsWith('MICRO'));
  const vel=v.reduce((s,r)=>s+(r.views_per_day||0),0);
  const views=v.reduce((s,r)=>s+(r.views||0),0);
  const meas=v.filter(r=>r.velocity_type==='measured').length;
  document.getElementById('cards').innerHTML = [
    [DATA.label,'Scan time'],
    [fmt(v.length),'Videos analysed'],
    [fmt(DATA.channels.length),'Channels found'],
    [fmt(views),'Total views in sample'],
    [fmt(vel)+'/day','Combined velocity'],
    [meas?`${Math.round(meas/v.length*100)}%`:'—','Δ measured velocity (seen in a prior scan)'],
    [hot.length? hot.map(h=>esc(h.topic)).slice(0,3).join(', ') : '—','Micro-hype topics'],
  ].map(([b,l])=>`<div class="card"><b>${b}</b><span>${l}</span></div>`).join('');
}

function renderBriefing(){
  const el=document.getElementById('briefing');
  const win=winners(), all=DATA.videos;
  const pct=(arr,f)=>arr.length?Math.round(arr.filter(f).length/arr.length*100):0;
  const shorts=pct(win,r=>r.is_short==='yes');
  const hash=pct(win,r=>String(r.title).includes('#'));
  const words=Math.round(win.reduce((s,r)=>s+String(r.title).split(/\s+/).length,0)/(win.length||1));
  const medEng=win.length?[...win].map(r=>r['engagement_%']||0).sort((a,b)=>a-b)[Math.floor(win.length/2)]:0;

  // 1. what to make now
  const opps=opportunities().slice(0,5);
  const maxD=Math.max(...opps.map(o=>o.demand),1);
  const oppHtml=opps.map(o=>{
    const who=(DATA.topic_channels[o.topic]||[]).slice(0,3);
    return `<div class="opp">
      <span class="t">${esc(o.topic)}</span>
      ${badge(o.status)} ${trend(o.topic,o.total_views_per_day)}
      <span>${meter(o.demand,maxD)}<b>${fmt(o.demand)}</b> <span class="hint" style="display:inline">views/day per video</span></span>
      <span class="why">${fmt(o.total_views_per_day)} views/day split across only
        ${o.videos} video${o.videos>1?'s':''}${o['fresh_velocity_share_%']!=null?` · ${o['fresh_velocity_share_%']}% of momentum is <30d old`:''}.
        Made by: ${who.map(c=>`<a href="${esc(c.channel_url)}" target="_blank">${esc(c.channel)}</a>`).join(', ')||'—'}</span>
    </div>`;}).join('');

  // 2. fastest rising fresh videos
  const rising=[...all].filter(r=>(r.age_days??99)<=35)
    .sort((a,b)=>(b.views_per_day||0)-(a.views_per_day||0)).slice(0,5);
  const risingHtml=rising.map(r=>`
    <div class="vcard"><a href="${esc(r.video_url)}" target="_blank">
      <img loading="lazy" src="${esc(r.thumbnail_url)}"></a>
      <div class="p"><a href="${esc(r.video_url)}" target="_blank">${esc(String(r.title).slice(0,64))}</a>
      <div class="m">${fmt(r.views_per_day)}/day · ${r.age_days}d old · ${esc(r.channel)}</div></div>
    </div>`).join('');

  // 3. channels to study
  const ctm=channelTopicsMap();
  const study=[...DATA.channels].filter(c=>(c.videos_in_sample||0)>=2)
    .sort((a,b)=>(b.channel_score||0)-(a.channel_score||0)).slice(0,4);
  const studyHtml=study.map(c=>{
    const tops=Object.entries(ctm[c.channel]||{}).sort((a,b)=>b[1]-a[1]).slice(0,4);
    return `<div class="opp">
      <span class="t"><a href="${esc(c.channel_url)}" target="_blank">${esc(c.channel)}</a></span>
      <span>${fmt(c.views_per_day_median)}/day median</span>
      <span>${c.uploads_last_30d} upload${c.uploads_last_30d===1?'':'s'} in 30d</span>
      <span class="why">covers: ${tops.map(([t])=>`<span class="chip">${esc(t)}</span>`).join('')||'—'}</span>
    </div>`;}).join('');

  el.innerHTML=`
   <div class="panel">
    <h3>🎯 What to make now</h3>
    <div class="sub">Topics ranked by opportunity — audience demand (views/day) divided by
      how many videos serve it. High bar + few videos = make this before everyone else does.</div>
    ${oppHtml||'<p class="hint">No data.</p>'}
   </div>
   <div class="panel">
    <h3>📦 The winning formula in this niche right now</h3>
    <div class="cards" style="margin:0">
     <div class="card"><b>${shorts}%</b><span>of winners are Shorts ≤60s</span></div>
     <div class="card"><b>~${words} words</b><span>winning title length</span></div>
     <div class="card"><b>${hash}%</b><span>of winners use #hashtags in title</span></div>
     <div class="card"><b>${medEng}%</b><span>median winner engagement</span></div>
    </div>
    <div class="hint">"Winners" = top quarter of scanned videos by views/day.
      Full pattern analysis is in the 💡 Growth tips tab.</div>
   </div>
   <div class="panel">
    <h3>🚀 Blowing up right now (&lt;35 days old)</h3>
    <div class="grid5">${risingHtml||'<p class="hint">Nothing fresh in this scan.</p>'}</div>
   </div>
   <div class="panel">
    <h3>🔭 Competitors to study</h3>
    <div class="sub">Dedicated channels (2+ niche videos) with the highest recent view velocity.</div>
    ${studyHtml||'<p class="hint">No dedicated competitors found.</p>'}
   </div>`;
}

function toggleTopic(i){openTopics.has(i)?openTopics.delete(i):openTopics.add(i);renderHype();}
function renderHype(){
  const el=document.getElementById('hypeTable');
  const rows=opportunities();   // already sorted by opportunity
  if(!rows.length){el.innerHTML='<p class="hint">No data in this scan.</p>';return;}
  const maxV=Math.max(...rows.map(r=>r.total_views_per_day||0),1);
  const maxD=Math.max(...rows.map(r=>r.demand||0),1);
  let h=`<table><tr>
    <th>Topic</th><th title="MICRO-HYPE: spiking on fresh videos. HEATING UP: big topic with fresh momentum. STEADY: evergreen. COOLING: nothing fresh.">Status</th>
    <th title="Change in this topic's views/day vs the previous scan day">Trend</th>
    <th title="Sample size confidence: high = 15+ videos, medium = 5+, low = under 5 (too small for MICRO-HYPE)">Conf</th>
    <th class="num" title="Number of videos found on this topic">Videos</th>
    <th class="num" title="Share of this topic's views/day coming from videos under 30 days old">Fresh %</th>
    <th title="Combined views/day of every video on this topic — total audience demand">Demand (views/day)</th>
    <th title="Views/day divided by video count. High = big audience, few videos serving it = your opportunity">Opportunity</th>
    <th class="num" title="Average (likes+comments)/views across the topic's videos">Eng %</th></tr>`;
  rows.forEach((r,i)=>{
    h+=`<tr class="clickable" onclick="toggleTopic(${i})">
      <td>${openTopics.has(i)?'▾':'▸'} <b>${esc(r.topic)}</b>${r.kind==='format'?' <span class="chip">format</span>':''}</td>
      <td>${badge(r.status)}</td>
      <td>${trend(r.topic,r.total_views_per_day)}</td>
      <td>${esc(r.confidence||'')}</td>
      <td class="num">${r.videos}</td>
      <td class="num">${r['fresh_velocity_share_%']!=null?r['fresh_velocity_share_%']+'%':''}</td>
      <td>${meter(r.total_views_per_day,maxV)}${fmt(r.total_views_per_day)}</td>
      <td>${meter(r.demand,maxD)}<b>${fmt(r.demand)}</b></td>
      <td class="num">${r['avg_engagement_%']??''}</td></tr>`;
    if(openTopics.has(i)){
      const chans=DATA.topic_channels[r.topic]||[];
      h+=`<tr class="detail"><td colspan="9">
        <b style="color:var(--acc)">Who makes "${esc(r.topic)}" content:</b>
        ${chans.length?chans.map(c=>
          `<span class="chip" style="font-size:.78rem">
            <a href="${esc(c.channel_url)}" target="_blank">${esc(c.channel)}</a>
            · ${c.videos} vid${c.videos>1?'s':''} · ${fmt(c.views_per_day)}/day</span>`).join(' ')
        :'<span class="hint">no channel data</span>'}
        <div class="hint">Top video: ${esc(r.top_video||'')}</div></td></tr>`;
    }
  });
  el.innerHTML=h+'</table>';
}

const PRESETS={
  viewed:{label:'👑 Most viewed', sort:{key:'views',dir:-1}},
  rising:{label:'🔥 Rising now', sort:{key:'views_per_day',dir:-1}, maxAge:35},
  fresh:{label:'🆕 This week', sort:{key:'views_per_day',dir:-1}, maxAge:7},
  eng:{label:'💬 Best engagement', sort:{key:'engagement_%',dir:-1}, minViews:100000},
};
function setPreset(p){vidPreset=p;vidSort={...PRESETS[p].sort};renderVideos();}
function sortVid(k){vidPreset=null;vidSort=vidSort.key===k?{key:k,dir:-vidSort.dir}:{key:k,dir:-1};renderVideos();}
function renderVideos(){
  document.getElementById('vidPresets').innerHTML=Object.entries(PRESETS).map(([k,p])=>
    `<button class="${vidPreset===k?'active':''}" onclick="setPreset('${k}')">${p.label}</button>`).join('');
  const q=document.getElementById('vidSearch').value.toLowerCase();
  const so=document.getElementById('shortsOnly').checked;
  const lo=document.getElementById('longOnly').checked;
  const pre=vidPreset?PRESETS[vidPreset]:null;
  let rows=DATA.videos.filter(r=>
    (!q || (r.title+' '+r.channel).toLowerCase().includes(q))
    && (!so || r.is_short==='yes') && (!lo || r.is_short==='no')
    && (!pre?.maxAge || (r.age_days??99)<=pre.maxAge)
    && (!pre?.minViews || (r.views||0)>=pre.minViews));
  rows=sortRows(rows,vidSort).slice(0,100);
  table(document.getElementById('vidTable'), rows, [
    {key:'thumbnail_url',label:'',render:r=>r.thumbnail_url?
      `<a href="${esc(r.video_url)}" target="_blank"><img class="thumb" loading="lazy" src="${esc(r.thumbnail_url)}"></a>`:''},
    {key:'title',label:'Title',render:r=>
      `<a href="${esc(r.video_url)}" target="_blank">${esc(r.title)}</a>
       <div class="hint">${esc(r.channel)} · ${esc(r.published)}
       ${(r.topics||[]).slice(0,3).map(t=>`<span class="chip">${esc(t)}</span>`).join('')}</div>`},
    {key:'views',label:'Views',num:1,render:r=>fmt(r.views)},
    {key:'views_per_day',label:'Views/day',num:1,
     tip:'Δ = measured between two scans (true current momentum). Others are lifetime views/age estimates.',
     render:r=>(r.velocity_type==='measured'?'<span class="dvel" title="measured between scans">Δ</span> ':'')+fmt(r.views_per_day)},
    {key:'engagement_%',label:'Eng %',num:1,tip:'(likes + comments) / views'},
    {key:'duration_sec',label:'Duration',num:1,render:r=>esc(r.duration)+(r.is_short==='yes'?' ⚡':'')},
    {key:'age_days',label:'Age',num:1,render:r=>r.age_days+'d'},
  ], vidSort, 'sortVid');
}

function sortCh(k){chSort=chSort.key===k?{key:k,dir:-chSort.dir}:{key:k,dir:-1};renderChannels();}
function renderChannels(){
  const ded=document.getElementById('dedicated').checked;
  const ctm=channelTopicsMap();
  let rows=DATA.channels.filter(r=>!ded||(r.videos_in_sample||0)>=2);
  rows=sortRows(rows,chSort).slice(0,100);
  const maxS=Math.max(...rows.map(r=>r.channel_score||0),1);
  table(document.getElementById('chTable'), rows, [
    {key:'channel',label:'Channel',render:r=>
      `<a href="${esc(r.channel_url)}" target="_blank">${esc(r.channel)}</a>
       ${r.deep_scanned==='yes'?'<span class="badge b-ok" title="recent uploads deep-scanned">deep</span>':''}
       <div>${Object.entries(ctm[r.channel]||{}).sort((a,b)=>b[1]-a[1]).slice(0,4)
              .map(([t])=>`<span class="chip">${esc(t)}</span>`).join('')}</div>`},
    {key:'channel_score',label:'Score',num:0,tip:'Median views/day of recent uploads × upload activity × niche relevance',
     render:r=>`${meter(r.channel_score||0,maxS)}${fmt(r.channel_score)}`},
    {key:'niche_share_%',label:'Niche %',num:1,tip:'Share of this channel\'s own recent uploads that are Invincible content — 100% = dedicated competitor, low = tourist with one viral hit',
     render:r=>r['niche_share_%']!=null?r['niche_share_%']+'%':''},
    {key:'views_per_day_median',label:'Views/day',num:1,tip:'Median views/day of the channel\'s recent uploads',render:r=>fmt(r.views_per_day_median)},
    {key:'uploads_per_week',label:'Uploads/wk',num:1,tip:'Upload rate over the last 90 days'},
    {key:'last_upload',label:'Last upload'},
    {key:'videos_in_sample',label:'In sample',num:1,tip:'How many of this channel\'s videos matched our niche keywords'},
    {key:'subscribers',label:'Subs',num:1,render:r=>fmt(r.subscribers)},
    {key:'avg_views_per_video',label:'Avg views/video',num:1,render:r=>fmt(r.avg_views_per_video)},
  ], chSort, 'sortCh');
}

function renderEmergent(){
  const bi=DATA.emergent.filter(r=>r.type==='title_bigram');
  const tg=DATA.emergent.filter(r=>r.type==='video_tag');
  const cols=[{key:'term',label:'Term'},{key:'count',label:'Count',num:1}];
  document.getElementById('bigrams').innerHTML='<h3>Title bigrams</h3>';
  document.getElementById('tags').innerHTML='<h3>Video tags</h3>';
  const t1=document.createElement('div'),t2=document.createElement('div');
  table(t1,bi,cols,null,'');table(t2,tg,cols,null,'');
  document.getElementById('bigrams').appendChild(t1);
  document.getElementById('tags').appendChild(t2);
}

function renderInsights(){
  const el=document.getElementById('insights');
  if(!DATA.insights_md){el.innerHTML='<p class="hint">No insights report in this scan.</p>';return;}
  el.innerHTML = window.marked ? marked.parse(DATA.insights_md)
                               : '<pre style="white-space:pre-wrap">'+esc(DATA.insights_md)+'</pre>';
  el.querySelectorAll('a').forEach(a=>a.target='_blank');
}

function renderAll(){
  openTopics.clear();
  renderCards();renderBriefing();renderHype();renderVideos();
  renderChannels();renderEmergent();renderInsights();
}

// ---- data + scan control -------------------------------------------------
async function loadScans(select){
  const scans=await (await fetch('/api/scans')).json();
  const sel=document.getElementById('scanSel');
  sel.innerHTML=scans.map(s=>`<option value="${s.stamp}">${s.label}</option>`).join('');
  if(scans.length){sel.value=select&&scans.some(s=>s.stamp===select)?select:scans[0].stamp;await loadData(sel.value);}
  else document.getElementById('cards').innerHTML=
    '<div class="card"><b>No scans yet</b><span>Hit "Run new scan" to start</span></div>';
}
async function loadData(stamp){
  DATA=await (await fetch('/api/data/'+stamp)).json();
  renderAll();
}
async function runScan(){
  const months=document.getElementById('months').value||6;
  const r=await fetch('/api/run',{method:'POST',headers:{'Content-Type':'application/json'},
                                  body:JSON.stringify({months:+months})});
  if(!r.ok){document.getElementById('err').textContent=(await r.json()).error||'failed';return;}
  document.getElementById('runBtn').disabled=true;
  document.getElementById('spin').style.display='inline';
  document.getElementById('err').textContent='';
  const poll=setInterval(async()=>{
    const st=await (await fetch('/api/status')).json();
    if(!st.running){
      clearInterval(poll);
      document.getElementById('runBtn').disabled=false;
      document.getElementById('spin').style.display='none';
      if(st.error) document.getElementById('err').textContent='Scan failed: '+st.error;
      else await loadScans(st.last_stamp);
    }
  },3000);
}

document.getElementById('scanSel').onchange=e=>loadData(e.target.value);
document.getElementById('tabs').querySelectorAll('button').forEach(b=>b.onclick=()=>{
  document.querySelectorAll('nav.tabs button').forEach(x=>x.classList.remove('active'));
  document.querySelectorAll('section').forEach(x=>x.classList.remove('active'));
  b.classList.add('active');document.getElementById(b.dataset.t).classList.add('active');
});
document.getElementById('months').value={{ default_months }};
loadScans();
</script></body></html>
""".replace("{{ default_months }}", str(config.INTEL_MONTHS))


def run_intel_dashboard():
    print("Intel dashboard: http://127.0.0.1:5001")
    app.run(host="127.0.0.1", port=5001, debug=False)

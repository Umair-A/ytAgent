"""DASHBOARD - Flask web UI showing pipeline status and stats.

Run:  python main.py dashboard   ->  http://127.0.0.1:5000
"""
from flask import Flask, render_template_string

from agent.database import get_session, Topic, SourceVideo, Short

app = Flask(__name__)

PAGE = """
<!doctype html><html><head><title>AI Video Agent</title>
<style>
 body{font-family:Segoe UI,Arial;margin:2rem;background:#0f1220;color:#e8e8f0}
 h1{color:#7c9cff} .cards{display:flex;gap:1rem;flex-wrap:wrap;margin-bottom:2rem}
 .card{background:#1a1f35;padding:1.2rem 2rem;border-radius:12px;min-width:140px}
 .card b{font-size:2rem;display:block;color:#7c9cff}
 table{border-collapse:collapse;width:100%;background:#1a1f35;border-radius:12px;overflow:hidden}
 th,td{padding:.6rem .9rem;text-align:left;border-bottom:1px solid #2a3050}
 th{background:#232946;color:#9db4ff} tr:hover{background:#232946}
 .tag{padding:.15rem .5rem;border-radius:6px;font-size:.8rem}
 .ready{background:#2d4a2d}.uploaded{background:#1f3a5f}.failed{background:#5f1f1f}
</style></head><body>
<h1>🤖 AI Video Agent Dashboard</h1>
<div class="cards">
 <div class="card"><b>{{topics}}</b>Topics</div>
 <div class="card"><b>{{sources}}</b>Source Videos</div>
 <div class="card"><b>{{ready}}</b>Shorts Ready</div>
 <div class="card"><b>{{uploaded}}</b>Uploaded</div>
 <div class="card"><b>{{views}}</b>Total Views</div>
</div>
<h2>Latest Shorts</h2>
<table><tr><th>Title</th><th>Dur</th><th>Status</th><th>Views</th><th>Likes</th><th>Link</th></tr>
{% for s in shorts %}
<tr><td>{{s.title[:60]}}</td><td>{{s.duration}}s</td>
<td><span class="tag {{s.status}}">{{s.status}}</span></td>
<td>{{"{:,}".format(s.views or 0)}}</td><td>{{"{:,}".format(s.likes or 0)}}</td>
<td>{% if s.yt_video_id %}<a style="color:#7c9cff" href="https://youtube.com/shorts/{{s.yt_video_id}}">open</a>{% endif %}</td></tr>
{% endfor %}
</table></body></html>
"""


@app.route("/")
def home():
    session = get_session()
    data = dict(
        topics=session.query(Topic).count(),
        sources=session.query(SourceVideo).count(),
        ready=session.query(Short).filter_by(status="ready").count(),
        uploaded=session.query(Short).filter_by(status="uploaded").count(),
        views=f"{sum(s.views or 0 for s in session.query(Short)):,}",
        shorts=session.query(Short).order_by(Short.created_at.desc()).limit(50).all(),
    )
    session.close()
    return render_template_string(PAGE, **data)


def run_dashboard():
    app.run(host="127.0.0.1", port=5000, debug=False)

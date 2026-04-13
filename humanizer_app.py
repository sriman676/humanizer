#!/usr/bin/env python3
"""
Humanizer Web App — Flask interface for the 2-pass Turnitin-bypass humanizer.
Run:  python humanizer_app.py
Open: http://localhost:5050
"""

import uuid
import threading
import time
from pathlib import Path
from flask import Flask, request, jsonify, send_file, render_template_string
from humanizer import (
    extract_text, humanize_document, word_count, page_count,
    make_chunks, STYLES, DEFAULT_MODEL, check_ollama, WORDS_PER_PAGE
)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

UPLOAD_DIR = Path("humanizer_uploads")
UPLOAD_DIR.mkdir(exist_ok=True)

JOBS: dict[str, dict] = {}

# ── HTML ───────────────────────────────────────────────────────────────────────

HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>Humanizer — Turnitin Bypass</title>
<style>
:root{
  --bg:#0d0f1a;--surface:#151929;--card:#1c2036;--border:#262d4a;
  --accent:#7c6fff;--accent2:#38d9f5;--text:#dde4f5;--muted:#7a88b0;
  --green:#3ecf8e;--yellow:#f5c542;--red:#ff6b6b;--radius:12px;
}
*,*::before,*::after{box-sizing:border-box;margin:0;padding:0;}
body{background:var(--bg);color:var(--text);font-family:'Segoe UI',system-ui,sans-serif;
  min-height:100vh;padding:28px 16px 72px;}
.wrap{max-width:880px;margin:0 auto;}

/* header */
header{text-align:center;margin-bottom:40px;}
header h1{font-size:2rem;font-weight:700;letter-spacing:-0.5px;}
header h1 .hl{color:var(--accent);}
header p{color:var(--muted);margin-top:8px;font-size:.92rem;}
.pills{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;margin-top:12px;}
.pill{background:rgba(124,111,255,.15);border:1px solid rgba(124,111,255,.3);
  color:var(--accent);border-radius:99px;padding:3px 12px;font-size:.75rem;font-weight:600;}
.pill.green{background:rgba(62,207,142,.12);border-color:rgba(62,207,142,.3);color:var(--green);}

/* card */
.card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);
  padding:24px;margin-bottom:20px;}
.card h2{font-size:.78rem;font-weight:700;color:var(--muted);text-transform:uppercase;
  letter-spacing:1.2px;margin-bottom:18px;}

/* drop zone */
#dz{border:2px dashed var(--border);border-radius:var(--radius);padding:44px 20px;
  text-align:center;cursor:pointer;transition:all .2s;}
#dz:hover,#dz.over{border-color:var(--accent);background:rgba(124,111,255,.05);}
#dz svg{width:38px;height:38px;color:var(--muted);margin-bottom:10px;}
#dz p{color:var(--muted);font-size:.88rem;}
#dz strong{color:var(--accent);cursor:pointer;}
#dz input{display:none;}
#finfo{margin-top:10px;font-size:.82rem;color:var(--green);display:none;}

/* form */
.g2{display:grid;grid-template-columns:1fr 1fr;gap:16px;}
@media(max-width:580px){.g2{grid-template-columns:1fr;}}
label{display:block;font-size:.8rem;color:var(--muted);margin-bottom:6px;font-weight:500;}
select,input[type=number],input[type=text]{
  width:100%;background:var(--surface);border:1px solid var(--border);
  color:var(--text);border-radius:8px;padding:10px 14px;font-size:.88rem;
  outline:none;transition:border .2s;}
select:focus,input:focus{border-color:var(--accent);}
textarea{width:100%;background:var(--surface);border:1px solid var(--border);
  color:var(--text);border-radius:8px;padding:14px;font-size:.86rem;
  line-height:1.7;resize:vertical;outline:none;font-family:inherit;}
textarea:focus{border-color:var(--accent);}

/* radio */
.rg{display:flex;gap:10px;}
.rb{flex:1;background:var(--surface);border:1px solid var(--border);border-radius:8px;
  padding:10px 14px;cursor:pointer;display:flex;align-items:center;gap:8px;
  font-size:.86rem;transition:all .2s;}
.rb:hover{border-color:var(--accent);}
.rb input{accent-color:var(--accent);}
.rb.sel{border-color:var(--accent);background:rgba(124,111,255,.1);}

/* button */
#btn{width:100%;padding:14px;font-size:1rem;font-weight:700;
  background:linear-gradient(135deg,var(--accent),var(--accent2));
  color:#fff;border:none;border-radius:var(--radius);cursor:pointer;
  transition:opacity .2s;margin-top:8px;letter-spacing:.3px;}
#btn:hover{opacity:.9;}
#btn:disabled{opacity:.35;cursor:not-allowed;}

/* progress */
#prog-sec{display:none;}
.pb-wrap{background:var(--surface);border-radius:99px;height:10px;overflow:hidden;margin:10px 0;}
.pb{height:100%;width:0%;background:linear-gradient(90deg,var(--accent),var(--accent2));
  border-radius:99px;transition:width .4s;}
#prog-label{font-size:.86rem;color:var(--text);}
#prog-sub{font-size:.78rem;color:var(--muted);margin-top:4px;}
.pass-row{display:flex;gap:10px;margin-top:12px;}
.pass-box{flex:1;background:var(--surface);border:1px solid var(--border);
  border-radius:8px;padding:10px 14px;text-align:center;font-size:.78rem;}
.pass-box .pass-num{font-weight:700;font-size:.9rem;margin-bottom:2px;}
.pass-box.active{border-color:var(--accent);color:var(--accent);}
.pass-box.done{border-color:var(--green);color:var(--green);}
.pass-box .pass-num.done-num{color:var(--green);}

/* result */
#res-sec{display:none;}
.meta-row{display:flex;justify-content:space-between;align-items:center;
  flex-wrap:wrap;gap:8px;margin-bottom:14px;}
.sp{background:var(--surface);border:1px solid var(--border);border-radius:99px;
  padding:4px 13px;font-size:.78rem;color:var(--muted);}
.sp b{color:var(--text);}
#res-txt{background:var(--surface);border:1px solid var(--border);border-radius:8px;
  padding:20px;font-size:.86rem;line-height:1.85;white-space:pre-wrap;
  max-height:65vh;overflow-y:auto;color:var(--text);}
.btn-row{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap;}
.bsec{padding:9px 18px;font-size:.86rem;border-radius:8px;border:1px solid var(--border);
  background:var(--surface);color:var(--text);cursor:pointer;transition:all .2s;}
.bsec:hover{border-color:var(--accent);color:var(--accent);}
.bdl{padding:9px 20px;font-size:.86rem;border-radius:8px;background:var(--green);
  color:#0d0f1a;border:none;font-weight:700;cursor:pointer;transition:opacity .2s;
  text-decoration:none;display:inline-flex;align-items:center;gap:6px;}
.bdl:hover{opacity:.85;}

/* error */
.ebox{background:rgba(255,107,107,.1);border:1px solid var(--red);border-radius:8px;
  padding:12px 16px;color:var(--red);font-size:.86rem;display:none;margin-top:12px;}

/* divider */
.or{text-align:center;color:var(--muted);margin:14px 0;font-size:.82rem;}
</style>
</head>
<body>
<div class="wrap">

<header>
  <h1>Text <span class="hl">Humanizer</span></h1>
  <p>Two-pass rewriter built to evade Turnitin AI detection &mdash; local Ollama, no API key needed.</p>
  <div class="pills">
    <span class="pill">2-Pass Rewrite</span>
    <span class="pill">Turnitin Targeted</span>
    <span class="pill green">100% Local &amp; Private</span>
    <span class="pill">PDF / DOCX / TXT</span>
  </div>
</header>

<!-- upload -->
<div class="card">
  <h2>1 — Upload File or Paste Text</h2>
  <div id="dz">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
      <path stroke-linecap="round" stroke-linejoin="round"
        d="M12 16v-8m0 0-3 3m3-3 3 3M4.5 19.5h15a2.25 2.25 0 0 0 0-4.5H18a6 6 0 1 0-11.572 2.13A2.25 2.25 0 0 0 4.5 19.5Z"/>
    </svg>
    <p>Drag &amp; drop here or <strong onclick="document.getElementById('fi').click()">browse</strong></p>
    <p style="margin-top:5px;font-size:.76rem;">PDF &bull; DOCX &bull; TXT &mdash; up to 50 MB</p>
    <input type="file" id="fi" accept=".pdf,.docx,.doc,.txt,.md"/>
    <div id="finfo"></div>
  </div>
  <div class="or">— or paste text directly —</div>
  <textarea id="pt" rows="7" placeholder="Paste your text here…"></textarea>
</div>

<!-- options -->
<div class="card">
  <h2>2 — Options</h2>
  <div class="g2">
    <div>
      <label>Writing Style</label>
      <select id="sty">
        {% for k in styles %}<option value="{{k}}" {{'selected' if k=='research' else ''}}>{{k|capitalize}}</option>{% endfor %}
      </select>
    </div>
    <div>
      <label>Target Pages &nbsp;<span style="font-weight:400;color:var(--muted)">(1 page ≈ 400 words)</span></label>
      <input type="number" id="pg" min="0.5" max="100" step="0.5" placeholder="Leave blank = match original"/>
    </div>
  </div>
  <div style="margin-top:14px;">
    <label>Ollama Model</label>
    <input type="text" id="mdl" value="{{default_model}}" placeholder="llama3.1:8b"/>
  </div>
  <div style="margin-top:14px;">
    <label>Output Format</label>
    <div class="rg">
      <label class="rb sel" id="lv"><input type="radio" name="fmt" value="text" checked onchange="selFmt(this)"> View on page</label>
      <label class="rb"    id="ld"><input type="radio" name="fmt" value="file"       onchange="selFmt(this)"> Download .txt file</label>
    </div>
  </div>
  <div class="ebox" id="ebox"></div>
  <button id="btn" onclick="start()">Humanize &rarr; (2-Pass)</button>
</div>

<!-- progress -->
<div class="card" id="prog-sec">
  <h2>3 — Processing</h2>
  <div id="prog-label">Starting…</div>
  <div class="pb-wrap"><div class="pb" id="pb"></div></div>
  <div id="prog-sub"></div>
  <div class="pass-row">
    <div class="pass-box" id="p1box">
      <div class="pass-num" id="p1num">Pass 1</div>
      <div style="color:var(--muted)">Structural rewrite</div>
    </div>
    <div class="pass-box" id="p2box">
      <div class="pass-num" id="p2num">Pass 2</div>
      <div style="color:var(--muted)">Humanization layer</div>
    </div>
  </div>
</div>

<!-- result -->
<div class="card" id="res-sec">
  <h2>4 — Result</h2>
  <div class="meta-row">
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <div class="sp">Original: <b id="s-orig">—</b></div>
      <div class="sp">Output: <b id="s-out">—</b></div>
      <div class="sp">Style: <b id="s-sty">—</b></div>
    </div>
  </div>
  <div id="res-txt"></div>
  <div class="btn-row">
    <button class="bsec" onclick="copy()">Copy to Clipboard</button>
    <a class="bdl" id="bdl" href="#" style="display:none;">&#8595; Download .txt</a>
    <button class="bsec" onclick="reset()">Start Over</button>
  </div>
</div>

</div><!-- /wrap -->

<script>
let jobId=null, pollT=null;

// drag & drop
const dz=document.getElementById('dz'),fi=document.getElementById('fi');
dz.addEventListener('dragover',e=>{e.preventDefault();dz.classList.add('over');});
dz.addEventListener('dragleave',()=>dz.classList.remove('over'));
dz.addEventListener('drop',e=>{e.preventDefault();dz.classList.remove('over');if(e.dataTransfer.files[0])setFile(e.dataTransfer.files[0]);});
fi.addEventListener('change',()=>{if(fi.files[0])setFile(fi.files[0]);});
function setFile(f){fi._f=f;const info=document.getElementById('finfo');info.style.display='block';info.textContent='✓ '+f.name+' ('+(f.size/1024).toFixed(0)+' KB)';document.getElementById('pt').value='';}

function selFmt(r){document.getElementById('lv').classList.toggle('sel',r.value==='text');document.getElementById('ld').classList.toggle('sel',r.value==='file');}

async function start(){
  const btn=document.getElementById('btn'),eb=document.getElementById('ebox');
  eb.style.display='none';
  const sty=document.getElementById('sty').value;
  const pg=document.getElementById('pg').value;
  const mdl=document.getElementById('mdl').value.trim()||'{{default_model}}';
  const fmt=document.querySelector('input[name=fmt]:checked').value;
  const pt=document.getElementById('pt').value.trim();
  const fobj=document.getElementById('fi')._f;
  if(!fobj&&!pt){showErr('Upload a file or paste text first.');return;}
  btn.disabled=true;btn.textContent='Processing…';
  document.getElementById('prog-sec').style.display='block';
  document.getElementById('res-sec').style.display='none';
  setPass(0);
  const fd=new FormData();
  if(fobj)fd.append('file',fobj);else fd.append('text',pt);
  fd.append('style',sty);fd.append('pages',pg);fd.append('model',mdl);fd.append('format',fmt);
  try{
    const r=await fetch('/api/submit',{method:'POST',body:fd});
    const d=await r.json();
    if(!r.ok)throw new Error(d.error||'Submission failed');
    jobId=d.job_id;
    updProg(0,d.total_chunks,'Queued…');
    pollT=setInterval(poll,2500);
  }catch(e){showErr(e.message);resetBtn();}
}

async function poll(){
  if(!jobId)return;
  try{
    const r=await fetch('/api/status/'+jobId);
    const d=await r.json();
    if(d.status==='running'){
      updProg(d.done,d.total,'Rewriting chunk '+d.done+' of '+d.total+'…');
      setPass(d.pass||1);
    }else if(d.status==='done'){
      clearInterval(pollT);
      updProg(d.total,d.total,'Complete!');
      setPass(3);
      showRes(d);
    }else if(d.status==='error'){
      clearInterval(pollT);showErr(d.error);resetBtn();
    }
  }catch(e){}
}

function updProg(done,total,label){
  const pct=total>0?Math.round(done/total*100):0;
  document.getElementById('pb').style.width=pct+'%';
  document.getElementById('prog-label').textContent=label;
  document.getElementById('prog-sub').textContent=total>0?done+' / '+total+' chunks ('+pct+'%)':'';
}

function setPass(p){
  const p1=document.getElementById('p1box'),p2=document.getElementById('p2box');
  p1.className='pass-box'+(p===1?' active':p>=2?' done':'');
  p2.className='pass-box'+(p===2?' active':p>=3?' done':'');
}

function showRes(d){
  document.getElementById('res-sec').style.display='block';
  document.getElementById('s-orig').textContent=d.orig_words+' words ('+d.orig_pages+'p)';
  document.getElementById('s-out').textContent=d.out_words+' words ('+d.out_pages+'p)';
  document.getElementById('s-sty').textContent=d.style;
  const fmt=document.querySelector('input[name=fmt]:checked').value;
  const rt=document.getElementById('res-txt'),dl=document.getElementById('bdl');
  if(fmt==='text'){rt.style.display='block';rt.textContent=d.result;dl.style.display='none';}
  else{rt.style.display='none';dl.style.display='inline-flex';dl.href='/api/download/'+jobId;}
  resetBtn();
  document.getElementById('res-sec').scrollIntoView({behavior:'smooth',block:'start'});
}

function showErr(m){const eb=document.getElementById('ebox');eb.textContent='⚠ '+m;eb.style.display='block';document.getElementById('prog-sec').style.display='none';resetBtn();}
function resetBtn(){const b=document.getElementById('btn');b.disabled=false;b.textContent='Humanize → (2-Pass)';}

function copy(){
  navigator.clipboard.writeText(document.getElementById('res-txt').textContent).then(()=>{
    const b=event.target;b.textContent='Copied!';setTimeout(()=>b.textContent='Copy to Clipboard',2000);
  });
}

function reset(){
  clearInterval(pollT);jobId=null;
  ['prog-sec','res-sec'].forEach(id=>document.getElementById(id).style.display='none');
  document.getElementById('ebox').style.display='none';
  document.getElementById('pt').value='';
  document.getElementById('finfo').style.display='none';
  document.getElementById('fi')._f=null;
  document.getElementById('fi').value='';
  document.getElementById('pg').value='';
  resetBtn();setPass(0);
}
</script>
</body>
</html>
"""

# ── Routes ─────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template_string(HTML, styles=STYLES, default_model=DEFAULT_MODEL)


@app.route("/api/submit", methods=["POST"])
def submit():
    job_id = str(uuid.uuid4())
    style  = request.form.get("style", "research")
    pages  = request.form.get("pages", "").strip()
    model  = request.form.get("model", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    fmt    = request.form.get("format", "text")

    if not check_ollama(model):
        return jsonify(error=f"Model '{model}' not found. Run: ollama pull {model}"), 400

    if "file" in request.files and request.files["file"].filename:
        f      = request.files["file"]
        suffix = Path(f.filename).suffix.lower()
        tmp    = UPLOAD_DIR / f"{job_id}{suffix}"
        f.save(str(tmp))
        try:
            original = extract_text(str(tmp))
        except Exception as e:
            return jsonify(error=str(e)), 400
    elif request.form.get("text", "").strip():
        original = request.form["text"].strip()
    else:
        return jsonify(error="No file or text provided."), 400

    if not original.strip():
        return jsonify(error="Extracted text is empty."), 400

    target_pages = float(pages) if pages else max(page_count(original), 0.25)
    target_pages = max(target_pages, 0.25)
    chunks       = make_chunks(original)

    JOBS[job_id] = {
        "status":     "running",
        "done":       0,
        "total":      len(chunks),
        "pass":       1,
        "result":     None,
        "error":      None,
        "orig_words": word_count(original),
        "orig_pages": round(page_count(original), 1),
        "style":      style,
        "format":     fmt,
    }

    threading.Thread(
        target=_run_job,
        args=(job_id, original, target_pages, style, model),
        daemon=True,
    ).start()

    return jsonify(job_id=job_id, total_chunks=len(chunks))


def _run_job(job_id, original, pages, style, model):
    def cb(done, total):
        if job_id in JOBS:
            JOBS[job_id]["done"] = done

    try:
        result = humanize_document(original, pages, style, model, cb)
        wc     = word_count(result)
        JOBS[job_id].update({
            "status":    "done",
            "result":    result,
            "out_words": wc,
            "out_pages": round(wc / WORDS_PER_PAGE, 1),
        })
        (UPLOAD_DIR / f"{job_id}_result.txt").write_text(result, encoding="utf-8")
    except Exception as e:
        JOBS[job_id].update({"status": "error", "error": str(e)})


@app.route("/api/status/<job_id>")
def status(job_id):
    job = JOBS.get(job_id)
    if not job:
        return jsonify(error="Job not found"), 404

    resp = {"status": job["status"], "done": job["done"],
            "total": job["total"], "pass": job.get("pass", 1)}

    if job["status"] == "done":
        resp.update({
            "result":     job["result"],
            "orig_words": job["orig_words"],
            "orig_pages": job["orig_pages"],
            "out_words":  job["out_words"],
            "out_pages":  job["out_pages"],
            "style":      job["style"],
        })
    elif job["status"] == "error":
        resp["error"] = job["error"]

    return jsonify(resp)


@app.route("/api/download/<job_id>")
def download(job_id):
    job = JOBS.get(job_id)
    if not job or job["status"] != "done":
        return jsonify(error="Result not ready"), 404
    path = UPLOAD_DIR / f"{job_id}_result.txt"
    if not path.exists():
        return jsonify(error="File not found"), 404
    return send_file(str(path), as_attachment=True,
                     download_name="humanized_output.txt", mimetype="text/plain")


# ── Cleanup ────────────────────────────────────────────────────────────────────

def _cleanup():
    while True:
        time.sleep(3600)
        if len(JOBS) > 50:
            for k in list(JOBS.keys())[:-50]:
                JOBS.pop(k, None)
                for f in UPLOAD_DIR.glob(f"{k}*"):
                    f.unlink(missing_ok=True)

threading.Thread(target=_cleanup, daemon=True).start()

# ── Main ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 56)
    print("  HUMANIZER  —  Turnitin Bypass  (2-Pass / Ollama)")
    print("  Open:  http://localhost:5050")
    print("  Stop:  Ctrl+C")
    print("=" * 56)
    app.run(host="0.0.0.0", port=5050, debug=False)

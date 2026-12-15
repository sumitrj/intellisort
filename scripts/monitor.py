"""End-to-end process monitor: services, GPU, extraction, candidates and the latest tournament on one live page.
usage: python3 scripts/monitor.py [port]   then open http://127.0.0.1:8210   (stdlib only, read-only)"""
import json
import re
import subprocess
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

API, OCR, LLM = "http://127.0.0.1:8100", "http://127.0.0.1:8090", "http://127.0.0.1:8080"


def get(url, t=4):
    try:
        with urllib.request.urlopen(url, timeout=t) as r:
            return json.load(r)
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)[:80]}


def gpu():
    try:
        o = subprocess.check_output(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                                     "--format=csv,noheader,nounits"], text=True, timeout=4).split(",")
        apps = subprocess.check_output(["nvidia-smi", "--query-compute-apps=used_memory,name", "--format=csv,noheader,nounits"],
                                       text=True, timeout=4).strip().splitlines()
        return {"util": round(float(o[0])), "used": round(float(o[1])), "total": round(float(o[2])), "temp": round(float(o[3])),
                "apps": [{"mb": round(float(a.split(",")[0])), "name": a.split(",")[1].strip().split("/")[-1]} for a in apps if a]}
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)[:80]}


UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def match_detail(mid):
    """Everything behind one decision: category scores and the full transcript. Read-only SQL, id checked as a UUID."""
    if not UUID.match(mid):
        return {"_error": "bad id"}
    q = ("select json_build_object("
         f"'scores', coalesce((select json_agg(json_build_object('cat',c.name,'weight',c.weight,'a',s.a_score,'b',s.b_score,'w',s.winner) order by c.position) "
         f"from tournament_score s join tournament_category c on c.id=s.category_id where s.match_id='{mid}'),'[]'::json),"
         f"'turns', coalesce((select json_agg(json_build_object('seq',t.seq,'sp',t.speaker,'cat',c.name,'text',t.text,'qt',t.quotes_total,'qv',t.quotes_verified) order by t.seq) "
         f"from tournament_turn t left join tournament_category c on c.id=t.category_id where t.match_id='{mid}'),'[]'::json),"
         f"'m', (select row_to_json(x) from (select label,summary,error,started_at,finished_at,a_total,b_total from tournament_match where id='{mid}') x))")
    try:
        out = subprocess.check_output(["docker", "exec", "sieve-db", "psql", "-U", "sieve", "-d", "sieve", "-At", "-c", q], text=True, timeout=15)
        return json.loads(out)
    except Exception as e:  # noqa: BLE001
        return {"_error": str(e)[:100]}


def state():
    pos = get(f"{API}/positions")
    out = {"gpu": gpu(), "ocr": get(f"{OCR}/health"), "llm": get(f"{LLM}/health"), "api": {"ok": isinstance(pos, list)}}
    if not isinstance(pos, list) or not pos:
        return out
    rid = pos[0]["id"]
    out["position"] = pos[0]["title"]
    out["role_id"] = rid
    out["intake"] = get(f"{API}/positions/{rid}/intake")
    rows = get(f"{API}/positions/{rid}/candidates").get("rows", [])
    out["candidates"] = {"total": len(rows), "details_flagged": sum(r["status"].get("details") == "flagged" for r in rows),
                         "check_flagged": sum(r["status"].get("check") == "flagged" for r in rows)}
    names = {r["application_id"]: r["name"] for r in rows}
    out["pool"] = [{"id": r["application_id"], "name": r["name"]} for r in rows]
    tl = get(f"{API}/positions/{rid}/tournaments")
    if isinstance(tl, list) and tl:
        out["tournaments"] = [{k: t.get(k) for k in ("id", "name", "status", "entrants", "played", "kind")} for t in tl[:6]]
        d = get(f"{API}/tournaments/{tl[0]['id']}", 40)
        if "matches" in d:
            ms = d["matches"]
            out["tournament"] = {"id": tl[0]["id"], "winner_id": d["tournament"]["winner_application_id"],
                                 "entrants": [{"id": e["application_id"], "name": e["name"], "seed": e["seed"], "rank": e["rank"]}
                                              for e in d["entrants"]],
                                 "seq": d.get("seq", 0), "name": d["tournament"]["name"], "status": d["tournament"]["status"],
                                 "winner": names.get(d["tournament"]["winner_application_id"]),
                                 "matches": [{"id": m["id"], "label": m["label"], "a_id": m["a_application_id"], "b_id": m["b_application_id"],
                                              "winner_id": m.get("winner_application_id"), "fin": m.get("finished_at"), "sum": (m.get("summary") or "")[:260], "state": m["state"], "a": names.get(m["a_application_id"]),
                                              "b": names.get(m["b_application_id"]), "at": m.get("a_total"), "bt": m.get("b_total"),
                                              "winner": names.get(m.get("winner_application_id")),
                                              "error": (m.get("error") or "")[:120]} for m in ms]}
    return out


PAGE = """<!doctype html><meta charset=utf-8><title>Sieve scoreboard</title><meta name=viewport content="width=device-width,initial-scale=1">
<style>
@font-face{font-family:Excalifont;src:url(https://cdn.jsdelivr.net/npm/@excalidraw/excalidraw@0.18.0/dist/prod/fonts/Excalifont/Excalifont-Regular-a88b72a24fb54c9f94e3b5fdaa7481c9.woff2) format("woff2");font-display:swap}
:root{--bg:#fff8e7;--card:#ffffff;--fg:#2b2d42;--mut:#6b6f8a;--ok:#12a150;--warn:#f08c00;--bad:#e03131;--acc:#3b5bdb;--line:#2b2d42;--soft:#e7f0ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px Excalifont,"Comic Sans MS","Comic Neue",cursive;padding:16px;max-width:1560px;margin:auto}
h1{font-size:28px;margin:0 0 4px;letter-spacing:.5px}.sub{color:var(--mut);margin-bottom:12px}h2{font-size:17px;color:var(--acc);margin:0 0 8px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin-bottom:14px}
.card{background:var(--card);border:2.5px solid var(--line);border-radius:14px 18px 12px 20px;box-shadow:4px 4px 0 var(--line);padding:12px;margin-bottom:14px}.grid .card{margin:0}
.grid .card:nth-child(1){background:#e3fafc}.grid .card:nth-child(2){background:#fff3bf}.grid .card:nth-child(3){background:#ebfbee}.grid .card:nth-child(4){background:#fff0f6}
.big{font-size:32px;font-weight:700}.row{display:flex;justify-content:space-between;padding:2px 0}
.dot{display:inline-block;width:11px;height:11px;border:2px solid var(--line);border-radius:50%;margin-right:6px;background:var(--bad)}.dot.ok{background:#51cf66}
.bar{height:12px;background:#fff;border:2px solid var(--line);border-radius:8px;overflow:hidden;margin:5px 0}.bar i{display:block;height:100%;background:repeating-linear-gradient(45deg,#4dabf7,#4dabf7 8px,#74c0fc 8px,#74c0fc 16px)}
table{width:100%;border-collapse:collapse}th,td{text-align:left;padding:5px 8px;border-bottom:1.5px dashed #b8bcd4;white-space:nowrap}
th{color:#fff;background:var(--acc);font-weight:400;position:sticky;top:0;cursor:pointer}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums}.wrap{max-height:calc(100vh - 360px);min-height:240px;overflow:auto;border:2px solid var(--line);border-radius:10px}
tbody tr:nth-child(even) td,table tr:nth-child(even) td{background:#f4f7ff}
.w{font-weight:700;color:#0b7a3b}.l{color:var(--mut)}.pill{padding:1px 10px;border:2px solid var(--line);border-radius:99px;font-size:12px;font-weight:700}
.s-done{background:#b2f2bb}.s-live{background:#ffd43b}.s-failed{background:#ffa8a8}.s-pending{background:#e9ecef;color:var(--mut)}.champ{background:#ffd43b}.in{background:#b2f2bb}.out{background:#e9ecef;color:var(--mut)}
#live{display:inline-flex;align-items:center;gap:6px;font-weight:700;padding:2px 11px;border:2.5px solid var(--line);border-radius:99px;background:#ff6b6b;color:#fff;font-size:14px;margin-left:10px;vertical-align:middle}
#live i{width:10px;height:10px;border-radius:50%;background:#fff;animation:pu 1s infinite}#live.off{background:#e9ecef;color:var(--mut)}#live.off i{animation:none;background:var(--mut)}
@keyframes pu{50%{opacity:.2;transform:scale(.7)}}tr.lv td{background:#fff3bf!important}
input{font:inherit;background:#fff;color:var(--fg);border:2px solid var(--line);border-radius:8px;padding:4px 10px;margin-left:8px}
.tabs button{font:inherit;background:#fff;color:var(--fg);border:2.5px solid var(--line);border-radius:10px;padding:3px 12px;margin:0 6px 8px 0;cursor:pointer;box-shadow:2px 2px 0 var(--line)}.tabs button.on{background:#ffd43b}
.cm{color:var(--mut);max-width:520px;overflow:hidden;text-overflow:ellipsis}
.burst{position:fixed;z-index:50;pointer-events:none;font-weight:700;font-size:54px;color:#e03131;background:#ffd43b;border:4px solid #2b2d42;padding:22px 34px;clip-path:polygon(50% 0,61% 22%,85% 8%,78% 33%,100% 40%,80% 55%,94% 82%,65% 72%,50% 100%,38% 74%,8% 86%,22% 58%,0% 42%,24% 32%,14% 8%,38% 24%);text-shadow:3px 3px 0 #fff;animation:pop 1.3s ease-out forwards}
@keyframes pop{0%{transform:scale(.1) rotate(-20deg);opacity:0}15%{transform:scale(1.25) rotate(6deg);opacity:1}30%{transform:scale(1) rotate(-3deg)}80%{opacity:1}100%{transform:scale(1.1) rotate(2deg) translateY(-40px);opacity:0}}
.lvc{border:2.5px solid var(--line);border-radius:12px;background:#fffbe0;margin-bottom:10px;box-shadow:3px 3px 0 var(--line)}.lvc .hd{display:flex;gap:10px;align-items:center;padding:6px 10px;border-bottom:2px dashed var(--line);background:#ffe066;border-radius:10px 10px 0 0}
.lvc .tx{max-height:210px;overflow:auto;padding:6px 10px;white-space:pre-wrap;font-size:13px;line-height:1.45}.lvc .tn{color:var(--acc);font-weight:700}.lvc .cur::after{content:"▌";animation:pu .7s infinite}
.tag{display:inline-block;transform:rotate(-4deg);font-weight:700;color:#e03131;border:2px solid var(--line);background:#ffd43b;border-radius:6px;padding:0 6px;margin-left:6px;font-size:12px}
.hist{padding:7px 4px;border-bottom:1.5px dashed #b8bcd4}.hist .sm{color:var(--mut);margin-top:2px;white-space:normal}
.mo{position:fixed;inset:0;background:#2b2d4299;z-index:60;display:none;align-items:flex-start;justify-content:center;overflow:auto;padding:4vh 12px}
.md{background:#fffdf5;border:3px solid var(--line);border-radius:16px 22px 14px 24px;box-shadow:6px 6px 0 var(--line);max-width:900px;width:100%;padding:16px 18px}
.md h3{margin:0 0 4px;font-size:22px}.x{float:right;font:inherit;cursor:pointer;background:#ff6b6b;color:#fff;border:2.5px solid var(--line);border-radius:10px;padding:2px 12px}
.cat{display:grid;grid-template-columns:150px 1fr 1fr 60px;gap:8px;align-items:center;padding:4px 0;border-bottom:1.5px dashed #b8bcd4}.cb{height:14px;border:2px solid var(--line);border-radius:7px;background:#fff;position:relative;overflow:hidden}.cb i{position:absolute;top:0;bottom:0;background:#4dabf7}.cb.bb i{background:#f76707}.cb b{position:absolute;right:5px;top:-3px;font-size:11px}
.why{background:#fff3bf;border:2.5px solid var(--line);border-radius:12px;padding:8px 12px;margin:10px 0}.tr{margin:8px 0;padding:6px 10px;border-radius:10px;border:2px solid var(--line);white-space:pre-wrap;line-height:1.45}
.tr.A{background:#e7f5ff}.tr.B{background:#fff4e6;margin-left:30px}.tr.J{background:#ebfbee}.tr.C{background:#fff9db}.tr small{display:block;color:var(--mut)}
tr[data-mid],.hist[data-mid],.lvc[data-mid]{cursor:pointer}tr[data-mid]:hover td{background:#fff3bf!important}.hist[data-mid]:hover{background:#fff3bf}

.layout{display:grid;grid-template-columns:minmax(0,1fr) 420px;gap:14px;align-items:start}
.rail{position:sticky;top:8px;max-height:calc(100vh - 16px);overflow:auto}.rail .card{margin-bottom:0}
@media(max-width:1150px){.layout{grid-template-columns:1fr}.rail{position:static;max-height:none}}
.grid{gap:10px;margin-bottom:10px}.grid .card{padding:8px 10px}.grid .big{font-size:24px}
.rail .lvc .tx{max-height:110px;font-size:12px}.rail .lvc .hd{flex-wrap:wrap;gap:6px;font-size:12px}
.sg{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:8px}.sg select,.sg button{font:inherit;background:#fff;border:2px solid var(--line);border-radius:8px;padding:2px 8px;cursor:pointer}
#c3{border:2.5px solid var(--line);border-radius:12px;background:#fff;display:none;width:100%;height:560px}
</style><h1>Sieve scoreboard <span id=live class=off><i></i><span>IDLE</span></span></h1><div class=sub id=sub>loading…</div>
<div class=tabs id=vt><button class=on data-v=1>Scoreboard</button><button data-v=2>Semantic map</button></div>
<div class=layout><div class=main>
<div id=v1><div class=grid id=top></div>
<div class=card><div class=tabs id=st><button class=on data-s=fx>Fixtures &amp; results</button><button data-s=hs>Match history <span id=hn></span></button><button data-s=cd>Candidates</button></div>
<div id=p_fx><div class=tabs id=tabs></div><div class=wrap><table id=fx></table></div></div>
<div id=p_hs style="display:none"><div class=wrap id=hs></div></div>
<div id=p_cd style="display:none"><input id=q placeholder="filter by name"><div class=wrap><table id=cd></table></div></div></div></div>
<div id=v2 style="display:none"><div class=card><h2>Semantic map of the pool <span class=sub id=mn></span></h2>
<div class=sg><select id=mc><option value=cluster>colour: cluster</option><option value=subgroup>colour: subgroup</option><option value=status>colour: tournament status</option><option value=form>colour: winning ↔ losing (form)</option></select>
<label>subgroups <select id=ks><option>2</option><option>3</option><option>4</option><option selected>5</option><option>6</option><option>7</option><option>8</option></select></label>
<button id=b3>3D view</button><span class=sub id=m3n></span></div>
<canvas id=cv width=900 height=620 style="border:2.5px solid var(--line);border-radius:12px;background:#fff;width:100%"></canvas><canvas id=c3></canvas>
<div id=lg style="margin-top:12px"></div></div></div>
</div><aside class=rail><div class=card><h2>LLM action <span class=sub id=rate></span></h2><div id=lv class=sub>nothing in play</div></div></aside></div>
<div class=mo id=mo><div class=md id=md></div></div>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const dot=ok=>`<span class="dot ${ok?'ok':''}"></span>`,bar=(a,b)=>`<div class=bar><i style="width:${b?Math.min(100,100*a/b):0}%"></i></div>`;
const stg=m=>+(/Stage ([0-9]+)/.exec(m.label)||[0,1])[1],heat=m=>+(/Heat ([0-9]+)/.exec(m.label)||[0,1])[1];
let cps=0,view3d=false,SGc=null;setInterval(()=>{const r=Math.round(cps/2);cps=0;const n=T?T.matches.filter(m=>m.state==='live').length:0;$('rate').textContent=n?`· ${n} streaming · ≈${r} chars/s`:''},2000);
let T=null,es=null,sel=null,sortk='wins',sortd=-1,cm={},turnIdx={},tid=null,lastStage=0,crowned=false,pend=false;
const pick=a=>a[Math.floor(Math.random()*a.length)];
function burst(t,sub){const b=document.createElement('div');b.className='burst';b.innerHTML=esc(t)+(sub?'<div style="font-size:18px;color:#2b2d42">'+esc(sub)+'</div>':'');
 b.style.left=(8+Math.random()*55)+'vw';b.style.top=(14+Math.random()*50)+'vh';document.body.appendChild(b);setTimeout(()=>b.remove(),1400)}
const tagFor=m=>{const d=Math.abs((m.at||0)-(m.bt||0));return d>=4?'BAM!':d>=2?'POW!':d>=0.8?'ZAP!':'PHEW!'};
function connect(){if(es||!T)return;tid=T.id;es=new EventSource(`/events/${T.id}?after=${T.seq||0}`);
 es.onmessage=e=>{const ev=JSON.parse(e.data);
  if(ev.type==='turn_start'){const t={id:ev.turn.id,sp:ev.turn.speaker,t:'',cur:true};(cm[ev.turn.match_id]??=[]).push(t);turnIdx[t.id]=t;sched()}
  else if(ev.type==='delta'){cps+=ev.text.length;const t=turnIdx[ev.turn_id];if(t){t.t+=ev.text;sched()}}
  else if(ev.type==='turn_end'){const t=turnIdx[ev.turn?.id];if(t){t.t=ev.turn.text||t.t;t.cur=false;sched()}}
  else if(ev.type==='match'){const st=ev.match.state;if(st==='done'){burst(pick(['BAM!','POW!','WHAM!','KAPOW!','ZAP!','BOOM!']),'match decided')}else if(st==='failed')burst('OOPS!','match failed');tick()}
  else if(ev.type==='tournament'||ev.type==='score')tick()};
 es.onerror=()=>{};}
function sched(){if(!pend){pend=true;requestAnimationFrame(()=>{pend=false;renderLive()})}}
const who=(m,sp)=>sp==='A'?m.a:sp==='B'?m.b:sp==='commentator'?'Commentator':'Judge';
function renderLive(){if(!T)return;const L=T.matches.filter(m=>m.state==='live'),on=L.length>0;
 $('live').className=on?'':'off';$('live').lastChild.textContent=on?`LIVE · ${L.length} in play`:(T.status==='done'?'FINISHED':'IDLE');
 const keep={};document.querySelectorAll('.lvc .tx').forEach(x=>keep[x.dataset.m]=x.scrollHeight-x.scrollTop-x.clientHeight<30);
 $('lv').innerHTML=L.length?L.map(m=>{const ts=(cm[m.id]||[]).slice(-4);return`<div class=lvc data-mid="${m.id}"><div class=hd><span class="pill s-live">LIVE</span><b>${esc(m.label)}</b><span class=w>${esc(m.a)}</span> v <span class=w>${esc(m.b)}</span></div><div class=tx data-m="${m.id}">${ts.length?ts.map(t=>`<span class=tn>${esc(who(m,t.sp))}:</span> <span class="${t.cur?'cur':''}">${esc(t.t)}</span>\n`).join(''):'<span class=l>waiting for the first words…</span>'}</div></div>`}).join(''):'nothing in play';
 document.querySelectorAll('.lvc .tx').forEach(x=>{if(keep[x.dataset.m]!==false)x.scrollTop=x.scrollHeight})}
function render(d){D=d;const g=d.gpu||{},i=d.intake||{},st=i.steps||{},c=d.candidates||{};T=d.tournament;
 $('sub').textContent=(d.position||'')+' · updated '+new Date().toLocaleTimeString();
 const step=(n,k)=>{const s=st[k]||{};return`<div class=row><span>${n}</span><span>${s.done??0}/${i.total??0}${s.flagged?` · ${s.flagged} flagged`:''}</span></div>${bar(s.done||0,i.total||0)}`};
 const done=T?T.matches.filter(m=>m.state==='done').length:0,tot=T?T.entrants.length-1:0;
 $('top').innerHTML=`<div class=card><h2>Services</h2><div class=row><span>${dot(d.api?.ok)}API</span></div><div class=row><span>${dot(d.ocr?.ok)}OCR</span><span>${esc(d.ocr?.device||'')}</span></div><div class=row><span>${dot(d.llm?.status=='ok')}Model</span></div></div>
 <div class=card><h2>GPU</h2><div class=big>${g.util??'–'}%</div><div class=sub>${g.used??'–'}/${g.total??'–'} MB · ${g.temp??'–'}°C</div>${bar(g.used||0,g.total||1)}</div>
 <div class=card><h2>Extraction · ${esc(i.state||'')}</h2>${step('Read','read')}${step('Details','details')}${step('Check','check')}</div>
 <div class=card><h2>Tournament</h2><div class=big>${done}/${tot||'–'}</div><div class=sub>duels played incl. reused ♻ · ${c.total??0} candidates</div>${bar(done,tot)}</div>`;
 if(!T)return;connect();renderLive();
 const curSt=Math.max(...T.matches.map(stg));if(lastStage&&curSt>lastStage)burst('WHOOSH!','stage '+curSt);lastStage=curSt;
 if(T.status==='done'&&T.winner&&!crowned){crowned=true;burst('KA-BOOM!','🏆 '+T.winner);setTimeout(()=>burst('CHAMPION!',T.winner),700)}
 const stages=[...new Set(T.matches.map(stg))].sort((a,b)=>a-b),cur=Math.max(...stages);if(sel===null||!stages.includes(sel))sel=cur;
 $('tabs').innerHTML=stages.map(s=>{const ms=T.matches.filter(m=>stg(m)===s),dn=ms.filter(m=>m.state==='done').length;return`<button class="${s===sel?'on':''}" data-s="${s}">Stage ${s} · ${dn}/${ms.length}</button>`}).join('');
 $('tabs').onclick=e=>{if(e.target.dataset.s){sel=+e.target.dataset.s;render(D)}};
 const rows=T.matches.filter(m=>stg(m)===sel).sort((a,b)=>heat(a)-heat(b));
 $('fx').innerHTML='<tr><th>Heat<th>Team A<th>Team B<th class=n>A<th class=n>B<th>Result<th>State</tr>'+rows.map(m=>{const aw=m.winner_id&&m.winner_id===m.a_id,bw=m.winner_id&&m.winner_id===m.b_id;
  return`<tr data-mid="${m.id}" class="${m.state==='live'?'lv':''}"><td>${heat(m)}${m.label.includes('earlier')?' ♻':''}<td class="${aw?'w':bw?'l':''}">${esc(m.a)}<td class="${bw?'w':aw?'l':''}">${esc(m.b)}<td class="n ${aw?'w':''}">${m.at??''}<td class="n ${bw?'w':''}">${m.bt??''}<td>${m.winner?esc(m.winner)+' by '+Math.abs((m.at||0)-(m.bt||0)).toFixed(2)+'<span class=tag>'+tagFor(m)+'</span>':''}<td><span class="pill s-${m.state}">${m.state}</span>${m.error?' <small class=l>'+esc(m.error)+'</small>':''}</tr>`}).join('');
 const H=T.matches.filter(m=>m.state==='done').sort((a,b)=>(b.fin||'').localeCompare(a.fin||''));$('hn').textContent='· '+H.length+' played';
 $('hs').innerHTML=H.length?H.map(m=>{const aw=m.winner_id===m.a_id;return`<div class=hist data-mid="${m.id}"><b>${esc(m.label)}</b> <span class=l>${m.fin?new Date(m.fin).toLocaleTimeString():''}</span><br><span class="${aw?'w':'l'}">${esc(m.a)} ${m.at??''}</span> v <span class="${aw?'l':'w'}">${esc(m.b)} ${m.bt??''}</span> → <b>${esc(m.winner||'')}</b><span class=tag>${tagFor(m)}</span><div class=sm>${esc(m.sum)}</div></div>`}).join(''):'<span class=l>no matches finished yet</span>';
 const S={};T.entrants.forEach(e=>S[e.id]={n:e.name,seed:e.seed,p:0,wins:0,out:null,pf:0,pa:0});
 T.matches.filter(m=>m.state==='done'&&m.winner_id).forEach(m=>{const w=S[m.winner_id],l=S[m.winner_id===m.a_id?m.b_id:m.a_id];if(!w||!l)return;w.p++;l.p++;w.wins++;l.out=stg(m);
  const wt=m.winner_id===m.a_id?[m.at,m.bt]:[m.bt,m.at];w.pf+=wt[0]||0;w.pa+=wt[1]||0;l.pf+=wt[1]||0;l.pa+=wt[0]||0});
 if(!MAP&&!loadingMap&&D.role_id){loadingMap=true;loadMap().finally(()=>loadingMap=false)}F=computeForm()||F;
 const q=$('q').value.toLowerCase(),list=Object.entries(S).map(([id,x])=>({id,...x,form:F?F.S[id]:0,st:id===T.winner_id?'Champion':x.out?`Out · stage ${x.out}`:(T.status==='done'?'Bye':'In')})).filter(x=>x.n.toLowerCase().includes(q));
 list.sort((a,b)=>sortk==='n'?sortd*a.n.localeCompare(b.n):sortd*((a[sortk]??0)-(b[sortk]??0))||a.seed-b.seed);
 $('cd').innerHTML='<tr><th data-k=seed class=n>Seed<th data-k=n>Candidate<th data-k=p class=n>P<th data-k=wins class=n>W<th class=n>Runs for<th class=n>Against<th data-k=form class=n>Form<th>Status</tr>'+list.map(x=>`<tr><td class=n>${x.seed}<td class="${x.st==='Champion'?'w':''}">${esc(x.n)}<td class=n>${x.p}<td class=n>${x.wins}<td class=n>${x.pf.toFixed(1)}<td class=n>${x.pa.toFixed(1)}<td class=n>${F?Math.round(F.S[x.id]??1500):''}<td><span class="pill ${x.st==='Champion'?'champ':x.st==='In'?'in':'out'}">${x.st}</span></tr>`).join('')}
let F=null,loadingMap=false;
function subgroups(k){const P=MAP.points,X=P.map(p=>[p.x,p.y,p.z||0]),d2=(a,b)=>(a[0]-b[0])**2+(a[1]-b[1])**2+(a[2]-b[2])**2;
 let C=[X[0]];while(C.length<k){let bi=0,bd=-1;X.forEach((x,i)=>{const m=Math.min(...C.map(c=>d2(x,c)));if(m>bd){bd=m;bi=i}});C.push(X[bi])}
 let as=new Array(X.length).fill(0);for(let it=0;it<15;it++){as=X.map(x=>{let bi=0,bd=1e9;C.forEach((c,i)=>{const d=d2(x,c);if(d<bd){bd=d;bi=i}});return bi});
  C=C.map((c,i)=>{const m=X.filter((_,j)=>as[j]===i);return m.length?[0,1,2].map(a=>m.reduce((s,v)=>s+v[a],0)/m.length):c})}
 const of={};P.forEach((p,i)=>of[p.application_id]=as[i]);
 const cl=MAP.clusters||[],par=C.map((_,i)=>{const cnt={};P.forEach((p,j)=>{if(as[j]===i)cnt[p.cluster_id]=(cnt[p.cluster_id]||0)+1});const b=Object.entries(cnt).sort((a,b)=>b[1]-a[1])[0];return b?(cl.find(c=>c.id===b[0])?.label||''):''});
 return{of,cent:C,par,k}}
// Form = win/lose signal (Elo-style rating with margin) blended with the semantic neighbourhood (nearest candidates on the map).
// A candidate with few games leans on the results of the people who read most like them; with many games, on their own record.
function computeForm(){if(!T||!MAP||!MAP.points)return null;const R={},N={},Wn={},Ln={};T.entrants.forEach(e=>{R[e.id]=1500;N[e.id]=0;Wn[e.id]=0;Ln[e.id]=0});
 const cl={};MAP.points.forEach(p=>cl[p.application_id]=p.cluster_id);const cross={};
 T.matches.filter(m=>m.state==='done'&&m.winner_id).sort((a,b)=>(a.fin||'').localeCompare(b.fin||'')).forEach(m=>{const a=m.a_id,b=m.b_id;if(!(a in R)||!(b in R))return;
  const ea=1/(1+Math.pow(10,(R[b]-R[a])/400)),sa=m.winner_id===a?1:0,mu=1+Math.min(1,Math.abs((m.at||0)-(m.bt||0))/8);R[a]+=32*mu*(sa-ea);R[b]+=32*mu*((1-sa)-(1-ea));N[a]++;N[b]++;
  const w=m.winner_id,l=w===a?b:a;Wn[w]++;Ln[l]++;if(cl[w]!==cl[l]){const k=cl[w]+'>'+cl[l];cross[k]=(cross[k]||0)+1}});
 const P=MAP.points,S={},prior={},LAM=2;
 P.forEach(p=>{const nb=P.filter(q=>q!==p&&(N[q.application_id]||0)>0).map(q=>({q,d:Math.hypot(p.x-q.x,p.y-q.y,(p.z||0)-(q.z||0))})).sort((u,v)=>u.d-v.d).slice(0,8);
  let ws=0,rs=0;nb.forEach(o=>{const w=1/(o.d+0.03);ws+=w;rs+=w*R[o.q.application_id]});prior[p.application_id]=ws?rs/ws:1500;
  const n=N[p.application_id]||0,r=R[p.application_id]??1500;S[p.application_id]=(n*r+LAM*prior[p.application_id])/(n+LAM)});
 const alive=P.filter(p=>{const st=statusOf(p.application_id)[0];return st==='Still in'||st==='Champion'}),Z=alive.reduce((a,p)=>a+Math.exp((S[p.application_id]-1500)/150),0)||1,chance={};
 alive.forEach(p=>chance[p.application_id]=Math.exp((S[p.application_id]-1500)/150)/Z);
 return{R,N,S,prior,chance,alive,cross,W:Wn,L:Ln}}
const hue=t=>{t=Math.max(-1,Math.min(1,t));const lerp=(a,b,u)=>a.map((v,i)=>Math.round(v+(b[i]-v)*u)),lo=[255,107,107],mid=[255,224,102],hi=[81,207,102],c=t<0?lerp(lo,mid,t+1):lerp(mid,hi,t);return`rgb(${c})`};
const PAL=['#4dabf7','#f76707','#51cf66','#cc5de8','#fcc419','#ff6b6b','#20c997','#845ef7'];let MAP=null,mpts=[],hov=null;
async function loadMap(){if(!D?.role_id)return;try{MAP=await (await fetch('/api/positions/'+D.role_id+'/map')).json();drawMap()}catch(e){}}
function statusOf(id){if(!T)return['—','#adb5bd'];if(id===T.winner_id)return['Champion','#ffd43b'];const e=T.entrants.some(x=>x.id===id);if(!e)return['Not entered','#adb5bd'];
 let out=null;T.matches.filter(m=>m.state==='done'&&m.winner_id&&(m.a_id===id||m.b_id===id)&&m.winner_id!==id).forEach(m=>out=stg(m));return out?['Out · stage '+out,'#ff8787']:['Still in','#51cf66']}
function drawMap(){if(!MAP||!MAP.points)return;const c=$('cv'),x=c.getContext('2d'),W=c.width,H=c.height,P=30,mode=$('mc').value,cl=MAP.clusters||[],ci={};SGc=mode==='subgroup'?subgroups(+$('ks').value):null;cl.forEach((k,i)=>ci[k.id]=i);
 x.clearRect(0,0,W,H);const xs=MAP.points.map(p=>p.x),ys=MAP.points.map(p=>p.y),mnx=Math.min(...xs),mxx=Math.max(...xs),mny=Math.min(...ys),mxy=Math.max(...ys);
 mpts=MAP.points.map(p=>({p,px:P+(p.x-mnx)/((mxx-mnx)||1)*(W-2*P),py:P+(p.y-mny)/((mxy-mny)||1)*(H-2*P)}));
 x.setLineDash([4,5]);x.strokeStyle='#ced4da';for(let i=1;i<6;i++){x.beginPath();x.moveTo(P+i*(W-2*P)/6,P);x.lineTo(P+i*(W-2*P)/6,H-P);x.moveTo(P,P+i*(H-2*P)/6);x.lineTo(W-P,P+i*(H-2*P)/6);x.stroke()}x.setLineDash([]);
 mpts.forEach(o=>{const st=statusOf(o.p.application_id),col=mode==='status'?st[1]:mode==='subgroup'&&SGc?PAL[SGc.of[o.p.application_id]%PAL.length]:mode==='form'&&F?hue((F.S[o.p.application_id]-1500)/45):PAL[ci[o.p.cluster_id]%PAL.length]||'#999',ent=st[0]!=='Not entered',r=st[0]==='Champion'?11:ent?7:4.5;
  x.beginPath();x.arc(o.px,o.py,r,0,7);x.fillStyle=col;x.globalAlpha=ent||mode==='status'?1:.75;x.fill();x.globalAlpha=1;x.lineWidth=ent?2.5:1;x.strokeStyle='#2b2d42';x.stroke();o.st=st;o.r=r;o.col=col});

 const lab=SGc?SGc.cent.map((c3,i)=>({x:c3[0],y:c3[1],z:c3[2],text:'S'+(i+1)+' '+SGc.par[i],col:PAL[i%PAL.length]})):cl.map((k,i)=>{const m=MAP.points.filter(p=>p.cluster_id===k.id);return{x:m.reduce((a,p)=>a+p.x,0)/(m.length||1),y:m.reduce((a,p)=>a+p.y,0)/(m.length||1),z:m.reduce((a,p)=>a+(p.z||0),0)/(m.length||1),text:k.label,col:PAL[i%PAL.length]}});
 lab.forEach(l=>{const px=P+(l.x-mnx)/((mxx-mnx)||1)*(W-2*P),py=P+(l.y-mny)/((mxy-mny)||1)*(H-2*P);x.font='15px Excalifont,"Comic Sans MS",cursive';x.lineWidth=4;x.strokeStyle='#fff';x.strokeText(l.text,px-30,py);x.fillStyle='#2b2d42';x.fillText(l.text,px-30,py)});
 const ok3=!!(window.M3&&window.M3.ok);$('b3').disabled=!ok3;$('m3n').textContent=ok3?'':'(3D needs WebGL: not available here)';
 $('cv').style.display=view3d&&ok3?'none':'';$('c3').style.display=view3d&&ok3?'block':'none';
 if(view3d&&ok3)window.M3.set(mpts.map(o=>({x:o.p.x,y:o.p.y,z:o.p.z||0,col:o.col,r:o.r,ent:o.st[0]!=='Not entered',name:o.p.name+' · '+o.st[0]})),lab);
 if(hov){x.font='14px Excalifont,"Comic Sans MS",cursive';const t=hov.p.name+' · '+hov.st[0],w=x.measureText(t).width+14;x.fillStyle='#fff';x.strokeStyle='#2b2d42';x.lineWidth=2;
  const bx=Math.min(hov.px+10,W-w-4),by=Math.max(hov.py-34,4);x.fillRect(bx,by,w,24);x.strokeRect(bx,by,w,24);x.fillStyle='#2b2d42';x.fillText(t,bx+7,by+17)}
 $('mn').textContent='· '+MAP.points.length+' candidates · '+cl.length+' clusters · big outlined dots entered the tournament';
 const cnt={};MAP.points.forEach(p=>{const s=statusOf(p.application_id)[0];(cnt[p.cluster_id]??={})[s]=(cnt[p.cluster_id][s]||0)+1});
 $('lg').innerHTML=whoWins(mode)+subTable()+(mode==='status'?['Champion','Still in','Out · stage','Not entered'].map(k=>`<div class=row><span>${esc(k)}</span></div>`).join('')+'<div class=sub>Dots turn red as candidates are knocked out.</div>':
  cl.map((k,i)=>{const n=MAP.points.filter(p=>p.cluster_id===k.id).length,live=Object.entries(cnt[k.id]||{}).filter(([s])=>s==='Still in'||s==='Champion').reduce((a,[,v])=>a+v,0);
  return`<div class=card style="margin-bottom:10px;background:#fff"><div class=row><b><span class=dot style="background:${PAL[i%PAL.length]}"></span>${esc(k.label)}</b><span>${n} · ${live} alive</span></div><div class=sub style="margin:2px 0">${esc(k.description||'')}</div><small class=l>${(k.terms||[]).slice(0,8).map(esc).join(' · ')}</small></div>`}).join('')+(MAP.insights||[]).map(t=>`<div class=sub>💡 ${esc(t)}</div>`).join(''))}
function subTable(){if(!SGc||!F)return'';const P=MAP.points;
 const rows=SGc.cent.map((_,i)=>{const mem=P.filter(p=>SGc.of[p.application_id]===i),al=mem.filter(p=>F.alive.includes(p)),w=mem.reduce((a,p)=>a+(F.W[p.application_id]||0),0),l=mem.reduce((a,p)=>a+(F.L[p.application_id]||0),0),avg=mem.reduce((a,p)=>a+F.S[p.application_id],0)/(mem.length||1),ch=al.reduce((a,p)=>a+(F.chance[p.application_id]||0),0);
  const ex=mem.slice(0,3).map(p=>esc(p.name)).join(', ');return`<tr><td><span class=dot style="background:${PAL[i%PAL.length]}"></span>S${i+1} · ${esc(SGc.par[i])}<br><small class=l>${ex}</small><td class=n>${al.length}/${mem.length}<td class=n>${w}–${l}<td class=n style="color:${avg>=1500?'#0b7a3b':'#c92a2a'}">${avg>=1500?'▲':'▼'} ${Math.round(avg)}<td class=n><b>${(100*ch).toFixed(0)}%</b></tr>`}).join('');
 return`<div class=card style="background:#f3f0ff;margin-bottom:10px"><h2>Subgroups (k-means on the map)</h2><table><tr><th>Subgroup<th class=n>Alive<th class=n>W–L<th class=n>Form<th class=n>Title share</tr>${rows}</table></div>`}
function whoWins(mode){F=computeForm();if(!F)return'';const cl=MAP.clusters||[],nm={};cl.forEach(k=>nm[k.id]=k.label);const A=F.alive,byId=Object.fromEntries(MAP.points.map(p=>[p.application_id,p]));
 const fav=[...A].sort((a,b)=>F.S[b.application_id]-F.S[a.application_id]).slice(0,8),risk=[...A].filter(p=>(F.N[p.application_id]||0)>0).sort((a,b)=>F.S[a.application_id]-F.S[b.application_id]).slice(0,5);
 const crows=cl.map((k,i)=>{const mem=MAP.points.filter(p=>p.cluster_id===k.id),al=mem.filter(p=>A.includes(p)),w=mem.reduce((a,p)=>a+(F.W[p.application_id]||0),0),l=mem.reduce((a,p)=>a+(F.L[p.application_id]||0),0),
   avg=mem.reduce((a,p)=>a+F.S[p.application_id],0)/(mem.length||1),ch=al.reduce((a,p)=>a+(F.chance[p.application_id]||0),0);
  return`<tr><td><span class=dot style="background:${PAL[i%PAL.length]}"></span>${esc(k.label)}<td class=n>${al.length}/${mem.length}<td class=n>${w}–${l}<td class=n style="color:${avg>=1500?'#0b7a3b':'#c92a2a'}">${avg>=1500?'▲':'▼'} ${Math.round(avg)}<td class=n><b>${(100*ch).toFixed(0)}%</b></tr>`}).join('');
 const xs=Object.entries(F.cross).map(([k,v])=>{const[a,b]=k.split('>');return`${esc(nm[a]||'?')} beat ${esc(nm[b]||'?')} ${v}×`}).join(' · ');
 const nm1=p=>esc(byId[p.application_id]?.name||'');
 return`<div class=card style="background:#f3fff3;margin-bottom:10px"><h2>Who seems to be winning</h2><div class=sub>Form = results (rating with margin) blended with the results of semantically similar CVs. Early on, unplayed candidates borrow their neighbours' record.</div>
 <table><tr><th>Cluster<th class=n>Alive<th class=n>W–L<th class=n>Form<th class=n>Title share</tr>${crows}</table>
 <div class=sub style="margin-top:6px">Head to head between clusters: ${xs||'no cross-cluster duels yet'}</div>
 <h2 style="margin-top:10px">Favourites</h2>${fav.map(p=>`<div class=row><span>${nm1(p)}</span><span><b>${(100*F.chance[p.application_id]).toFixed(1)}%</b> <small class=l>form ${Math.round(F.S[p.application_id])} · ${F.N[p.application_id]||0} played</small></span></div>`).join('')}
 <h2 style="margin-top:10px">Under pressure (alive, weakest form)</h2>${risk.map(p=>`<div class=row><span>${nm1(p)}</span><span class=l>form ${Math.round(F.S[p.application_id])}</span></div>`).join('')||'<div class=sub>nobody has played yet</div>'}</div>`}
$('cv').onmousemove=e=>{const r=$('cv').getBoundingClientRect(),sx=$('cv').width/r.width,mx=(e.clientX-r.left)*sx,my=(e.clientY-r.top)*sx;let b=null,bd=1e9;mpts.forEach(o=>{const d=(o.px-mx)**2+(o.py-my)**2;if(d<bd&&d<200){bd=d;b=o}});if(b!==hov){hov=b;drawMap()}};
$('mc').onchange=drawMap;$('ks').onchange=()=>{$('mc').value='subgroup';drawMap()};$('b3').onclick=()=>{view3d=!view3d;$('b3').textContent=view3d?'2D view':'3D view';drawMap()};window.addEventListener('m3hover',e=>{const t=$('m3n');t.textContent=e.detail?e.detail.name:''});$('vt').onclick=e=>{const v=e.target.dataset.v;if(!v)return;document.querySelectorAll('#vt button').forEach(b=>b.classList.toggle('on',b.dataset.v===v));$('v1').style.display=v==='1'?'':'none';$('v2').style.display=v==='2'?'':'none';if(v==='2')loadMap()};
setInterval(()=>{if($('v2').style.display!=='none')loadMap()},6000);
let D=null,rp=null;
$('st').onclick=e=>{const k=e.target.closest('button')?.dataset.s;if(!k)return;document.querySelectorAll('#st button').forEach(b=>b.classList.toggle('on',b.dataset.s===k));['fx','hs','cd'].forEach(x=>$('p_'+x).style.display=x===k?'':'none')};
function closeM(){$('mo').style.display='none';rp&&clearInterval(rp)}
$('mo').onclick=e=>{if(e.target.id==='mo'||e.target.classList.contains('x'))closeM()};addEventListener('keydown',e=>{if(e.key==='Escape')closeM()});
document.addEventListener('click',e=>{const r=e.target.closest('[data-mid]');if(r&&!e.target.closest('.tx'))openM(r.dataset.mid)});
async function openM(id){const m=T?.matches.find(x=>x.id===id);if(!m)return;$('mo').style.display='flex';$('md').innerHTML='<div class=sub>loading the replay…</div>';
 const d=await (await fetch('/match/'+id)).json();if(d._error){$('md').innerHTML='<button class=x>close</button>could not load: '+esc(d._error);return}
 const sc=d.scores||[],tt=d.turns||[],tw=sc.reduce((a,c)=>a+c.weight,0)||1,mx=Math.max(10,...sc.flatMap(c=>[c.a,c.b])),aw=m.winner_id===m.a_id,decided=m.state==='done'&&m.winner_id;
 const wa=sc.reduce((a,c)=>a+c.a*c.weight,0)/tw,wb=sc.reduce((a,c)=>a+c.b*c.weight,0)/tw,wonA=sc.filter(c=>c.a>c.b),wonB=sc.filter(c=>c.b>c.a);
 const swing=[...sc].sort((x,y)=>Math.abs(y.a-y.b)*y.weight-Math.abs(x.a-x.b)*x.weight)[0],cmt=[...tt].reverse().find(t=>t.sp==='commentator');
 const nm=sp=>sp==='A'?m.a:sp==='B'?m.b:sp==='commentator'?'Commentator':'Judge';
 const why=decided?`<div class=why><b>Why ${esc(m.winner)} won</b><br>Weighted score ${wa.toFixed(2)} to ${wb.toFixed(2)} (margin ${Math.abs(wa-wb).toFixed(2)}<span class=tag>${tagFor({at:wa,bt:wb})}</span>). ${esc(m.a)} took ${wonA.length} of ${sc.length} categories, ${esc(m.b)} took ${wonB.length}.`+(swing?` Biggest swing: <b>${esc(swing.cat)}</b> (weight ${swing.weight}) — ${esc(m.a)} ${swing.a} vs ${esc(m.b)} ${swing.b}.`:'')+(cmt?`<br><i>${esc(cmt.text)}</i>`:'')+(m.sum?`<br><small>${esc(m.sum)}</small>`:'')+`</div>`:`<div class=why>${m.state==='live'?'In play — scores appear as the judges finish each category.':esc(m.state)}</div>`;
 const q=t=>t.qt?` · evidence quotes verified ${t.qv}/${t.qt}`:'';
 $('md').innerHTML=`<button class=x>close ✕</button><h3>${esc(m.label)}</h3><div class=sub>${esc(m.a)} <b>${wa.toFixed(2)}</b> v <b>${wb.toFixed(2)}</b> ${esc(m.b)} · ${decided?'winner '+esc(m.winner):esc(m.state)}</div>`+why+
 '<h2>Category scores</h2>'+(sc.map(c=>`<div class=cat><span>${esc(c.cat)} <small class=l>×${c.weight}</small></span><div class=cb><i style="width:${100*c.a/mx}%"></i><b>${c.a}</b></div><div class="cb bb"><i style="width:${100*c.b/mx}%"></i><b>${c.b}</b></div><span class="${c.w==='A'?'w':c.w==='B'?'w':'l'}">${c.w==='A'?'A':c.w==='B'?'B':'tie'}</span></div>`).join('')||'<div class=sub>no scores recorded</div>')+
 `<h2 style="margin-top:12px">Replay <button class=x style="background:#4dabf7" id=pl>▶ play</button></h2><div id=tl>`+(tt.map(t=>`<div class="tr ${t.sp==='A'?'A':t.sp==='B'?'B':t.sp==='commentator'?'C':'J'}"><small>${esc(nm(t.sp))}${t.cat?' · '+esc(t.cat):''}${q(t)}</small><span>${esc(t.text)}</span></div>`).join('')||'<div class=sub>no transcript saved for this match</div>')+'</div>';
 $('pl').onclick=()=>{rp&&clearInterval(rp);const els=[...document.querySelectorAll('#tl .tr')],full=els.map(e=>e.lastChild.textContent);els.forEach(e=>{e.style.display='none';e.lastChild.textContent=''});let i=0,c=0;
  rp=setInterval(()=>{if(i>=els.length){clearInterval(rp);return}const e=els[i];e.style.display='';c+=6;e.lastChild.textContent=full[i].slice(0,c);e.scrollIntoView({block:'nearest'});if(c>=full[i].length){i++;c=0}},30)}}
$('cd').onclick=e=>{const k=e.target.dataset?.k;if(k){sortd=sortk===k?-sortd:-1;sortk=k;render(D)}};$('q').oninput=()=>D&&render(D);
async function tick(){try{render(await (await fetch('/state')).json())}catch(e){$('sub').textContent='monitor server unreachable'}}
tick();setInterval(tick,4000);
</script>
<script type=module>
try{const THREE=await import('https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js');const {OrbitControls}=await import('https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/controls/OrbitControls.js');
 const cv=document.getElementById('c3'),ren=new THREE.WebGLRenderer({canvas:cv,antialias:true});ren.setClearColor(0xffffff);
 const scene=new THREE.Scene(),cam=new THREE.PerspectiveCamera(50,1,.1,500);cam.position.set(0,12,42);const ctl=new OrbitControls(cam,cv);ctl.enableDamping=true;ctl.autoRotate=true;ctl.autoRotateSpeed=.7;cv.addEventListener('pointerdown',()=>ctl.autoRotate=false);
 scene.add(new THREE.AmbientLight(0xffffff,.8));const dl=new THREE.DirectionalLight(0xffffff,.9);dl.position.set(10,20,15);scene.add(dl);
 const box=new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(30,30,30)),new THREE.LineBasicMaterial({color:0xced4da}));scene.add(box);
 let grp=new THREE.Group(),meshes=[],data=[];scene.add(grp);const S=30;
 const txt=(t,col)=>{const c=document.createElement('canvas');c.width=512;c.height=96;const x=c.getContext('2d');x.font='700 38px Excalifont,Comic Sans MS,cursive';x.textAlign='center';x.lineWidth=8;x.strokeStyle='#fff';x.strokeText(t,256,60);x.fillStyle=col;x.fillText(t,256,60);return new THREE.CanvasTexture(c)};
 window.M3={ok:true,set(pts,labels){scene.remove(grp);grp=new THREE.Group();scene.add(grp);data=pts;
  const mn=[0,1,2].map(a=>Math.min(...pts.map(p=>[p.x,p.y,p.z][a]))),mx=[0,1,2].map(a=>Math.max(...pts.map(p=>[p.x,p.y,p.z][a]))),f=(v,a)=>((v-mn[a])/((mx[a]-mn[a])||1)-.5)*S;
  const g=new THREE.SphereGeometry(1,14,14),m=new THREE.InstancedMesh(g,new THREE.MeshStandardMaterial({roughness:.5,metalness:.1}),pts.length),o=new THREE.InstancedMesh(g,new THREE.MeshBasicMaterial({color:0x2b2d42,side:THREE.BackSide}),pts.length),M=new THREE.Matrix4(),col=new THREE.Color();
  pts.forEach((p,i)=>{const r=p.r*.13,pos=[f(p.x,0),f(p.y,1),f(p.z,2)];M.makeScale(r,r,r).setPosition(...pos);m.setMatrixAt(i,M);M.makeScale(r*1.25,r*1.25,r*1.25).setPosition(...pos);o.setMatrixAt(i,M);col.set(p.col);m.setColorAt(i,col);p.pos=pos});
  grp.add(m,o);meshes=[m];labels.forEach(l=>{const s=new THREE.Sprite(new THREE.SpriteMaterial({map:txt(l.text,'#2b2d42'),depthTest:false}));s.scale.set(11,2,1);s.position.set(f(l.x,0),f(l.y,1)+2.5,f(l.z,2));grp.add(s)})}};
 const ray=new THREE.Raycaster(),mv=new THREE.Vector2();cv.addEventListener('pointermove',e=>{const r=cv.getBoundingClientRect();mv.set((e.clientX-r.left)/r.width*2-1,-((e.clientY-r.top)/r.height)*2+1);ray.setFromCamera(mv,cam);const h=meshes.length?ray.intersectObjects(meshes)[0]:null;window.dispatchEvent(new CustomEvent('m3hover',{detail:h?data[h.instanceId]:null}))});
 const size=()=>{const w=cv.clientWidth,h=cv.clientHeight;if(w&&(cv.width!==w||cv.height!==h)){ren.setSize(w,h,false);cam.aspect=w/h;cam.updateProjectionMatrix()}};
 (function loop(){if(cv.style.display==='block'){size();ctl.update();ren.render(scene,cam)}requestAnimationFrame(loop)})();
}catch(e){window.M3={ok:false}}
</script>"""


class H(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/state":
            body, ctype = json.dumps(state()).encode(), "application/json"
        elif self.path.startswith("/events/"):          # live stream: relay the API's server-sent events
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("cache-control", "no-cache")
            self.end_headers()
            try:
                with urllib.request.urlopen(API + "/tournaments/" + self.path[8:].split("?")[0] + "/events"
                                            + ("?" + self.path.split("?")[1] if "?" in self.path else ""), timeout=3600) as r:
                    while chunk := r.readline():
                        self.wfile.write(chunk)
                        self.wfile.flush()
            except Exception:  # noqa: BLE001  client left or the run ended
                pass
            return
        elif self.path.startswith("/match/"):
            body, ctype = json.dumps(match_detail(self.path[7:].split("?")[0])).encode(), "application/json"
        elif self.path.startswith("/api/"):             # read-only passthrough for the page
            body, ctype = json.dumps(get(API + self.path[4:], 20)).encode(), "application/json"
        else:
            body, ctype = PAGE.encode(), "text/html"
        self.send_response(200)
        self.send_header("content-type", ctype + "; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8210
    print(f"monitor on http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()

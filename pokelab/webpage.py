"""Showdown-styled page for the browser interface.

Visual language borrowed from the Pokemon Showdown client: the blue gradient
topbar with tab strip, beige/grey body, inset panels with 1px borders and soft
gradients, chunky bevelled buttons, and the right-hand log column.
"""

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<title>PokeLab</title><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{
  /* topbar */
  --top1:#5a8ab8; --top2:#3d6c99; --top3:#2b5178; --topline:#1d3a58;
  --tab1:#5c88b0; --tab2:#3f668f; --tabline:#2a4c70; --tabtext:#dbe7f2;
  /* body */
  --bg1:#2c3a4b; --bg2:#1f2b39;
  --panel1:#3e5066; --panel2:#334354; --panelline:#5b7089; --panelin:#202b38;
  --ink:#eaf0f6; --mut:#a7b6c7; --dim:#8697a9;
  /* buttons: light bevels, dark text, as in the client */
  --btn1:#fbfcfd; --btn2:#c9d4e0; --btnline:#7f8c9b;
  --btnh1:#ffffff; --btnh2:#dbe4ee;
  --pri1:#8fb9e0; --pri2:#4a7cab; --priline:#2f577d;
  --dgr1:#e8a0a0; --dgr2:#bf5a5a; --dgrline:#8f3f3f;
  /* log */
  --log:#141a21; --logline:#0d1218; --logfg:#c6d3e0;
  --good:#7ec98a; --bad:#f0868f; --warn:#e8be6a; --link:#8ab4e8;
}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;font:12px/1.5 Verdana,Helvetica,Arial,sans-serif;color:var(--ink);
  background:linear-gradient(to bottom,var(--bg1),var(--bg2)) fixed}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
code{font:11px Consolas,monospace;background:#26303b;padding:1px 4px;border-radius:3px}

/* ---------- topbar ---------- */
.topbar{height:46px;display:flex;align-items:flex-end;padding:0 10px;gap:1px;
  background:linear-gradient(to bottom,var(--top1) 0%,var(--top2) 55%,var(--top3) 100%);
  border-bottom:1px solid var(--topline);
  box-shadow:0 1px 4px rgba(0,0,0,.45);position:sticky;top:0;z-index:30}
.brand{display:flex;flex-direction:column;justify-content:center;height:46px;
  padding:0 16px 0 2px;line-height:1}
.brand .n1{font:italic 900 17px Verdana,sans-serif;color:#fff;letter-spacing:-.5px;
  text-shadow:0 1px 2px rgba(0,0,0,.55)}
.brand .n2{font:900 8px Verdana,sans-serif;letter-spacing:3.5px;color:#cfe2f5;
  margin-top:2px;text-shadow:0 1px 1px rgba(0,0,0,.5)}
.tab{background:linear-gradient(to bottom,var(--tab1),var(--tab2));
  color:var(--tabtext);border:1px solid var(--tabline);border-bottom:none;
  border-radius:6px 6px 0 0;padding:7px 16px 8px;cursor:pointer;font-size:12px;
  margin-bottom:-1px;white-space:nowrap;user-select:none;
  box-shadow:0 1px 0 rgba(255,255,255,.18) inset}
.tab:hover{background:linear-gradient(to bottom,#6f9ac1,#4e78a1);color:#fff}
.tab.on{background:linear-gradient(to bottom,#87b3da,#5f8fbc);color:#0f2438;
  font-weight:bold;border-color:#3f6c96;text-shadow:0 1px 0 rgba(255,255,255,.45);
  box-shadow:0 1px 0 rgba(255,255,255,.5) inset}
.topright{margin-left:auto;padding-bottom:8px;display:flex;gap:6px;align-items:center}
.pill{font-size:10px;padding:3px 10px;border-radius:11px;border:1px solid #1c3853;
  background:#2a4a6b;color:#c3d8ec}
.pill.up{background:#2c5a35;border-color:#1c3d22;color:#cdeed3}
.pill.down{background:#5c2f2f;border-color:#3d1e1e;color:#f0d2d2}

/* ---------- layout ---------- */
.wrap{display:flex;gap:10px;padding:10px;align-items:flex-start}
.main{flex:1;min-width:0}
.side{width:330px;flex:none}
@media(max-width:1100px){.wrap{flex-wrap:wrap}.side{width:100%}}

.panel{background:linear-gradient(to bottom,var(--panel1),var(--panel2));
  border:1px solid var(--panelline);border-radius:9px;margin-bottom:11px;
  box-shadow:0 1px 0 rgba(255,255,255,.11) inset,0 2px 7px rgba(0,0,0,.35)}
.panel>h3{margin:0;padding:7px 13px;font-size:11px;text-transform:uppercase;
  letter-spacing:1px;color:#cfe0f2;background:linear-gradient(to bottom,rgba(255,255,255,.09),rgba(0,0,0,.16));
  border-bottom:1px solid rgba(0,0,0,.34);border-radius:8px 8px 0 0;
  text-shadow:0 1px 1px rgba(0,0,0,.4)}
.panel .body{padding:13px}
.row{display:flex;gap:9px;flex-wrap:wrap;align-items:flex-end}
.col{flex:1;min-width:150px}
label{display:block;font-size:10px;text-transform:uppercase;letter-spacing:.5px;
  color:var(--mut);margin-bottom:3px}

/* ---------- controls ---------- */
button{font:bold 12px Verdana,sans-serif;color:#1e2a36;cursor:pointer;
  background:linear-gradient(to bottom,var(--btn1),var(--btn2));
  border:1px solid var(--btnline);border-radius:5px;padding:7px 14px;
  box-shadow:0 1px 0 rgba(255,255,255,.85) inset,0 1px 2px rgba(0,0,0,.3);
  text-shadow:0 1px 0 rgba(255,255,255,.6)}
button:hover{background:linear-gradient(to bottom,var(--btnh1),var(--btnh2))}
button:active{background:var(--btn2);box-shadow:0 2px 4px rgba(0,0,0,.35) inset;
  transform:translateY(1px)}
button:disabled{color:#8c98a5;background:linear-gradient(to bottom,#dfe4ea,#c3cbd4);
  cursor:default;box-shadow:none;transform:none}
button.pri,button.big{background:linear-gradient(to bottom,var(--pri1),var(--pri2));
  border-color:var(--priline);color:#fff;text-shadow:0 -1px 0 rgba(0,0,0,.35);
  box-shadow:0 1px 0 rgba(255,255,255,.35) inset,0 1px 2px rgba(0,0,0,.35)}
button.pri:hover,button.big:hover{background:linear-gradient(to bottom,#a3c9ea,#5b8dbb)}
button.big{padding:13px 26px;font-size:15px;line-height:1.15}
button.big small{display:block;font-weight:normal;font-size:10px;opacity:.88;
  margin-top:3px;text-transform:none;letter-spacing:0}
button.danger{background:linear-gradient(to bottom,var(--dgr1),var(--dgr2));
  border-color:var(--dgrline);color:#fff;text-shadow:0 -1px 0 rgba(0,0,0,.3)}
button.sm{padding:4px 9px;font-size:11px}
input,select,textarea{font:12px Verdana,sans-serif;color:#e8edf3;width:100%;
  background:var(--panelin);border:1px solid #1e2731;border-radius:4px;
  padding:6px 7px;box-shadow:0 1px 3px rgba(0,0,0,.4) inset}
input:focus,select:focus,textarea:focus{outline:none;border-color:#5f90bf;
  box-shadow:0 0 0 2px rgba(95,144,191,.25),0 1px 3px rgba(0,0,0,.4) inset}
textarea{font-family:Consolas,monospace;font-size:11px;min-height:158px;resize:vertical}
select{cursor:pointer}option{background:#26303b}

/* ---------- tables ---------- */
table{width:100%;border-collapse:collapse;font-size:11px;
  background:rgba(0,0,0,.14);border:1px solid rgba(0,0,0,.3);border-radius:5px;
  overflow:hidden}
th{background:rgba(0,0,0,.28);text-align:left;padding:6px 8px;font-size:10px;
  text-transform:uppercase;letter-spacing:.6px;color:#a9bccf;
  border-bottom:1px solid rgba(0,0,0,.35)}
td{padding:5px 8px;border-bottom:1px solid rgba(255,255,255,.05);color:#dbe4ee}
tr:last-child td{border-bottom:none}
tr:hover td{background:rgba(255,255,255,.045)}
.ok{color:var(--good);font-weight:bold}.bad{color:var(--bad);font-weight:bold}
.mut{color:var(--mut)}.warn{color:var(--warn)}

/* ---------- teams browser ---------- */
.tcard{display:flex;gap:10px;align-items:center;padding:9px 10px;margin-bottom:7px;
  background:linear-gradient(to bottom,rgba(255,255,255,.05),rgba(0,0,0,.1));
  border:1px solid rgba(0,0,0,.32);border-radius:7px}
.tcard:hover{border-color:#5f90bf;
  background:linear-gradient(to bottom,rgba(95,144,191,.16),rgba(0,0,0,.1))}
.tcard .meta{flex:1;min-width:0}
.tcard .nm{font-weight:bold;font-size:12px;color:#eef3f8;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis}
.tags{margin-top:4px;display:flex;gap:5px;align-items:center;flex-wrap:wrap}
.tag{font-size:9px;text-transform:uppercase;letter-spacing:.6px;padding:2px 7px;
  border-radius:9px;background:#2a4a6b;color:#c3d8ec;border:1px solid #1c3853}
.tag.arch{background:#2f5a3a;color:#cfeed6;border-color:#1e3d26}
.tag.inst{background:#4a4020;color:#f0dfae;border-color:#332c15}

/* ---------- progress / log ---------- */
.bar{height:22px;border-radius:5px;overflow:hidden;background:var(--panelin);
  border:1px solid #1e2731;box-shadow:0 1px 4px rgba(0,0,0,.45) inset}
.bar>div{height:100%;width:0%;transition:width .45s;
  background:linear-gradient(to bottom,#8fc4f0,#3f7bb0);
  box-shadow:0 1px 0 rgba(255,255,255,.35) inset}
.stat{display:flex;gap:22px;flex-wrap:wrap;margin-top:11px}
.stat div{min-width:74px}
.stat b{display:block;font-size:17px;color:#eaf2fa;line-height:1.25}
.stat span{font-size:10px;text-transform:uppercase;letter-spacing:.6px;color:var(--dim)}
.logpanel .body{padding:0}
#log{background:var(--log);color:var(--logfg);font:10px/1.55 Consolas,monospace;
  padding:9px 11px;height:calc(100vh - 152px);min-height:320px;overflow:auto;
  border-radius:0 0 8px 8px;white-space:pre-wrap;word-break:break-word;
  border-top:1px solid var(--logline)}
#log::-webkit-scrollbar{width:10px}
#log::-webkit-scrollbar-track{background:#0e141a}
#log::-webkit-scrollbar-thumb{background:#33414f;border-radius:5px}
.hide{display:none}
.note{font-size:10px;color:var(--dim);margin-top:8px;line-height:1.5}
.foot{text-align:center;padding:6px 0 16px;font-size:10px;color:var(--dim)}
.wrap{max-width:1360px;margin:0 auto}
.side{position:sticky;top:57px}
@media(max-width:1150px){.side{position:static}}
</style></head><body>

<div class="topbar">
  <div class="brand"><div class="n1">PokéLab</div><div class="n2">TEAM LAB</div></div>
  <div class="tab on" data-tab="run">Battle</div>
  <div class="tab" data-tab="teams">Teambuilder</div>
  <div class="tab" data-tab="browse">Teams Browser</div>
  <div class="tab" data-tab="data">Results</div>
  <div class="tab" data-tab="setup">Server</div>
  <div class="topright">
    <span class="pill" id="srv">server</span>
    <span class="pill" id="busy" style="display:none"></span>
  </div>
</div>

<div class="wrap">
<div class="main">

  <!-- ============ BATTLE ============ -->
  <div id="p-run">
    <div class="panel"><h3>Format &amp; opponents</h3><div class="body">
      <div class="row">
        <div class="col"><label>Format</label><select id="fmt"></select></div>
        <div class="col"><label>Your team</label><select id="myteam"></select></div>
        <div class="col"><label>Battles per matchup</label>
          <input id="n" type="number" value="300" min="1"></div>
      </div>
      <div class="row" style="margin-top:9px">
        <div class="col"><label>Your seat</label>
          <select id="me"><option value="scripted">scripted (fast, in-process)</option>
          <option value="subproc">subproc (scripted, own process)</option>
          <option value="metamon">Metamon (humanlike)</option>
          <option value="foulplay">foul-play (MCTS)</option></select></div>
        <div class="col"><label>Opponent seat</label>
          <select id="op"><option value="scripted">scripted (fast, in-process)</option>
          <option value="subproc">subproc (scripted, own process)</option>
          <option value="metamon">Metamon (humanlike)</option>
          <option value="foulplay">foul-play (MCTS)</option></select></div>
        <div class="col"><label>Workers</label>
          <input id="workers" type="number" value="2" min="1" max="32"></div>
        <div class="col"><label>Search ms</label>
          <input id="stms" type="number" value="250" min="50" step="50"></div>
      </div>
      <div class="note" id="estimate"></div>
    </div></div>

    <div class="panel"><h3>Run</h3><div class="body">
      <button class="big" onclick="startRun()">Battle!<small>run the full gauntlet</small></button>
      <button onclick="act('stop_run')">Stop</button>
      <button onclick="act('datasheet')">Build datasheet</button>
      <button onclick="act('report')">Build report</button>
      <div style="margin-top:11px" class="bar"><div id="pb"></div></div>
      <div class="stat">
        <div><b id="s-done">0</b><span class="mut">battles</span></div>
        <div><b id="s-wr">—</b><span class="mut">win rate</span></div>
        <div><b id="s-ci">—</b><span class="mut">95% CI</span></div>
        <div><b id="s-eta">—</b><span class="mut">ETA</span></div>
        <div><b id="s-rate">—</b><span class="mut">battles/hr</span></div>
      </div>
    </div></div>
  </div>

  <!-- ============ TEAMBUILDER ============ -->
  <div id="p-teams" class="hide">
    <div class="panel"><h3>Import your team</h3><div class="body">
      <div class="row">
        <div class="col" style="flex:3"><label>Pokepaste URL</label>
          <input id="paste" placeholder="https://pokepast.es/..."></div>
        <div><button onclick="act('fetch_paste',{url:v('paste')})">Fetch</button></div>
      </div>
      <label style="margin-top:9px">Showdown export</label>
      <textarea id="team" placeholder="Great Tusk @ Booster Energy&#10;Ability: Protosynthesis&#10;..."></textarea>
      <div class="row" style="margin-top:8px">
        <div class="col" style="max-width:200px"><label>Save as</label>
          <input id="tname" value="v1"></div>
        <div><button class="pri" onclick="saveTeam()">Save as my team</button></div>
        <div><button onclick="act('validate')">Validate all</button></div>
      </div>
    </div></div>
    <div class="panel"><h3>Opponent gauntlet (this format)</h3><div class="body">
      <div id="localteams"></div>
      <div class="row" style="margin-top:9px">
        <div class="col" style="max-width:120px"><label>Synthesize</label>
          <input id="mn" type="number" value="12"></div>
        <div><button onclick="act('gen_meta',{n:+v('mn'),fmt:v('fmt')})">
          From usage stats</button></div>
      </div>
      <div class="note">Synthetic teams sample each Pokemon independently, so team
        cohesion is not modelled. Good for breadth, not for verdicts.</div>
    </div></div>
  </div>

  <!-- ============ TEAMS BROWSER ============ -->
  <div id="p-browse" class="hide">
    <div class="panel"><h3>Teams browser</h3><div class="body">
      <div class="row">
        <div class="col"><label>Format</label><select id="bfmt"></select></div>
        <div class="col"><label>Archetype</label><select id="barch">
          <option value="">all</option><option>hyper offense</option>
          <option>bulky offense</option><option>balance</option>
          <option>stall</option><option>weather</option>
          <option>trick room</option><option>other</option></select></div>
        <div class="col"><label>Search</label>
          <input id="bq" placeholder="name or author" oninput="renderBrowse()"></div>
        <div><button onclick="act('refresh_catalog',{fmt:v('bfmt')})">Refresh</button></div>
      </div>
      <div class="row" style="margin-top:9px">
        <div class="col" style="flex:3"><label>Add any pokepaste by hand</label>
          <input id="addurl" placeholder="https://pokepast.es/..."></div>
        <div><button onclick="act('add_url',{url:v('addurl'),fmt:v('bfmt')})">Add</button></div>
      </div>
      <div class="note" id="bnote"></div>
    </div></div>
    <div class="panel"><h3>Available teams</h3><div class="body">
      <div id="browselist"></div>
    </div></div>
  </div>

  <!-- ============ RESULTS ============ -->
  <div id="p-data" class="hide">
    <div class="panel"><h3>Leaderboard</h3><div class="body">
      <div id="lb"></div></div></div>
    <div class="panel"><h3>Reports &amp; datasheets</h3><div class="body">
      <div id="reps"></div>
      <div class="note">Datasheets contain the full per-battle and per-Pokemon
        grain as CSV plus a JSON bundle, ready for an analysis tool.</div>
    </div></div>
  </div>

  <!-- ============ SERVER ============ -->
  <div id="p-setup" class="hide">
    <div class="panel"><h3>Local Showdown server</h3><div class="body">
      <button class="pri" onclick="act('start_server')">Start server</button>
      <button onclick="act('stop_server')">Stop</button>
      <button onclick="act('smoke')">Smoke test</button>
      <div class="note">Runs with <code>--no-security</code> on localhost only.</div>
    </div></div>
    <div class="panel"><h3>Environment</h3><div class="body">
      <div id="doc"></div></div></div>
  </div>

  <div class="foot">PokéLab &mdash; local battle lab &middot; not affiliated with
    Pokémon Showdown or Nintendo</div>
</div>

<div class="side">
  <div class="panel logpanel" style="margin-bottom:0">
    <h3>Activity</h3><div class="body"><div id="log"></div></div>
  </div>
</div>
</div>

<script>
let CAT=[], FMTS=[], STATE={};
function v(id){return document.getElementById(id).value;}
function el(id){return document.getElementById(id);}
function esc(s){return (s==null?'':String(s)).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));}

document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>{
  document.querySelectorAll('.tab').forEach(x=>x.classList.remove('on'));
  t.classList.add('on');
  ['run','teams','browse','data','setup'].forEach(n=>
    el('p-'+n).classList.toggle('hide', n!==t.dataset.tab));
});

async function act(a,extra){
  const b={action:a}; Object.assign(b,extra||{});
  await fetch('/api/action',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(b)});
  setTimeout(tick,300);
}
function startRun(){act('run',{fmt:v('fmt'),n:+v('n'),me:v('me'),op:v('op'),
  workers:+v('workers'),stms:+v('stms'),myteam:v('myteam')});}
function saveTeam(){act('save_team',{text:v('team'),name:v('tname'),fmt:v('fmt')});}

function estimate(){
  // Seconds per battle come from `pokelab calibrate` on THIS machine.
  const n=+v('n')||0, cal=STATE.calibration||{};
  const self_=e=>cal[e+'|'+e]||cal[e+'|scripted']||cal['scripted|'+e];
  let sec=cal[v('me')+'|'+v('op')];
  if(sec==null && self_(v('me'))!=null && self_(v('op'))!=null) sec=Math.max(self_(v('me')),self_(v('op')));
  const w=Math.max(+v('workers')||1,1);
  const nm=(STATE.local_teams||[]).length;
  const tot=n*nm, s=sec==null?null:tot*sec/w;
  const h=s==null?'? (uncalibrated: run pokelab calibrate)':(s<3600?Math.round(s/60)+' min':(s/3600).toFixed(1)+' h');
  const ci=n?(1.96*Math.sqrt(0.25/n)*100).toFixed(1):'—';
  el('estimate').innerHTML = nm
    ? `${nm} opponent team(s) &times; ${n} battles = <b>${tot.toLocaleString()}</b> battles
       &middot; about <b>${h}</b>${sec==null?'':' at '+sec.toFixed(2)+'s/battle (measured)'} across ${w} workers
       &middot; &plusmn;${ci} pp CI per matchup
       <br>Detecting a 5 pp change needs ~1,570 battles per arm.`
    : 'No opponent teams for this format yet — add some in the Teams Browser.';
}
['n','me','op','workers','fmt'].forEach(id=>{
  const e=el(id); if(e) e.addEventListener('input',estimate);
});

function renderBrowse(){
  const f=v('bfmt'), a=v('barch'), q=(v('bq')||'').toLowerCase();
  const inst=new Set(STATE.installed||[]);
  const rows=CAT.filter(t=>(!f||t.battle_format===f)&&(!a||t.archetype===a)
    &&(!q||(t.name+' '+t.author).toLowerCase().includes(q)));
  el('browselist').innerHTML = rows.length? rows.map(t=>{
    const on=inst.has(t.id);
    return `<div class="tcard">
      <div class="meta">
        <div class="nm">${esc(t.name)}</div>
        <div><span class="tag">${esc(t.battle_format)}</span>
             <span class="tag arch">${esc(t.archetype)}</span>
             ${t.author?'<span class="tag">by '+esc(t.author)+'</span>':''}
             ${on?'<span class="tag inst">installed</span>':''}
             <a href="${esc(t.paste_url)}" target="_blank">paste</a></div>
      </div>
      <button class="${on?'danger':''}" onclick="act('${on?'uninstall':'install'}',
        {id:'${t.id}',fmt:'${esc(t.battle_format)}'})">${on?'Remove':'Add'}</button>
    </div>`;}).join('') : '<div class="mut">No teams match. Try Refresh, or add a pokepaste by hand.</div>';
  el('bnote').textContent = `${CAT.length} team(s) in catalog`;
}
['bfmt','barch'].forEach(id=>{const e=el(id); if(e) e.onchange=renderBrowse;});

async function tick(){
  let r; try{ r=await (await fetch('/api/status')).json(); }catch(e){ return; }
  STATE=r; CAT=r.catalog||[];

  const up=r.server_up;
  const s=el('srv'); s.textContent='server '+(up?'up':'down');
  s.className='pill '+(up?'up':'down');
  el('busy').textContent=r.busy?('● '+r.busy):'';
  el('busy').style.display=r.busy?'':'none';

  if(FMTS.length===0 && r.formats){
    FMTS=r.formats;
    const opts=FMTS.map(f=>`<option value="${f.format}">${f.format} — gen${f.gen} ${f.tier}</option>`).join('');
    el('fmt').innerHTML=opts; el('bfmt').innerHTML=opts;
    el('fmt').value=r.battle_format||'gen9ou'; el('bfmt').value=r.battle_format||'gen9ou';
    el('fmt').onchange=()=>{act('set_format',{fmt:v('fmt')});};
  }
  el('n').placeholder=r.battles_per_matchup||300;

  el('myteam').innerHTML=(r.my_teams||[]).map(t=>
    `<option ${t===r.my_team?'selected':''}>${esc(t)}</option>`).join('')
    || '<option value="">(none saved)</option>';

  el('doc').innerHTML='<table><tr><th>component</th><th>state</th><th>detail</th></tr>'+
    (r.doctor||[]).map(c=>`<tr><td>${esc(c.name)}</td>
      <td class="${c.ok?'ok':'bad'}">${c.ok?'OK':'—'}</td>
      <td class="mut">${esc(c.detail)}</td></tr>`).join('')+'</table>';

  const p=r.progress||{}, pct=p.total?Math.round(100*p.done/p.total):0;
  el('pb').style.width=pct+'%';
  el('s-done').textContent=(p.done||0)+' / '+(p.total||0);
  el('s-wr').textContent=p.n?(p.wr*100).toFixed(1)+'%':'—';
  el('s-ci').textContent=p.ci||'—';
  el('s-eta').textContent=fmtT(p.eta_s);
  el('s-rate').textContent=p.rate_per_s?Math.round(p.rate_per_s*3600):'—';

  el('localteams').innerHTML=(r.local_teams||[]).length
    ? '<table><tr><th>team</th><th>file</th><th></th></tr>'+r.local_teams.map(t=>
      `<tr><td>${esc(t.name)}</td><td class="mut">${esc(t.stem)}.txt</td>
       <td><button onclick="act('uninstall_local',{fmt:v('fmt'),stem:'${esc(t.stem)}'})">remove</button></td></tr>`
      ).join('')+'</table>'
    : '<div class="mut">No opponent teams yet.</div>';

  el('lb').innerHTML=(r.leaderboard||[]).length
    ? '<table><tr><th>run</th><th>team</th><th>seats</th><th>n</th><th>win %</th></tr>'+
      r.leaderboard.map(x=>`<tr><td>${esc(x.run_name)}</td>
        <td class="mut">${esc((x.my_team_id||'').slice(0,10))}</td>
        <td class="mut">${esc(x.my_engine)} vs ${esc(x.opp_engine)}</td>
        <td>${x.n}</td><td><b>${x.wr==null?'—':x.wr}</b></td></tr>`).join('')+'</table>'
    : '<div class="mut">No runs yet.</div>';

  el('reps').innerHTML=(r.reports||[]).length
    ? r.reports.map(f=>`<div><a href="/reports/${encodeURIComponent(f)}" target="_blank">${esc(f)}</a></div>`).join('')
    : '<div class="mut">Nothing generated yet.</div>';

  el('log').textContent=(r.log||[]).join('\n');
  el('log').scrollTop=el('log').scrollHeight;
  renderBrowse(); estimate();
}
function fmtT(s){ if(!s||s<0) return '—'; s=Math.round(s);
  if(s<60) return s+'s'; if(s<3600) return Math.floor(s/60)+'m';
  return Math.floor(s/3600)+'h '+Math.floor(s%3600/60)+'m';}
tick(); setInterval(tick,1500);
</script></body></html>"""

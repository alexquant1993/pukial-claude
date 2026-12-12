#!/usr/bin/env python3
"""review_page.py: the owner's review page from a run's proposals.json (stdlib only).

Run:
  python3 -I review_page.py <run-dir>            # reads <run-dir>/proposals.json, writes <run-dir>/page/index.html
  python3 -I review_page.py <run-dir> --proposals proposals.bank.json   # writes <run-dir>/page/bank.html

To look at it in a browser tool that refuses file:// pages, serve the folder: python3 -m http.server -d <run-dir>/page

The page is one self-contained HTML file: ✓ / ✗ per item, a reason box and a "my version" box after a mark,
marks kept in localStorage, a warning when two ticked items in a group share a basis phrase or an opener, and a
"Copy my answers" button whose text fold_answers.py reads. Format of proposals.json: references/review.md.
"""
import argparse
import json
import os
import sys

_ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
_ap.add_argument('run', help='the run folder holding proposals.json')
_ap.add_argument('--proposals', default='proposals.json', help='proposals file in the run folder')
_A = _ap.parse_args()
RUN = os.path.abspath(_A.run)
_src = os.path.join(RUN, _A.proposals)
_PAGE = 'index.html' if _A.proposals == 'proposals.json' else _A.proposals.replace('proposals.', '').replace('.json', '') + '.html'
if not os.path.exists(_src):
    sys.exit(f'no proposals.json in {RUN}: build it first (build_proposals.py {RUN} --job write|inspect)')
with open(_src, encoding='utf-8') as f:
    P = json.load(f)
P.setdefault('run', os.path.basename(RUN))
for g in P.get('groups', []):
    for it in g.get('items', []):
        w = [x for x in it.get('text', '').lower().replace('¿', ' ').replace('¡', ' ').split() if x]
        it.setdefault('opener', ' '.join(w[:2]))
blob = json.dumps(P, ensure_ascii=False).replace('</', '<\\/')
TITLE = P.get('title', 'Proposals to check').replace('<', '&lt;')

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<meta name="claude:search" content="A review sheet of proposed user-facing lines grouped by moment and language. Each ranked line has keep and cut buttons, a reason box and an edit box, and a button copies the answers as compact text. Like a copy review checklist or a proof sheet.">
<style>
/* A calm working sheet for one reviewer: the line text is the biggest thing on every card. */
:root{color-scheme:light dark;--bg:light-dark(#ffffff,#10151a);--ink:light-dark(#14202b,#e8eef3);--mute:light-dark(#5b6873,#9aa8b4);
--acc:light-dark(#0b6b5f,#62d0c1);--accbg:light-dark(#e7f4f1,#13302c);--line:light-dark(#d8e0e5,#283642);--amber:light-dark(#9a5600,#ffc35e);
--amberbg:light-dark(#fff4de,#3a2a0c);--red:light-dark(#b3261e,#ffb4ab);--redbg:light-dark(#fdecea,#3b1513);--card:light-dark(#fbfcfd,#141c23)}
*{box-sizing:border-box;min-width:0}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;overflow-x:clip}
.wrap{max-width:880px;margin:0 auto;padding:0 max(4vw,16px)}
header.top{padding:36px 0 8px}
h1{font-size:clamp(28px,5vw,42px);line-height:1.08;margin:0 0 12px;text-wrap:balance}
h2{font-size:26px;line-height:1.15;margin:44px 0 8px}
h3{font-size:19px;margin:0}
p{margin:0 0 12px}.mute{color:var(--mute)}
.mono{font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:12.5px}
.how{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px;margin:18px 0}
.how div{background:var(--accbg);border-radius:12px;padding:14px 16px}
.banner{border:2px solid var(--amber);background:var(--amberbg);border-radius:12px;padding:12px 16px;margin:12px 0}
details.box{border:1px solid var(--line);border-radius:12px;padding:12px 16px;margin:12px 0;background:var(--card)}
details.box summary{cursor:pointer;font-weight:700}
table{border-collapse:collapse;width:100%;font-size:14px;margin-top:10px}
th,td{text-align:start;vertical-align:top;padding:8px 6px;border-bottom:1px solid var(--line)}
nav.bar{position:sticky;top:0;z-index:5;background:var(--bg);border-bottom:1px solid var(--line);padding:8px 0}
nav.bar .row{display:flex;gap:8px;align-items:center;overflow-x:auto;padding-bottom:2px}
nav.bar a{flex:none;text-decoration:none;color:var(--acc);font-size:14px;padding:6px 10px;border-radius:999px;border:1px solid var(--line)}
nav.bar a.lang{background:var(--acc);color:var(--bg);border-color:var(--acc);font-weight:700}
.progress{font-size:14px;margin-inline-start:auto;flex:none;padding-inline-start:8px}
section.grp{margin:26px 0;scroll-margin-top:64px}
.ghead{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:baseline;border-bottom:2px solid var(--acc);padding-bottom:6px;margin-bottom:10px}
.note{font-size:14px;color:var(--mute)}
.ctx{font-size:14px;color:var(--mute);margin:4px 0 10px;white-space:pre-wrap}
.item{display:grid;grid-template-columns:32px 1fr auto;gap:4px 12px;padding:12px 10px;border:1px solid var(--line);border-radius:12px;margin:8px 0;background:var(--card)}
.item.keep{border-color:var(--acc);background:var(--accbg)}.item.cut{border-color:var(--red);background:var(--redbg)}
.rk{font:700 15px ui-monospace,monospace;color:var(--mute);padding-top:3px}
.txt{font-size:19px;line-height:1.35;white-space:pre-wrap}
.meta{grid-column:2/4;display:flex;flex-wrap:wrap;gap:6px;font-size:13px;color:var(--mute)}
.tag{border:1px solid var(--line);border-radius:6px;padding:1px 7px}
.tag.loud{border-color:var(--amber);color:var(--amber);background:var(--amberbg)}
.tag.src{border-color:var(--acc);color:var(--acc)}
.btns{display:flex;gap:6px;align-items:start}
button{font:inherit;cursor:pointer}
.b{width:44px;height:44px;border-radius:10px;border:1px solid var(--line);background:var(--bg);color:var(--ink);font-size:20px}
.b:focus-visible,input:focus-visible,.cp:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.item.keep .b.k{background:var(--acc);color:var(--bg);border-color:var(--acc)}
.item.cut .b.x{background:var(--red);color:var(--bg);border-color:var(--red)}
.why{grid-column:2/4;display:none;gap:6px}.item.cut .why,.item.keep .why{display:grid}
.why input{width:100%;font:16px ui-sans-serif,system-ui,sans-serif;padding:8px 10px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--ink)}
.warn{font-size:13px;color:var(--amber)}
.facts{font-size:15px;color:var(--mute)}.facts b{color:var(--ink)}
.copybar{position:sticky;bottom:0;background:var(--bg);border-top:1px solid var(--line);padding:10px 0;margin-top:40px}
.copybar .wrap{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.cp{background:var(--acc);color:var(--bg);border:0;border-radius:10px;padding:12px 18px;font-weight:700;min-height:44px}
.sec{background:var(--bg);color:var(--acc);border:1px solid var(--acc)}
textarea{width:100%;min-height:140px;font:13px ui-monospace,monospace;margin-top:8px;display:none;background:var(--bg);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:8px}
.cols{columns:2 260px;font-size:14px}.cols div{break-inside:avoid;margin:0 0 6px}
@media(max-width:600px){.txt{font-size:17px}.item{grid-template-columns:24px 1fr}.btns{grid-column:2}.meta,.why{grid-column:1/3}h2{font-size:22px}}
</style>
</head>
<body>
<div class="wrap">
<header class="top">
<h1 id="title"></h1>
<p id="lede"></p>
<p class="facts" id="facts"></p>
<div id="banner"></div>
<div class="how">
<div><b>Tick ✓</b> what you would ship as written. <b>Cross ✗</b> what you would not. Leave the rest.</div>
<div>After a mark, a <b>reason</b> box opens (one word is enough: robotic, nobody says it, translated, cold, wrong moment) and a <b>my version</b> box if you would rather edit.</div>
<div>Marks stay in this browser. When done, press <b>Copy my answers</b> and paste the text back in the chat.</div>
</div>
<details class="box" id="callsbox"><summary>Calls made for you</summary><table id="calls"><thead><tr><th>Chose</th><th>Why</th><th>Reversible</th></tr></thead><tbody></tbody></table></details>
<details class="box" id="methodbox"><summary>How these were made, and the numbers</summary><div id="method"></div></details>
</header>
</div>
<nav class="bar"><div class="wrap"><div class="row" id="nav"></div></div></nav>
<main class="wrap" id="main"></main>
<div class="wrap" id="extra"></div>
<div class="copybar"><div class="wrap"><button class="cp" id="copy">Copy my answers</button><button class="cp sec" id="clear">Clear my marks</button><span class="mute" id="copied"></span><textarea id="out" aria-label="Your answers as text" readonly></textarea></div></div>
<script type="application/json" id="data">__DATA__</script>
<script>
{
const D=JSON.parse(document.getElementById('data').textContent);
const KEY='voicewright:'+D.run;
let S={};try{S=JSON.parse(localStorage.getItem(KEY)||'{}')||{}}catch(e){S={}}
const save=()=>{try{localStorage.setItem(KEY,JSON.stringify(S))}catch(e){}};
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
document.getElementById('title').textContent=D.title||'Proposals to check';
document.getElementById('lede').textContent=D.lede||'';
const J=D.judge||{};
document.getElementById('facts').innerHTML=[D.depth?`<b>Depth:</b> ${esc(D.depth)}`:'',J.engine?`<b>Judge:</b> ${esc(J.engine)} ${esc(J.model||'')}`:''].filter(Boolean).join(' · ');
document.getElementById('banner').innerHTML=J.warning?`<div class="banner"><b>Judge warning.</b> ${esc(J.warning)}</div>`:'';
const calls=D.calls||[];
if(calls.length){document.querySelector('#calls tbody').innerHTML=calls.map(c=>`<tr><td>${esc(c.chose)}</td><td>${esc(c.why)}</td><td>${esc(c.reversible)}</td></tr>`).join('');document.getElementById('callsbox').open=true}
else document.getElementById('callsbox').remove();
const meth=(D.method||[]).concat(J.engine?[`Judge: ${J.engine} ${J.model||''}. Depth: ${D.depth||''}.`]:[]);
document.getElementById('method').innerHTML=meth.map(m=>`<p>${esc(m)}</p>`).join('');
const langs=(D.languages&&D.languages.length)?D.languages:[...new Set((D.groups||[]).map(g=>g.lang))].map(c=>({code:c,name:c}));
let nav='',main='';
for(const L of langs){
  const groups=(D.groups||[]).filter(g=>g.lang===L.code);
  if(!groups.length)continue;
  nav+=`<a class="lang" href="#L-${esc(L.code)}">${esc(L.name)}</a>`+groups.map(g=>`<a href="#G-${esc(L.code)}-${esc(g.id)}">${esc(g.short||g.id)}</a>`).join('');
  main+=`<h2 id="L-${esc(L.code)}">${esc(L.name)}</h2>`+(L.note?`<p class="mute">${esc(L.note)}</p>`:'');
  for(const g of groups){
    main+=`<section class="grp" id="G-${esc(L.code)}-${esc(g.id)}"><div class="ghead"><h3>${esc(g.label||g.id)}</h3><span class="note">${esc(g.note||'')}</span></div>`;
    if(g.context)main+=`<div class="ctx">${esc(g.context)}</div>`;
    if(g.fixed&&g.fixed.length)main+=`<div class="ctx">Already approved here (not for review): ${g.fixed.map(esc).join(' / ')}</div>`;
    main+=(g.items||[]).map(k=>`<div class="item" data-id="${esc(k.id)}" data-grp="${esc(L.code+'-'+g.id)}" data-basis="${esc(k.basis||'')}" data-open="${esc(k.opener||'')}">
<div class="rk">${esc(k.rank??'')}</div><div class="txt" lang="${esc(L.code)}">${esc(k.text)}</div>
<div class="btns"><button class="b k" aria-label="Keep ${esc(k.id)}">✓</button><button class="b x" aria-label="Cut ${esc(k.id)}">✗</button></div>
<div class="meta"><span class="mono">${esc(k.id)}</span>${k.source?`<span class="tag src">${esc(k.source)}</span>`:''}${(k.tags||[]).map(t=>`<span class="tag ${t==='loud'?'loud':''}">${esc(t)}</span>`).join('')}${k.basis?`<span class="tag">on: ${esc(k.basis)}${k.evidence?` (heard in: ${esc(k.evidence)})`:''}</span>`:(k.evidence?`<span class="tag src">heard in: ${esc(k.evidence)}</span>`:'')}${(k.notes||[]).map(n=>`<span class="tag">${esc(n)}</span>`).join('')}</div>
<div class="why"><input type="text" class="r" placeholder="Reason (optional)" aria-label="Reason for ${esc(k.id)}"><input type="text" class="e" placeholder="My version (optional): write the line as you would ship it" aria-label="Your version of ${esc(k.id)}"><div class="warn"></div></div></div>`).join('');
    main+=`</section>`;
  }
}
nav+=`<span class="progress" id="prog"></span>`;
document.getElementById('nav').innerHTML=nav;
document.getElementById('main').innerHTML=main;
let extra='';
if(D.passed&&D.passed.length)extra+=`<details class="box"><summary>Passed without a flag (${D.passed.length})</summary><div class="cols">${D.passed.map(p=>`<div><span class="mono">${esc(p.id)}</span> ${esc(p.text)}</div>`).join('')}</div></details>`;
for(const a of (D.appendix||[]))extra+=`<details class="box"><summary>${esc(a.title)}</summary><div class="cols">${(a.rows||[]).map(r=>`<div>${esc(r)}</div>`).join('')}</div></details>`;
document.getElementById('extra').innerHTML=extra;
const items=[...document.querySelectorAll('.item')];
const paint=()=>{
  for(const el of items){const s=S[el.dataset.id]||{};el.classList.toggle('keep',s.v==='k');el.classList.toggle('cut',s.v==='x');
    const r=el.querySelector('.r'),e=el.querySelector('.e');if(document.activeElement!==r)r.value=s.r||'';if(document.activeElement!==e)e.value=s.e||'';el.querySelector('.warn').textContent=''}
  const groups={};for(const el of items){const s=S[el.dataset.id];if(s&&s.v==='k')(groups[el.dataset.grp]=groups[el.dataset.grp]||[]).push(el)}
  for(const g of Object.values(groups))for(let a=0;a<g.length;a++)for(let b=a+1;b<g.length;b++){const A=g[a],B=g[b];
    if(A.dataset.basis&&A.dataset.basis===B.dataset.basis)B.querySelector('.warn').textContent='Two ticked lines here build on the same phrase ('+A.dataset.basis+')';
    else if(A.dataset.open&&A.dataset.open===B.dataset.open)B.querySelector('.warn').textContent='Two ticked lines here start the same way'}
  document.getElementById('prog').textContent=items.filter(el=>S[el.dataset.id]&&S[el.dataset.id].v).length+' of '+items.length+' marked';
};
for(const el of items){const id=el.dataset.id;
  el.querySelector('.k').addEventListener('click',()=>{S[id]=S[id]||{};S[id].v=S[id].v==='k'?'':'k';save();paint()});
  el.querySelector('.x').addEventListener('click',()=>{S[id]=S[id]||{};S[id].v=S[id].v==='x'?'':'x';save();paint();if(S[id].v==='x')el.querySelector('.r').focus()});
  el.querySelector('.r').addEventListener('input',e=>{S[id]=S[id]||{};S[id].r=e.target.value;save()});
  el.querySelector('.e').addEventListener('input',e=>{S[id]=S[id]||{};S[id].e=e.target.value;save()});
}
paint();
const out=document.getElementById('out');
document.getElementById('copy').addEventListener('click',async()=>{
  const rows=items.filter(el=>S[el.dataset.id]&&S[el.dataset.id].v).map(el=>{const s=S[el.dataset.id];const ed=(s.e||'').trim();const r=(s.r||'').trim();
    return el.dataset.id+' '+(ed?'✎':(s.v==='k'?'✓':'✗'))+(r?' '+r:'')+(ed?' => '+ed:'')});
  const txt='voicewright answers '+D.run+' ('+rows.length+')\n'+rows.join('\n');
  out.value=txt;out.style.display='block';
  try{await navigator.clipboard.writeText(txt);document.getElementById('copied').textContent='Copied. Paste it in the chat.'}
  catch(e){out.select();document.getElementById('copied').textContent='Select the text below and copy it.'}
});
document.getElementById('clear').addEventListener('click',()=>{const b=document.getElementById('clear');if(b.dataset.sure){S={};save();paint();b.textContent='Clear my marks';delete b.dataset.sure}else{b.dataset.sure='1';b.textContent='Press again to clear all'}});
}
</script>
</body>
</html>
"""
os.makedirs(os.path.join(RUN, 'page'), exist_ok=True)
dest = os.path.join(RUN, 'page', _PAGE)
with open(dest, 'w', encoding='utf-8') as f:
    f.write(HTML.replace('__TITLE__', TITLE).replace('__DATA__', blob))
n = sum(len(g.get('items', [])) for g in P.get('groups', []))
print(json.dumps({'page': dest, 'groups': len(P.get('groups', [])), 'items': n}))

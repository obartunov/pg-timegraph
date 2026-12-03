import json,sys,pathlib as P,re
out,old,html=map(P.Path,sys.argv[1:]);s=old.read_text();g=json.loads((out/'pgkg.json').read_text());j=json.loads((out/'trace-join.json').read_text());assert g['binary_sha256']==j['binary_sha256'];
# Preserve original verified trace and UI. Add a separate, synchronized view.
assert s.count('<div class="panel"><h2>04 / Проверка обязательств')==1
s=s.replace('<div class="panel"><h2>04 / Проверка обязательств',(out/'pgkg-panel.html').read_text()+'<div class="panel"><h2>04 / Проверка обязательств')
enc=lambda x:json.dumps(x,ensure_ascii=False,separators=(',',':')).replace('</','<\\/')
js=(out/'pgkg-ui.js').read_text().replace('/*__PGKG__*/',enc(g)).replace('/*__JOIN__*/',enc(j))
assert s.count('function render(){')==1;s=s.replace('function render(){',js+'\nfunction render(){')
assert s.count('plot();graph();inspect();obligations()}')==1;s=s.replace('plot();graph();inspect();obligations()}','plot();graph();inspect();obligations();pgRender()}')
s=s.replace('SLONIK RESEARCH LAB · TG-002','SLONIK RESEARCH LAB · TG-003 / PGKG')
s=s.replace('<title>Postgres · Query Timegraph</title>','<title>Postgres · Query Timegraph + PGKG</title>')
html.write_text(s);print(html,html.stat().st_size)

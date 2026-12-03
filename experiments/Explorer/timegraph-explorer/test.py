from pathlib import Path
from playwright.sync_api import sync_playwright
import json
p=Path(__file__).resolve().parent.parent/'Query-Timegraph-Explorer.html'; errors=[]; checks=[]
with sync_playwright() as w:
 b=w.chromium.launch(executable_path='/usr/bin/chromium',headless=True,args=['--no-sandbox','--disable-dev-shm-usage']); page=b.new_page(viewport={'width':1440,'height':1120});page.on('pageerror',lambda e:errors.append(str(e)))
 page.goto(p.as_uri());page.wait_for_selector('#timeline svg, #timeline [data-event]'); assert page.locator('#case option').count()==12;checks.append('12 traces selectable')
 page.click('#first');assert 'Нарушен INT4_SUM_TRANSITION' in page.locator('#inspector').inner_text();assert 'Локальный oracle: 10' in page.locator('#inspector').inner_text();checks.append('masked first violation and independent oracle')
 page.screenshot(path=str(p.parent/'timegraph-explorer'/'masked.png'),full_page=True)
 page.click('#reset'); page.locator('#speed').select_option('4');page.click('#play'); page.wait_for_function("document.getElementById('play').textContent.includes('Play')",timeout=8000);assert '7 / 7' in page.locator('#metrics').inner_text();checks.append('playback final state')
 for val in page.locator('#case option').evaluate_all('(xs)=>xs.map(x=>x.value)'):
  page.select_option('#case',val); page.locator('#time').evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}");assert page.locator('#timeline [data-event]').count()>0;assert 'undefined' not in page.locator('#metrics').inner_text()
 checks.append('all 12 trace views render at completion')
 page.select_option('#case','lock_wait');page.locator('#time').evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}");assert '4/4' in page.locator('#obligations').inner_text();assert '4 наблюдения' in page.locator('#graph').inner_text();page.screenshot(path=str(p.parent/'timegraph-explorer'/'lock.png'),full_page=True);checks.append('wait samples and blocker relationship')
 page.click('#diffTab');page.select_option('#fixture','masked');page.locator('#dstep').evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}");assert 'Итог SQL совпадает' in page.locator('#dsummary').inner_text();assert 'LOCAL FAIL' in page.locator('#diffgraph').inner_text();page.screenshot(path=str(p.parent/'timegraph-explorer'/'diff.png'),full_page=True);checks.append('masked final equal but local violations')
 for val in page.locator('#fixture option').evaluate_all('(xs)=>xs.map(x=>x.value)'):
  page.select_option('#fixture',val);page.locator('#dstep').evaluate("e=>{e.value=e.max;e.dispatchEvent(new Event('input'))}");assert page.locator('#dtable tbody tr').count()>=2
 checks.append('all 5 paired contrasts')
 page.set_viewport_size({'width':390,'height':844});page.click('#singleTab');page.select_option('#case','mutant_masked');page.click('#first');assert page.evaluate('document.documentElement.scrollWidth<=innerWidth');page.screenshot(path=str(p.parent/'timegraph-explorer'/'mobile.png'),full_page=True);checks.append('mobile viewport without page-wide horizontal overflow')
 b.close()
assert not errors,errors
print(json.dumps({'passed':checks,'javascript_errors':errors,'browser':'Chromium headless'},ensure_ascii=False,indent=2))

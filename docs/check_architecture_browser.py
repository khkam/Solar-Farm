"""Run with bundled Python and webapp-testing/.runtime on PYTHONPATH."""
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/architecture-checks'
OUT.mkdir(exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(channel='msedge', headless=True)
    page = browser.new_page(viewport={'width': 1366, 'height': 900}, device_scale_factor=1)
    errors, requests = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: requests.append(r.url))
    page.goto((ROOT / 'docs/architecture.html').as_uri())
    page.wait_for_load_state('networkidle')
    assert page.locator('.node').count() == 17
    assert page.locator('.edge').count() == 22
    page.screenshot(path=str(OUT / 'overview-1366.png'), full_page=True)
    page.locator('[data-node="mcp"]').click()
    assert '角色 MCP：Streamable HTTP' in page.locator('#node-detail').inner_text()
    page.locator('#flow-type').select_option('mcp')
    assert page.locator('.edge:not(.dim)').count() == 2
    page.locator('#flow-type').select_option('all')
    page.locator('#zoom-in').click()
    assert page.locator('#diagram').evaluate('(e)=>e.style.width') == '120%'
    page.locator('#zoom-reset').click()
    page.locator('#fullscreen').click()
    assert page.evaluate('document.fullscreenElement?.id') == 'diagram-wrap'
    page.locator('#fullscreen').click()
    assert page.evaluate('document.fullscreenElement') is None
    viewport_style = page.locator('#viewport').get_attribute('style') or ''
    page.locator('#viewport').evaluate("e=>{e.style.height='auto';e.style.maxHeight='none';e.style.overflow='visible';e.style.minHeight='0'}")
    page.locator('#diagram').screenshot(path=str(OUT / 'diagram-full.png'))
    page.locator('#viewport').evaluate('(e,s)=>e.setAttribute("style",s)', viewport_style)
    text_overflows = page.locator('.node').evaluate_all('''nodes=>nodes.flatMap(n=>{
      let box=n.querySelector('rect').getBBox();
      return [...n.querySelectorAll('text')].filter(t=>t.getBBox().x+t.getBBox().width>box.x+box.width-4).map(t=>t.textContent);
    })''')
    assert not text_overflows, text_overflows
    invalid_edges = page.locator('.edge').evaluate_all('''edges=>edges.flatMap(e=>{
      const path=e.querySelector('path'),start=path.getPointAtLength(0),end=path.getPointAtLength(path.getTotalLength());
      const inside=(id,p)=>{const b=document.querySelector('[data-node="'+id+'"]').querySelector('rect').getBBox();return p.x>=b.x-1&&p.x<=b.x+b.width+1&&p.y>=b.y-1&&p.y<=b.y+b.height+1};
      return inside(e.dataset.from,start)&&inside(e.dataset.to,end)?[]:[e.dataset.from+' → '+e.dataset.to];
    })''')
    assert not invalid_edges, invalid_edges
    crossed_nodes = page.locator('.edge').evaluate_all('''edges=>edges.flatMap(e=>{
      const path=e.querySelector('path'),bad=new Set();
      const others=[...document.querySelectorAll('.node')].filter(n=>![e.dataset.from,e.dataset.to].includes(n.dataset.node));
      for(let d=0;d<path.getTotalLength();d+=4){const p=path.getPointAtLength(d);for(const n of others){const b=n.querySelector('rect').getBBox();if(p.x>b.x+2&&p.x<b.x+b.width-2&&p.y>b.y+2&&p.y<b.y+b.height-2)bad.add(n.dataset.node)}}
      return [...bad].map(n=>e.dataset.from+' → '+e.dataset.to+' crosses '+n);
    })''')
    assert not crossed_nodes, crossed_nodes
    # Pointer drag must move the scrollable diagram without triggering a node.
    page.locator('#viewport').evaluate('(e)=>{e.scrollTop=0;e.scrollLeft=0}')
    rect = page.locator('#viewport').bounding_box()
    page.mouse.move(rect['x'] + rect['width'] * .7, rect['y'] + 190)
    page.mouse.down()
    page.mouse.move(rect['x'] + rect['width'] * .7, rect['y'] + 90)
    page.mouse.up()
    assert page.locator('#viewport').evaluate('(e)=>e.scrollTop') > 0
    page.locator('[data-tab="catalog"]').click()
    assert page.locator('#api-body tr').count() == 50
    page.locator('#module-filter').select_option('node:mcp')
    assert page.locator('#api-body tr').count() == 46
    page.locator('#module-filter').select_option('all')
    page.locator('#catalog-mode').select_option('tools')
    assert page.locator('#api-body tr').count() == 35
    for role, count in [('pe', 27), ('ops', 24), ('mgr', 27), ('human', 35)]:
        page.locator('#role-filter').select_option(role)
        assert page.locator('#api-body tr').count() == count, role
    page.locator('#role-filter').select_option('all')
    page.locator('#api-search').fill('complete_module_replacement')
    assert page.locator('#api-body tr').count() == 1
    page.locator('.api-open').click()
    assert 'now<expires_at' in page.locator('#api-dialog-body').inner_text()
    page.locator('#api-dialog-body summary').click()
    assert 'isolation_id' in page.locator('#api-dialog-body pre').inner_text()
    page.keyboard.press('Escape')
    page.locator('#api-search').fill('no-such-solar-route')
    assert page.locator('#api-empty').is_visible()
    page.locator('#clear-filters').click()
    page.locator('#catalog-mode').select_option('rest-only')
    assert page.locator('#api-body tr').count() == 15
    page.screenshot(path=str(OUT / 'catalog-1366.png'), full_page=True)
    page.locator('[data-tab="flows"]').click()
    counts = {}
    for key in ['main', 'partial', 'hardware', 'rain', 'shading', 'comm', 'daily']:
        page.locator('#scenario-select').select_option(key)
        n = page.locator('[data-step]').count()
        counts[key] = n
        assert n >= 2
        for i in range(n):
            page.locator(f'[data-step="{i}"]').click()
            assert page.locator('.tool-links button').count() > 0
            # Every displayed tool must resolve to a real HTTP route and role entry.
            for tool in page.locator('.tool-links button').all():
                tool.click()
                assert '/api/v1/' in page.locator('#api-dialog-body').inner_text()
                page.locator('#close-dialog').click()
        assert page.locator('#next-step').is_disabled()
    page.locator('#scenario-select').select_option('hardware')
    page.locator('[data-step="5"]').click()
    page.screenshot(path=str(OUT / 'hardware-1366.png'), full_page=True)
    page.locator('[data-tab="runtime"]').click()
    assert page.locator('#event-body tr').count() == 12
    page.locator('[data-tab="sources"]').click()
    for a in page.locator('#source-links a').all():
        href = a.get_attribute('href')
        assert (ROOT / 'docs' / href).is_file(), href
    # Tab keyboard semantics and focus.
    page.locator('[data-tab="overview"]').focus()
    page.keyboard.press('ArrowRight')
    assert page.locator('[data-tab="catalog"]').get_attribute('aria-selected') == 'true'
    # Responsive content must not cause body horizontal overflow; diagram/table have own scroll.
    widths = [375, 768, 1024, 1440]
    for width in widths:
        page.set_viewport_size({'width': width, 'height': 900})
        for tab in ['overview', 'catalog', 'flows', 'runtime', 'sources']:
            page.locator(f'[data-tab="{tab}"]').click()
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), (width, tab)
        if width == 375:
            page.locator('[data-tab="flows"]').click()
            page.screenshot(path=str(OUT / 'flows-375.png'), full_page=True)
    assert not errors, errors
    assert all(u.startswith('file:') or u.startswith('data:') for u in requests), requests
    result = {'status': 'PASS', 'browser': 'headless Microsoft Edge', 'http': 50, 'tools': 35,
              'role_tools': {'pe': 27, 'ops': 24, 'mgr': 27}, 'nodes': 17, 'edges': 22,
              'scenario_steps': counts, 'responsive_widths': widths,
              'checks': ['file:// offline', 'all tabs', 'role/search/empty filters', 'schema dialog/Escape',
                         'all scenario tool links', 'flow highlight', 'zoom/reset/fullscreen', 'pan', 'keyboard tabs',
                         'SVG node text bounds', 'SVG edge endpoints match declared nodes', 'no edges cross unrelated nodes',
                         'local source links', 'no body horizontal overflow', 'no JS errors', 'no HTTP requests'],
              'errors': errors}
    (OUT / 'browser-results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False, indent=2))
    browser.close()

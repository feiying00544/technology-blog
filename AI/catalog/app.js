(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const raw = JSON.parse($('catalog-data').textContent);
  const items = Array.isArray(raw.items) ? raw.items : [];
  const categories = ['协作与交付', '代码与版本', '运行与验证', '设计与素材', '工具管理'];
  const clients = [['Codex', '#5273df'], ['ClaudeCode', '#d78861'], ['通用', '#5c8d87']];
  const priority = ['project-orchestrator', 'scoped-commit', 'delivery-verification', 'visual-design-review', 'dev-runtime-manager', 'task-handoff'];
  const clientLabel = (name) => ({ClaudeCode: 'Claude Code'}[name] || name);
  const state = {category: '', platform: '', favoritesOnly: false, type: 'all', query: '', sort: 'default', view: 'grid'};
  const renamed = new Map([
    ['skill:commit', 'skill:scoped-commit'],
    ['skill:portrait-reference-match', 'skill:ai-video-portrait-match'],
    ['skill:character-reference-board', 'skill:ai-video-character-boards']
  ]);
  let favorites = new Set();
  let previousFocus = null;
  let toastTimer = null;

  try {
    const saved = JSON.parse(localStorage.getItem('ai-toolbox-favorites') || '[]');
    if (Array.isArray(saved)) {
      favorites = new Set(saved.filter((x) => typeof x === 'string').map((id) => renamed.get(id) || id));
    }
  } catch (_) { /* Storage is optional. */ }

  function store(key, value) {
    try { localStorage.setItem(key, value); } catch (_) { /* Keep the current session usable. */ }
  }
  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }
  const paths = {
    grid: ['M3 3h6v6H3zM15 3h6v6h-6zM3 15h6v6H3zM15 15h6v6h-6z'],
    star: ['m12 2.5 2.9 5.9 6.5.9-4.7 4.6 1.1 6.5L12 17.3l-5.8 3.1 1.1-6.5-4.7-4.6 6.5-.9z'],
    layers: ['M3 8 12 3l9 5-9 5-9-5Zm0 4 9 5 9-5M3 16l9 5 9-5'],
    code: ['m9 5-7 7 7 7M15 5l7 7-7 7'],
    pulse: ['M2 13h5l3-7 4 13 3-9h5'],
    picture: ['M4 4h16v16H4zM5 17l5-5 4 4 2-2 3 3M16 8h.1'],
    sliders: ['M3 6h18M3 12h18M3 18h18M8 4v4M16 10v4M10 16v4'],
    spark: ['m12 2 2.3 7.7L22 12l-7.7 2.3L12 22l-2.3-7.7L2 12l7.7-2.3z']
  };
  function icon(name, className) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    if (className) svg.classList.add(className);
    for (const shape of paths[name] || paths.layers) {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('d', shape);
      svg.append(path);
    }
    return svg;
  }
  const categoryStyle = {
    '协作与交付': ['layers', '#456ce2', '#eef3ff'],
    '代码与版本': ['code', '#8066c6', '#f0edff'],
    '运行与验证': ['pulse', '#398a73', '#eaf7f3'],
    '设计与素材': ['picture', '#bb704b', '#fff3ed'],
    '工具管理': ['sliders', '#487fa5', '#ecf6fd']
  };
  function cardIcon(item) {
    const [categoryIcon, color, background] = categoryStyle[item.category] || categoryStyle['工具管理'];
    const shape = ({'project-orchestrator': 'layers', 'task-handoff': 'spark', 'scoped-commit': 'code',
      'delivery-verification': 'pulse', 'visual-design-review': 'picture', 'dev-runtime-manager': 'sliders',
      'workspace_inspector.py': 'grid', 'verification_runner.py': 'pulse', 'runtime_manager.py': 'sliders',
      'visual_compare.py': 'picture', 'build_catalog.py': 'layers', 'skill_manager.py': 'spark'})[item.name] || categoryIcon;
    const box = node('span', 'card-icon');
    box.style.setProperty('--accent', color);
    box.style.setProperty('--accent-bg', background);
    box.append(icon(shape));
    return box;
  }
  function sourceNames(item) {
    return [...new Set((item.sources || []).flatMap((source) => source.clients))];
  }
  function notify(message) {
    const toast = $('toast');
    toast.textContent = message;
    toast.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toast.hidden = true; }, 2600);
  }
  function setTheme(theme) {
    document.documentElement.dataset.theme = theme;
    $('theme-label').textContent = theme === 'dark' ? '深色' : '浅色';
    $('theme-toggle').setAttribute('aria-label', theme === 'dark' ? '切换浅色主题' : '切换深色主题');
    store('ai-toolbox-theme', theme);
  }
  let initialTheme = 'light';
  try { if (localStorage.getItem('ai-toolbox-theme') === 'dark') initialTheme = 'dark'; } catch (_) { /* Use light. */ }
  setTheme(initialTheme);
  $('theme-toggle').addEventListener('click', () => setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));

  function navButton(parent, options) {
    const button = node('button', 'nav-item' + (options.active ? ' active' : ''));
    button.type = 'button';
    button.disabled = Boolean(options.disabled);
    button.dataset.focusKey = options.key;
    button.setAttribute('aria-pressed', String(options.active));
    if (options.dot) {
      const dot = node('span', 'platform-dot');
      dot.style.setProperty('--dot', options.dot);
      button.append(dot);
    } else button.append(icon(options.icon, 'nav-icon'));
    button.append(node('span', 'nav-name', options.label), node('span', 'nav-count', String(options.count)));
    button.addEventListener('click', options.click);
    parent.append(button);
  }
  function searchable(item) {
    return [item.title, item.name, item.category, item.summary, item.source_description,
      ...(item.keywords || []), ...(item.usage || []), ...(item.notes || []),
      ...(item.detected_flags || []), ...(item.examples || []).flatMap((x) => [x.label, x.text]),
      ...(item.params || []).flatMap((x) => [x.name, x.description]),
      ...(item.sources || []).map((x) => x.path), item.variant_label, ...sourceNames(item)].filter(Boolean).join(' ').toLocaleLowerCase();
  }
  function matchesFilters(item, omit = '') {
    if (state.favoritesOnly && !favorites.has(item.id)) return false;
    if (omit !== 'category' && state.category && item.category !== state.category) return false;
    if (omit !== 'platform' && state.platform && !sourceNames(item).includes(state.platform)) return false;
    if (omit !== 'type' && state.type !== 'all' && item.kind !== state.type) return false;
    const terms = state.query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean);
    const text = searchable(item);
    return terms.every((term) => text.includes(term));
  }
  function relevance(item) {
    const fields = [item.title, item.name, (item.keywords || []).join(' '), item.category, item.summary, searchable(item)]
      .map((value) => (value || '').toLocaleLowerCase());
    return state.query.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean).reduce((score, term) => {
      const rank = fields.findIndex((value) => value.includes(term));
      return score + (rank < 0 ? fields.length : rank);
    }, 0);
  }
  function filtered() {
    const visible = items.filter((item) => matchesFilters(item));
    visible.sort((a, b) => {
      if (state.sort === 'default') {
        if (state.query.trim()) {
          const rank = relevance(a) - relevance(b);
          if (rank) return rank;
        }
        const left = priority.indexOf(a.name), right = priority.indexOf(b.name);
        const score = (left < 0 ? 1000 : left) - (right < 0 ? 1000 : right);
        if (score) return score;
      }
      return a.title.localeCompare(b.title, 'zh-CN') || a.name.localeCompare(b.name);
    });
    return visible;
  }
  function renderNav() {
    const primary = $('primary-nav'), category = $('category-nav'), platform = $('platform-nav');
    primary.replaceChildren(); category.replaceChildren(); platform.replaceChildren();
    navButton(primary, {key: 'all', icon: 'grid', label: '全部资源', count: items.length,
      active: !state.favoritesOnly && !state.category && !state.platform,
      click: () => updateFromNav(() => { state.favoritesOnly = false; state.category = ''; state.platform = ''; })});
    navButton(primary, {key: 'favorite', icon: 'star', label: '我的收藏', count: items.filter((x) => favorites.has(x.id)).length,
      active: state.favoritesOnly, click: () => updateFromNav(() => { state.favoritesOnly = !state.favoritesOnly; })});
    const categoryPool = items.filter((item) => matchesFilters(item, 'category'));
    for (const name of categories) {
      const count = categoryPool.filter((item) => item.category === name).length;
      navButton(category, {key: 'category:' + name, icon: (categoryStyle[name] || [])[0], label: name, count,
        active: state.category === name, disabled: count === 0 && state.category !== name,
        click: () => updateFromNav(() => { state.category = state.category === name ? '' : name; })});
    }
    const platformPool = items.filter((item) => matchesFilters(item, 'platform'));
    for (const [name, color] of clients) {
      if (!items.some((item) => sourceNames(item).includes(name)) && state.platform !== name) continue;
      const count = platformPool.filter((item) => sourceNames(item).includes(name)).length;
      navButton(platform, {key: 'platform:' + name, dot: color, label: clientLabel(name), count,
        active: state.platform === name, disabled: count === 0 && state.platform !== name,
        click: () => updateFromNav(() => { state.platform = state.platform === name ? '' : name; })});
    }
  }
  function renderTabs() {
    const container = $('type-tabs'); container.replaceChildren();
    const pool = items.filter((item) => matchesFilters(item, 'type'));
    for (const [kind, label] of [['all', '全部'], ['skill', 'Skills'], ['tool', 'Tools']]) {
      const button = node('button', 'tab' + (state.type === kind ? ' active' : ''));
      button.type = 'button'; button.dataset.focusKey = 'type:' + kind;
      button.setAttribute('aria-pressed', String(state.type === kind));
      const count = kind === 'all' ? pool.length : pool.filter((x) => x.kind === kind).length;
      button.disabled = kind !== 'all' && count === 0 && state.type !== kind;
      button.append(node('span', '', label), node('span', 'tab-count', String(count)));
      button.addEventListener('click', () => { state.type = kind !== 'all' && state.type === kind ? 'all' : kind; render(); });
      container.append(button);
    }
  }
  function renderFilters() {
    const chips = $('filter-chips'); chips.replaceChildren();
    const selected = [];
    if (state.category) selected.push(['category', state.category]);
    if (state.platform) selected.push(['platform', clientLabel(state.platform)]);
    if (state.type !== 'all') selected.push(['type', state.type === 'skill' ? 'Skills' : 'Tools']);
    if (state.favoritesOnly) selected.push(['favorites', '仅收藏']);
    if (state.query.trim()) selected.push(['query', state.query.trim()]);
    $('active-filters').hidden = selected.length === 0;
    for (const [index, [key, label]] of selected.entries()) {
      const button = node('button', 'filter-chip');
      button.type = 'button'; button.dataset.filterKey = key; button.setAttribute('aria-label', `移除筛选：${label}`);
      button.append(node('span', 'filter-chip-label', label));
      const close = node('span', 'filter-chip-close', '×'); close.setAttribute('aria-hidden', 'true'); button.append(close);
      button.addEventListener('click', () => {
        const neighbor = (selected[index + 1] || selected[index - 1] || [])[0];
        if (key === 'category') state.category = '';
        else if (key === 'platform') state.platform = '';
        else if (key === 'type') state.type = 'all';
        else if (key === 'favorites') state.favoritesOnly = false;
        else { state.query = ''; $('search').value = ''; }
        render();
        const next = [...$('filter-chips').children].find((chip) => chip.dataset.filterKey === neighbor);
        (next || $('search')).focus({preventScroll: true});
      });
      chips.append(button);
    }
  }
  function toggleFavorite(item) {
    if (favorites.has(item.id)) favorites.delete(item.id); else favorites.add(item.id);
    store('ai-toolbox-favorites', JSON.stringify([...favorites].sort()));
    render();
  }
  function renderCard(item) {
    const article = node('article', 'resource-card');
    const main = node('button', 'card-main'); main.type = 'button';
    main.setAttribute('aria-label', `查看${item.title}详情`);
    main.append(cardIcon(item), node('span', 'card-title', item.title), node('span', 'card-name',
      item.variant_label ? `${item.name} · ${item.variant_label}` : item.name),
      node('span', 'card-summary', item.summary));
    const footer = node('span', 'card-footer');
    footer.append(node('span', 'platform-indicator'), node('span', 'platform-name', sourceNames(item).map(clientLabel).join(' / ')),
      node('span', 'footer-divider', '·'), node('span', 'category-name', item.category),
      node('span', 'kind-label', item.kind === 'skill' ? 'Skill' : 'Tool'));
    main.append(footer); main.addEventListener('click', () => openDetail(item.id));
    const favorite = node('button', 'favorite'); favorite.type = 'button'; favorite.dataset.focusKey = 'favorite:' + item.id;
    favorite.setAttribute('aria-pressed', String(favorites.has(item.id)));
    favorite.setAttribute('aria-label', `${favorites.has(item.id) ? '取消收藏' : '收藏'}${item.title}`);
    favorite.append(icon('star')); favorite.addEventListener('click', () => toggleFavorite(item));
    article.append(main, favorite); return article;
  }
  function render() {
    const active = document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.focusKey : null;
    renderNav(); renderTabs(); renderFilters();
    const visible = filtered(), results = $('results');
    results.replaceChildren(...visible.map(renderCard));
    results.classList.toggle('list', state.view === 'list');
    $('empty-state').hidden = visible.length !== 0;
    $('results-summary').textContent = `找到 ${visible.length} 项资源`;
    $('total-count').textContent = `${items.length} 项`;
    $('clear-search').hidden = !state.query;
    $('grid-view').setAttribute('aria-pressed', String(state.view === 'grid'));
    $('list-view').setAttribute('aria-pressed', String(state.view === 'list'));
    if (active) {
      const replacement = [...document.querySelectorAll('[data-focus-key]')].find((x) => x.dataset.focusKey === active);
      if (replacement && !replacement.disabled) replacement.focus({preventScroll: true});
      else $('search').focus({preventScroll: true});
    }
  }
  function resetFilters() {
    state.category = ''; state.platform = ''; state.favoritesOnly = false; state.type = 'all'; state.query = '';
    $('search').value = ''; render();
  }
  $('search').addEventListener('input', (event) => { state.query = event.target.value; render(); });
  $('clear-search').addEventListener('click', () => { state.query = ''; $('search').value = ''; render(); $('search').focus(); });
  $('clear-all-filters').addEventListener('click', () => { resetFilters(); $('search').focus(); });
  $('sort').addEventListener('change', (event) => { state.sort = event.target.value; render(); });
  $('grid-view').addEventListener('click', () => { state.view = 'grid'; render(); });
  $('list-view').addEventListener('click', () => { state.view = 'list'; render(); });
  let sidebarFocusFrame = null;
  function cancelSidebarFocus() {
    if (sidebarFocusFrame !== null) window.cancelAnimationFrame(sidebarFocusFrame);
    sidebarFocusFrame = null;
  }
  function sidebarOpen(open) {
    cancelSidebarFocus();
    $('sidebar').classList.toggle('open', open);
    $('sidebar-backdrop').hidden = !open;
    $('filters-open').setAttribute('aria-expanded', String(open));
    $('sidebar').inert = !open && window.innerWidth <= 900;
    $('main-content').inert = open;
    document.querySelector('.skip-link').inert = open;
    if (open) { $('sidebar').setAttribute('role', 'dialog'); $('sidebar').setAttribute('aria-modal', 'true'); }
    else { $('sidebar').removeAttribute('role'); $('sidebar').removeAttribute('aria-modal'); }
    document.body.classList.toggle('filters-open', open);
    if (open) {
      window.getComputedStyle($('sidebar')).visibility;
      $('filters-close').focus({preventScroll: true});
      sidebarFocusFrame = window.requestAnimationFrame(() => {
        sidebarFocusFrame = null;
        if (window.innerWidth <= 900 && $('sidebar').classList.contains('open') &&
            !$('sidebar').inert && !$('sidebar').contains(document.activeElement)) {
          $('filters-close').focus({preventScroll: true});
        }
      });
    } else if (window.innerWidth <= 900) $('filters-open').focus({preventScroll: true});
  }
  function updateFromNav(update) {
    update();
    if (window.innerWidth <= 900 && $('sidebar').classList.contains('open')) sidebarOpen(false);
    render();
  }
  $('filters-open').addEventListener('click', () => sidebarOpen(true));
  $('filters-close').addEventListener('click', () => sidebarOpen(false));
  $('sidebar-backdrop').addEventListener('click', () => sidebarOpen(false));
  window.addEventListener('resize', () => {
    if (window.innerWidth > 900) {
      const focusOnMobileControl = document.activeElement === $('filters-close') || document.activeElement === $('filters-open');
      cancelSidebarFocus();
      $('sidebar').classList.remove('open'); $('sidebar-backdrop').hidden = true; $('filters-open').setAttribute('aria-expanded', 'false');
      $('sidebar').inert = false; $('main-content').inert = false; document.querySelector('.skip-link').inert = false;
      $('sidebar').removeAttribute('role'); $('sidebar').removeAttribute('aria-modal'); document.body.classList.remove('filters-open');
      if (focusOnMobileControl) {
        const target = $('primary-nav').querySelector('button:not([disabled])') || $('search');
        target.focus({preventScroll: true});
      }
    } else if (!$('sidebar').classList.contains('open')) {
      $('sidebar').inert = true;
    }
  });

  function section(title) {
    const box = node('section', 'detail-section'); box.append(node('h3', '', title)); return box;
  }
  function textList(title, values) {
    if (!values || !values.length) return null;
    const box = section(title), list = node('ul');
    for (const text of values) list.append(node('li', '', text));
    box.append(list); return box;
  }
  async function copyText(text, block) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text); notify('已复制'); return;
      }
    } catch (_) { /* Try a local fallback. */ }
    const temporary = node('textarea', 'manual-copy'); temporary.value = text;
    temporary.setAttribute('aria-label', '待复制内容'); block.append(temporary); temporary.focus(); temporary.select();
    let copied = false;
    try { copied = document.execCommand('copy'); } catch (_) { copied = false; }
    if (copied) { temporary.remove(); notify('已复制'); }
    else { notify('无法自动复制，请手动复制已选内容'); }
  }
  function copyBlock(label, text) {
    const block = node('div', 'copy-block'), head = node('div', 'copy-head');
    const button = node('button', 'copy-button', '复制'); button.type = 'button';
    button.setAttribute('aria-label', '复制' + label); button.addEventListener('click', () => copyText(text, block));
    head.append(node('strong', '', label), button); block.append(head, node('pre', '', text)); return block;
  }
  function setHash(id) {
    const hash = id ? '#resource=' + encodeURIComponent(id) : location.pathname + location.search;
    try { history.replaceState(null, '', hash); } catch (_) { if (id) location.hash = hash; else location.hash = ''; }
  }
  function detailContent(item) {
    const body = $('detail-body'); body.replaceChildren();
    const heading = node('div', 'detail-heading'), intro = node('div');
    const title = node('h2', '', item.title); title.id = 'detail-title';
    intro.append(title, node('p', 'detail-name', item.name)); heading.append(cardIcon(item), intro);
    body.append(heading, node('p', 'detail-summary', item.summary));
    const meta = node('div', 'detail-meta');
    for (const label of [item.kind === 'skill' ? 'Skill' : 'Tool', item.category, ...sourceNames(item).map(clientLabel)]) meta.append(node('span', '', label));
    body.append(meta);
    const usage = textList('使用场景', item.usage); if (usage) body.append(usage);
    if (item.examples && item.examples.length) {
      const examples = section('使用示例');
      for (const example of item.examples) examples.append(copyBlock(example.label || '示例', example.text));
      body.append(examples);
    }
    if (item.params && item.params.length) {
      const parameters = section('参数说明'), list = node('ul');
      for (const entry of item.params) {
        const line = node('li'); line.append(node('strong', '', entry.name), document.createTextNode(' — ' + entry.description)); list.append(line);
      }
      parameters.append(list); body.append(parameters);
    } else if (item.detected_flags && item.detected_flags.length) {
      const parameters = section('源码中可见的参数');
      parameters.append(node('p', '', item.detected_flags.join('  '))); body.append(parameters);
    }
    const notes = textList('注意事项', item.notes); if (notes) body.append(notes);
    const sources = section('源码位置'), links = node('div', 'source-list');
    for (const source of item.sources || []) {
      if (!source.href || /^(?:[a-z][a-z0-9+.-]*:|\/|\\)/i.test(source.href) || source.href.split('/').includes('..')) continue;
      const link = node('a', 'source-link'); link.href = source.href; link.target = '_blank'; link.rel = 'noopener';
      link.append(node('strong', '', source.clients.map(clientLabel).join(' / ')), node('span', '', source.path)); links.append(link);
    }
    sources.append(links); body.append(sources);
    const related = (item.related || []).map((id) => items.find((x) => x.id === id)).filter(Boolean);
    if (related.length) {
      const box = section('关联资源'), list = node('div', 'related-list');
      for (const other of related) {
        const button = node('button', 'related-button', other.title); button.type = 'button';
        button.addEventListener('click', () => openDetail(other.id)); list.append(button);
      }
      box.append(list); body.append(box);
    }
    if (item.source_description && item.source_description !== item.summary) {
      const original = section('源码说明'); original.append(node('p', '', item.source_description)); body.append(original);
    }
  }
  function openDetail(id, updateHash = true) {
    const item = items.find((entry) => entry.id === id); if (!item) return false;
    const dialog = $('detail-dialog');
    if (!dialog.open) previousFocus = document.activeElement;
    detailContent(item);
    if (!dialog.open) {
      try { dialog.showModal(); } catch (_) { dialog.setAttribute('open', ''); }
    }
    if (updateHash) setHash(item.id);
    $('detail-close').focus(); return true;
  }
  function closeDetail(updateHash = true) {
    const dialog = $('detail-dialog');
    if (dialog.open) {
      if (typeof dialog.close === 'function') dialog.close(); else dialog.removeAttribute('open');
    }
    if (updateHash) setHash('');
    if (previousFocus && previousFocus.isConnected) previousFocus.focus();
  }
  $('detail-close').addEventListener('click', () => closeDetail());
  $('detail-dialog').addEventListener('cancel', (event) => { event.preventDefault(); closeDetail(); });
  $('detail-dialog').addEventListener('click', (event) => { if (event.target === $('detail-dialog')) closeDetail(); });
  function openFromHash() {
    const id = new URLSearchParams(location.hash.slice(1)).get('resource');
    if (id) openDetail(renamed.get(id) || id, renamed.has(id)); else if ($('detail-dialog').open) closeDetail(false);
  }
  window.addEventListener('hashchange', openFromHash);
  document.addEventListener('keydown', (event) => {
    const target = event.target;
    const editing = target && (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable);
    if (event.key === 'Tab' && $('sidebar').classList.contains('open')) {
      const controls = [...$('sidebar').querySelectorAll('button:not([disabled])')].filter((button) => button.offsetParent !== null);
      if (controls.length && event.shiftKey && document.activeElement === controls[0]) { event.preventDefault(); controls[controls.length - 1].focus(); }
      else if (controls.length && !event.shiftKey && document.activeElement === controls[controls.length - 1]) { event.preventDefault(); controls[0].focus(); }
    } else if (event.key === '/' && !editing && !$('detail-dialog').open && !$('sidebar').classList.contains('open') && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault(); $('search').focus();
    } else if (event.key === 'Escape' && !$('detail-dialog').open) {
      if ($('sidebar').classList.contains('open')) { event.preventDefault(); sidebarOpen(false); }
      else if (state.query) { event.preventDefault(); state.query = ''; $('search').value = ''; render(); $('search').focus(); }
    }
  });
  $('sidebar').inert = window.innerWidth <= 900;
  render(); openFromHash();
})();

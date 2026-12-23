'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../catalog/app.js'), 'utf8');
function section(first, next) {
  const start = source.indexOf(`  function ${first}(`);
  const end = source.indexOf(`  function ${next}(`, start);
  assert.ok(start >= 0 && end > start, `missing ${first}`);
  return source.slice(start, end);
}
const aliases = source.slice(source.indexOf('  const renamed ='), source.indexOf('  function store('));
const savedIds = vm.runInNewContext(aliases + '\nArray.from(favorites)', {
  localStorage: {getItem: () => JSON.stringify(['skill:commit', 'skill:scoped-commit', 'skill:code-review'])}
});
assert.deepEqual(Array.from(savedIds), ['skill:scoped-commit', 'skill:code-review']);
const clientsForSource = vm.runInNewContext(section('sourceNames', 'notify') + '\nsourceNames');
assert.deepEqual(Array.from(clientsForSource({sources: [{clients: ['Codex', 'ClaudeCode']}]})),
  ['Codex', 'ClaudeCode']);
assert.deepEqual(Array.from(clientsForSource({sources: [{clients: ['ClaudeCode']}, {clients: ['ClaudeCode']}]})),
  ['ClaudeCode']);
function element(text = '') {
  return {
    textContent: text, children: [], dataset: {}, attributes: {}, disabled: false,
    replaceChildren(...children) { this.children = children; },
    append(...children) { this.children.push(...children); },
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(name, fn) { this[name] = fn; },
    focus() { this.focused = true; }
  };
}
const nodes = Object.fromEntries(['primary-nav', 'category-nav', 'platform-nav', 'type-tabs', 'filter-chips', 'active-filters', 'search'].map((id) => [id, element()]));
const items = [
  {id: 'a', category: '工具管理', kind: 'skill', sources: ['Codex'], text: '归档'},
  {id: 'b', category: '工具管理', kind: 'skill', sources: ['通用'], text: '初始化'},
  {id: 'c', category: '工具管理', kind: 'tool', sources: ['Codex', 'ClaudeCode'], text: '工具'},
  {id: 'd', category: '工具管理', kind: 'tool', sources: ['Codex'], text: '工具'},
  {id: 'e', category: '工具管理', kind: 'tool', sources: ['通用'], text: '工具'},
  {id: 'f', category: '设计与素材', kind: 'skill', sources: ['Codex', 'ClaudeCode'], text: '设计'}
];
const state = {category: '工具管理', platform: '', favoritesOnly: false, type: 'skill', query: '', sort: 'name', view: 'list'};
const favorites = new Set(['a', 'c']);
const nav = [];
const context = {
  state, favorites, items,
  categories: ['工具管理', '设计与素材'],
  clients: [['Codex', '#000'], ['ClaudeCode', '#000'], ['通用', '#000']],
  categoryStyle: {},
  sourceNames: (item) => [...new Set(item.sources)],
  searchable: (item) => item.text.toLocaleLowerCase(),
  clientLabel: (name) => name === 'ClaudeCode' ? 'Claude Code' : name,
  node: (_tag, _className, text) => element(text),
  $: (id) => nodes[id],
  navButton: (_parent, options) => nav.push(options),
  updateFromNav: (fn) => fn(),
  render: () => {},
};
const code = [section('matchesFilters', 'relevance'), section('renderNav', 'renderTabs'),
  section('renderTabs', 'renderFilters'), section('renderFilters', 'toggleFavorite'),
  source.slice(source.indexOf('  function resetFilters('), source.indexOf("  $('search').addEventListener"))].join('\n');
vm.createContext(context);
vm.runInContext(code, context);
context.render = () => context.renderFilters();
const count = (omit, pred = () => true) => items.filter((item) => context.matchesFilters(item, omit) && pred(item)).length;

assert.equal(count('type'), 5);
assert.equal(count('type', (x) => x.kind === 'skill'), 2);
assert.equal(count('type', (x) => x.kind === 'tool'), 3);
assert.equal(count('platform', (x) => x.sources.includes('Codex')), 1);
assert.equal(count('platform', (x) => x.sources.includes('ClaudeCode')), 0);
assert.equal(count('platform', (x) => x.sources.includes('通用')), 1);
context.renderNav();
assert.equal(nav.find((x) => x.key === 'platform:ClaudeCode').disabled, true);
assert.equal(nav.find((x) => x.key === 'platform:Codex').count, 1);
context.renderTabs();
assert.deepEqual(nodes['type-tabs'].children.map((x) => x.children[1].textContent), ['5', '2', '3']);
nodes['type-tabs'].children[1].click();
assert.equal(state.type, 'all');
state.type = 'skill';

state.platform = 'ClaudeCode'; state.query = 'missing';
nav.length = 0; context.renderNav(); context.renderTabs();
assert.equal(nav.find((x) => x.key === 'platform:ClaudeCode').disabled, false);
assert.equal(nav.find((x) => x.key === 'category:工具管理').disabled, false);
assert.equal(nodes['type-tabs'].children[0].disabled, false);
assert.equal(nodes['type-tabs'].children[1].disabled, false);
assert.equal(nodes['type-tabs'].children[2].disabled, true);

state.query = ''; state.category = ''; state.platform = 'ClaudeCode'; state.type = 'all';
assert.equal(count('type'), 2); // A resource with multiple clients is counted only once.
state.platform = ''; state.favoritesOnly = true; state.query = '工具';
assert.equal(count('type'), 1);
state.favoritesOnly = false; state.query = '';

state.category = '工具管理'; state.platform = 'ClaudeCode'; state.type = 'skill'; state.favoritesOnly = true;
state.query = '<img src=x onerror=1>'; nodes.search.value = state.query;
context.renderFilters();
assert.equal(nodes['active-filters'].hidden, false);
assert.equal(nodes['filter-chips'].children.length, 5);
assert.equal(nodes['filter-chips'].children[4].children[0].textContent, state.query);
nodes['filter-chips'].children[4].click();
assert.equal(state.query, '');
assert.equal(nodes.search.value, '');
assert.equal(nodes['filter-chips'].children[3].dataset.filterKey, 'favorites');
assert.equal(nodes['filter-chips'].children[3].focused, true);
assert.notEqual(nodes.search.focused, true);
assert.equal(state.category, '工具管理');
assert.equal(state.platform, 'ClaudeCode');
assert.equal(state.type, 'skill');
assert.equal(state.favoritesOnly, true);
context.renderFilters(); nodes['filter-chips'].children[0].click();
assert.equal(state.category, ''); assert.equal(state.platform, 'ClaudeCode');
assert.equal(nodes['filter-chips'].children[0].dataset.filterKey, 'platform');
assert.equal(nodes['filter-chips'].children[0].focused, true);
context.renderFilters(); nodes['filter-chips'].children[0].click();
assert.equal(state.platform, ''); assert.equal(state.type, 'skill');
context.renderFilters(); nodes['filter-chips'].children[0].click();
assert.equal(state.type, 'all'); assert.equal(state.favoritesOnly, true);
context.renderFilters(); nodes['filter-chips'].children[0].click();
assert.equal(state.favoritesOnly, false); assert.equal(favorites.size, 2);
assert.equal(nodes.search.focused, true);
context.renderFilters();
assert.equal(nodes['active-filters'].hidden, true);
Object.assign(state, {category: '工具管理', platform: 'Codex', type: 'tool', favoritesOnly: true, query: '归档'});
nodes.search.value = '归档'; context.resetFilters();
assert.equal(state.category, ''); assert.equal(state.platform, ''); assert.equal(state.type, 'all');
assert.equal(state.favoritesOnly, false); assert.equal(state.query, ''); assert.equal(nodes.search.value, '');
assert.equal(favorites.size, 2);
assert.equal(state.sort, 'name');
assert.equal(state.view, 'list');

function classes() {
  const values = new Set();
  return {
    add: (name) => values.add(name), remove: (name) => values.delete(name),
    contains: (name) => values.has(name),
    toggle(name, on) { if (on) values.add(name); else values.delete(name); }
  };
}
const mobileNodes = Object.fromEntries(['sidebar', 'sidebar-backdrop', 'filters-open', 'filters-close', 'main-content', 'primary-nav', 'search'].map((id) => [id, element()]));
for (const value of Object.values(mobileNodes)) {
  value.classList = classes();
  value.removeAttribute = (name) => { delete value.attributes[name]; };
}
const skip = element();
const mobileDocument = {activeElement: null, body: {classList: classes()}, querySelector: () => skip};
const desktopNav = element();
desktopNav.focus = () => { mobileDocument.activeElement = desktopNav; };
mobileNodes['primary-nav'].querySelector = () => desktopNav;
const frames = new Map(); let frameId = 0; let resizeHandler; let failInitialFocus = true;
mobileNodes.sidebar.contains = (value) => value === mobileNodes['filters-close'];
mobileNodes['filters-close'].focus = () => {
  if (failInitialFocus) { failInitialFocus = false; return; }
  mobileDocument.activeElement = mobileNodes['filters-close'];
};
mobileNodes['filters-open'].focus = () => { mobileDocument.activeElement = mobileNodes['filters-open']; };
const mobileWindow = {
  innerWidth: 390,
  getComputedStyle: () => ({visibility: 'visible'}),
  requestAnimationFrame(fn) { const id = ++frameId; frames.set(id, fn); return id; },
  cancelAnimationFrame(id) { frames.delete(id); },
  addEventListener(name, fn) { if (name === 'resize') resizeHandler = fn; }
};
const mobile = {window: mobileWindow, document: mobileDocument, $: (id) => mobileNodes[id]};
vm.createContext(mobile);
const openStart = source.indexOf('  let sidebarFocusFrame = null;');
const openEnd = source.indexOf('  function updateFromNav(', openStart);
const resizeStart = source.indexOf("  window.addEventListener('resize',", openEnd);
const resizeEnd = source.indexOf('\n\n  function section(', resizeStart);
assert.ok(openStart >= 0 && openEnd > openStart && resizeStart > openEnd && resizeEnd > resizeStart);
vm.runInContext(source.slice(openStart, openEnd) + '\n' + source.slice(resizeStart, resizeEnd), mobile);
function flushFrames() { const callbacks = [...frames.values()]; frames.clear(); callbacks.forEach((fn) => fn()); }
mobile.sidebarOpen(true);
assert.equal(mobileNodes.sidebar.inert, false);
assert.equal(mobileNodes['main-content'].inert, true);
flushFrames();
assert.equal(mobileDocument.activeElement, mobileNodes['filters-close']);
failInitialFocus = true; mobile.sidebarOpen(true); mobile.sidebarOpen(false); flushFrames();
assert.equal(mobileDocument.activeElement, mobileNodes['filters-open']);
assert.equal(mobileNodes.sidebar.inert, true);
failInitialFocus = true; mobile.sidebarOpen(true); mobileWindow.innerWidth = 1200; resizeHandler(); flushFrames();
assert.equal(mobileNodes.sidebar.classList.contains('open'), false);
assert.equal(mobileNodes['main-content'].inert, false);
assert.equal(frames.size, 0);
assert.equal(mobileDocument.activeElement, desktopNav);
console.log('catalog filter checks passed');

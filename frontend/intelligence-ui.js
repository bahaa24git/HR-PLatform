// Northstar intelligence layer: role dashboards, AI agent, evaluations, planner,
// document intelligence, automations and recommendations.
// All data comes from authorized API endpoints; the server enforces every rule.
import {renderReport} from './report-format.js';
import {S,$,$$,t,esc,api,toast,busy,empty,heading,money,btn,icon,tag,modal,close,dateText,fileData,labelFor,pdfLink,today} from './ui.js';

const ROLE = () => S.boot.user.role;
const MANAGERS = ['hr', 'manager', 'leader', 'sales_leader', 'sales_manager', 'project_manager', 'owner', 'executive'];

// ------------------------------------------------------------------ formatting

function fmt(value, format) {
  if (value === null || value === undefined || value === '') return '—';
  switch (format) {
    case 'money': return money(value);
    case 'percent': return `${Number(value).toLocaleString(S.lang === 'ar' ? 'ar-EG' : 'en-GB', {maximumFractionDigits: 1})}%`;
    case 'hours': return `${Number(value).toLocaleString(undefined, {maximumFractionDigits: 1})} h`;
    case 'number': return typeof value === 'number' ? value.toLocaleString(S.lang === 'ar' ? 'ar-EG' : 'en-GB', {maximumFractionDigits: 1}) : esc(value);
    case 'date': case 'datetime': return dateText(value);
    case 'list': return Array.isArray(value) ? value.map(esc).join(' · ') : esc(value);
    case 'bool': return value ? t('Yes') : t('No');
    case 'skill': return value === 'declared' ? `<span class="ns-muted">${t('declared')}</span>` : esc(value);
    default: return esc(value);
  }
}

function cell(value, format) {
  if (format === 'status') return value ? tag(String(value)) : '—';
  if (['list', 'skill', 'number', 'percent', 'money', 'hours', 'date', 'datetime', 'bool'].includes(format)) return fmt(value, format);
  return esc(value ?? '—');
}

function trend(item) {
  if (item.change_percent === null || item.change_percent === undefined) return item.previous !== undefined && item.previous !== null ? `<span class="ns-trend flat">${t('Previous')}: ${fmt(item.previous, item.format)}</span>` : '';
  const up = item.change_percent > 0, flat = item.change_percent === 0;
  return `<span class="ns-trend ${flat ? 'flat' : up ? 'up' : 'down'}" title="${t('Compared with the previous period')}: ${esc(fmt(item.previous, item.format))}">${flat ? '→' : up ? '▲' : '▼'} ${Math.abs(item.change_percent)}%</span>`;
}

function kpiCard(item) {
  const attrs = item.page ? `data-action="navigate" data-page="${esc(item.page)}" role="button" tabindex="0"` : '';
  const shown = item.format === 'text' ? esc(item.value ?? '—') : fmt(item.value, item.format);
  const plain = String(shown).replace(/<[^>]+>/g, '');
  return `<article class="metric ns-kpi ${item.status === 'risk' ? 'risk' : ''} ${item.page ? 'clickable' : ''}" ${attrs}><div class="metric-label">${esc(t(item.label))}</div><strong class="${plain.length > 11 ? 'long' : ''}" title="${plain}">${shown}</strong>${trend(item)}<small>${esc(t(item.note || ''))}</small></article>`;
}

function barChart(w) {
  const labels = w.labels || [], series = w.series || [];
  if (!labels.length || series.every(s => s.values.every(v => v === null || v === 0))) return `<section class="panel ns-widget ${w.size || 'half'}"><div class="panel-head"><div><h2>${esc(t(w.title))}</h2></div></div>${empty('No data recorded for this chart yet', w.note || '')}</section>`;
  const values = series.flatMap(s => s.values).filter(v => typeof v === 'number');
  const max = Math.max(1, ...values), min = Math.min(0, ...values), range = max - min || 1;
  const width = 640, height = 230, left = 46, bottom = 190, plot = 165;
  const groupWidth = (width - left - 10) / labels.length, barWidth = Math.max(4, Math.min(26, (groupWidth - 8) / series.length));
  const y = v => bottom - ((v - min) / range) * plot;
  const maxChars = Math.max(4, Math.floor(groupWidth / 6.2));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => min + f * range);
  const short = v => w.format === 'money' ? new Intl.NumberFormat(undefined, {notation: 'compact', maximumFractionDigits: 1}).format(v / 100) : w.format === 'percent' ? Math.round(v) + '%' : new Intl.NumberFormat(undefined, {notation: 'compact', maximumFractionDigits: 1}).format(v);
  const bars = labels.map((label, i) => series.map((s, k) => {
    const v = s.values[i], x = left + i * groupWidth + (groupWidth - barWidth * series.length) / 2 + k * barWidth;
    if (v === null || v === undefined) return `<g><title>${esc(label)} · ${esc(s.name)}: ${t('no data')}</title><rect x="${x}" y="${bottom - 2}" width="${barWidth - 2}" height="2" class="ns-bar-missing"/></g>`;
    const top = Math.min(y(v), y(0)), h = Math.max(1.5, Math.abs(y(v) - y(0)));
    return `<g><title>${esc(label)} · ${esc(s.name)}: ${esc(fmt(v, w.format).replace(/<[^>]+>/g, ''))}</title><rect x="${x}" y="${top}" width="${barWidth - 2}" height="${h}" rx="3" class="ns-bar s${k}"/></g>`;
  }).join('') + `<text x="${left + i * groupWidth + groupWidth / 2}" y="${bottom + 16}" text-anchor="middle"><title>${esc(label)}</title>${esc(String(label).length > maxChars ? String(label).slice(0, Math.max(3, maxChars - 1)) + '…' : label)}</text>`).join('');
  return `<section class="panel ns-widget ${w.size || 'half'}"><div class="panel-head"><div><h2>${esc(t(w.title))}</h2>${w.note ? `<p>${esc(t(w.note))}</p>` : ''}</div></div><div class="chart-wrap"><svg viewBox="0 0 ${width} ${height}" class="chart ns-chart" role="img" aria-label="${esc(t(w.title))}">${ticks.map(v => `<line x1="${left}" x2="${width - 6}" y1="${y(v)}" y2="${y(v)}" class="gridline"/><text x="${left - 6}" y="${y(v) + 3}" text-anchor="end">${esc(short(v))}</text>`).join('')}${bars}</svg></div><div class="legend">${series.map((s, k) => `<span><i class="ns-dot s${k}"></i>${esc(t(s.name))}</span>`).join('')}</div></section>`;
}

function linkAttrs(link, row) {
  if (!link) return '';
  if (link.kind === 'page') return `data-action="navigate" data-page="${esc(link.page)}"`;
  if (!row.id) return '';
  return `data-action="${link.kind === 'h' ? 'h-view' : 'b-view'}" data-entity="${esc(link.entity)}" data-id="${row.id}"`;
}

function tableWidget(w) {
  const rows = w.rows || [];
  const body = rows.length ? `<div class="table-wrap"><table class="ns-table"><thead><tr>${w.columns.map(c => `<th>${esc(t(c.label))}</th>`).join('')}</tr></thead><tbody>${rows.map(r => {
    const attrs = linkAttrs(w.link, r);
    return `<tr ${attrs ? `class="clickable" ${attrs} tabindex="0"` : ''}>${w.columns.map(c => `<td>${cell(r[c.key], c.format)}</td>`).join('')}</tr>`;
  }).join('')}</tbody></table></div>` : `<div class="ns-empty">${esc(t(w.empty || 'No records in this view yet.'))}</div>`;
  return `<section class="panel ns-widget ${w.size || 'half'}"><div class="panel-head"><div><h2>${esc(t(w.title))}</h2>${w.note ? `<p>${esc(t(w.note))}</p>` : ''}</div>${w.link?.kind === 'page' ? btn('Open', 'navigate', `data-page="${esc(w.link.page)}"`, 'small') : ''}</div>${body}</section>`;
}

function insightsWidget(w) {
  return `<section class="panel ns-widget ${w.size || 'half'}"><div class="panel-head"><div><h2>${esc(t(w.title))}</h2><p>${esc(t(w.note || ''))}</p></div>${icon('spark')}</div>${w.items.length ? `<div class="ns-insights">${w.items.map(i => `<article class="ns-insight"><div class="row between"><b>${esc(i.title)}</b><span class="badge ${i.method === 'rule' ? 'blue' : 'amber'}">${t(i.method === 'rule' ? 'Rule-based' : 'AI-assisted')}</span></div><p>${esc(i.detail || '')}</p><small>${esc(i.source || '')} · ${t('Updated')} ${dateText(i.updated)}</small>${i.id ? btn('Review', 'navigate', 'data-page="recommendations"', 'small ghost') : ''}</article>`).join('')}</div>` : `<div class="ns-empty">${t('No open recommendations. Automations run on schedule and when work changes.')}</div>`}</section>`;
}

function widget(w) {
  if (w.type === 'kpis') return `<section class="metrics ns-kpis">${w.items.map(kpiCard).join('')}</section>`;
  if (w.type === 'bar') return barChart(w);
  if (w.type === 'table') return tableWidget(w);
  if (w.type === 'insights') return insightsWidget(w);
  return '';
}

// ------------------------------------------------------------------ dashboard

function presets() {
  const d = new Date(), iso = x => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
  const end = iso(d);
  const month = iso(new Date(d.getFullYear(), d.getMonth(), 1));
  const days30 = iso(new Date(d.getFullYear(), d.getMonth(), d.getDate() - 29));
  const quarter = iso(new Date(d.getFullYear(), Math.floor(d.getMonth() / 3) * 3, 1));
  const year = iso(new Date(d.getFullYear(), 0, 1));
  return [['This month', month, end], ['Last 30 days', days30, end], ['This quarter', quarter, end], ['Year to date', year, end]];
}

async function dashboardPage() {
  S.dashboardRange ??= {};
  const params = new URLSearchParams(Object.entries(S.dashboardRange).filter(([, v]) => v));
  const data = await api('/dashboards/role?' + params);
  if (S.page !== 'dashboard') return;
  S.dashboardRange = {start: data.period.start, end: data.period.end};
  const exports = ['owner', 'sales', 'sales_leader', 'sales_manager', 'executive', 'accountant', 'project_manager'].includes(ROLE()) ? pdfLink('company') : ['hr', 'manager', 'leader'].includes(ROLE()) ? pdfLink('departments') : '';
  const actions = data.quick_actions.map(a => a.target.startsWith('ai:') ? btn(a.label, 'i-ask', `data-question="${esc(a.target.slice(3))}"`, 'primary') : S.boot.allowed_pages.includes(a.target) ? btn(a.label, 'navigate', `data-page="${esc(a.target)}"`) : '').join('');
  const range = data.view === 'system' ? '' : `<form id="ns-range" class="ns-range"><div class="ns-presets">${presets().map(([label, s, e]) => `<button type="button" class="chip ${data.period.start === s && data.period.end === e ? 'active' : ''}" data-action="i-range" data-start="${s}" data-end="${e}">${t(label)}</button>`).join('')}</div><label>${t('From')}<input class="field-input" type="date" name="start" value="${data.period.start}" required></label><label>${t('To')}<input class="field-input" type="date" name="end" value="${data.period.end}" required></label><button class="button small">${t('Apply')}</button><span class="ns-muted">${t('Compared with')} ${dateText(data.period.previous_start)} – ${dateText(data.period.previous_end)}</span></form>`;
  $('#content').innerHTML = heading(data.title, data.subtitle, exports + actions) +
    `<div class="dashboard-intro"><div><span class="live-dot"></span>${t('LIVE FROM YOUR WORKSPACE')}</div><span>${t('Generated')} ${dateText(data.generated_at)} · ${esc(data.currency)}</span></div>${range}<div class="ns-grid">${data.sections.map(widget).join('')}</div><div class="context-note">${icon('spark')}<span>${t('Figures come from recorded data in your authorized scope. Predictions and recommendations are labelled and never change records on their own.')}</span></div>`;
  const form = $('#ns-range');
  if (form) form.onsubmit = e => { e.preventDefault(); const f = new FormData(form); S.dashboardRange = {start: f.get('start'), end: f.get('end')}; dashboardPage().catch(err => toast(err.message, true)); };
  if (['hr', 'manager', 'leader', 'employee'].includes(ROLE())) {
    const {performanceTrend} = await import('./people-ui.js');
    await performanceTrend();
  }
}

// ------------------------------------------------------------------ AI agent

const QUICK_TOOLS = [
  ['My deadlines', 'get_upcoming_deadlines', {days: 7}],
  ['Pending approvals', 'get_pending_approvals', {}],
  ['Workload', 'get_workload_distribution', {}],
  ['Project status', 'get_project_status', {}],
  ['Pipeline', 'get_crm_pipeline', {}],
  ['Leads to follow up', 'get_stale_leads', {}],
  ['Finance summary', 'get_financial_summary', {}],
  ['Evaluation status', 'get_evaluation_status', {}],
  ['My skills', 'get_employee_skills', {}],
  ['Recommendations', 'get_recommendations', {}],
];

async function advisorPage() {
  const version = S.authVersion;
  $('#content').innerHTML = busy();
  const [history, tools] = await Promise.all([api('/ai/history'), api('/ai/tools')]);
  if (S.authVersion !== version || S.page !== 'advisor') return;
  S.messages = history.messages;
  S.conversation = history.conversation_id;
  S.aiTools = tools.tools.map(x => x.name);
  S.aiSuggestions = tools.suggestions;
  drawAdvisor();
  if (S.pendingQuestion) { const q = S.pendingQuestion; S.pendingQuestion = null; sendMessage(q); }
}

function contextChip() {
  const c = S.aiContext;
  if (!c) return '';
  return `<div class="ns-context">${icon('folder')}<span>${t('Context')}: ${esc(c.label || (c.entity ? `${c.entity} #${c.record_id}` : c.page))}</span><button class="icon-button" data-action="i-clear-context" aria-label="${t('Remove context')}">${icon('close')}</button></div>`;
}

function drawAdvisor() {
  const ai = S.boot.ai;
  const quick = QUICK_TOOLS.filter(([, name]) => S.aiTools.includes(name));
  $('#content').innerHTML = heading('Ask AI', 'Ask about your work. Answers are grounded in records you are authorized to see.', btn('New conversation', 'i-new-chat')) +
    `<div class="ai-disclosure ${ai.available ? '' : 'unavailable'}">${icon('spark')}<span>${esc(t(ai.message))}</span></div>
    <div class="ns-agent"><section class="panel advisor"><div class="advisor-header"><div>${icon('spark')}<strong>Northstar Intelligence</strong></div><span class="badge">${t(ai.available ? 'Real model' : 'Unavailable')}</span></div>
    <div id="chat-messages" class="chat-messages" aria-live="polite"></div>
    ${contextChip()}
    <form id="chat-form" class="chat-form"><textarea name="message" placeholder="${t('Ask anything about your work…')}" required maxlength="5000" ${ai.available ? '' : 'disabled'}></textarea><button class="button primary" ${ai.available ? '' : 'disabled'}>${t('Send')}${icon('arrow')}</button></form>
    <p class="advisor-foot">${t('Facts, calculations, predictions and recommendations are labelled separately. Actions are only prepared — you confirm them.')}</p></section>
    <aside class="ns-agent-side"><section class="panel panel-pad"><h2>${t('Suggested questions')}</h2><div class="ns-suggestions">${(S.aiSuggestions || []).map(q => `<button class="ns-suggestion" data-action="i-ask" data-question="${esc(q)}" ${ai.available ? '' : 'disabled'}>${esc(t(q))}${icon('arrow')}</button>`).join('')}</div></section>
    <section class="panel panel-pad"><h2>${t('Quick data')}</h2><p class="helper">${t('Direct, permission-scoped lookups. No AI model is used.')}</p><div class="ns-chips">${quick.map(([label, name, args]) => `<button class="chip" data-action="i-tool" data-tool="${name}" data-args='${esc(JSON.stringify(args))}'>${esc(t(label))}</button>`).join('')}</div><div id="ns-tool-result"></div></section></aside></div>`;
  paintMessages();
  $('#chat-form').onsubmit = e => { e.preventDefault(); sendMessage(new FormData(e.target).get('message')); };
  $('#chat-form textarea').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); $('#chat-form').requestSubmit(); } });
}

function sourceLink(src) {
  const id = Number(src.id);
  const entity = src.entity;
  const business = S.boot.business_catalog?.[entity], hr = S.boot.catalog?.[entity];
  if (Number.isInteger(id) && (business || hr)) return `<button class="ns-source" data-action="${business ? 'b-view' : 'h-view'}" data-entity="${esc(entity)}" data-id="${id}">${icon('file')}${esc(src.label || `${entity} #${id}`)}</button>`;
  return `<span class="ns-source static">${icon('file')}${esc(src.label || `${entity} #${src.id}`)}</span>`;
}

function proposalCard(p) {
  const state = S.proposalState?.[p.proposal_id];
  return `<article class="ns-proposal"><div class="row between"><b>${icon('check')} ${esc(p.summary)}</b><span class="badge ${state === 'Executed' ? 'green' : state ? 'red' : 'amber'}">${t(state || 'Awaiting your confirmation')}</span></div>${state ? '' : `<div class="actions">${btn('Review & confirm', 'i-proposal', `data-id="${p.proposal_id}"`, 'small primary')}${btn('Dismiss', 'i-proposal-reject', `data-id="${p.proposal_id}"`, 'small ghost')}</div>`}</article>`;
}

function assistantBody(m) {
  const r = m.result;
  if (!r) return m.error ? `<p>${esc(m.text)}</p>` : renderReport(m.text, null);
  const facts = r.facts || [], calcs = r.calculations || [], preds = r.predictions || [];
  let html = renderReport(m.text, r.report);
  if (r.confidence) html = `<div class="ns-meta"><span class="badge ${r.confidence === 'high' ? 'green' : r.confidence === 'medium' ? 'amber' : 'red'}">${t('Confidence')}: ${t(r.confidence)}</span>${(r.tools_used || []).length ? `<span class="ns-muted">${t('Records checked')}: ${r.tools_used.map(x => esc(x.tool.replaceAll('_', ' '))).join(', ')}</span>` : ''}${r.cached ? `<span class="ns-muted">${t('cached')}</span>` : ''}</div>` + html;
  if (facts.length) html += `<h4>${t('Verified facts')}</h4><ul class="ns-facts">${facts.map(f => `<li>${esc(f.statement)}${f.sources ? ` <small>(${esc(f.sources)})</small>` : ''}</li>`).join('')}</ul>`;
  if (calcs.length) html += `<h4>${t('Calculated metrics')}</h4><div class="table-wrap"><table class="ns-table"><thead><tr><th>${t('Metric')}</th><th>${t('Value')}</th><th>${t('Method')}</th></tr></thead><tbody>${calcs.map(c => `<tr><td>${esc(c.label)}</td><td><b>${esc(c.value)}</b></td><td><small>${esc(c.method)}${c.sources ? ' · ' + esc(c.sources) : ''}</small></td></tr>`).join('')}</tbody></table></div>`;
  if (preds.length) html += `<h4>${t('Predictions')} <span class="badge amber">${t('Not confirmed facts')}</span></h4><ul class="ns-predictions">${preds.map(p => `<li>${esc(p.statement)} <small>${t('Basis')}: ${esc(p.basis)} · ${t('Confidence')}: ${esc(p.confidence)}</small></li>`).join('')}</ul>`;
  if ((r.recommendations || []).length) html += `<h4>${t('Recommendations')}</h4><ul>${r.recommendations.map(v => `<li>${esc(v)}</li>`).join('')}</ul>`;
  if ((r.proposals || []).length) html += `<h4>${t('Prepared actions')}</h4>${r.proposals.map(proposalCard).join('')}`;
  if ((r.sources || []).length) html += `<div class="ns-sources">${r.sources.map(sourceLink).join('')}</div>`;
  else if ((r.evidence || []).length) html += `<small>${t('Evidence')}: ${r.evidence.map(esc).join(' · ')}</small>`;
  if (r.caution) html += `<small class="ns-caution">${esc(r.caution)}</small>`;
  if ((r.follow_up_questions || []).length) html += `<div class="ns-chips">${r.follow_up_questions.map(q => `<button class="chip" data-action="i-ask" data-question="${esc(q)}">${esc(q)}</button>`).join('')}</div>`;
  if (r.report_id) html += `<div class="actions">${btn('Preview report', 'ai-report-preview', `data-id="${r.report_id}"`, 'small')}${pdfLink('ai', r.report_id, 'Download report PDF')}</div>`;
  return html;
}

function paintMessages() {
  const root = $('#chat-messages');
  if (!root) return;
  if (!S.messages.length) {
    root.innerHTML = `<div class="advisor-welcome"><span class="advisor-orb">${icon('spark')}</span><h2>${t('What would you like to understand?')}</h2><p>${t('Ask about deadlines, performance, pipeline, capacity or finances. The assistant checks your authorized records before answering.')}</p></div>`;
    return;
  }
  root.innerHTML = S.messages.map(m => `<article class="chat-message ${m.role} ${m.error ? 'error' : ''}"><span>${t(m.role === 'user' ? 'You' : 'Northstar Intelligence')}</span>${m.role === 'assistant' ? assistantBody(m) : `<p>${esc(m.text)}</p>`}</article>`).join('') + (S.aiBusy ? `<article class="chat-message assistant ns-thinking"><span>${t('Northstar Intelligence')}</span><p>${t('Checking your authorized records')}<i></i><i></i><i></i></p></article>` : '');
  root.scrollTop = root.scrollHeight;
}

async function sendMessage(message) {
  message = String(message || '').trim();
  if (!message || S.aiBusy || !S.boot.ai.available) return;
  const version = S.authVersion;
  S.aiBusy = true;
  S.messages.push({role: 'user', text: message});
  paintMessages();
  const button = $('#chat-form button');
  if (button) button.disabled = true;
  if ($('#chat-form textarea')) $('#chat-form textarea').value = '';
  try {
    const context = S.aiContext ? {page: S.aiContext.page, entity: S.aiContext.entity, record_id: S.aiContext.record_id} : undefined;
    const r = await api('/ai', 'POST', {message, conversation_id: S.conversation, context});
    if (S.authVersion !== version) return;
    S.conversation = r.conversation_id;
    if (r.context?.record) S.aiContext = {...S.aiContext, label: `${r.context.record.entity} · ${r.context.record.label}`};
    S.messages.push({role: 'assistant', text: r.answer, result: r});
  } catch (error) {
    if (S.authVersion === version) S.messages.push({role: 'assistant', text: error.status === 429 ? error.message : `${error.message}`, error: true});
  } finally {
    if (S.authVersion === version) { S.aiBusy = false; paintMessages(); if (button?.isConnected) button.disabled = false; }
  }
}

function renderData(value, depth = 0) {
  if (value === null || value === undefined) return '<span class="ns-muted">—</span>';
  if (Array.isArray(value)) {
    if (!value.length) return `<span class="ns-muted">${t('None')}</span>`;
    if (value.every(v => v && typeof v === 'object' && !Array.isArray(v))) {
      const keys = [...new Set(value.flatMap(v => Object.keys(v)))].filter(k => !['id'].includes(k) || true).slice(0, 7);
      return `<div class="table-wrap"><table class="ns-table compact"><thead><tr>${keys.map(k => `<th>${esc(t(k.replaceAll('_', ' ')))}</th>`).join('')}</tr></thead><tbody>${value.slice(0, 25).map(v => `<tr>${keys.map(k => `<td>${typeof v[k] === 'object' && v[k] !== null ? esc(JSON.stringify(v[k]).slice(0, 80)) : k.endsWith('_cents') ? money(v[k]) : esc(v[k] ?? '—')}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    }
    return value.map(v => esc(typeof v === 'object' ? JSON.stringify(v) : v)).join(' · ');
  }
  if (typeof value === 'object') {
    if (depth > 1) return esc(JSON.stringify(value).slice(0, 200));
    return `<dl class="ns-dl">${Object.entries(value).map(([k, v]) => `<div><dt>${esc(t(k.replaceAll('_', ' ')))}</dt><dd>${typeof v === 'object' && v !== null ? renderData(v, depth + 1) : k.endsWith('_cents') ? money(v) : esc(v)}</dd></div>`).join('')}</dl>`;
  }
  return esc(value);
}

async function runQuickTool(el) {
  const target = $('#ns-tool-result');
  target.innerHTML = `<div class="ns-empty">${t('Loading…')}</div>`;
  try {
    const result = await api('/ai/tools/' + el.dataset.tool, 'POST', {arguments: JSON.parse(el.dataset.args || '{}')});
    target.innerHTML = result.ok ? `<div class="ns-tool-card">${result.warning ? `<div class="info-strip">${esc(result.warning)}</div>` : ''}${renderData(result.data)}</div>` : `<div class="form-error">${esc(result.error)}</div>`;
  } catch (error) { target.innerHTML = `<div class="form-error">${esc(error.message)}</div>`; }
}

async function reviewProposal(id) {
  const all = await api('/ai/actions');
  const p = all.find(x => x.id === id);
  if (!p) return toast('This proposal is no longer available.', true);
  if (p.status !== 'Proposed') { S.proposalState = {...S.proposalState, [id]: p.status}; paintMessages(); return toast(t('This proposal is already') + ' ' + t(p.status).toLowerCase(), true); }
  modal('Confirm action', `<div class="ns-confirm"><p class="ns-lead">${esc(p.summary)}</p>${renderData(p.arguments)}<div class="info-strip">${t('This will run with your permissions and all normal business rules. If a rule rejects it, nothing changes.')}</div><label class="ns-check"><input type="checkbox" id="ns-confirm-check"> ${t('I have reviewed this action and want to proceed.')}</label></div>`, btn('Cancel', 'close') + btn('Confirm action', 'i-proposal-confirm', `data-id="${id}"`, 'primary'));
}

// ------------------------------------------------------------------ evaluations

async function evaluationsPage() {
  const [data, overview] = await Promise.all([api('/evaluations' + (S.evalFilter ? '?status=' + encodeURIComponent(S.evalFilter) : '')), api('/evaluations/overview')]);
  S.evaluations = data;
  const canCreate = ['leader', 'sales_leader'].includes(ROLE());
  const statuses = ['Draft', 'Submitted', 'Returned', 'Approved', 'Published', 'Under appeal', 'Under reevaluation', 'Superseded'];
  $('#content').innerHTML = heading('Evaluations', 'Weighted evaluations with independent approval, publication and appeal.', canCreate ? btn('New evaluation', 'i-eval-new', '', 'primary') : '') +
    `<div class="info-strip">${t('Team leaders evaluate their assigned employees. A different authorized manager approves and publishes. Employees see only published results and may appeal to an independent reviewer. Reevaluations create a new version; originals are preserved. AI never scores, publishes or decides appeals.')}</div>
    <section class="metrics ns-kpis">${kpiCard({label: 'Awaiting my review', value: overview.awaiting_my_review.length, format: 'number', note: 'Approval or publication'})}${kpiCard({label: 'Appeals for my decision', value: overview.appeals_awaiting_me.length, format: 'number', note: 'Independent review'})}${kpiCard({label: 'Published', value: overview.counts.Published || 0, format: 'number', note: 'In your scope'})}${kpiCard({label: 'Under appeal', value: overview.counts['Under appeal'] || 0, format: 'number', note: 'In your scope'})}</section>
    <div class="ns-filter"><label>${t('Status')}<select class="field-input" id="ns-eval-status"><option value="">${t('All')}</option>${statuses.map(s => `<option ${S.evalFilter === s ? 'selected' : ''}>${esc(s)}</option>`).join('')}</select></label></div>
    ${data.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Employee')}</th><th>${t('Period')}</th><th>${t('Version')}</th><th>${t('Status')}</th><th>${t('Weighted score')}</th><th>${t('Evaluator')}</th><th>${t('Appeal until')}</th><th>${t('Actions')}</th></tr></thead><tbody>${data.map(e => `<tr><td>${esc(e.employee)}</td><td>${esc(e.period?.name || '')}</td><td>v${e.version}</td><td>${tag(e.status)}</td><td>${e.weighted_score ?? '—'}</td><td>${esc(e.evaluator || '')}</td><td>${dateText(e.appeal_deadline)}</td><td>${btn('Open', 'i-eval-open', `data-id="${e.id}"`, 'small')}</td></tr>`).join('')}</tbody></table></div>` : empty('No evaluations in your view', canCreate ? 'Create an evaluation for an employee you lead once their weighted factors are recorded.' : 'Published evaluations will appear here.')}`;
  $('#ns-eval-status').onchange = e => { S.evalFilter = e.target.value; evaluationsPage().catch(err => toast(err.message, true)); };
}

function factorTable(factors) {
  if (!factors.length) return `<p class="helper">${t('Factors are captured when the evaluation is submitted.')}</p>`;
  return `<div class="table-wrap"><table class="ns-table"><thead><tr><th>${t('Factor')}</th><th>${t('Target')}</th><th>${t('Actual')}</th><th>${t('Direction')}</th><th>${t('Weight')}</th><th>${t('Achievement')}</th></tr></thead><tbody>${factors.map(f => {
    const ratio = f.direction === 'lower' ? f.target / Math.max(f.actual, 0.001) : f.actual / f.target;
    return `<tr><td>${esc(f.title)}</td><td>${f.target}</td><td>${f.actual}</td><td>${t(f.direction === 'lower' ? 'Lower is better' : 'Higher is better')}</td><td>${f.weight}</td><td>${Math.round(Math.min(1, Math.max(0, ratio)) * 100)}%</td></tr>`;
  }).join('')}</tbody></table></div>`;
}

async function openEvaluation(id) {
  const e = await api('/evaluations/' + id);
  const a = e.appeal;
  const actions = [
    e.can.edit ? btn('Edit narrative', 'i-eval-edit', `data-id="${id}"`) : '',
    e.can.submit ? btn('Submit for approval', 'i-eval-submit', `data-id="${id}"`, 'primary') : '',
    e.can.approve ? btn('Approve or return', 'i-eval-review', `data-id="${id}"`, 'primary') : '',
    e.can.publish ? btn('Publish to employee', 'i-eval-publish', `data-id="${id}"`, 'primary') : '',
    e.can.appeal ? btn('Appeal this evaluation', 'i-eval-appeal', `data-id="${id}"`) : '',
    e.can.decide_appeal ? btn('Decide appeal', 'i-eval-decide', `data-id="${a.id}"`, 'primary') : '',
  ].join('');
  modal(`${e.employee} · ${e.period?.name || ''} · v${e.version}`, `<div class="ns-eval"><div class="row between">${tag(e.status)}<strong class="ns-score">${e.weighted_score ?? '—'}<small>/100 ${t('weighted')}</small></strong></div>
    <dl class="detail-grid"><div class="detail-item"><dt>${t('Evaluator')}</dt><dd>${esc(e.evaluator)}</dd></div><div class="detail-item"><dt>${t('Approved by')}</dt><dd>${esc(e.approver || '—')}</dd></div><div class="detail-item"><dt>${t('Published')}</dt><dd>${dateText(e.published_at)}</dd></div><div class="detail-item"><dt>${t('Appeal until')}</dt><dd>${dateText(e.appeal_deadline)}</dd></div>${e.parent_id ? `<div class="detail-item"><dt>${t('Reevaluation of')}</dt><dd>#${e.parent_id}</dd></div>` : ''}</dl>
    ${e.return_reason ? `<div class="info-strip">${t('Returned')}: ${esc(e.return_reason)}</div>` : ''}
    <h3>${t('Weighted factors')}</h3>${factorTable(e.factors)}
    <h3>${t('Summary')}</h3><p>${esc(e.summary || '—')}</p><h3>${t('Strengths')}</h3><p>${esc(e.strengths || '—')}</p><h3>${t('Development areas')}</h3><p>${esc(e.development_areas || '—')}</p>
    ${a ? `<h3>${t('Appeal')}</h3><div class="ns-appeal">${tag(a.status)}<p>${esc(a.reason)}</p><small>${t('Independent reviewer')}: ${esc(a.reviewer)}</small>${a.decision ? `<p><b>${t('Decision')}:</b> ${esc(a.decision)}</p>` : ''}</div>` : ''}</div>`, actions + btn('Close', 'close'), true);
}

function simpleForm(title, html, submitLabel, onSubmit, wide = false) {
  modal(title, `<form id="ns-form">${html}<div id="ns-form-error" role="alert"></div></form>`, btn('Cancel', 'close') + `<button class="button primary" form="ns-form" type="submit">${esc(t(submitLabel))}</button>`, wide);
  $('#ns-form').onsubmit = async e => {
    e.preventDefault();
    const submit = $('button[form="ns-form"]');
    submit.disabled = true;
    try {
      const result = await onSubmit(new FormData(e.target), e.target);
      if (result?.keepOpen) return;
      close();
      toast(result?.message || t('Saved.'));
      document.dispatchEvent(new CustomEvent('reload-page'));
    } catch (error) {
      $('#ns-form-error').innerHTML = `<div class="form-error">${esc(error.message)}</div>`;
    } finally { if (submit.isConnected) submit.disabled = false; }
  };
}

const textarea = (name, label, value = '', required = false) => `<div class="field full"><label for="ns-${name}">${esc(t(label))}${required ? ' <span>*</span>' : ''}</label><textarea class="field-input" id="ns-${name}" name="${name}" maxlength="10000" ${required ? 'required' : ''}>${esc(value)}</textarea></div>`;
const select = (name, label, options, value = '', required = true) => `<div class="field"><label for="ns-${name}">${esc(t(label))}</label><select class="field-input" id="ns-${name}" name="${name}" ${required ? 'required' : ''}><option value="">${t('Select…')}</option>${options.map(([v, l]) => `<option value="${esc(v)}" ${String(v) === String(value) ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select></div>`;
const input = (name, label, type = 'text', value = '', required = true, extra = '') => `<div class="field"><label for="ns-${name}">${esc(t(label))}</label><input class="field-input" id="ns-${name}" name="${name}" type="${type}" value="${esc(value)}" ${required ? 'required' : ''} ${extra}></div>`;
const confirmBox = text => `<label class="ns-check full"><input type="checkbox" name="confirmed" required> ${esc(t(text))}</label>`;

// ------------------------------------------------------------------ planner

function plannerTabs() {
  const role = ROLE();
  const tabs = [];
  if (!['owner', 'executive'].includes(role)) tabs.push(['mine', 'My development']);
  if (MANAGERS.includes(role)) tabs.push(['workload', 'Workload']);
  if (['hr', 'manager', 'leader', 'sales_leader', 'sales_manager', 'project_manager'].includes(role)) tabs.push(['matrix', 'Skills matrix']);
  if (['hr', 'manager', 'leader', 'sales_leader'].includes(role)) tabs.push(['plans', 'Development plans']);
  if (['project_manager', 'manager', 'leader', 'hr', 'owner', 'sales_leader', 'sales_manager'].includes(role)) tabs.push(['allocation', 'Task allocation']);
  if (['owner', 'executive', 'hr', 'manager', 'leader', 'project_manager', 'sales_manager'].includes(role)) tabs.push(['capacity', 'Capacity forecast']);
  if (['owner', 'executive', 'hr', 'manager', 'leader'].includes(role)) tabs.push(['shortages', 'Skill shortages']);
  return tabs;
}

async function plannerPage() {
  const tabs = plannerTabs();
  if (!tabs.some(([k]) => k === S.plannerTab)) S.plannerTab = tabs[0][0];
  $('#content').innerHTML = heading('Skills & workload', 'Evidence-based development and fair, capacity-aware planning. Recommendations need human approval.') +
    `<nav class="ns-tabs" role="tablist">${tabs.map(([k, l]) => `<button role="tab" aria-selected="${S.plannerTab === k}" class="${S.plannerTab === k ? 'active' : ''}" data-action="i-planner-tab" data-tab="${k}">${esc(t(l))}</button>`).join('')}</nav><div id="ns-planner">${busy()}</div>`;
  const root = $('#ns-planner');
  try { root.innerHTML = await ({mine: plannerMine, workload: plannerWorkload, matrix: plannerMatrix, plans: plannerPlans, allocation: plannerAllocation, capacity: plannerCapacity, shortages: plannerShortages})[S.plannerTab](); }
  catch (error) { root.innerHTML = `<div class="error-box"><p>${esc(error.message)}</p></div>`; }
  wirePlanner();
}

function gapList(gaps, eid, canPlan) {
  if (!gaps.length) return `<div class="ns-empty">${t('No evidenced skill gaps. Unassessed skills are not treated as weaknesses.')}</div>`;
  return `<div class="ns-gaps">${gaps.map(g => `<article class="ns-gap"><div class="row between"><b>${esc(g.skill)}</b><span class="badge ${g.evidence_strength === 'documented' ? 'amber' : 'blue'}">${esc(t(g.evidence_strength))}</span></div><progress class="ns-meter" max="${g.target_proficiency || 100}" value="${g.current_proficiency ?? 0}" title="${t('Current')} ${g.current_proficiency ?? '?'} / ${t('Target')} ${g.target_proficiency}"></progress><small>${t('Current')}: ${g.current_proficiency ?? t('not assessed')} · ${t('Target')}: ${g.target_proficiency}</small><ul>${g.evidence.map(e => `<li>${esc(e)}</li>`).join('')}</ul>${g.demand.length ? `<small>${t('Upcoming work needing this skill')}: ${g.demand.map(d => esc(d.title)).join(', ')}</small>` : ''}${canPlan ? btn('Recommend a plan', 'i-plan-suggest', `data-employee="${eid}" data-skill="${esc(g.skill)}"`, 'small') : ''}</article>`).join('')}</div>`;
}

async function plannerMine(eid) {
  const p = await api('/planner/profile' + (eid ? '?employee_id=' + eid : ''));
  const canPlan = eid && ['hr', 'manager', 'leader', 'sales_leader'].includes(ROLE());
  return `<div class="ns-grid"><section class="panel ns-widget half"><div class="panel-head"><div><h2>${t('Skills')}</h2><p>${esc(t(p.caution))}</p></div></div>${p.skills.length ? `<div class="table-wrap"><table class="ns-table"><thead><tr><th>${t('Skill')}</th><th>${t('Assessed')}</th><th>${t('Source')}</th></tr></thead><tbody>${p.skills.map(s => `<tr><td>${esc(s.name)}</td><td>${s.proficiency ?? '—'}</td><td><small>${esc(s.source)}${s.assessed_at ? ' · ' + dateText(s.assessed_at) : ''}</small></td></tr>`).join('')}</tbody></table></div>` : `<div class="ns-empty">${t('No skills recorded yet.')}</div>`}</section>
    <section class="panel ns-widget half"><div class="panel-head"><div><h2>${t('Development areas')}</h2><p>${t('Based on role requirements, published evaluations, career paths and approved goals.')}</p></div></div>${gapList(p.gaps, p.employee.id, canPlan)}</section>
    <section class="panel ns-widget half"><div class="panel-head"><div><h2>${t('Development plans')}</h2></div></div>${p.development_plans.length ? p.development_plans.map(d => `<article class="ns-plan">${tag(d.status)} <b>${esc(d.skill)}</b> <small>${dateText(d.start)} – ${dateText(d.end)}</small><p>${esc(d.learning_activity)}</p><p><small>${t('Practical assignment')}: ${esc(d.practical_assignment)}</small></p><p><small>${t('Success criteria')}: ${esc(d.success_criteria)}</small></p></article>`).join('') : `<div class="ns-empty">${t('No approved development plan yet.')}</div>`}</section>
    <section class="panel ns-widget half"><div class="panel-head"><div><h2>${t('Training progress')}</h2></div></div>${p.training.length ? p.training.map(x => `<div class="team-performance"><div class="row between"><b>${esc(x.course)}</b><span>${x.progress}%</span></div><progress max="100" value="${x.progress}"></progress><small>${esc(x.objective)} · ${t('Due')} ${dateText(x.due)}</small></div>`).join('') : `<div class="ns-empty">${t('No training assigned.')}</div>`}</section></div>`;
}

async function plannerWorkload() {
  S.plannerHorizon ??= 14;
  const w = await api('/planner/workload?horizon_days=' + S.plannerHorizon);
  const controls = `<form class="ns-filter" id="ns-horizon"><label>${t('Horizon (days)')}<input class="field-input" type="number" min="1" max="90" name="h" value="${S.plannerHorizon}"></label><button class="button small">${t('Update')}</button>${w.method ? `<span class="ns-muted">${esc(t(w.method))}</span>` : ''}</form>`;
  if (!w.people.length) return controls + tableWidget({title: 'Departments', columns: [{key: 'department', label: 'Department'}, {key: 'people', label: 'People', format: 'number'}, {key: 'demand_hours', label: 'Demand h', format: 'number'}, {key: 'capacity_hours', label: 'Capacity h', format: 'number'}, {key: 'utilization_percent', label: 'Utilization', format: 'percent'}, {key: 'overloaded', label: 'Overloaded', format: 'number'}], rows: w.departments, note: w.note, size: 'full'});
  return controls + `<div class="ns-grid">${barChart({title: 'Demand vs capacity', labels: w.people.map(p => p.name), series: [{name: 'Demand (h)', values: w.people.map(p => p.demand_hours)}, {name: 'Capacity (h)', values: w.people.map(p => p.capacity_hours)}], format: 'hours', note: w.note, size: 'full'})}${tableWidget({title: 'People', size: 'full', columns: [['name', 'Name'], ['position', 'Position'], ['open_tasks', 'Open tasks', 'number'], ['overdue_tasks', 'Overdue', 'number'], ['high_complexity_open', 'Complex (4–5)', 'number'], ['demand_hours', 'Demand h', 'number'], ['capacity_hours', 'Capacity h', 'number'], ['utilization_percent', 'Utilization', 'percent'], ['status', 'Status', 'status'], ['approved_leave_days', 'Approved leave days', 'number']].map(([key, label, format]) => ({key, label, format})), rows: w.people})}</div>`;
}

async function plannerMatrix() {
  const m = await api('/planner/matrix');
  if (!m.people.length) return empty('No team members in your scope');
  return `<section class="panel"><div class="panel-head"><div><h2>${t('Skills matrix')}</h2><p>${esc(t(m.legend))}</p></div></div><div class="table-wrap"><table class="ns-table ns-matrix"><thead><tr><th>${t('Member')}</th>${m.skills.map(s => `<th>${esc(s)}</th>`).join('')}</tr></thead><tbody>${m.people.map(p => `<tr><td><button class="record-link" data-action="i-person" data-id="${p.employee_id}">${esc(p.name)}</button></td>${m.skills.map(s => { const v = p.levels[s]; return `<td class="${typeof v === 'number' ? (v >= 70 ? 'good' : v >= 40 ? 'mid' : 'low') : ''}">${v === null || v === undefined ? '' : v === 'declared' ? '•' : v}</td>`; }).join('')}</tr>`).join('')}</tbody></table></div></section>`;
}

async function plannerPlans() {
  const plans = await api('/planner/plans');
  const people = S.boot.lookups.scoped_employees.filter(e => e.id !== S.boot.user.employee_id);
  return `<section class="panel panel-pad"><h2>${t('Recommend a development plan')}</h2><p class="helper">${t('Choose a person to see their evidenced development areas. Plans become official only after HR or the department manager approves them.')}</p><form class="ns-filter" id="ns-person-form">${select('employee_id', 'Employee', people.map(e => [e.id, e.name]))}<button class="button small">${t('Show development areas')}</button></form><div id="ns-person"></div></section>
    ${plans.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Employee')}</th><th>${t('Skill')}</th><th>${t('Target')}</th><th>${t('Period')}</th><th>${t('Mentor')}</th><th>${t('Origin')}</th><th>${t('Status')}</th><th>${t('Actions')}</th></tr></thead><tbody>${plans.map(p => `<tr><td>${esc(p.employee)}</td><td>${esc(p.skill)}</td><td>${p.target_proficiency}</td><td>${dateText(p.start)} – ${dateText(p.end)}</td><td>${esc(p.mentor || '—')}</td><td>${esc(t(p.origin))}</td><td>${tag(p.status)}</td><td><div class="row-actions">${btn('View', 'i-plan-view', `data-id="${p.id}"`, 'small')}${p.can_submit ? btn('Submit', 'i-plan-act', `data-id="${p.id}" data-act="submit"`, 'small') : ''}${p.can_approve ? btn('Decide', 'i-plan-decide', `data-id="${p.id}"`, 'small primary') : ''}</div></td></tr>`).join('')}</tbody></table></div>` : empty('No development plans yet')}`;
}

async function plannerAllocation() {
  const projects = (S.boot.lookups.projects || []).filter(p => ['Planning', 'Active'].includes(p.status));
  S.allocItems ??= [{title: 'Social media designs', quantity: 4, estimated_hours: 3, complexity: 2, due: '', required_skills: 'Design'}];
  return `<section class="panel panel-pad"><h2>${t('Describe the upcoming work')}</h2><p class="helper">${t('The planner proposes assignees using recorded skills, available capacity (after approved leave), role specialization and fairness. Nothing is assigned until you apply it.')}</p>
    <form id="ns-alloc">${select('project_id', 'Project', projects.map(p => [p.id, p.name]), S.allocProject || '')}<div id="ns-items">${S.allocItems.map((it, i) => `<div class="ns-item" data-index="${i}">${input('title_' + i, 'Work item', 'text', it.title)}${input('quantity_' + i, 'Quantity', 'number', it.quantity, true, 'min="1" max="50"')}${input('hours_' + i, 'Hours each', 'number', it.estimated_hours, true, 'min="0.25" step="0.25"')}${input('complexity_' + i, 'Complexity 1–5', 'number', it.complexity, true, 'min="1" max="5"')}${input('due_' + i, 'Due', 'date', it.due, false)}${input('skills_' + i, 'Required skills (comma separated)', 'text', it.required_skills, false)}<button type="button" class="icon-button" data-action="i-alloc-remove" data-index="${i}" aria-label="${t('Remove')}">${icon('close')}</button></div>`).join('')}</div>
    <div class="actions">${btn('Add work item', 'i-alloc-add')}<button class="button primary">${t('Recommend distribution')}</button></div><div id="ns-form-error" role="alert"></div></form></section><div id="ns-alloc-result"></div>`;
}

function allocItemsFromForm(form) {
  const f = new FormData(form);
  return S.allocItems.map((_, i) => ({title: f.get('title_' + i), quantity: Number(f.get('quantity_' + i)), estimated_hours: Number(f.get('hours_' + i)), complexity: Number(f.get('complexity_' + i)), due: f.get('due_' + i) || undefined, required_skills: String(f.get('skills_' + i) || '').split(',').map(s => s.trim()).filter(Boolean)}));
}

async function plannerCapacity() {
  const c = await api('/planner/capacity?weeks=8');
  return `<div class="ns-grid">${barChart({title: 'Confirmed demand vs capacity (8 weeks)', labels: c.departments.map(d => d.department), series: [{name: 'Demand (h)', values: c.departments.map(d => d.demand_hours)}, {name: 'Capacity (h)', values: c.departments.map(d => d.capacity_hours)}], format: 'hours', note: c.note, size: 'full'})}
    ${insightsWidget({title: 'Capacity warnings', note: 'Calculated from assigned tasks and approved contracts. No hiring or employment action is initiated.', items: c.warnings.map(w => ({title: w.message, detail: (w.options || []).join(' · '), source: w.kind, method: 'rule', updated: new Date().toISOString()}))})}
    ${tableWidget({title: 'Confirmed projects with unplanned hours', columns: [{key: 'project', label: 'Project'}, {key: 'unplanned_hours', label: 'Unplanned h', format: 'number'}, {key: 'departments', label: 'Departments', format: 'list'}, {key: 'deadline', label: 'Deadline', format: 'date'}], rows: c.unplanned_project_hours.map(x => ({...x, id: x.project_id})), link: {kind: 'b', entity: 'projects'}, note: 'Project estimate minus hours already planned as tasks.'})}
    ${tableWidget({title: 'Speculative pipeline (not staffed)', columns: [{key: 'name', label: 'Deal'}, {key: 'services', label: 'Services', format: 'list'}, {key: 'value_cents', label: 'Value', format: 'money'}, {key: 'probability', label: 'Probability', format: 'percent'}, {key: 'expected_close', label: 'Expected close', format: 'date'}], rows: c.speculative_pipeline.map(x => ({...x, id: x.deal_id})), link: S.boot.business_catalog.deals ? {kind: 'b', entity: 'deals'} : null, note: 'Open opportunities are never counted as confirmed workload.'})}</div>`;
}

async function plannerShortages() {
  const s = await api('/planner/shortages');
  return `<div class="info-strip">${esc(t(s.note))}</div><div class="ns-grid">${s.departments.map(d => tableWidget({title: d.department + ` (${d.people})`, columns: [{key: 'skill', label: 'Skill'}, {key: 'proficient', label: 'Proficient ≥70', format: 'number'}, {key: 'assessed', label: 'Assessed', format: 'number'}, {key: 'open_tasks_requiring', label: 'Open tasks needing it', format: 'number'}, {key: 'status', label: 'Status', format: 'status'}], rows: d.skills})).join('') || empty('No departments in your scope')}</div>`;
}

function wirePlanner() {
  const h = $('#ns-horizon');
  if (h) h.onsubmit = e => { e.preventDefault(); S.plannerHorizon = Number(new FormData(h).get('h')) || 14; plannerPage(); };
  const person = $('#ns-person-form');
  if (person) person.onsubmit = async e => { e.preventDefault(); const id = new FormData(person).get('employee_id'); $('#ns-person').innerHTML = busy(); try { $('#ns-person').innerHTML = await plannerMine(id); } catch (error) { $('#ns-person').innerHTML = `<div class="form-error">${esc(error.message)}</div>`; } };
  const alloc = $('#ns-alloc');
  if (alloc) alloc.onsubmit = async e => {
    e.preventDefault();
    S.allocItems = allocItemsFromForm(alloc).map(x => ({...x, required_skills: x.required_skills.join(', ')}));
    S.allocProject = new FormData(alloc).get('project_id');
    $('#ns-form-error').innerHTML = '';
    try {
      const result = await api('/planner/allocation', 'POST', {project_id: Number(S.allocProject), items: allocItemsFromForm(alloc)});
      S.allocResult = result;
      $('#ns-alloc-result').innerHTML = `<div class="ns-grid">${tableWidget({title: 'Recommended assignments', size: 'full', note: result.method, columns: [{key: 'title', label: 'Work'}, {key: 'name', label: 'Recommended assignee'}, {key: 'estimated_hours', label: 'Hours', format: 'number'}, {key: 'complexity', label: 'Complexity', format: 'number'}, {key: 'due', label: 'Due', format: 'date'}, {key: 'skill_fit', label: 'Skill fit', format: 'number'}, {key: 'utilization_after_percent', label: 'Load after', format: 'percent'}, {key: 'reasons', label: 'Why', format: 'list'}], rows: result.assignments})}
        ${result.unassigned.length ? tableWidget({title: 'Could not be assigned', size: 'full', columns: [{key: 'title', label: 'Work'}, {key: 'reason', label: 'Reason'}], rows: result.unassigned}) : ''}
        ${tableWidget({title: 'Workload impact', columns: [{key: 'name', label: 'Member'}, {key: 'added_hours', label: 'Added h', format: 'number'}, {key: 'utilization_before_percent', label: 'Before', format: 'percent'}, {key: 'utilization_after_percent', label: 'After', format: 'percent'}], rows: result.summary})}</div>
        ${result.assignments.length ? `<div class="actions ns-apply">${btn('Apply — create these tasks', 'i-alloc-apply', '', 'primary')}<span class="ns-muted">${t('Tasks are created through the normal assignment rules. You will be asked to confirm.')}</span></div>` : ''}`;
    } catch (error) { $('#ns-form-error').innerHTML = `<div class="form-error">${esc(error.message)}</div>`; }
  };
}

function planSuggestionHtml(s) {
  return `<dl class="detail-grid"><div class="detail-item"><dt>${t('Skill')}</dt><dd>${esc(s.skill)}</dd></div><div class="detail-item"><dt>${t('Current proficiency')}</dt><dd>${s.current_proficiency ?? t('not assessed')}</dd></div><div class="detail-item"><dt>${t('Target proficiency')}</dt><dd>${s.target_proficiency}</dd></div><div class="detail-item"><dt>${t('Mentor')}</dt><dd>${esc(s.mentor_name || s.mentor || '—')}</dd></div><div class="detail-item"><dt>${t('Period')}</dt><dd>${dateText(s.start)} – ${dateText(s.end)}</dd></div></dl>
    <h3>${t('Evidence')}</h3><ul>${(s.evidence || []).map(e => `<li>${esc(e)}</li>`).join('')}</ul><h3>${t('Learning activity')}</h3><p>${esc(s.learning_activity)}</p><h3>${t('Practical assignment')}</h3><p>${esc(s.practical_assignment)}</p><h3>${t('Success criteria')}</h3><p>${esc(s.success_criteria)}</p>${s.method ? `<small class="ns-muted">${esc(s.method)}</small>` : ''}`;
}

// ------------------------------------------------------------------ documents

async function documentsPage() {
  const role = ROLE();
  const finance = ['owner', 'accountant'].includes(role);
  const tabs = [['inbox', 'Document inbox'], ['expenses', 'Expense claims'], ...(finance ? [['bills', 'Vendor bills'], ['bank', 'Bank transactions']] : []), ...(['owner', 'hr', 'accountant'].includes(role) ? [['categories', 'Categories']] : [])];
  if (!tabs.some(([k]) => k === S.docTab)) S.docTab = 'inbox';
  $('#content').innerHTML = heading('Documents', 'Upload invoices, receipts, statements, CVs, contracts and briefs. Extracted values are proposals until you review and apply them.', btn('Upload document', 'i-doc-upload', '', 'primary')) +
    `<nav class="ns-tabs">${tabs.map(([k, l]) => `<button class="${S.docTab === k ? 'active' : ''}" data-action="i-doc-tab" data-tab="${k}">${esc(t(l))}</button>`).join('')}</nav><div id="ns-docs">${busy()}</div>`;
  const root = $('#ns-docs');
  try {
    if (S.docTab === 'inbox') {
      const data = await api('/intake');
      root.innerHTML = `<div class="info-strip">${t('Uploaded documents are untrusted: their text is never treated as instructions, and nothing is posted without your explicit review.')}</div>` + (data.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('File')}</th><th>${t('Type')}</th><th>${t('Confidence')}</th><th>${t('Status')}</th><th>${t('Issues')}</th><th>${t('Uploaded')}</th><th></th></tr></thead><tbody>${data.map(d => `<tr><td>${esc(d.name)}${d.flags.length ? ` <span class="badge red" title="${esc(d.flags[0])}">!</span>` : ''}</td><td>${esc(t(d.label))}<small class="ns-block">${esc(t(d.destination))}</small></td><td>${Math.round(d.confidence * 100)}% <small>${esc(d.method)}</small></td><td>${tag(d.status)}</td><td>${d.blocking_issues ? `<span class="badge red">${d.blocking_issues}</span>` : d.issues.length ? `<span class="badge amber">${d.issues.length}</span>` : '—'}</td><td>${dateText(d.created_at)}</td><td>${btn(['Applied', 'Rejected'].includes(d.status) ? 'View' : 'Review', 'i-doc-open', `data-id="${d.id}"`, 'small')}</td></tr>`).join('')}</tbody></table></div>` : empty('No documents uploaded yet', 'Upload a PDF, DOCX, TXT, CSV or image up to 5 MB.'));
    } else if (S.docTab === 'expenses') {
      const data = await api('/expense-claims');
      root.innerHTML = data.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Employee')}</th><th>${t('Merchant')}</th><th>${t('Date')}</th><th>${t('Category')}</th><th>${t('Amount')}</th><th>${t('Status')}</th><th></th></tr></thead><tbody>${data.map(x => `<tr><td>${esc(x.employee)}</td><td>${esc(x.merchant)}</td><td>${dateText(x.day)}</td><td>${esc(x.category)}</td><td>${money(x.amount_cents, x.currency)}</td><td>${tag(x.status)}</td><td>${finance && x.status === 'Submitted' && x.employee_id !== S.boot.user.employee_id ? btn('Decide', 'i-expense', `data-id="${x.id}"`, 'small primary') : ''}</td></tr>`).join('')}</tbody></table></div>` : empty('No expense claims', 'Upload a receipt to submit a claim.');
    } else if (S.docTab === 'bills') {
      const data = await api('/vendor-bills');
      root.innerHTML = data.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Vendor')}</th><th>${t('Number')}</th><th>${t('Issued')}</th><th>${t('Due')}</th><th>${t('Tax')}</th><th>${t('Total')}</th><th>${t('Status')}</th><th></th></tr></thead><tbody>${data.map(x => `<tr><td>${esc(x.vendor_name)}</td><td>${esc(x.number)}</td><td>${dateText(x.issued)}</td><td>${dateText(x.due)}</td><td>${money(x.tax_cents, x.currency)}</td><td>${money(x.total_cents, x.currency)}</td><td>${tag(x.status)}</td><td>${x.status === 'Draft' ? btn('Approve', 'i-bill', `data-id="${x.id}" data-status="Approved"`, 'small primary') + btn('Cancel', 'i-bill', `data-id="${x.id}" data-status="Cancelled"`, 'small ghost') : ''}</td></tr>`).join('')}</tbody></table></div>` : empty('No vendor bills recorded');
    } else if (S.docTab === 'bank') {
      const data = await api('/bank-transactions');
      root.innerHTML = `<div class="info-strip">${t('Imported transactions are deduplicated by date, amount, direction, description and reference. Reconciliation against receipts remains a manual review.')}</div>` + (data.length ? `<div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Date')}</th><th>${t('Description')}</th><th>${t('Reference')}</th><th>${t('Direction')}</th><th>${t('Amount')}</th></tr></thead><tbody>${data.map(x => `<tr><td>${dateText(x.day)}</td><td>${esc(x.description)}</td><td>${esc(x.reference)}</td><td>${tag(x.direction === 'credit' ? 'Credit' : 'Debit')}</td><td>${money(x.amount_cents, x.currency)}</td></tr>`).join('')}</tbody></table></div>` : empty('No bank transactions imported', 'Upload a bank statement CSV.'));
    } else {
      const data = await api('/document-categories');
      root.innerHTML = `<section class="panel panel-pad"><h2>${t('Add a custom category')}</h2><form id="ns-cat" class="form-grid">${input('key', 'Key (e.g. media_plan)')}${input('label', 'Label')}${input('destination', 'Destination description', 'text', 'Manual filing', false)}${input('keywords', 'Keywords (comma separated)')}<button class="button primary">${t('Save category')}</button></form><div id="ns-form-error"></div></section><div class="panel table-wrap"><table class="ns-table"><thead><tr><th>${t('Category')}</th><th>${t('Destination')}</th><th>${t('Keywords')}</th><th>${t('Sensitive')}</th><th>${t('Type')}</th></tr></thead><tbody>${data.map(c => `<tr><td>${esc(c.label)}</td><td>${esc(c.destination)}</td><td><small>${JSON.parse(c.keywords).map(esc).join(', ')}</small></td><td>${c.sensitive ? tag('Review required') : '—'}</td><td>${c.builtin ? t('Built-in') : t('Custom')}</td></tr>`).join('')}</tbody></table></div>`;
      $('#ns-cat').onsubmit = async e => { e.preventDefault(); const f = new FormData(e.target); try { const r = await api('/document-categories', 'POST', {key: f.get('key'), label: f.get('label'), destination: f.get('destination'), keywords: String(f.get('keywords')).split(',').map(s => s.trim()).filter(Boolean)}); toast(r.message); documentsPage(); } catch (error) { $('#ns-form-error').innerHTML = `<div class="form-error">${esc(error.message)}</div>`; } };
    }
  } catch (error) { root.innerHTML = `<div class="error-box"><p>${esc(error.message)}</p></div>`; }
}

function fieldEditor(key, f) {
  const value = f.value;
  const conf = Math.round((f.confidence || 0) * 100);
  const badge = `<span class="badge ${conf >= 80 ? 'green' : conf >= 60 ? 'amber' : 'red'}" title="${esc(f.source || '')}">${conf}%</span>`;
  if (key === 'line_items' || key === 'transactions') return `<div class="field full"><label>${esc(t(key.replaceAll('_', ' ')))} ${badge}</label>${renderData(value)}</div>`;
  if (Array.isArray(value)) return `<div class="field full"><label for="ns-f-${key}">${esc(t(key.replaceAll('_', ' ')))} ${badge}</label><input class="field-input" id="ns-f-${key}" data-field="${key}" data-list="1" value="${esc(value.join(', '))}"><small class="ns-muted">${esc(f.source || '')}</small></div>`;
  const shown = key.endsWith('_cents') && typeof value === 'number' ? (value / 100).toFixed(2) : value;
  const type = ['issued', 'due', 'day'].includes(key) ? 'date' : 'text';
  return `<div class="field"><label for="ns-f-${key}">${esc(t(key.replace('_cents', '').replaceAll('_', ' ')))} ${badge}</label><input class="field-input" id="ns-f-${key}" type="${type}" data-field="${key}" value="${esc(shown ?? '')}"><small class="ns-muted">${esc(f.source || '')}</small></div>`;
}

function targetControls(d) {
  const tg = d.targets || {};
  const parts = [];
  if (tg.contracts) parts.push(select('contract_id', d.doc_type === 'client_contract' ? 'Attach to client contract' : 'Approved client contract', tg.contracts.map(c => [c.id, `${c.label} — ${c.client}${c.match ? ' ✓' : ''}`]), tg.contracts.find(c => c.match)?.id || ''));
  if (tg.projects) parts.push(select('project_id', ['creative_brief', 'project_report', 'purchase_document'].includes(d.doc_type) ? 'Attach to project' : 'Project (optional)', tg.projects.map(p => [p.id, p.label]), '', ['creative_brief', 'project_report', 'purchase_document'].includes(d.doc_type)));
  if (tg.jobs) parts.push(select('job_id', 'Vacancy', tg.jobs.map(j => [j.id, j.label])));
  if (tg.employees) parts.push(select('employee_id', 'Employee', tg.employees.map(j => [j.id, j.label])));
  if (d.doc_type === 'vendor_invoice') parts.push(input('vendor_name', 'Vendor name', 'text', d.extracted.issuer?.value || ''));
  return parts.join('');
}

async function openDocument(id) {
  const d = await api('/intake/' + id);
  S.currentDoc = d;
  const closed = ['Applied', 'Rejected'].includes(d.status);
  const issues = d.issues.length ? `<ul class="ns-issues">${d.issues.map(i => `<li class="${i.level}"><b>${esc(t(i.level))}</b> ${esc(i.message)}</li>`).join('')}</ul>` : `<p class="ns-muted">${t('No issues detected.')}</p>`;
  modal(d.name, `<div class="ns-doc"><div class="ns-doc-head">${tag(d.status)}<span>${t('Classified as')} <b>${esc(t(d.label))}</b> · ${Math.round(d.confidence * 100)}% (${esc(d.method)}) · ${t('Text')}: ${esc(d.extraction_method || '—')}</span><a class="button small" href="/api/intake/${d.id}/file">${icon('download')}${t('Original')}</a></div>
    ${d.flags.map(f => `<div class="info-strip warn">${esc(f)}</div>`).join('')}${d.duplicate_of ? `<div class="info-strip warn">${t('Same file as intake')} #${d.duplicate_of}</div>` : ''}
    ${closed ? `<p>${t('Applied to')} ${esc(d.applied_entity || '—')} ${d.applied_record_id ? '#' + d.applied_record_id : ''} ${d.error ? '· ' + esc(d.error) : ''}</p>` : `<form id="ns-doc-form"><div class="form-grid">${select('doc_type', 'Document type', d.categories.map(c => [c.key, `${c.label} → ${c.destination}`]), d.doc_type)}</div><h3>${t('Extracted fields')}</h3><div class="form-grid">${Object.entries(d.extracted).map(([k, f]) => fieldEditor(k, f)).join('') || `<p class="ns-muted">${t('No fields extracted. Enter values manually or use AI assist.')}</p>`}</div>
    <h3>${t('Validation')}</h3>${issues}<h3>${t('Destination')}</h3><div class="form-grid">${targetControls(d)}</div>${confirmBox('I have checked these values against the document.')}<div id="ns-form-error" role="alert"></div></form><div id="ns-ai-assist"></div>`}
    <details><summary>${t('Extracted text (first 3,000 characters)')}</summary><pre class="ns-pre">${esc(d.text_excerpt || '')}</pre></details></div>`,
    closed ? btn('Close', 'close') : btn('Reject', 'i-doc-reject', `data-id="${id}"`, 'ghost') + (S.boot.ai.available ? btn('AI assist', 'i-doc-ai', `data-id="${id}"`) : '') + btn('Save corrections', 'i-doc-save', `data-id="${id}"`) + btn('Apply to destination', 'i-doc-apply', `data-id="${id}"`, 'primary'), true);
}

function collectCorrections() {
  const fields = {};
  $$('[data-field]').forEach(el => {
    const key = el.dataset.field, original = S.currentDoc.extracted[key]?.value;
    let value = el.value.trim();
    if (el.dataset.list) value = value.split(',').map(s => s.trim()).filter(Boolean);
    const originalShown = key.endsWith('_cents') && typeof original === 'number' ? (original / 100).toFixed(2) : Array.isArray(original) ? original : original ?? '';
    if (JSON.stringify(value) !== JSON.stringify(originalShown) && value !== '') fields[key] = value;
  });
  const docType = $('#ns-doc_type')?.value;
  return {fields, doc_type: docType && docType !== S.currentDoc.doc_type ? docType : undefined};
}

// ------------------------------------------------------------------ automations & recommendations

async function automationsPage() {
  const data = await api('/automations');
  const sch = data.scheduler;
  $('#content').innerHTML = heading('Automations', 'Event and scheduled workflows with approvals, retries and execution logs.') +
    `<div class="info-strip">${t('Scheduler')}: ${sch.enabled ? t('running') : t('not started in this process')} · ${t('last tick')} ${esc(sch.last_tick || '—')}${sch.last_error ? ' · ' + t('last error') + ' ' + esc(sch.last_error) : ''}. ${t('Automations recommend and notify; deadlines, assignments, scores and financial records never change without an authorized person.')}</div>
    <div class="ns-automations">${data.automations.map(a => `<section class="panel panel-pad ns-automation"><div class="row between"><div><h2>${esc(a.name)}</h2><p class="helper">${esc(a.description)}</p></div>${tag(a.enabled ? 'Active' : 'Disabled')}</div>
      <dl class="detail-grid"><div class="detail-item"><dt>${t('Trigger')}</dt><dd>${esc(a.trigger)}</dd></div><div class="detail-item"><dt>${t('Every')}</dt><dd>${a.interval_minutes} min</dd></div><div class="detail-item"><dt>${t('Last run')}</dt><dd>${dateText(a.last_run_at)}</dd></div><div class="detail-item"><dt>${t('Next run')}</dt><dd>${dateText(a.next_run_at)}</dd></div><div class="detail-item"><dt>${t('Permitted actions')}</dt><dd>${a.permitted_actions.map(esc).join(', ')}</dd></div></dl>
      ${data.can_manage ? `<div class="actions">${btn(a.enabled ? 'Disable' : 'Enable', 'i-auto-toggle', `data-id="${a.id}" data-enabled="${a.enabled ? 0 : 1}"`, 'small')}${btn('Run now', 'i-auto-run', `data-id="${a.id}"`, 'small')}${btn('Change interval', 'i-auto-interval', `data-id="${a.id}" data-value="${a.interval_minutes}"`, 'small ghost')}</div>` : ''}
      ${a.runs.length ? `<div class="table-wrap"><table class="ns-table compact"><thead><tr><th>${t('Started')}</th><th>${t('Trigger')}</th><th>${t('Status')}</th><th>${t('Attempts')}</th><th>${t('Summary')}</th><th></th></tr></thead><tbody>${a.runs.map(r => `<tr><td>${dateText(r.started_at)} <small>${esc(String(r.started_at).slice(11, 16))}</small></td><td><small>${esc(r.trigger_ref.split(':')[0])}</small></td><td>${tag(r.status === 'Succeeded' ? 'Completed' : r.status)}</td><td>${r.attempts}</td><td><small>${esc(r.summary || r.error)}</small></td><td>${r.status === 'Failed' && data.can_manage ? btn('Retry', 'i-auto-retry', `data-id="${r.id}"`, 'small') : ''}</td></tr>`).join('')}</tbody></table></div>` : `<div class="ns-empty">${t('No runs yet.')}</div>`}</section>`).join('')}</div>`;
}

async function recommendationsPage() {
  S.recFilter ??= 'Open';
  const data = await api('/recommendations?status=' + S.recFilter);
  $('#content').innerHTML = heading('Recommendations', 'Explained, evidence-linked suggestions from automations. You decide what happens.') +
    `<nav class="ns-tabs">${['Open', 'Acknowledged', 'Actioned', 'Dismissed', 'all'].map(s => `<button class="${S.recFilter === s ? 'active' : ''}" data-action="i-rec-filter" data-status="${s}">${esc(t(s === 'all' ? 'All' : s))}</button>`).join('')}</nav>` +
    (data.length ? `<div class="ns-recs">${data.map(r => `<article class="panel panel-pad ns-rec"><div class="row between"><h2>${esc(r.title)}</h2>${tag(r.status)}</div><p>${esc(r.explanation)}</p><small class="ns-muted">${esc(r.source)} · ${dateText(r.created_at)}</small>
      ${r.evidence.length ? `<h4>${t('Evidence')}</h4><ul class="ns-evidence">${r.evidence.map(e => `<li>${e.entity && e.id && (S.boot.business_catalog[e.entity] || S.boot.catalog[e.entity]) ? `<button class="record-link" data-action="${S.boot.business_catalog[e.entity] ? 'b-view' : 'h-view'}" data-entity="${esc(e.entity)}" data-id="${e.id}">${esc(e.label)}</button>` : esc(e.label)}${e.detail ? ` <small>${esc(e.detail)}</small>` : ''}</li>`).join('')}</ul>` : ''}
      ${r.suggested_actions.length ? `<h4>${t('Suggested actions')}</h4><div class="ns-actions-list">${r.suggested_actions.map((a, i) => `<div class="ns-suggested"><span>${esc(a.label)}</span>${a.tool && r.status === 'Open' ? btn('Prepare', 'i-rec-propose', `data-id="${r.id}" data-index="${i}"`, 'small') : ''}</div>`).join('')}</div>` : ''}
      ${r.status === 'Open' ? `<div class="actions">${btn('Acknowledge', 'i-rec-act', `data-id="${r.id}" data-act="acknowledge"`, 'small')}${btn('Dismiss', 'i-rec-act', `data-id="${r.id}" data-act="dismiss"`, 'small ghost')}</div>` : ''}</article>`).join('')}</div>` : empty('Nothing needs your attention', 'Automations will add explained recommendations here.'));
}

// ------------------------------------------------------------------ routing

export async function intelligencePage(page) {
  if (page === 'dashboard') { await dashboardPage(); return true; }
  if (page === 'advisor') { await advisorPage(); return true; }
  if (page === 'evaluations') { await evaluationsPage(); return true; }
  if (page === 'planner') { await plannerPage(); return true; }
  if (page === 'documents') { await documentsPage(); return true; }
  if (page === 'automations') { await automationsPage(); return true; }
  if (page === 'recommendations') { await recommendationsPage(); return true; }
  return false;
}

const reload = () => document.dispatchEvent(new CustomEvent('reload-page'));

export async function intelligenceAction(el) {
  const a = el.dataset.action, id = Number(el.dataset.id);
  if (!a?.startsWith('i-')) return false;
  switch (a) {
    case 'i-range': S.dashboardRange = {start: el.dataset.start, end: el.dataset.end}; await dashboardPage(); return true;
    case 'i-ask':
      if (S.page !== 'advisor') { S.pendingQuestion = el.dataset.question; S.aiContext ??= {page: S.page}; document.dispatchEvent(new CustomEvent('navigate-to', {detail: 'advisor'})); }
      else sendMessage(el.dataset.question);
      return true;
    case 'i-new-chat': S.messages = []; S.conversation = null; paintMessages(); return true;
    case 'i-clear-context': S.aiContext = null; drawAdvisor(); return true;
    case 'i-tool': await runQuickTool(el); return true;
    case 'i-proposal': await reviewProposal(id); return true;
    case 'i-proposal-reject': { const r = await api('/ai/actions/' + id, 'POST', {decision: 'reject'}); S.proposalState = {...S.proposalState, [id]: 'Rejected'}; toast(r.message); paintMessages(); return true; }
    case 'i-proposal-confirm': {
      if (!$('#ns-confirm-check')?.checked) { toast(t('Tick the confirmation box first.'), true); return true; }
      const r = await api('/ai/actions/' + id, 'POST', {decision: 'confirm', confirmed: true});
      S.proposalState = {...S.proposalState, [id]: r.status};
      close(); toast(r.message, r.status !== 'Executed');
      if (S.page === 'advisor') paintMessages(); else reload();
      return true;
    }
    // evaluations
    case 'i-eval-open': await openEvaluation(id); return true;
    case 'i-eval-new': {
      const people = S.boot.lookups.scoped_employees.filter(e => e.id !== S.boot.user.employee_id);
      simpleForm('New evaluation', `<div class="form-grid">${select('employee_id', 'Employee', people.map(e => [e.id, e.name]))}${select('period_id', 'Evaluation period', S.boot.lookups.periods.map(p => [p.id, p.name]))}${textarea('summary', 'Summary', '', false)}${textarea('strengths', 'Strengths')}${textarea('development_areas', 'Development areas')}</div><p class="helper">${t('Weighted factors are the employee’s KPIs for the period. They are captured and locked when you submit.')}</p>`, 'Create draft', f => api('/evaluations', 'POST', {employee_id: Number(f.get('employee_id')), period_id: Number(f.get('period_id')), summary: f.get('summary'), strengths: f.get('strengths'), development_areas: f.get('development_areas')}), true);
      return true;
    }
    case 'i-eval-edit': {
      const e = await api('/evaluations/' + id);
      simpleForm('Edit evaluation', `<div class="form-grid">${textarea('summary', 'Summary', e.summary, true)}${textarea('strengths', 'Strengths', e.strengths)}${textarea('development_areas', 'Development areas', e.development_areas)}</div>`, 'Save draft', f => api('/evaluations/' + id, 'PATCH', {summary: f.get('summary'), strengths: f.get('strengths'), development_areas: f.get('development_areas')}), true);
      return true;
    }
    case 'i-eval-submit': { const r = await api('/evaluations/' + id + '/submit', 'POST', {}); close(); toast(r.message); reload(); return true; }
    case 'i-eval-review':
      simpleForm('Approve or return evaluation', `<div class="form-grid">${select('decision', 'Decision', [['approve', 'Approve'], ['return', 'Return to evaluator']])}${textarea('reason', 'Comments (required when returning)')}<label class="ns-check full"><input type="checkbox" name="confirmed"> ${t('I reviewed the factors, weights and evidence independently.')}</label></div>`, 'Record decision', f => api('/evaluations/' + id + '/review', 'POST', {decision: f.get('decision'), reason: f.get('reason'), confirmed: f.get('confirmed') === 'on'}));
      return true;
    case 'i-eval-publish':
      simpleForm('Publish evaluation', `<p>${t('Publishing makes this evaluation visible to the employee and opens the appeal window.')}</p>${confirmBox('Publish this approved evaluation.')}`, 'Publish', f => api('/evaluations/' + id + '/publish', 'POST', {confirmed: f.get('confirmed') === 'on'}));
      return true;
    case 'i-eval-appeal':
      simpleForm('Appeal evaluation', `<p class="helper">${t('Your appeal goes to an independent reviewer who did not evaluate or approve this evaluation. The original stays on record.')}</p>${textarea('reason', 'Grounds for appeal (at least 20 characters)', '', true)}`, 'Submit appeal', f => api('/evaluations/' + id + '/appeal', 'POST', {reason: f.get('reason')}));
      return true;
    case 'i-eval-decide':
      simpleForm('Decide appeal', `<div class="form-grid">${select('decision', 'Decision', [['Upheld', 'Uphold the published evaluation'], ['Reevaluation ordered', 'Order a reevaluation (new version)']])}${textarea('reason', 'Documented reasoning', '', true)}${confirmBox('I am independent of this evaluation and have reviewed the evidence.')}</div>`, 'Record decision', f => api('/evaluations/appeals/' + id + '/decision', 'POST', {decision: f.get('decision'), reason: f.get('reason'), confirmed: f.get('confirmed') === 'on'}));
      return true;
    // planner
    case 'i-planner-tab': S.plannerTab = el.dataset.tab; await plannerPage(); return true;
    case 'i-person': S.plannerTab = 'plans'; await plannerPage(); $('#ns-employee_id').value = String(id); $('#ns-person-form').requestSubmit(); return true;
    case 'i-plan-suggest': {
      const s = await api(`/planner/suggest-plan?employee_id=${el.dataset.employee}&skill=${encodeURIComponent(el.dataset.skill)}`);
      S.planSuggestion = s;
      modal('Recommended development plan', `<div class="info-strip">${t('Recommendation only. Review and adjust before saving. HR or the department manager must approve it before it becomes official.')}</div>${planSuggestionHtml(s)}`, btn('Cancel', 'close') + btn('Save as draft', 'i-plan-save', 'data-submit="0"') + btn('Save & submit for approval', 'i-plan-save', 'data-submit="1"', 'primary'), true);
      return true;
    }
    case 'i-plan-save': {
      const s = S.planSuggestion;
      const r = await api('/planner/plans', 'POST', {...s, origin: 'recommended', submit: el.dataset.submit === '1'});
      close(); toast(r.message); reload(); return true;
    }
    case 'i-plan-view': {
      const plan = (await api('/planner/plans')).find(p => p.id === id);
      modal('Development plan', planSuggestionHtml(plan) + `<p>${tag(plan.status)} ${plan.decision_reason ? esc(plan.decision_reason) : ''}</p>`, btn('Close', 'close'), true);
      return true;
    }
    case 'i-plan-act': { const r = await api('/planner/plans/' + id, 'POST', {action: el.dataset.act}); toast(r.message); reload(); return true; }
    case 'i-plan-decide':
      simpleForm('Decide development plan', `<div class="form-grid">${select('action', 'Decision', [['approve', 'Approve (make official)'], ['reject', 'Reject']])}${textarea('reason', 'Reason (required when rejecting)')}<label class="ns-check full"><input type="checkbox" name="confirmed"> ${t('I reviewed the evidence and the plan.')}</label></div>`, 'Record decision', f => api('/planner/plans/' + id, 'POST', {action: f.get('action'), reason: f.get('reason'), confirmed: f.get('confirmed') === 'on'}));
      return true;
    case 'i-alloc-add': S.allocItems = [...allocItemsFromForm($('#ns-alloc')).map(x => ({...x, required_skills: x.required_skills.join(', ')})), {title: '', quantity: 1, estimated_hours: 2, complexity: 3, due: '', required_skills: ''}]; S.allocProject = $('#ns-project_id').value; await plannerPage(); return true;
    case 'i-alloc-remove': { const items = allocItemsFromForm($('#ns-alloc')).map(x => ({...x, required_skills: x.required_skills.join(', ')})); items.splice(Number(el.dataset.index), 1); S.allocItems = items.length ? items : [{title: '', quantity: 1, estimated_hours: 2, complexity: 3, due: '', required_skills: ''}]; S.allocProject = $('#ns-project_id').value; await plannerPage(); return true; }
    case 'i-alloc-apply': {
      const r = S.allocResult;
      simpleForm('Create tasks', `<p>${t('Create')} ${r.assignments.length} ${t('tasks with the recommended assignees? Each one is validated by the normal assignment rules; if any fails, none are created.')}</p>${confirmBox('I reviewed the proposed distribution.')}`, 'Create tasks', f => api('/planner/allocation-apply', 'POST', {project_id: r.project_id, confirmed: f.get('confirmed') === 'on', assignments: r.assignments.map(x => ({title: x.title, employee_id: x.employee_id, estimated_hours: x.estimated_hours, complexity: x.complexity, due: x.due, priority: x.priority, required_skills: x.required_skills}))}));
      return true;
    }
    // documents
    case 'i-doc-tab': S.docTab = el.dataset.tab; await documentsPage(); return true;
    case 'i-doc-upload': {
      const cats = (await api('/document-categories')).filter(c => c.active);
      simpleForm('Upload document', `<div class="form-grid"><div class="field full"><label for="ns-file">${t('File (PDF, DOCX, TXT, CSV, PNG, JPG · max 5 MB)')}</label><input class="field-input" id="ns-file" name="file" type="file" accept=".pdf,.docx,.txt,.csv,.png,.jpg,.jpeg" required></div>${select('doc_type', 'Document type (optional — detected automatically)', cats.map(c => [c.key, c.label]), '', false)}</div>`, 'Upload & analyse', async (f, form) => {
        const file = $('#ns-file', form).files[0];
        const data = await fileData(file);
        const r = await api('/intake', 'POST', {name: file.name, data, doc_type: f.get('doc_type') || undefined});
        close(); S.docTab = 'inbox'; await documentsPage(); await openDocument(r.id); return {keepOpen: true};
      });
      return true;
    }
    case 'i-doc-open': await openDocument(id); return true;
    case 'i-doc-save': {
      try { const d = await api('/intake/' + id, 'PATCH', collectCorrections()); toast(t('Corrections saved and re-validated.')); await openDocument(d.id); } catch (error) { $('#ns-form-error').innerHTML = `<div class="form-error">${esc(error.message)}</div>`; }
      return true;
    }
    case 'i-doc-apply': {
      const form = $('#ns-doc-form');
      const f = new FormData(form);
      try {
        const corrections = collectCorrections();
        if (Object.keys(corrections.fields).length || corrections.doc_type) await api('/intake/' + id, 'PATCH', corrections);
        const body = {confirmed: f.get('confirmed') === 'on'};
        for (const key of ['contract_id', 'project_id', 'job_id', 'employee_id']) if (f.get(key)) body[key] = Number(f.get(key));
        if (f.get('vendor_name')) body.vendor_name = f.get('vendor_name');
        const r = await api('/intake/' + id + '/apply', 'POST', body);
        close(); toast(r.message); reload();
      } catch (error) { $('#ns-form-error').innerHTML = `<div class="form-error">${esc(error.message)}</div>`; }
      return true;
    }
    case 'i-doc-reject':
      simpleForm('Reject document', `<p>${t('No business record will be created. The original stays in the private audit trail.')}</p>${textarea('reason', 'Reason', '', true)}`, 'Reject document', f => api('/intake/' + id + '/reject', 'POST', {reason: f.get('reason')}));
      return true;
    case 'i-doc-ai': {
      const target = $('#ns-ai-assist');
      target.innerHTML = `<div class="ns-empty">${t('Asking the AI model… the document text is sent to the configured provider as data only.')}</div>`;
      try {
        const r = await api('/intake/' + id + '/ai-assist', 'POST', {});
        target.innerHTML = `<section class="ns-ai-box"><h3>${t('AI suggestions (unverified)')}</h3><p>${t('Suggested type')}: <b>${esc(r.doc_type)}</b> · ${Math.round(r.confidence * 100)}%</p><p class="ns-muted">${esc(r.disclosure)}</p>${Object.entries(r.fields).map(([k, f]) => `<div class="ns-suggested"><span><b>${esc(k)}</b>: ${esc(Array.isArray(f.value) ? f.value.join(', ') : k.endsWith('_cents') ? (f.value / 100).toFixed(2) : f.value)} <small>${Math.round(f.confidence * 100)}%</small></span>${$(`[data-field="${k}"]`) ? `<button type="button" class="button small" data-action="i-doc-use" data-field="${esc(k)}" data-value="${esc(Array.isArray(f.value) ? f.value.join(', ') : k.endsWith('_cents') ? (f.value / 100).toFixed(2) : f.value)}">${t('Use')}</button>` : ''}</div>`).join('')}${r.notes ? `<small>${esc(r.notes)}</small>` : ''}</section>`;
      } catch (error) { target.innerHTML = `<div class="form-error">${esc(error.message)}</div>`; }
      return true;
    }
    case 'i-doc-use': { const field = $(`[data-field="${el.dataset.field}"]`); if (field) { field.value = el.dataset.value; field.classList.add('ns-changed'); } return true; }
    case 'i-expense':
      simpleForm('Decide expense claim', `<div class="form-grid">${select('decision', 'Decision', [['Approved', 'Approve'], ['Rejected', 'Reject']])}${textarea('reason', 'Reason (required when rejecting)')}</div>`, 'Record decision', f => api('/expense-claims/' + id + '/decision', 'POST', {decision: f.get('decision'), reason: f.get('reason')}));
      return true;
    case 'i-bill':
      simpleForm(el.dataset.status === 'Approved' ? 'Approve vendor bill' : 'Cancel vendor bill', confirmBox(el.dataset.status === 'Approved' ? 'Approve this vendor bill.' : 'Cancel this vendor bill.'), 'Confirm', f => api('/vendor-bills/' + id, 'POST', {status: el.dataset.status, confirmed: f.get('confirmed') === 'on'}));
      return true;
    // automations & recommendations
    case 'i-auto-toggle': { const r = await api('/automations/' + id, 'PATCH', {enabled: el.dataset.enabled === '1'}); toast(r.message); reload(); return true; }
    case 'i-auto-run': { const r = await api('/automations/' + id + '/run', 'POST', {}); toast(`${t(r.status)}: ${r.summary || r.error || ''}`, r.status === 'Failed'); reload(); return true; }
    case 'i-auto-retry': { const r = await api('/automations/runs/' + id + '/retry', 'POST', {}); toast(`${t(r.status)}: ${r.summary || r.error || ''}`, r.status === 'Failed'); reload(); return true; }
    case 'i-auto-interval':
      simpleForm('Change interval', input('interval', 'Interval in minutes (5–10080)', 'number', el.dataset.value, true, 'min="5" max="10080"'), 'Save', f => api('/automations/' + id, 'PATCH', {interval_minutes: Number(f.get('interval'))}));
      return true;
    case 'i-rec-filter': S.recFilter = el.dataset.status; await recommendationsPage(); return true;
    case 'i-rec-act': { const r = await api('/recommendations/' + id, 'POST', {action: el.dataset.act}); toast(r.message); reload(); return true; }
    case 'i-rec-propose': {
      const p = await api('/recommendations/' + id, 'POST', {action: 'propose', index: Number(el.dataset.index)});
      await reviewProposal(p.proposal_id);
      return true;
    }
  }
  return false;
}

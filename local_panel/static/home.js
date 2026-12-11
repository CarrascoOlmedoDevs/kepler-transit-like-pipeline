'use strict';
const $ = id => document.getElementById(id);
let token = '';
let reviewLimit = 12;
let lastOverview = null;

// ---- Selector Kepler | TESS (compartido por las dos páginas) ----
let mission = 'kepler';
const PREFIX = {kepler: 'KIC', tess: 'TIC'};
const starName = (id, m) => `${PREFIX[m || mission] || 'KIC'} ${id}`;
async function loadMode() {
  const response = await fetch('api/settings');
  mission = (await response.json()).mission || 'kepler';
  document.body.dataset.mission = mission;
  for (const button of document.querySelectorAll('.mode-switch button')) {
    button.classList.toggle('on', button.dataset.mission === mission);
    button.onclick = async () => {
      if (button.dataset.mission === mission) return;
      if (!token) token = (await (await fetch('api/state')).json()).token;
      const result = await fetch('api/settings', {method: 'POST', headers: {'Content-Type': 'application/json',
        'X-Panel-Token': token}, body: JSON.stringify({mission: button.dataset.mission})});
      if (result.ok) location.href = location.pathname;  // Recargar en el nuevo modo.
    };
  }
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function api(path, body) {
  const options = body ? {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Panel-Token': token},
    body: JSON.stringify(body)} : {};
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Error');
  return data;
}

const num = value => { const n = Number(value); return Number.isFinite(n) && String(value) !== '' ? n : null; };
const fixed = (value, digits) => { const n = num(value); return n === null ? '—' : n.toFixed(digits); };
const percent = value => { const n = num(value); return n === null ? 'sin modelo' : Math.round(n * 100) + ' %'; };
const known = row => String(row.known_koi).toLowerCase() === 'true';

function kpi(value, label, hint) {
  const box = node('div', null, 'kpi');
  box.append(node('strong', String(value)), node('span', label));
  if (hint) box.append(node('small', hint));
  return box;
}

function openLink(job, kic) {
  const link = node('a', 'Abrir →', 'open');
  link.href = `control?job=${encodeURIComponent(job)}&kic=${encodeURIComponent(kic)}`;
  return link;
}

function followButton(kic, watched) {
  const button = node('button', watched ? '★ Siguiendo' : '☆ Seguir', watched ? 'secondary follow on' : 'secondary follow');
  button.onclick = async () => {
    try {
      if (watched) await api('api/watch', {kic, action: 'remove'});
      else await api('api/watch', {kic, action: 'add', note: prompt(`Nota para ${starName(kic)} (opcional):`) || ''});
      await refresh();
    } catch (error) { msg(error.message); }
  };
  return button;
}

function dismissButton(row) {
  const button = node('button', 'Descartar', 'secondary');
  button.title = 'Quitarla de esta lista tras revisarla (se puede recuperar)';
  button.onclick = async () => {
    const note = prompt(`¿Por qué descartas la señal de ${fixed(row.period_days, 2)} d de ${starName(row.kic)}? (p. ej. FAP 95 %, variabilidad)`);
    if (note === null) return;
    try {
      await api('api/dismiss', {kic: row.kic, period: Number(row.period_days), action: 'add', note});
      await refresh();
    } catch (error) { msg(error.message); }
  };
  return button;
}

function card(row, watched) {
  const box = node('article', null, 'star ' + row.label);
  if (/^candidate_[0-9]+_folded\.png$/.test(row.plot_file || '')) {
    const link = document.createElement('a');
    link.href = `files/${row.job}/${row.kic}/${row.plot_file}`;
    link.target = '_blank';
    link.rel = 'noopener';
    const img = document.createElement('img');
    img.src = link.href;
    img.loading = 'lazy';
    img.alt = `Curva plegada de ${starName(row.kic)}`;
    img.onerror = () => link.remove();
    link.append(img);
    box.append(link);
  }
  const head = node('div', null, 'star-head');
  head.append(node('h3', starName(row.kic)));
  const knownToi = String(row.known_toi).toLowerCase() === 'true';
  head.append(known(row)
    ? node('span', `Ya conocida · ${row.matched_koi_name || 'KOI'}${row.known_disposition ? ' · ' + row.known_disposition : ''}`, 'tag known')
    : knownToi
      ? node('span', `Ya conocida · ${row.matched_toi_name}${row.known_toi_disposition ? ' · ' + row.known_toi_disposition : ''}`, 'tag known')
      : node('span', 'Señal nueva', 'tag new'));
  box.append(head);
  const facts = node('dl', null, 'facts');
  for (const [label, value] of [['Periodo', fixed(row.period_days, 4) + ' d'], ['Profundidad', fixed(row.depth_ppm, 0) + ' ppm'],
      ['SNR', fixed(row.depth_snr, 1)], ['Tránsitos', fixed(row.number_of_transits, 0)],
      ['RF', percent(row.rf_probability)], ['CNN', percent(row.cnn_probability)], ['Prioridad', fixed(row.priority_score, 1)]]) {
    const item = node('div');
    item.append(node('dt', label), node('dd', value));
    facts.append(item);
  }
  box.append(facts);
  box.append(node('p', row.reason, 'reason small muted'));
  if (row.vetting_flags) box.append(node('p', 'Alertas: ' + String(row.vetting_flags).split('|').join(', '), 'flags small'));
  const meta = node('p', `Candidato ${row.rank} · analizada ${new Date(row.analyzed * 1000).toLocaleDateString()}${row.by ? ' por ' + row.by : ''}`, 'small muted');
  box.append(meta);
  const actions = node('div', null, 'actions');
  actions.append(followButton(row.kic, watched), dismissButton(row), openLink(row.job, row.kic));
  box.append(actions);
  return box;
}

function msg(text) { $('message').textContent = text || ''; }

function render(data) {
  lastOverview = data;
  const watched = new Set(data.watchlist.map(w => Number(w.kic)));
  const labels = data.labels || {};
  $('status-badge').textContent = data.helpers ? `${data.helpers_online} de ${data.helpers} equipos conectados` : 'Solo este PC';
  $('status-badge').classList.toggle('live', data.helpers_online > 0);
  const n = value => Number(value || 0).toLocaleString('es-ES');
  $('kpis').replaceChildren(
    kpi(n(data.stars), 'estrellas analizadas'),
    kpi(n(data.candidates), 'señales detectadas'),
    kpi(n(labels.prioritario), 'serias'),
    kpi(n(labels.revisar), 'para revisar'),
    kpi(data.model ? Number(data.model.roc_auc).toLocaleString('es-ES', {maximumFractionDigits: 2}) : '—',
        data.model ? (mission === 'tess' ? 'AUC del modelo (orientativo en TESS)' : 'AUC del modelo RF') : 'modelo sin entrenar'),
  );
  $('no-model').hidden = !data.without_model;
  $('no-model').textContent = data.without_model
    ? `${data.without_model} estrella(s) se analizaron sin modelo RF: no pueden salir como prioritarias. Si quieres, vuelve a analizarlas desde Control.`
    : '';

  const priority = data.follow.filter(r => r.label === 'prioritario');
  const review = data.follow.filter(r => r.label === 'revisar');
  $('priority-count').textContent = `${priority.length} señal(es)`;
  $('review-count').textContent = `${review.length} señal(es)`;
  $('priority').replaceChildren(...priority.map(row => card(row, watched.has(row.kic))));
  $('review').replaceChildren(...review.slice(0, reviewLimit).map(row => card(row, watched.has(row.kic))));
  $('review-more').hidden = review.length <= reviewLimit;
  // Secciones vacías: una sola línea en vez de tarjetas grandes.
  $('priority-section').hidden = !priority.length;
  $('review-section').hidden = !review.length;
  const empty = !priority.length && !review.length;
  $('empty-signals').hidden = !empty;
  $('empty-signals').textContent = !data.stars
    ? 'Aún no hay estrellas analizadas en esta misión. Empieza desde Control de análisis.'
    : mission === 'tess'
      ? 'Ninguna señal para revisar todavía. En TESS no se marcan serias automáticamente: las mejores aparecerán aquí.'
      : `Ninguna señal seria ni para revisar entre las ${data.stars.toLocaleString('es-ES')} estrellas analizadas. Es lo normal: la mayoría de estrellas no tienen planetas en tránsito.`;

  renderTeam(data.team || []);
  renderCampaigns(data.campaigns || []);
  renderDismissed(data.dismissed || []);
  renderRecent(data.recent || []);

  $('watch-section').hidden = !data.watchlist.length;
  $('watchlist').replaceChildren();
  for (const entry of data.watchlist) {
    const row = node('div', null, 'watch-row');
    const text = node('div');
    text.append(node('strong', starName(entry.kic)), node('span', entry.note || 'sin nota', 'muted small'));
    const actions = node('div', null, 'actions');
    if (entry.job) actions.append(openLink(entry.job, entry.kic));
    else actions.append(node('span', 'aún sin analizar', 'muted small'));
    const remove = node('button', 'Dejar de seguir', 'secondary');
    remove.onclick = async () => { await api('api/watch', {kic: entry.kic, action: 'remove'}); refresh(); };
    actions.append(remove);
    row.append(text, actions);
    $('watchlist').append(row);
  }
}

function renderDismissed(list) {
  $('dismissed-section').hidden = !list.length;
  $('dismissed').replaceChildren(...list.map(entry => {
    const row = node('div', null, 'watch-row');
    const text = node('div');
    text.append(node('strong', `${starName(entry.kic)} · ${fixed(entry.period_days, 2)} d`),
                node('span', entry.note || 'sin motivo', 'muted small'));
    const actions = node('div', null, 'actions');
    if (entry.job) actions.append(openLink(entry.job, entry.kic));
    const restore = node('button', 'Recuperar', 'secondary');
    restore.onclick = async () => {
      try {
        await api('api/dismiss', {kic: entry.kic, period: Number(entry.period_days), action: 'remove'});
        await refresh();
      } catch (error) { msg(error.message); }
    };
    actions.append(restore);
    row.append(text, actions);
    return row;
  }));
}

function renderCampaigns(campaigns) {
  $('campaign-section').hidden = !campaigns.length;
  const box = $('campaign');
  box.replaceChildren();
  let done = 0, total = 0;
  for (const c of campaigns) {
    done += c.complete + c.failed;
    total += c.total;
    const row = document.createElement('div');
    row.className = 'campaign-row';
    const name = document.createElement('span');
    name.textContent = c.name.replace(/^control: /, '').replace(/_/g, ' ');
    const bar = document.createElement('div');
    bar.className = 'campaign-bar';
    const fill = document.createElement('span');
    fill.style.width = `${c.total ? 100 * (c.complete + c.failed) / c.total : 0}%`;
    bar.append(fill);
    const count = document.createElement('span');
    count.className = 'muted small';
    count.textContent = `${c.complete + c.failed}/${c.total}` + (c.running ? ` · ${c.running} en curso` : '') + (c.failed ? ` · ${c.failed} fallidas` : '');
    row.append(name, bar, count);
    box.append(row);
  }
  $('campaign-total').textContent = total ? `${done} de ${total} estrellas` : '';
}

function renderTeam(team) {
  $('team-section').hidden = !team.length;
  $('team').replaceChildren(...team.map(helper => {
    const item = node('div', null, 'member' + (helper.online ? ' online' : ''));
    const name = node('strong', helper.name.replace(' (este PC)', ''));
    if (helper.name.includes('(este PC)')) name.append(node('em', 'este PC'));
    if (helper.host) item.title = helper.host.replace(' (este PC)', '');
    const doing = helper.current
      ? `analiza ${starName(helper.current, helper.current_mission)}`
      : (helper.online ? 'esperando trabajo' : 'desconectado');
    item.append(name, node('span', doing), node('small', `${Number(helper.completed).toLocaleString('es-ES')} hechas en esta sesión`));
    return item;
  }));
}

const LABEL_TEXT = {prioritario: 'Seria', revisar: 'Para revisar', 'débil': 'Débil', debil: 'Débil', descartable: 'Descartada'};
function renderRecent(recent) {
  $('recent-section').hidden = !recent.length;
  $('recent').replaceChildren(...recent.map(star => {
    const tile = document.createElement('a');
    tile.className = 'tile';
    tile.href = `control?job=${encodeURIComponent(star.job)}&kic=${encodeURIComponent(star.kic)}`;
    const file = /^candidate_[0-9]+_folded\.png$/.test(star.plot_file || '') ? star.plot_file : 'lightcurve.png';
    const img = document.createElement('img');
    img.src = `files/${star.job}/${star.kic}/${file}`;
    img.loading = 'lazy';
    img.alt = `Curva de ${starName(star.kic)}`;
    img.onerror = () => img.remove();
    const head = node('div', null, 'tile-head');
    head.append(node('strong', starName(star.kic)),
      node('span', star.label ? LABEL_TEXT[star.label] || star.label : 'Sin señal', 'tag ' + (star.label || 'none')));
    const facts = star.label
      ? `${fixed(star.period_days, 3)} d · SNR ${fixed(star.depth_snr, 1)}`
      : 'Curva completa';
    tile.append(img, head, node('span', facts, 'small muted'));
    return tile;
  }));
}

async function refresh() {
  try {
    if (!token) token = (await api('api/state')).token;
    render(await api('api/overview?mission=' + mission));
    msg('');
  } catch (error) {
    msg('No se pudo actualizar: ' + error.message);
  }
}

$('review-more').onclick = () => { reviewLimit += 12; render(lastOverview); };

// Fondo real de la misión (imágenes de la NASA descargadas con DESCARGAR_IMAGENES_NASA.bat).
const ART = {
  kepler: {file: 'img/kepler-field.jpg', credit: 'Fondo: campo de visión de Kepler. NASA/Ames/JPL-Caltech.'},
  tess: {file: 'img/tess-south.jpg', credit: 'Fondo: cielo austral de TESS. NASA/MIT/TESS y Ethan Kruse (USRA).'},
};
function loadArt() {
  const art = ART[mission];
  const probe = new Image();
  probe.onload = () => {
    document.querySelector('.hero-art').dataset.art = mission;
    $('art-credit').textContent = ' ' + art.credit;
  };
  probe.src = art.file;
}

loadMode().then(() => {
  loadArt();
  $('home-eyebrow').textContent = mission === 'tess' ? 'Resumen del observatorio en TESS' : 'Resumen del observatorio en Kepler';
  refresh();
});
setInterval(refresh, 20000);

'use strict';
/* Panel del voluntario de Umbra: datos de este PC, de la cuenta y de la red; estrellas y ajustes. */
(() => {
  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  if (params.get('t')) {
    sessionStorage.setItem('umbra-token', params.get('t'));
    history.replaceState(null, '', '/');  // El token no se queda a la vista en la barra de direcciones.
  }
  const token = sessionStorage.getItem('umbra-token') || '';

  const EN = {
    subtitle: 'your panel', pause: 'Pause', resume: 'Resume',
    pc_title: 'This PC', pc_stars: 'stars analysed', pc_hours: 'computing hours', pc_signals: 'signals found',
    account_title: 'Your account', acc_stars: 'stars across all your computers', acc_validated: 'validated by another computer',
    acc_rank: 'leaderboard position', net_title: 'The Umbra network', net_stars: 'stars analysed',
    net_volunteers: 'volunteers', net_online: 'computers online',
    stars_title: 'Your stars', stars_hint: 'The latest stars analysed by this PC. Click one to see its light curve.',
    th_star: 'Star', th_when: 'When', th_signals: 'Signals', th_period: 'Best period',
    no_stars: 'This PC has not finished a star yet. The first one usually takes a few minutes.',
    settings_title: 'Settings', set_workers: 'Stars at once', set_workers_hint: 'Each star uses one processor core.',
    set_limit: 'Maximum use of what your PC leaves free', set_limit_hint: 'If you use your PC, Umbra steps back within seconds.',
    set_autostart: 'Start Umbra when I sign in to Windows', set_theme: 'Theme',
    theme_dark: 'Dark', theme_light: 'Light', theme_system: 'Same as system', save: 'Save', close: 'Close',
    fig_curve: 'Full light curve', fig_folded: 'Best signal, folded on its period',
    img_missing: 'Could not get the plots for this star right now. Try again later.',
    img_loading: 'If the curve is no longer on this PC, it is downloaded from MAST and drawn (this may take a minute).',
    link_archive: 'NASA Exoplanet Archive page', link_mast: 'Original data at MAST',
    s_working: n => `Analysing · ${n} at once`, s_paused: 'Paused', s_waiting: 'Waiting for work', s_offline: 'No connection',
    saved: 'Saved.', saved_restart: 'Saved. Restarting the work with the new settings; stars in progress go back to the queue.',
    own: 'coordinator computer', rank: (a, b) => `${a} of ${b}`, batch: (m, a, b) => `Current search: ${m}, batch ${a} of ${b}.`,
    facts: r => `${r.signals} signal(s) · best period ${r.period ?? '—'} d · SNR ${r.snr ?? '—'} · ${r.seconds} s of computing`,
    view: 'View', none: '—',
    setup_title: 'Welcome to Umbra',
    setup_lede: 'Your computer is about to help search for planets in data from NASA’s Kepler and TESS telescopes. To start, paste the personal token you got when you signed up at codevs.live/umbra.',
    setup_token: 'Your personal token', setup_advanced: 'Advanced options', setup_server: 'Coordinator address',
    setup_go: 'Start', cancel: 'Cancel', setup_signup: 'No token? Sign up',
    change_token: 'Change token', quit: 'Quit Umbra completely',
    close_hint: 'If you close the window, Umbra keeps working in the background (icon next to the clock).',
    activity_title: 'Activity', quit_confirm: 'Umbra is closing. Open it again whenever you like.',
  };
  const ES = {
    quit_confirm: 'Umbra se está cerrando. Ábrelo de nuevo cuando quieras.',
    resume: 'Reanudar', s_working: n => `Analizando · ${n} a la vez`, s_paused: 'En pausa', s_waiting: 'Esperando trabajo',
    s_offline: 'Sin conexión', saved: 'Guardado.',
    saved_restart: 'Guardado. Se relanza el trabajo con los ajustes nuevos; las estrellas en curso vuelven a la cola.',
    own: 'equipo del coordinador', rank: (a, b) => `${a} de ${b}`, batch: (m, a, b) => `Búsqueda en curso: ${m}, lote ${a} de ${b}.`,
    facts: r => `${r.signals} señal(es) · mejor periodo ${r.period ?? '—'} d · SNR ${r.snr ?? '—'} · ${r.seconds} s de cálculo`,
    view: 'Ver', none: '—',
  };
  const original = {};
  document.querySelectorAll('[data-i18n]').forEach(el => { original[el.dataset.i18n] = el.textContent; });
  let lang = localStorage.getItem('umbra-lang') || ((navigator.language || 'es').toLowerCase().startsWith('es') ? 'es' : 'en');
  const t = key => (lang === 'en' ? EN[key] : (ES[key] ?? original[key])) ?? original[key] ?? key;
  const fmt = n => n == null ? '—' : new Intl.NumberFormat(lang === 'en' ? 'en-GB' : 'es-ES').format(n);
  let last = null;
  let settingsLoaded = false;

  async function api(path, data) {
    const response = await fetch(path, data ? {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Umbra-Token': token}, body: JSON.stringify(data),
    } : {headers: {'X-Umbra-Token': token}, cache: 'no-store'});
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || response.statusText);
    return body;
  }

  function applyTheme(theme) {
    const resolved = theme === 'sistema'
      ? (matchMedia('(prefers-color-scheme: light)').matches ? 'claro' : 'oscuro') : theme;
    document.documentElement.dataset.tema = resolved;
  }

  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-i18n]').forEach(el => { const v = t(el.dataset.i18n); if (typeof v === 'string') el.textContent = v; });
    $('lang').textContent = lang === 'en' ? 'ES' : 'EN';
    if (last) render(last);
  }

  function when(seconds) {
    return new Date(seconds * 1000).toLocaleString(lang === 'en' ? 'en-GB' : 'es-ES',
      {day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
  }

  let setupOpen = false;
  function showSetup(open, state) {
    setupOpen = open;
    $('setup').hidden = !open;
    $('dashboard').hidden = open;
    $('pause').hidden = open;
    $('status').hidden = open;
    if (open && state) {
      const a = state.ajustes;
      $('setup-workers').max = a.max_workers;
      $('setup-workers').value = state.estado.configurado ? a.workers : Math.max(1, Math.floor(a.max_workers / 2));
      $('setup-workers-value').textContent = $('setup-workers').value;
      $('setup-server').value = state.estado.servidor || 'https://codevs.live/umbra';
      $('setup-autostart').checked = state.estado.configurado ? a.autostart : true;
      $('setup-cancel').hidden = !state.estado.configurado;
      $('setup-token').focus();
    }
  }

  function render(state) {
    last = state;
    const s = state.estado, a = state.ajustes;
    if (!s.configurado && !setupOpen) showSetup(true, state);
    if (setupOpen) { applyTheme(a.tema); return; }
    const status = $('status');
    status.className = 'pill' + (s.pausado ? ' paused' : (s.trabajando ? ' on' : ''));
    status.textContent = s.pausado ? t('s_paused') : (!state.red ? t('s_offline') : (s.trabajando ? t('s_working')(a.workers) : t('s_waiting')));
    $('pause').textContent = s.pausado ? t('resume') : t('pause');

    $('pc-stars').textContent = fmt(state.pc.estrellas);
    $('pc-hours').textContent = fmt(state.pc.horas);
    $('pc-signals').textContent = fmt(state.pc.senales);

    const account = state.cuenta || {};
    $('alias').textContent = account.alias ? `· ${account.alias}` : '';
    if (account.propio) {
      $('acc-stars').textContent = t('none');
      $('acc-validated').textContent = t('own');
      $('acc-rank').textContent = t('none');
    } else {
      $('acc-stars').textContent = fmt(account.estrellas);
      $('acc-validated').textContent = fmt(account.validadas);
      $('acc-rank').textContent = account.puesto ? t('rank')(fmt(account.puesto), fmt(account.voluntarios)) : t('none');
    }

    const net = state.red || {};
    $('net-stars').textContent = fmt(net.estrellas);
    $('net-volunteers').textContent = fmt(net.voluntarios);
    $('net-online').textContent = fmt(net.equipos_conectados);
    $('net-batch').textContent = net.lote && net.lote.lotes
      ? t('batch')(net.lote.mision === 'tess' ? 'TESS' : 'Kepler', fmt(net.lote.lote), fmt(net.lote.lotes)) : '';

    const body = $('stars');
    body.replaceChildren();
    for (const r of state.pc.recientes) {
      const row = document.createElement('tr');
      const cells = [r.label, when(r.t), fmt(r.signals), r.period != null ? `${fmt(Math.round(r.period * 100) / 100)} d` : '—',
                     r.snr != null ? fmt(Math.round(r.snr * 10) / 10) : '—'];
      for (const value of cells) {
        const cell = document.createElement('td');
        cell.textContent = value;
        row.append(cell);
      }
      const action = document.createElement('td');
      const see = document.createElement('button');
      see.type = 'button';
      see.className = 'see';
      see.textContent = t('view');
      action.append(see);
      row.append(action);
      row.addEventListener('click', () => openStar(r));
      body.append(row);
    }
    $('no-stars').hidden = state.pc.recientes.length > 0;

    if (!settingsLoaded) {
      $('workers').max = a.max_workers;
      $('workers').value = a.workers;
      $('limit').value = a.limite;
      $('autostart').checked = a.autostart;
      $('theme').value = a.tema;
      showRanges();
      settingsLoaded = true;
    }
    applyTheme($('theme').value);
    $('folder').textContent = s.carpeta;
  }

  function showRanges() {
    $('workers-value').textContent = $('workers').value;
    $('limit-value').textContent = `${$('limit').value} %`;
  }

  function openStar(record) {
    const id = `${record.mission}_${record.kic}`;
    const query = `?t=${encodeURIComponent(token)}`;
    $('modal-title').textContent = record.label;
    $('modal-facts').textContent = `${when(record.t)} · ${t('facts')(record)}`;
    $('img-missing').hidden = true;
    $('img-loading').hidden = false;
    let failed = 0;
    for (const [img, name] of [['img-curve', 'lightcurve'], ['img-folded', 'candidate_01_folded']]) {
      const element = $(img);
      element.closest('figure').hidden = false;
      element.onerror = () => { element.closest('figure').hidden = true; if (++failed === 2) { $('img-missing').hidden = false; $('img-loading').hidden = true; } };
      element.onload = () => { $('img-loading').hidden = true; };
      element.alt = record.label;
      element.src = `api/curva/${id}/${name}.png${query}`;
    }
    const name = record.mission === 'kepler' ? `KIC ${record.kic}` : `TIC ${record.kic}`;
    $('link-archive').href = `https://exoplanetarchive.ipac.caltech.edu/overview/${encodeURIComponent(name)}`;
    $('link-mast').href = `https://mast.stsci.edu/portal/Mashup/Clients/Mast/Portal.html?searchQuery=${encodeURIComponent(name)}`;
    $('modal').hidden = false;
    $('close').focus();
  }

  $('setup-workers').addEventListener('input', () => { $('setup-workers-value').textContent = $('setup-workers').value; });
  $('setup-form').addEventListener('submit', async event => {
    event.preventDefault();
    $('setup-error').hidden = true;
    $('setup-go').disabled = true;
    try {
      await api('api/configurar', {
        token: $('setup-token').value.trim(), server: $('setup-server').value.trim(),
        workers: Number($('setup-workers').value), autostart: $('setup-autostart').checked,
      });
      $('setup-token').value = '';
      settingsLoaded = false;
      showSetup(false);
      await refresh();
    } catch (error) {
      $('setup-error').textContent = error.message;
      $('setup-error').hidden = false;
    } finally { $('setup-go').disabled = false; }
  });
  $('setup-cancel').addEventListener('click', () => { showSetup(false); refresh(); });
  $('change-token').addEventListener('click', () => { if (last) showSetup(true, last); });
  $('quit').addEventListener('click', async () => {
    $('quit').disabled = true;
    $('notice').textContent = t('quit_confirm');
    $('notice').hidden = false;
    try { await api('api/salir', {}); } catch (_) { /* La ventana se cierra. */ }
  });

  async function refreshLog() {
    if (setupOpen) return;
    try {
      const data = await api('api/registro');
      const box = $('log');
      const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
      box.textContent = data.lineas.join(String.fromCharCode(10));
      if (atBottom) box.scrollTop = box.scrollHeight;
    } catch (_) { /* Se reintenta. */ }
  }

  $('close').addEventListener('click', () => { $('modal').hidden = true; });
  $('modal').addEventListener('click', event => { if (event.target === $('modal')) $('modal').hidden = true; });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') $('modal').hidden = true; });

  $('workers').addEventListener('input', showRanges);
  $('limit').addEventListener('input', showRanges);
  $('theme').addEventListener('change', () => applyTheme($('theme').value));

  $('settings').addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const result = await api('api/ajustes', {
        workers: Number($('workers').value), limite: Number($('limit').value),
        autostart: $('autostart').checked, tema: $('theme').value,
      });
      $('saved').textContent = result.reinicio ? t('saved_restart') : t('saved');
      refresh();
    } catch (error) { $('saved').textContent = error.message; }
  });

  $('pause').addEventListener('click', async () => {
    $('pause').disabled = true;
    try { await api('api/pausa', {pausado: !(last && last.estado.pausado)}); await refresh(); }
    catch (error) { $('notice').textContent = error.message; $('notice').hidden = false; }
    finally { $('pause').disabled = false; }
  });

  $('lang').addEventListener('click', () => {
    lang = lang === 'en' ? 'es' : 'en';
    localStorage.setItem('umbra-lang', lang);
    applyLang();
  });

  async function refresh() {
    try {
      render(await api('api/estado'));
      $('notice').hidden = true;
    } catch (error) {
      $('notice').textContent = error.message;
      $('notice').hidden = false;
    }
  }

  applyLang();
  refresh();
  refreshLog();
  setInterval(refresh, 15000);
  setInterval(refreshLog, 5000);
})();

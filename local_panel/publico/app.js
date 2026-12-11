'use strict';
/* Página pública de Umbra: idioma, cifras en directo y alta de voluntarios. Sin dependencias. */
(() => {
  const EN = {
    nav_roman: 'Roman',
    roman_eyebrow: 'New mission · NASA’s Nancy Grace Roman Space Telescope',
    roman_caption: 'The Roman observatory at Kennedy Space Center before being enclosed in the Falcon Heavy fairing (21 August 2026). Photo: NASA/Sydney Rohde.',
    roman_soon: 'Coming soon',
    roman_lede: 'Roman launched on 30 August 2026 and will observe the centre of the Milky Way in infrared with a field of view about a hundred times larger than Hubble’s. It is expected to find tens of thousands of transiting planets. Umbra will be ready to analyse them when the first data are released.',
    roman_count: 'Countdown to the first data · 1 February 2027',
    cd_days: 'days', cd_hours: 'hours', cd_minutes: 'minutes', cd_seconds: 'seconds',
    roman_back: 'Back to Kepler', roman_join: 'Join now and be ready',
    nav_how: 'How it works', nav_results: 'Results', nav_join: 'Join', nav_faq: 'FAQ',
    eyebrow: 'Volunteer computing for planetary research',
    title: 'Hunt for planets with your computer',
    lede: 'When a planet crosses in front of its star, the light dips very slightly, sometimes by less than one part in ten thousand. Umbra searches for that signature in the public data from NASA’s Kepler and TESS space telescopes. Every computer that joins analyses stars while you are not using it.',
    cta_join: 'Join the network', cta_how: 'How it works',
    art: 'A transit: the light curve dips while the planet covers part of the star.',
    k_stars: 'stars analysed', k_volunteers: 'volunteers', k_online: 'computers online now', k_running: 'stars being analysed now',
    how_title: 'How it works',
    how1_t: 'Open data',
    how1: 'Kepler watched about 200,000 stars for four years, TESS is still sweeping the sky, and NASA’s Nancy Grace Roman Space Telescope will join soon. Their light curves are public in NASA’s MAST archive, but analysing them all in depth takes a lot of computing.',
    how2_t: 'Your computer analyses',
    how2: 'The program asks for a star, downloads its light curve, cleans it and searches for periodic dips. It then measures each signal and scores it with machine-learning models trained on known planets. Each process handles one star.',
    how3_t: 'The network double-checks',
    how3: 'The coordinator gathers the results. Every promising signal, plus one in ten at random, is repeated on another computer to confirm the result is reliable. The best candidates then go through statistical tests.',
    honest: 'A signal is not a planet. Most turn out to be noise from the star itself or instrument effects, which is why every candidate is tested before it is taken seriously. Every star ruled out rigorously is a useful result too.',
    join_title: 'Join the network',
    join_lede: 'All you need is a 64-bit Windows 10 or 11 PC, an internet connection and about 2 GB of free space. Pick an alias: it is what the leaderboard will show.',
    alias: 'Public alias', signup: 'Sign me up',
    alias_hint: '3 to 32 characters: letters, digits, spaces, dots or hyphens. You do not need to use your real name.',
    welcome: 'Welcome,', token_intro: 'This is your personal token. Keep it safe: it is only shown now.',
    copy: 'Copy', copied: 'Copied',
    i1: 'Download the program (about 190 MB).', download: 'Download Umbra.exe',
    download_off: 'The download will be available shortly.',
    i2: 'Open it. The first time, Windows will warn about an “unknown publisher”: click “More info” and then “Run anyway”.',
    i3: 'Paste your token and choose how many stars to analyse at once. Each one uses one processor core.',
    i4: 'Done. You can close it whenever you like; if you ask, it starts automatically when you turn on your PC.',
    ranking: 'Top contributors',
    faq_title: 'Frequently asked questions',
    q1: 'Will it slow down my computer?',
    a1: 'It runs at low priority and, by default, uses at most half of what your PC leaves free. If you start gaming or working, the limit drops within seconds. It also checks free memory before starting each star.',
    q2: 'Is it safe?',
    a2: 'The program only works inside its own folder (%LOCALAPPDATA%\\Umbra) and only downloads public astronomical data. It updates itself, but only with versions signed by the Umbra coordinator. An update without that signature is rejected, even if someone took over the server.',
    q3: 'What data do you keep about me?',
    a3: 'Your alias, which is public; the IP address you signed up from, only to prevent abuse; and how many stars you have analysed. Your computer’s name is never shown publicly. No email or account needed.',
    q4: 'Why are some stars analysed twice?',
    a4: 'So nobody can sneak in false results, by mistake or on purpose. If two computers disagree, one of the coordinator’s own machines decides, and anyone who repeatedly gets it wrong is removed from the network.',
    q5: 'How do I stop or uninstall it?',
    a5: 'Close the window to stop it; the star in progress goes back to the queue. To uninstall, run “Umbra.exe --reconfigurar”, answer “no” to automatic start, then delete the program and the %LOCALAPPDATA%\\Umbra folder.',
    q6: 'What about Linux or macOS?',
    a6: 'For now the ready-to-use program is Windows only.',
    q7: 'I lost my token',
    a7: 'Sign up again with a different alias and use “Umbra.exe --reconfigurar” to change it.',
    credits: 'Data: NASA’s Kepler and TESS missions, via the MAST archive (STScI).',
    coordinator: 'Coordinator access',
    results_title: 'Results',
    results_lede: 'Every signal the network finds ends up in one of these categories. Those that reach “review” are examined by hand with extra tests, and we publish the verdict here.',
    c_priority: 'priority', c_priority_d: 'pass every filter: in-depth follow-up',
    c_review: 'under review', c_review_d: 'moderate signals we check by hand',
    c_weak: 'weak', c_weak_d: 'do not stand out enough from the noise',
    c_discard: 'automatically discarded', c_discard_d: 'noise, instrument effects or false alarms',
    nav_method: 'Method', nav_roadmap: 'Roadmap',
    auto_title: 'Automatic classification',
    auto_note: 'These categories are assigned automatically by the software. They are not a scientific verdict: only the signals in the list below have been reviewed by hand.',
    reviewed_lede: 'Signals that reached “review” and that we examined one by one with additional tests. These are the only ones with a manual scientific verdict.',
    m_title: 'Method',
    m_lede: 'The analysis is reproducible: the same star, with the same code and models, gives the same result on any computer in the network, within the numerical tolerances given in step 6. These are the steps and their parameters.',
    l_title: 'Known limitations',
    l1: 'Transits longer than about 24 hours: the 3-day filter that removes the star’s variability would also weaken them. This mainly affects very long-period planets around large stars.',
    l2: 'Periods longer than 300 days, or with fewer than 2 transits in the data, are outside this campaign.',
    l3: 'The sensitivity measured in the validation campaign (65.7%) applies to Kepler and to planets with at least 2 transits; it will have to be measured again for other missions.',
    del_sure: 'I understand this cannot be undone', del_go: 'Delete my account',
    del_done: 'Account deleted. Thank you for your help.', online_split: (v, o) => `${v} from volunteers · ${o} from the project`,
    m1_t: 'Data', m1: 'Kepler long-cadence (30 min) PDCSAP light curves, quarters Q0–Q17, downloaded from NASA’s MAST archive. Points flagged as bad by the mission are discarded.',
    m2_t: 'Cleaning', m2: 'The star’s slow variability is removed with a 3-day biweight filter that protects possible transits, and outliers are clipped at 7σ.',
    m3_t: 'Search', m3: 'Box Least Squares (BLS) over periods from 0.5 to 300 days. The duration grid starts at 1.2–10.8 hours and widens automatically if the best signal hits the edge, up to the physical maximum for that period (2.5 times the duration of a central transit across a Sun-like star) and never above 24 hours. Up to 5 signals per star, with SNR ≥ 7.1 and at least 2 transits.',
    m4_t: 'Automatic tests', m4: 'Odd versus even transits, secondary eclipse, depth consistency, comparison with the noise of the inverted light curve and, for long periods, a false-alarm probability computed by shuffling the star’s own data.',
    m5_t: 'Classification', m5: 'A random forest trained on the Kepler candidate catalogue (KOI DR25) and a transit-shape neural network score every signal. A deliberately conservative triage decides whether it is priority, review, weak or discardable.',
    m6_t: 'Cross-validation', m6: 'Every promising signal, plus 10% of results at random, is repeated on another computer. Two results agree if the period differs by less than 0.2%, the depth by less than 10% (or 5 ppm) and the SNR by less than 10%: the rounding margin between different processors and systems. If they disagree, a coordinator machine decides.',
    m7_t: 'Manual review', m7: 'Signals that reach “review” are studied by hand: false-alarm probability with 100 realisations, transits one by one, centroid shift and transit shape.',
    r_title: 'Roadmap',
    r1_p: 'Phase 1 · now', r1_t: 'Technology demonstration', r1: 'Reach 10,000 analysed stars, stabilise the network, show that results are reproducible and measure sensitivity with a control campaign on known planets.',
    r2_p: 'Phase 2', r2_t: 'Scientific community', r2: 'Goal: 100 volunteers. Publish method, code, statistics and open results.',
    r3_p: 'Phase 3', r3_t: 'Scientific validation', r3: 'Goal: 100,000 stars. University collaboration, injection-recovery tests with synthetic transits and a first scientific paper.',
    r4_p: 'Phase 4', r4_t: 'International consolidation', r4: 'Goal: 1,000 volunteers. Institutional funding, sponsors and new campaigns: TESS and the Nancy Grace Roman telescope.',
    phase1: (a, b) => `${a} of ${b} stars`,
    t_title: 'Transparency', t_lede: 'What is already in place and what is coming, plainly.',
    st_done: 'Done', st_next: 'Planned',
    t1: 'Cryptographically signed updates', t1d: 'The program rejects any code or model without the coordinator’s signature.',
    t2: 'Cross-validation of results', t2d: 'Promising signals and a random 10% are repeated on another computer.',
    t3: 'Public results and reviews', t3d: 'Automatic classification and manual review verdicts, on this page.',
    t4: 'Published method', t4d: 'Steps and parameters of the analysis, above.',
    t5: 'Privacy policy', t5d: 'What data we keep and why, below.',
    t6: 'Program source code on GitHub', t6d: 'So anyone can check what runs on their computer, including the Umbra program. Source visible for review; proprietary license.',
    t7: 'Signed Windows executable', t7d: 'No “unknown publisher” warning when installing.',
    t8: 'Donated CPU hours and historical statistics', t9: 'Interactive light curves on the website',
    t10: 'Public download of the results catalogue',
    t11: 'Recovery of known exoplanets', t11d: 'Validation campaign on 987 stars: confirmed planets, known false positives and stars without transits. Results above.',
    nav_validation: 'Validation',
    v_eyebrow: 'Umbra v1.0 · validation campaign · December 2026', v_title: 'Scientific validation',
    v_lede: 'To measure how many real planets Umbra detects and how many false signals it lets through, we analysed 987 Kepler stars whose answer is already known: confirmed planets, catalogued false positives and stars without transits. None of them was used to train the classification models.',
    v_k1: 'confirmed planets recovered', v_k1d: '497 of 757 · 95% interval: 62–69%',
    v_k2: 'known false positives rejected', v_k2d: '184 of 205 · 95% interval: 85–93%',
    v_k3: 'control stars with a false alarm', v_k3d: '381 signals, none became a candidate · fewer than 15 per 1,000 stars (95%)',
    v_k4: 'processing failures', v_k4d: '987 of 987 stars analysed by the network',
    v_f_title: 'Where planets are lost', v_f1: 'Found by the search (BLS)', v_f2: 'Passes the automatic tests', v_f3: 'The AI sees it as planetary', v_f4: 'Becomes a candidate',
    v_f_note: 'Known false positives at the same stages: 83%, 25%, 11% and 10%. The automatic tests and the AI are what tell them apart.',
    v_p_title: 'By orbital period', v_p1: 'Under 1 day', v_p2: '1–3 days', v_p3: '3–10 days', v_p4: '10–30 days', v_p5: '30–100 days', v_p6: '100–300 days',
    v_r_title: 'By planet size', v_r1: 'Under 1.25 Earths', v_r2: '1.25–2 Earths', v_r3: '2–4 Earths', v_r4: '4–6 Earths', v_r5: '6–15 Earths',
    v_s_title: 'By star type', v_s1: 'Red dwarfs (M)', v_s2: 'Orange dwarfs (K)', v_s3: 'Sun-like (G)', v_s4: 'Hotter (F)', v_s5: 'Subgiants and giants',
    v_ci: 'Next to each percentage: planets recovered out of those evaluated, and the 95% confidence interval (Wilson).',
    v_next_title: 'What we will improve (Umbra v2)',
    v_n1: 'Periods under one day: the search finds them (8 of 12), but a test designed for longer periods discards them. We will build a dedicated search.',
    v_n2: 'Two automatic tests (transit coverage and negative transits) discard real planets more often than necessary. We will tune them and measure the effect on false alarms.',
    v_n3: 'Multi-planet systems and red dwarfs: the search misses more planets there than elsewhere.',
    v_n4: 'Each improvement will be evaluated separately against this reference and then on a new set of stars.',
    v_note: 'These results are not discoveries: they are already known planets and false signals, used to measure the system. The share of correct answers depends on the mix of the sample and is not the probability that a new candidate is a planet. The results are frozen as the Umbra v1.0 reference together with a fingerprint of the code used; the full data are available to researchers on request.',
    t12: 'Volunteer certificates and donations',
    c_title: 'For scientists and collaborators',
    c_lede: 'We are looking for research groups, universities and astronomers who want to help validate candidates, propose new campaigns or use the network’s computing power.',
    c1: 'Access to the full results and the intermediate data for every star.',
    c2: 'Joint review of signals and co-authorship of any resulting papers.',
    c3: 'Custom campaigns on star lists or new data (TESS, Roman).',
    c_cta: 'Write to us on X: @UmbraPlanets',
    p_title: 'Privacy',
    p1_t: 'What we keep', p1: 'Your alias (public), the IP address you signed up from (only to limit abuse), a cryptographic fingerprint (SHA-256) of your token, never the token itself, the stars your computer has analysed and their results. The program also sends your computer’s name to the coordinator; it is never shown publicly.',
    p2_t: 'What we do not do', p2: 'We do not ask for email, real name or payment details. The program only works inside its own folder and only downloads public astronomical data. We do not sell or share data with third parties.',
    p3_t: 'Your rights', p3: 'You can stop taking part at any time by uninstalling the program. To delete your account (alias, sign-up IP and history) paste your token here: that is how we know the account is yours. The scientific results your computer calculated are kept, without your alias.',
    reviewed_title: 'Manual scientific review', reviewed_note: 'The technical notes for each review are in Spanish.',
    verdict: 'False alarm', summary: (s, n) => `${s} signals found in ${n} stars.`,
    follow: 'Follow us on X: @UmbraPlanets',
    batch: (m, a, b) => `Current search: ${m}, batch ${a} of ${b}.`,
    err_network: 'Could not reach Umbra. Try again in a moment.',
  };
  const ES_EXTRA = {
    copied: 'Copiado',
    batch: (m, a, b) => `Búsqueda en curso: ${m}, lote ${a} de ${b}.`,
    err_network: 'No se pudo contactar con Umbra. Inténtalo de nuevo en un momento.',
    phase1: (a, b) => `${a} de ${b} estrellas`,
    del_done: 'Cuenta borrada. Gracias por tu ayuda.', online_split: (v, o) => `${v} de voluntarios · ${o} del proyecto`,
    verdict: 'Falsa alarma', summary: (s, n) => `${s} señales encontradas en ${n} estrellas.`,
  };
  const $ = id => document.getElementById(id);
  document.querySelectorAll('.bars i[data-v]').forEach(i => { i.style.width = `${i.dataset.v}%`; });
  const original = {};
  document.querySelectorAll('[data-i18n]').forEach(el => { original[el.dataset.i18n] = el.textContent; });
  let lang = localStorage.getItem('umbra-lang') || ((navigator.language || 'es').toLowerCase().startsWith('es') ? 'es' : 'en');
  let lastStats = null;

  const t = key => (lang === 'en' ? EN[key] : (ES_EXTRA[key] ?? original[key])) ?? original[key] ?? key;

  function applyLang() {
    document.documentElement.lang = lang;
    document.querySelectorAll('[data-i18n]').forEach(el => { const v = t(el.dataset.i18n); if (typeof v === 'string') el.textContent = v; });
    document.title = lang === 'en' ? 'Umbra · Hunt for planets with your computer' : 'Umbra · Busca planetas con tu ordenador';
    $('lang').textContent = lang === 'en' ? 'ES' : 'EN';
    if (lastStats) render(lastStats);
    if (lastResults) renderResults(lastResults);
  }
  $('lang').addEventListener('click', () => {
    lang = lang === 'en' ? 'es' : 'en';
    localStorage.setItem('umbra-lang', lang);
    applyLang();
  });

  const number = n => new Intl.NumberFormat(lang === 'en' ? 'en-GB' : 'es-ES').format(n);

  function render(stats) {
    lastStats = stats;
    $('s-stars').textContent = number(stats.estrellas);
    $('s-volunteers').textContent = number(stats.voluntarios);
    $('s-online').textContent = number(stats.equipos_conectados);
    const volunteers = stats.equipos_voluntarios || 0;
    $('s-online-split').textContent = t('online_split')(number(volunteers), number(stats.equipos_conectados - volunteers));
    $('s-running').textContent = number(stats.en_curso);
    const batch = stats.lote;
    $('s-batch').textContent = batch && batch.lotes
      ? t('batch')(batch.mision === 'tess' ? 'TESS' : 'Kepler', number(batch.lote), number(batch.lotes)) : '';
    const goal = 10000;
    $('phase1-bar').style.width = `${Math.min(100, 100 * stats.estrellas / goal)}%`;
    $('phase1-text').textContent = t('phase1')(number(stats.estrellas), number(goal));
    $('download').hidden = !stats.descarga;
    $('download-off').hidden = !!stats.descarga;
    const list = $('ranking');
    list.replaceChildren();
    for (const person of stats.ranking || []) {
      const item = document.createElement('li');
      const name = document.createElement('span');
      name.textContent = person.alias;
      const count = document.createElement('strong');
      count.textContent = number(person.estrellas);
      item.append(name, count);
      list.append(item);
    }
    $('ranking-section').dataset.hiddenByData = (stats.ranking || []).length ? '0' : '1';
    $('ranking-section').hidden = location.hash === '#roman' || !(stats.ranking || []).length;
  }

  let lastResults = null;
  function renderResults(found) {
    lastResults = found;
    const kepler = found && found.kepler;
    if (!kepler) return;
    const labels = kepler.clasificacion || {};
    $('r-prioritario').textContent = number(labels.prioritario || 0);
    $('r-revisar').textContent = number(labels.revisar || 0);
    $('r-debil').textContent = number((labels['débil'] || 0) + (labels.debil || 0));
    $('r-descartable').textContent = number(labels.descartable || 0);
    $('r-summary').textContent = t('summary')(number(kepler.senales), number(lastStats ? lastStats.estrellas : kepler.estrellas));
    const list = $('reviewed');
    list.replaceChildren();
    for (const item of kepler.revisadas || []) {
      const row = document.createElement('li');
      const head = document.createElement('div');
      const star = document.createElement('strong');
      star.textContent = item.estrella;
      const period = document.createElement('span');
      period.className = 'muted';
      period.textContent = ` · ${item.periodo.toLocaleString(lang === 'en' ? 'en-GB' : 'es-ES')} d`;
      const verdict = document.createElement('span');
      verdict.className = 'verdict';
      verdict.textContent = t('verdict');
      head.append(star, period, verdict);
      const why = document.createElement('p');
      why.textContent = item.motivo;
      row.append(head, why);
      list.append(row);
    }
    $('resultados').dataset.hiddenByData = '0';
    $('resultados').hidden = location.hash === '#roman';
  }

  async function refreshResults() {
    try {
      const response = await fetch('cluster/v1/resultados', {cache: 'no-store'});
      if (response.ok) renderResults(await response.json());
    } catch (_) { /* Se reintenta más tarde. */ }
  }

  async function refresh() {
    try {
      const response = await fetch('cluster/v1/publico', {cache: 'no-store'});
      if (response.ok) render(await response.json());
    } catch (_) { /* Sin conexión: se reintenta en el siguiente ciclo. */ }
  }

  $('signup').addEventListener('submit', async event => {
    event.preventDefault();
    const error = $('signup-error');
    error.hidden = true;
    const button = $('signup-button');
    button.disabled = true;
    try {
      const response = await fetch('cluster/v1/registro', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({alias: $('alias').value.trim()}),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || t('err_network'));
      $('welcome-alias').textContent = data.alias;
      $('token').textContent = data.token;
      $('welcome').hidden = false;
      $('signup').hidden = true;
      refresh();
    } catch (problem) {
      error.textContent = problem instanceof TypeError ? t('err_network') : problem.message;
      error.hidden = false;
    } finally {
      button.disabled = false;
    }
  });

  $('delete-form').addEventListener('submit', async event => {
    event.preventDefault();
    const message = $('delete-msg');
    const token = $('delete-token').value.trim();
    if (!token || !$('delete-sure').checked) return;
    try {
      const response = await fetch('cluster/v1/baja', {
        method: 'POST', headers: {'Content-Type': 'application/json', 'Authorization': `Bearer ${token}`}, body: '{}',
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || t('err_network'));
      message.textContent = t('del_done');
      $('delete-token').value = '';
      refresh();
    } catch (problem) {
      message.textContent = problem instanceof TypeError ? t('err_network') : problem.message;
    }
  });

  $('copy').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText($('token').textContent);
      $('copy').textContent = t('copied');
    } catch (_) {
      const range = document.createRange();
      range.selectNodeContents($('token'));
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    }
  });

  // Pestaña Roman: vista propia con cuenta atrás (el resto de la página se oculta mientras tanto).
  const ROMAN_DATA = Date.parse('2027-02-01T00:00:00+01:00');
  const pad = n => String(n).padStart(2, '0');
  function tick() {
    const left = Math.max(0, ROMAN_DATA - Date.now());
    const s = Math.floor(left / 1000);
    $('cd-days').textContent = number(Math.floor(s / 86400));
    $('cd-hours').textContent = pad(Math.floor(s / 3600) % 24);
    $('cd-minutes').textContent = pad(Math.floor(s / 60) % 60);
    $('cd-seconds').textContent = pad(s % 60);
  }
  let ticking = null;
  function route() {
    const roman = location.hash === '#roman';
    document.querySelectorAll('main > *').forEach(el => { el.hidden = roman ? el.id !== 'roman-view' : (el.id === 'roman-view' || el.dataset.hiddenByData === '1'); });
    $('tab-roman').classList.toggle('active', roman);
    if (roman) {
      window.scrollTo(0, 0);
      tick();
      ticking = ticking || setInterval(tick, 1000);
    } else {
      clearInterval(ticking);
      ticking = null;
      const target = location.hash && document.getElementById(location.hash.slice(1));
      if (target) target.scrollIntoView();
    }
  }
  // Secciones que se muestran sólo cuando hay datos (resultados, clasificación): las recuerda la vista.
  for (const id of ['resultados', 'ranking-section']) $(id).dataset.hiddenByData = $(id).hidden ? '1' : '0';
  window.addEventListener('hashchange', route);

  applyLang();
  route();
  refresh();
  refreshResults();
  setInterval(refresh, 30000);
  setInterval(refreshResults, 300000);
})();

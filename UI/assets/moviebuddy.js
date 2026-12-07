(() => {
  'use strict';

  const find = (id) => document.getElementById(id);
  const form = find('movie-search-form');
  const input = find('movie-query-input');
  const userQuery = find('conversation-user-query');
  const answer = find('conversation-ai-reply');
  const source = find('conversation-source');
  const filtersRow = find('applied-filters-row');
  const filtersLabel = filtersRow.firstElementChild;
  const chipTemplate = filtersRow.querySelector('[data-component-id="chip-input"]').cloneNode(true);
  const panels = Object.fromEntries(
    ['results', 'loading', 'empty', 'missing-streaming', 'error', 'refusal'].map((state) => [state, find(`state-${state}`)]),
  );
  const tabs = [...document.querySelectorAll('.state-tab')];
  const resultsTab = tabs.find((tab) => tab.dataset.stateTrigger === 'results');
  const cardTemplate = panels.results.querySelector('[data-movie-card-template]').cloneNode(true);
  cardTemplate.removeAttribute('data-movie-card-template');
  const suggestions = find('relaxation-suggestions');
  const emptyTitle = find('empty-title');
  const refusalMessage = find('refusal-message');
  const historyPanel = find('conversation-history');
  const historyContent = find('conversation-history-turns');
  const turns = [];
  const preview = {
    query: userQuery.textContent,
    answer: answer.textContent,
    source: source.textContent,
    cards: [...panels.results.children].map((card) => card.cloneNode(true)),
    filters: [...filtersRow.children].slice(1).map((chip) => chip.cloneNode(true)),
    empty: emptyTitle.textContent,
    refusal: refusalMessage.textContent,
  };
  let activeRequest = null;
  let lastQuery = '';

  function watchIllustrations(root) {
    for (const image of root.querySelectorAll('img[src^="https://lh3.googleusercontent.com/"]')) {
      const hideBrokenImage = () => image.classList.add('invisible');
      if (image.complete && image.naturalWidth === 0) hideBrokenImage();
      else image.addEventListener('error', hideBrokenImage, { once: true });
    }
  }

  watchIllustrations(document);

  function setInterfaceState(state) {
    for (const [name, panel] of Object.entries(panels)) {
      panel.classList.toggle('hidden', name !== state);
    }
    for (const tab of tabs) {
      const selected = tab.dataset.stateTrigger === state;
      tab.setAttribute('aria-selected', String(selected));
      for (const style of ['bg-primary', 'text-on-primary']) tab.classList.toggle(style, selected);
      for (const style of ['bg-surface-container', 'text-on-surface-variant', 'border', 'border-outline-variant']) {
        tab.classList.toggle(style, !selected);
      }
    }
    find('results-stage').setAttribute('aria-busy', String(state === 'loading'));
  }

  function text(value, fallback = 'Unknown') {
    return value === null || value === undefined || value === '' ? fallback : String(value);
  }

  function duration(film) {
    if (film.type === 'Series') {
      const parts = [];
      if (Number.isFinite(film.seasons)) parts.push(`${film.seasons} ${film.seasons === 1 ? 'season' : 'seasons'}`);
      if (Number.isFinite(film.episodes)) parts.push(`${film.episodes} ${film.episodes === 1 ? 'episode' : 'episodes'}`);
      return parts.join(' · ') || 'Not available';
    }
    if (!Number.isFinite(film.runtime_min)) return text(film.runtime_min, 'Not available');
    const hours = Math.floor(film.runtime_min / 60);
    const minutes = film.runtime_min % 60;
    return hours ? `${hours}h${minutes ? ` ${minutes}m` : ''}` : `${minutes}m`;
  }

  function catalogUrl(value, hosts) {
    try {
      const url = new URL(value);
      return url.protocol === 'https:' && !url.username && !url.password && !url.port && hosts.includes(url.hostname)
        ? url.href : null;
    } catch {
      return null;
    }
  }

  function checkedDate(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return text(value);
    const date = new Date(`${value}T00:00:00Z`);
    if (!Number.isFinite(date.getTime())) return 'Unknown';
    return new Intl.DateTimeFormat('en-GB', {
      day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC',
    }).format(date);
  }

  function movieCard({ film, reason }) {
    const card = cardTemplate.cloneNode(true);
    const get = (field) => card.querySelector(`[data-movie-field="${field}"]`);
    const poster = get('poster');
    const fallback = get('poster-fallback');
    const posterUrl = catalogUrl(film.poster_url, ['image.tmdb.org']);
    const showPosterFallback = () => {
      poster.removeAttribute('src');
      poster.classList.add('hidden');
      fallback.classList.remove('hidden');
    };
    if (posterUrl) {
      poster.addEventListener('error', showPosterFallback, { once: true });
      poster.loading = 'lazy';
      poster.alt = `Poster for ${text(film.title)}`;
      poster.src = posterUrl;
    } else {
      showPosterFallback();
    }

    card.dataset.titleId = text(film.title_id);
    get('badge').textContent = 'Catalog';
    get('type').textContent = text(film.type);
    get('title').textContent = text(film.title);
    get('metadata').textContent = [text(film.release_year), text(film.language), duration(film)].join(' • ');
    get('rating').textContent = Number.isFinite(film.rating) ? film.rating.toFixed(1) : text(film.rating);
    get('hook').textContent = text(film.hook, 'Not available');
    get('reason').textContent = text(reason, 'Not available');
    const platforms = get('platforms');
    platforms.classList.remove('whitespace-nowrap');
    platforms.classList.add('break-words', 'min-w-0');
    platforms.parentElement.classList.add('flex-wrap');
    platforms.parentElement.parentElement.classList.add('flex-wrap');
    platforms.textContent = Array.isArray(film.streaming_in) && film.streaming_in.length
      ? film.streaming_in.join(', ') : text(film.streaming_in, 'Not available');
    const access = get('access');
    access.classList.remove('whitespace-nowrap');
    if (film.free_to_watch === true) {
      access.textContent = 'Free';
    } else {
      access.classList.remove('bg-success/15', 'text-success');
      access.classList.add('bg-surface-container-high', 'text-on-surface-variant');
      access.textContent = text(film.access_type, 'Not available').replace(/ \(see TMDB watch page\)$/i, '');
    }
    get('checked').textContent = `Checked: ${checkedDate(film.data_as_of)}`;
    const reference = get('tmdb');
    const tmdbUrl = catalogUrl(film.tmdb_url, ['www.themoviedb.org', 'themoviedb.org']);
    if (tmdbUrl) {
      reference.href = tmdbUrl;
    } else {
      reference.removeAttribute('href');
      reference.classList.add('hidden');
      get('tmdb-fallback').classList.remove('hidden');
    }
    return card;
  }

  function displayFilters(filters) {
    const chips = filters.map((label) => {
      const chip = chipTemplate.cloneNode(true);
      chip.firstElementChild.textContent = label;
      return chip;
    });
    filtersRow.replaceChildren(filtersLabel, ...chips);
    filtersRow.classList.toggle('hidden', chips.length === 0);
  }

  function displayHistory(earlier) {
    historyPanel.classList.toggle('hidden', earlier.length === 0);
    historyContent.replaceChildren(...earlier.map((turn) => {
      const item = document.createElement('div');
      for (const [label, content] of [['User', turn.query], ['Movie Buddy', turn.message]]) {
        const line = document.createElement('p');
        const name = document.createElement('span');
        name.className = 'font-label text-on-surface mr-1';
        name.textContent = `${label}:`;
        line.append(name, document.createTextNode(content));
        item.append(line);
      }
      return item;
    }));
  }

  function displayResponse(payload) {
    const { query, message, state } = payload;
    userQuery.textContent = `"${query}"`;
    answer.textContent = message;
    source.textContent = 'Catalog response';
    displayFilters(payload.filters || []);
    const cards = (payload.recommendations || []).map(movieCard);
    panels.results.replaceChildren(...cards);
    resultsTab.textContent = `Results (${cards.length})`;
    if (state === 'empty') emptyTitle.textContent = message;
    if (state === 'refusal') refusalMessage.textContent = message;
    suggestions.replaceChildren(...(payload.relaxation_suggestions || []).map((suggestion) => {
      const item = document.createElement('li');
      item.textContent = suggestion;
      return item;
    }));
    suggestions.classList.toggle('hidden', suggestions.children.length === 0);

    const turn = { query, message };
    if (turns.at(-1)?.query === query) turns[turns.length - 1] = turn;
    else turns.push(turn);
    displayHistory(turns.slice(-11, -1));
    setInterfaceState(state);
  }

  async function submitQuery(value) {
    const query = value.trim();
    if (!query) {
      input.focus();
      return;
    }
    activeRequest?.abort();
    const request = new AbortController();
    activeRequest = request;
    lastQuery = query;
    input.value = query;
    userQuery.textContent = `"${query}"`;
    answer.textContent = 'Searching the Movie Buddy catalog…';
    source.textContent = 'Catalog search';
    displayFilters([]);
    displayHistory(turns.at(-1)?.query === query ? turns.slice(-11, -1) : turns.slice(-10));
    tabs.forEach((tab) => { tab.disabled = true; });
    setInterfaceState('loading');
    find('discover').scrollIntoView({ block: 'start' });
    try {
      const response = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query }),
        signal: request.signal,
      });
      const payload = await response.json();
      if (activeRequest !== request) return;
      if (!response.ok && payload.state !== 'error') throw new Error('Search request failed');
      if (!['results', 'empty', 'refusal', 'error'].includes(payload.state)) throw new Error('Invalid search response');
      displayResponse(payload);
    } catch (error) {
      if (activeRequest !== request || error.name === 'AbortError') return;
      displayResponse({ query, state: 'error', message: 'Movie Buddy search is temporarily unavailable. Please retry.' });
    } finally {
      if (activeRequest === request) activeRequest = null;
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    submitQuery(input.value);
  });
  document.querySelectorAll('.example-prompt-chip').forEach((chip) => {
    chip.addEventListener('click', () => submitQuery(chip.dataset.prompt));
  });
  find('retry-query-btn').addEventListener('click', () => submitQuery(lastQuery || input.value));
  tabs.forEach((tab) => tab.addEventListener('click', () => setInterfaceState(tab.dataset.stateTrigger)));
  document.querySelectorAll('[data-reset-results]').forEach((button) => button.addEventListener('click', () => {
    activeRequest?.abort();
    activeRequest = null;
    lastQuery = '';
    userQuery.textContent = preview.query;
    answer.textContent = preview.answer;
    source.textContent = preview.source;
    panels.results.replaceChildren(...preview.cards.map((card) => card.cloneNode(true)));
    watchIllustrations(panels.results);
    resultsTab.textContent = `Results (${preview.cards.length})`;
    filtersRow.replaceChildren(filtersLabel, ...preview.filters.map((chip) => chip.cloneNode(true)));
    filtersRow.classList.remove('hidden');
    emptyTitle.textContent = preview.empty;
    refusalMessage.textContent = preview.refusal;
    suggestions.replaceChildren();
    suggestions.classList.add('hidden');
    displayHistory([]);
    tabs.forEach((tab) => { tab.disabled = false; });
    setInterfaceState('results');
    input.focus();
  }));
})();

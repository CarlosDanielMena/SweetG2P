/* 066DV: offline, project-independent Help Center. */
(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const dialog = byId('helpCenterDialog');
  const search = byId('helpCenterSearch');
  const nav = byId('helpCenterNav');
  const content = byId('helpCenterContent');
  const results = byId('helpCenterSearchResults');
  const matches = byId('helpCenterMatches');
  const status = byId('helpCenterSearchStatus');
  const goal = byId('helpCenterGoal');
  const articles = Array.from(content.querySelectorAll('[data-help-article]'));
  const tabs = Array.from(nav.querySelectorAll('[data-help-topic]'));
  const advice = Array.from(byId('helpCenterAdvice').querySelectorAll('[data-help-goal]'));
  const normalize = text => text.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  const index = articles.map(article => ({
    id: article.dataset.helpArticle,
    title: article.querySelector('h3').textContent,
    summary: article.querySelector('.sg-help-intro').textContent,
    words: normalize(article.textContent + ' ' + article.dataset.keywords)
  }));
  let current = 'choosing';

  function showTopic(id, focus = true) {
    if (!index.some(item => item.id === id)) return;
    current = id;
    search.value = '';
    results.hidden = true;
    matches.replaceChildren();
    status.textContent = '';
    for (const article of articles) article.hidden = article.dataset.helpArticle !== id;
    for (const tab of tabs) {
      if (tab.dataset.helpTopic === id) tab.setAttribute('aria-current', 'page');
      else tab.removeAttribute('aria-current');
    }
    content.scrollTop = 0;
    if (focus) articles.find(article => !article.hidden).querySelector('h3').focus();
  }

  function searchTopics() {
    const terms = normalize(search.value).split(' ').filter(Boolean);
    if (!terms.length) { showTopic(current, false); return; }
    for (const article of articles) article.hidden = true;
    for (const tab of tabs) tab.removeAttribute('aria-current');
    results.hidden = false;
    const found = index.filter(item => terms.every(term => item.words.includes(term)));
    status.textContent = found.length
      ? found.length + (found.length === 1 ? ' topic found.' : ' topics found.')
      : 'No matching topics. Try a shorter or different search.';
    matches.replaceChildren();
    for (const item of found) {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.helpLink = item.id;
      const title = document.createElement('strong');
      title.textContent = item.title;
      const summary = document.createElement('span');
      summary.textContent = item.summary;
      button.append(title, summary);
      matches.append(button);
    }
    content.scrollTop = 0;
  }

  function showAdvice() {
    for (const item of advice) item.hidden = item.dataset.helpGoal !== goal.value;
  }

  function open() {
    if (dialog.open) return;
    showTopic(current, false);
    showAdvice();
    dialog.showModal();
    search.focus();
  }

  function close() { if (dialog.open) dialog.close(); }
  nav.addEventListener('click', event => {
    const button = event.target.closest('[data-help-topic]');
    if (button) showTopic(button.dataset.helpTopic);
  });
  content.addEventListener('click', event => {
    const button = event.target.closest('[data-help-link]');
    if (button) showTopic(button.dataset.helpLink);
  });
  search.addEventListener('input', searchTopics);
  goal.addEventListener('change', showAdvice);
  byId('helpCenterClose').addEventListener('click', close);
  byId('helpCenterDone').addEventListener('click', close);
  dialog.addEventListener('close', () => {
    // The menu closes on selection; restore focus to its visible summary.
    byId('openHelpCenter').closest('.app-menu')?.querySelector('summary')?.focus();
  });
  dialog.addEventListener('keydown', event => {
    // Search within Help instead of opening the editor's Find bar.
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'f') {
      event.preventDefault();
      search.focus();
      search.select();
    }
  });
  window.SweetHelpCenter = {open};
})();

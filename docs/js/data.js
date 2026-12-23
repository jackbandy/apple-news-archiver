let stories = [];
let sortCol = 'last_seen', sortDir = -1;
let dateDays = [], dateMinIdx = 0, dateMaxIdx = 0;
let filterRunTime = '';
const sections = [];

function parseReaderAuthor(headline) {
  // "., Author" pattern — period-comma split (e.g. "Story., Katharine Chan, MSc, BSc, PMP")
  const pcIdx = headline.indexOf('., ');
  if (pcIdx !== -1) {
    return { headline: headline.slice(0, pcIdx + 1), author: headline.slice(pcIdx + 3) };
  }
  // Trailing ", Name" pattern — last comma followed by a capitalized name (e.g. "Story, Daniel Liberto")
  const commaIdx = headline.lastIndexOf(', ');
  if (commaIdx !== -1) {
    const suffix = headline.slice(commaIdx + 2);
    if (/^[A-Z][A-Za-z'-]*(?: [A-Z][A-Za-z'-]*){0,3}$/.test(suffix)) {
      return { headline: headline.slice(0, commaIdx), author: suffix };
    }
  }
  return { headline, author: null };
}

const STORY_LABELS = new Set(['Video', 'DEVELOPING', 'BREAKING', 'LIVE']);

// Some cards put the title in the publisher slot and metadata or a subtitle below it.
function normalizeCard(r, { headline, publication, label }) {
  const age = /^\d+ (?:minutes?|hours?|days?) ago(?:,|$)/i.test(headline);
  const podcast = /Play Now\s+\d+ min/i.test(headline);
  const splitTitle = publication.length > 25 && r.article_headline?.startsWith(publication);
  const titleAndSubtitle = publication.length > 45 && !r.article_headline &&
    (/[.!?]$/.test(headline) || /[.!?]$/.test(publication));
  const separator = publication.lastIndexOf(' - ');
  const fragment = publication.slice(0, separator);
  if (separator > 0 && (headline.includes(fragment) || /[—–]$/.test(headline) || /^[a-z]/.test(fragment))) {
    // Scraper retained the end of a headline before the source separator.
    publication = publication.slice(separator + 3);
  } else if (publication && (podcast || splitTitle || titleAndSubtitle || (age && publication.length > 25))) {
    const subtitle = headline.replace(/,?\s*Play Now\s+\d+ min.*$/i, '');
    headline = splitTitle ? r.article_headline : age || !subtitle ? publication : `${publication} — ${subtitle}`;
    publication = '';
  }
  return { headline, publication, label };
}

function extractStoryLabel(headline, publication) {
  // Pattern A: publication field is the label, real pub is the headline prefix
  // e.g. publication="Video", headline="CBS News, actual headline"
  if (STORY_LABELS.has(publication)) {
    const ci = headline.indexOf(', ');
    if (ci !== -1)
      return { headline: headline.slice(ci + 2), publication: headline.slice(0, ci), label: publication };
  }
  // Pattern B: headline starts with a label prefix
  // e.g. headline="DEVELOPING, actual headline"
  for (const lbl of STORY_LABELS) {
    if (headline.startsWith(lbl + ', '))
      return { headline: headline.slice(lbl.length + 2), publication, label: lbl };
  }
  return { headline, publication, label: null };
}

function dedup(rows) {
  const map = new Map();
  rows.forEach(r => {
    const card = extractStoryLabel(r.headline || '', r.publication || '');
    const key = r.link || `${card.headline}||${card.publication}`;
    if (!map.has(key)) {
      let { headline, publication, label } = normalizeCard(r, card);
      let author = null;
      if (r.section === 'reader_favorites' && headline) {
        ({ headline, author } = parseReaderAuthor(headline));
      }
      map.set(key, { link: r.link, headline, article_headline: r.article_headline, publication, author, label, appearances: [] });
    }
    map.get(key).appearances.push({ run_time: r.run_time, rank: r.rank, section: r.section });
  });
  map.forEach(s => {
    s.appearances.sort((a, b) => a.run_time > b.run_time ? 1 : -1);
    s.first_seen = s.appearances[0].run_time;
    s.last_seen  = s.appearances[s.appearances.length - 1].run_time;
    s.section    = s.appearances[s.appearances.length - 1].section;
  });
  return [...map.values()];
}

function populateFilters() {
  const pubs = [...new Set(stories.map(s => s.publication).filter(Boolean))].sort();
  const sel  = document.getElementById('filter-pub');
  pubs.forEach(p => sel.appendChild(new Option(p, p)));

  const counts = new Map();
  for (const story of stories) {
    for (const section of new Set(story.appearances.map(a => a.section))) {
      if (section) counts.set(section, (counts.get(section) || 0) + 1);
    }
  }
  const preferred = ['top', 'trending', 'reader_favorites', 'popular'];
  sections.push(...preferred.filter(sec => counts.has(sec)),
    ...[...counts.keys()].filter(sec => !preferred.includes(sec)).sort());
  const sectionSelect = document.getElementById('filter-section');
  sections.forEach(sec => sectionSelect.add(new Option(sectionLabel(sec), sec)));
  const rows = sections.map(sec =>
    `<div class="stats-row"><span class="stats-label">${esc(sectionLabel(sec))}</span><span class="stats-val">${counts.get(sec).toLocaleString()}</span></div>`
  ).join('');
  document.getElementById('stats-tooltip').innerHTML =
    `<div class="stats-table">${rows}</div>`;

  // Find latest run_time
  let latestRun = '';
  stories.forEach(s => {
    s.appearances.forEach(a => {
      if (a.run_time && a.run_time > latestRun) latestRun = a.run_time;
    });
  });
  const latestDate = latestRun ? new Date(latestRun).toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—';
  document.getElementById('latest-run').textContent = `Latest scraper run: ${latestDate}`;
  document.getElementById('total-count').textContent = `${stories.length.toLocaleString()} stories`;
}

// Labels/sources that Apple News appends after a comma at the end
const TRAILING_LABELS_RE = /,\s*(MORE DETAILS|MORE COVERAGE|DEVELOPING STORY|BREAKING NEWS|WATCH LIVE|LIVE UPDATES?|APPLE NEWS PLUS|LIVE)\s*$/gi;

function normalizeHeadlineWords(str) {
  return str
    .replace(/[^\w\s]/g, '')
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .join(' ');
}

function stripAppleNewsExtras(headline, publication) {
  let h = headline;
  // Strip pipe or em/en-dash separated source: "Headline | Source" or "Headline — Source"
  h = h.replace(/\s*[|—–]\s*.+$/, '');
  // Strip leading source/label before comma: "CBS News, Headline" or "DEVELOPING, Headline"
  // Matches a short title-case/all-caps label (≤40 chars) followed by ", " and a headline-start char.
  // Loop to handle multi-part prefixes like "Local News, Chicago, Headline".
  const prefixRe = /^[A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,6},\s+(?=[A-Z0-9"'\u201c])/;
  for (let i = 0; i < 3; i++) {
    const h2 = h.replace(prefixRe, '');
    if (h2 === h) break;
    h = h2;
  }
  // Strip trailing label after comma: "Headline, MORE DETAILS"
  h = h.replace(TRAILING_LABELS_RE, '');
  // Strip the publication name if it appears at start or end (with optional comma)
  if (publication) {
    const escaped = publication.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    h = h.replace(new RegExp('^' + escaped + ',?\\s*', 'i'), '');
    h = h.replace(new RegExp(',?\\s*' + escaped + '\\s*$', 'i'), '');
  }
  return h.replace(/\s+/g, ' ').trim();
}

function headlinesWordDiffer(appleHeadline, articleHeadline, publication) {
  const stripped = stripAppleNewsExtras(appleHeadline, publication);
  return normalizeHeadlineWords(stripped) !== normalizeHeadlineWords(articleHeadline);
}

function getFiltered() {
  const section  = document.getElementById('filter-section').value;
  const pub      = document.getElementById('filter-pub').value;
  const q        = document.getElementById('search').value.toLowerCase();
  const edited   = document.getElementById('filter-edited').checked;
  const hasLink  = document.getElementById('filter-has-link').checked;
  const dateFiltered = dateMinIdx > 0 || dateMaxIdx < dateDays.length - 1;
  const results = [];
  stories.forEach(s => {
    if (!s.headline && !s.publication) return;
    if (pub && s.publication !== pub) return;
    if (q && !`${s.headline} ${s.publication}`.toLowerCase().includes(q)) return;
    if (hasLink && !s.link) return;
    if (edited && !(s.article_headline && headlinesWordDiffer(s.headline, s.article_headline, s.publication))) return;
    // Require the same observation to satisfy all the active constraints.
    if (filterRunTime || section || dateFiltered || edited) {
      const match = s.appearances.findLast(a => {
        if (filterRunTime && a.run_time !== filterRunTime) return false;
        if (section && a.section !== section) return false;
        if (edited && a.section !== 'top') return false;
        if (!dateFiltered) return true;
        const day = a.run_time.slice(0, 10);
        return day >= dateDays[dateMinIdx] && day <= dateDays[dateMaxIdx];
      });
      if (!match) return;
      if (match.section !== s.section) s = { ...s, section: match.section };
    }
    results.push(s);
  });
  return results;
}

function getSorted(list) {
  return [...list].sort((a, b) => {
    const av = a[sortCol] || '', bv = b[sortCol] || '';
    return av < bv ? -sortDir : av > bv ? sortDir : 0;
  });
}

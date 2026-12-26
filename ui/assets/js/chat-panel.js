// The law panel of the chat page: draw the cited article, open, close and drag the panel.

// Paragraphs and table rows drawn at first and by each press of the button.
const PANEL_BATCH = 200;

// Screens on which the panel rises from the bottom.
const SMALL_SCREEN = '(max-width:980px)';

// Every text of the panel, per language.
const PANEL_TEXT = {
  ar: {
    amended: (count) => count === 1 ? 'عُدّل مرة واحدة' : count === 2 ? 'عُدّل مرتين'
      : 'عُدّل ' + count + ' ' + arabicWord(count, ['مرة', 'مرة', 'مرات', 'مرة']),
    official: 'الصفحة الرسمية', more: 'عرض المزيد', repealedLaw: 'أُلغي هذا التشريع. النص معروض للاطلاع فقط.', repealedArticle: 'هذه المادة ملغاة.',
    image: 'هذا الملحق منشور على الصفحة الرسمية في صورة، ولم يُنقل نصه إلى سند.',
    imageMention: 'تشير هذه المادة إلى ملحق، ومن ملاحق هذا التشريع ما هو منشور في صورة.',
    seeAnnex: 'عرض الملحق على الصفحة الرسمية', missing: 'تعذّر عرض نص المادة هنا. راجعه على الصفحة الرسمية.',
  },
  en: {
    amended: (count) => count + (count === 1 ? ' amendment' : ' amendments'),
    official: 'Official page', more: 'Show more', repealedLaw: 'This law was repealed. The text is shown for reference only.',
    repealedArticle: 'This article is repealed.',
    image: 'This annex is published on the official page as a picture. Its text is not in Sanad.',
    imageMention: 'This article mentions an annex, and this law has annexes published as pictures.',
    seeAnnex: 'See the annex on the official page',
    missing: 'The text of the article could not be shown here. Read it on the official page.',
  },
}[LANG];

// Laws already fetched, what the panel shows and the text still to draw.
const panel = { laws: new Map(), key: null, article: null, request: 0, text: { blocks: [], block: 0, row: 0 }, pull: null };

// The name of one citation, to know which button is pressed.
function sourceKey(source) {
  return source.article_id + '|' + (source.clause || '');
}

// Give the address only when it is a web address.
function safeLink(address) {
  return /^https?:\/\//i.test(address || '') ? address : null;
}

// Fetch one law once; a failed fetch can be tried again.
function loadLaw(docId) {
  if (!panel.laws.has(docId)) {
    const request = fetch('/laws/' + encodeURIComponent(docId)).then((response) => {
      if (!response.ok) throw new Error('GET /laws/' + docId + ' failed with status ' + response.status);
      return response.json();
    });
    request.catch(() => panel.laws.delete(docId));
    panel.laws.set(docId, request);
  }
  return panel.laws.get(docId);
}

// Find the cited article, issuing article or annex inside its law.
function findPart(law, articleId) {
  const groups = [['issuing', law.issuing_articles], ['article', law.articles], ['annex', law.annexes]];
  for (const [kind, parts] of groups) {
    const part = (parts || []).find((entry) => (entry.article_id || entry.annex_id) === articleId);
    if (part) return { kind, part };
  }
  return null;
}

// Write the category, the name, the number and the state of the law.
function writePanelHead(law) {
  const category = CATEGORIES.indexOf(law.category), words = law.short_name.split(' ');
  const styled = Math.min(2, words.length - 1) || 1, plain = words.slice(0, -styled).join(' ');
  document.getElementById('panel-category').textContent = category >= 0 ? categoryName(category) : '';
  const name = document.getElementById('panel-name');
  name.replaceChildren(plain ? plain + ' ' : '', createElement('span', 'r', words.slice(-styled).join(' ')));
  name.classList.toggle('long', law.short_name.length > 40);
  const facts = [TEXT.lawHead(law), TEXT[lawState(law)]];
  if (law.amendments_count) facts.push(PANEL_TEXT.amended(law.amendments_count));
  document.getElementById('panel-facts').textContent = facts.join(' · ');
}

// The Arabic heading of the article, as the official text writes it.
function partHeading(found) {
  const { kind, part } = found;
  if (kind === 'annex') return part.title || 'الملحق';
  const number = part.number + (part.suffix ? ' ' + part.suffix : '');
  return (kind === 'issuing' ? 'مادة الإصدار' : 'المادة') + ' (' + number + ') ' + (part.title || '');
}

// Make a grey note with a sentence and, when the address is good, a link.
function createPanelNote(text, address, label) {
  const note = createElement('p', 'note', text);
  note.lang = LANG;
  note.dir = document.documentElement.dir;
  if (!safeLink(address)) return note;
  const link = createElement('a', '', label);
  link.href = officialAddress(address);
  note.append(' ', link);
  return note;
}

// Say what is special about the cited article: repealed, or an annex published as a picture.
function createPartNotes(law, part) {
  const notes = [];
  const repealedLine = part.lines.length === 1 && /^(أُ?لغيت|ملغاة|ملغى)/.test(part.lines[0]);
  if (lawState(law) === 'repealed') notes.push(createPanelNote(PANEL_TEXT.repealedLaw));
  if (repealedLine) notes.push(createPanelNote(PANEL_TEXT.repealedArticle));
  if (part.is_image || part.has_image_annex) {
    const text = part.is_image ? PANEL_TEXT.image : PANEL_TEXT.imageMention;
    notes.push(createPanelNote(text, part.annex_url, PANEL_TEXT.seeAnnex));
  }
  return notes;
}

// Position of the line of the cited clause, or -1.
function findHighlight(lines, highlight) {
  if (!highlight) return -1;
  const plain = (text) => text.replace(/\s+/g, ' ').trim();
  const wanted = plain(highlight);
  const exact = lines.findIndex((line) => typeof line === 'string' && plain(line) === wanted);
  if (exact >= 0) return exact;
  return lines.findIndex((line) => typeof line === 'string' && plain(line).includes(wanted));
}

// Draw the next batch of the article and put each paragraph in a span that can be marked.
function drawPanelBatch(size) {
  const pieces = takeBatch(panel.text, size, 'grid');
  pieces.filter((piece) => piece.tagName === 'P')
    .forEach((piece) => piece.replaceChildren(createElement('span', '', piece.textContent)));
  document.getElementById('panel-lines').append(...pieces);
  document.getElementById('panel-more').hidden = panel.text.block >= panel.text.blocks.length;
}

// Put in place of the text the note that it cannot be shown, with the official page.
function writeMissing(address) {
  document.getElementById('panel-title').textContent = '';
  const note = createPanelNote(PANEL_TEXT.missing, address, PANEL_TEXT.official);
  document.getElementById('panel-lines').replaceChildren(note);
  document.getElementById('panel-more').hidden = true;
}

// Draw the article from its start, far enough to include the cited clause.
function writeArticle(law, source) {
  const found = findPart(law, source.article_id), box = document.getElementById('panel-lines');
  if (!found) return writeMissing(law.official_link);
  const marked = findHighlight(found.part.lines, source.highlight);
  document.getElementById('panel-title').textContent = partHeading(found);
  box.replaceChildren(...createPartNotes(law, found.part));
  panel.text = { blocks: measureBlocks(found.part.lines), block: 0, row: 0 };
  drawPanelBatch(Math.max(PANEL_BATCH, marked + 20));
}

// Point the two links under the article at the full law and its official page.
function writePanelLinks(law, source) {
  const part = source.article_id.slice(law.doc_id.length + 1);
  document.getElementById('panel-law').href = PREFIX + '/law/' + encodeURIComponent(law.doc_id) + '#' + part;
  const official = document.getElementById('panel-official');
  official.hidden = !safeLink(law.official_link);
  if (!official.hidden) official.href = officialAddress(law.official_link);
}

// Mark the cited clause, and only it.
function markClause(highlight) {
  const lines = [...document.getElementById('panel-lines').children].filter((child) => child.firstElementChild
    && child.firstElementChild.tagName === 'SPAN');
  const at = findHighlight(lines.map((line) => line.textContent), highlight);
  lines.forEach((line, index) => { line.firstElementChild.className = index === at ? 'on' : ''; });
  return lines[at] || null;
}

// Stay at the start of the article when the clause is already in view there, otherwise move to it.
function clauseScrollTop(sheet, line) {
  if (!line || line.offsetTop + line.offsetHeight <= sheet.clientHeight - 20) return 0;
  return Math.max(0, line.offsetTop - 110);
}

// Show as pressed the buttons of the article and clause that the panel shows.
function markButtons() {
  const open = !document.querySelector('.panel').classList.contains('shut');
  document.querySelectorAll('.cite').forEach((button) => {
    button.setAttribute('aria-pressed', open && button.dataset.key === panel.key);
  });
}

// Open or close the panel and tell the page.
function setPanelOpen(open) {
  const box = document.querySelector('.panel');
  box.classList.toggle('shut', !open);
  box.setAttribute('aria-hidden', !open);
  box.inert = !open;
  document.querySelector('.app').classList.toggle('reading', open);
  markButtons();
}

// Close the panel and forget any article still being fetched.
function closePanel() {
  panel.request += 1;
  setPanelOpen(false);
}

// Open the panel with only the law name when its text cannot be loaded; the next press tries again.
function showUnloaded(source) {
  document.getElementById('panel-category').textContent = '';
  const name = document.getElementById('panel-name');
  name.textContent = source.law_name;
  name.classList.toggle('long', source.law_name.length > 40);
  document.getElementById('panel-facts').textContent = '';
  writeMissing(source.link);
  writePanelLinks({ doc_id: source.doc_id, official_link: source.link }, source);
  panel.article = null;
  panel.key = sourceKey(source);
  setPanelOpen(true);
}

// Show the article of a citation and move to its clause.
async function openArticle(source) {
  const request = ++panel.request;
  let law;
  try {
    law = await loadLaw(source.doc_id);
  } catch (error) {
    console.error(error);
    if (request === panel.request) showUnloaded(source);
    return;
  }
  if (request !== panel.request) return;
  const same = panel.article === source.article_id && !document.querySelector('.panel').classList.contains('shut');
  if (panel.article !== source.article_id) {
    writePanelHead(law);
    writeArticle(law, source);
    writePanelLinks(law, source);
  }
  panel.article = source.article_id;
  panel.key = sourceKey(source);
  setPanelOpen(true);
  const line = markClause(source.highlight), sheet = document.querySelector('.sheet');
  const behavior = same && !prefersReducedMotion() ? 'smooth' : 'auto';
  sheet.scrollTo({ top: clauseScrollTop(sheet, line), behavior });
}

// The panel follows the finger on small screens.
function setupPanelDrag(box, handle) {
  handle.addEventListener('pointerdown', (event) => {
    if (!matchMedia(SMALL_SCREEN).matches || event.target.closest('button')) return;
    panel.pull = { y: event.clientY, time: performance.now(), distance: 0 };
    box.classList.add('held');
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener('pointermove', (event) => {
    if (!panel.pull) return;
    const distance = event.clientY - panel.pull.y;
    panel.pull.distance = distance;
    box.style.transform = 'translateY(' + (distance > 0 ? distance : distance / 8) + 'px)';
  });
  handle.addEventListener('pointerup', () => dropPanel(box));
  handle.addEventListener('pointercancel', () => dropPanel(box));
}

// Let go of the panel: a quick or a long pull closes it.
function dropPanel(box) {
  if (!panel.pull) return;
  const { distance, time } = panel.pull, speed = distance / Math.max(1, performance.now() - time);
  panel.pull = null;
  box.classList.remove('held');
  box.style.transform = '';
  if (distance > 24 && (speed > 0.11 || distance > box.offsetHeight * 0.35)) closePanel();
}

// The close button, Escape on small screens, the button for more text and dragging.
function setupPanel() {
  const box = document.querySelector('.panel');
  document.querySelector('.panel .x').addEventListener('click', closePanel);
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && matchMedia(SMALL_SCREEN).matches) closePanel();
  });
  const more = document.getElementById('panel-more');
  more.textContent = PANEL_TEXT.more;
  more.addEventListener('click', () => drawPanelBatch(PANEL_BATCH));
  setupPanelDrag(box, box.querySelector('.head'));
  setPanelOpen(false);
}

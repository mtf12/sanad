// Law page: the cover of the law, the list of its articles with search, and the open article.

// Units shown at first and added by each batch; a unit is one paragraph or one table row.
const BATCH_SIZE = 200;

// Usual width of a table column in pixels, shared out by the length of the text.
const USUAL_COLUMN = 110;

// Narrowest a table column may get, and the pixels of one digit and of a cell's padding.
const MIN_COLUMN = 90, DIGIT_WIDTH = 10, CELL_PADDING = 22;

// A number with its separators, as written in a table cell.
const NUMBER = /[\d٠-٩][\d٠-٩.,\/\-:%]*/g;

// Longest name that still fits the large title of the cover.
const LONG_NAME = 40;

// Start of the one line that stands in place of a repealed article.
const REPEALED_LINE = /^(أُ?لغيت|ملغاة|ملغى)/;

// Every text of the law page, per language.
const LAW_TEXT = {
  ar: {
    locale: 'ar-AE-u-nu-latn', since: (date) => 'يُعمل به من ' + date,
    articles: (count) => arabicWord(count, ['مادة', 'مادتان', 'مواد', 'مادة']),
    amendments: (count) => arabicWord(count, ['تعديل', 'تعديلان', 'تعديلات', 'تعديلًا']),
    applies: (date) => 'يُعمل به من ' + date, cameIntoForce: (date) => 'كان يُعمل به من ' + date,
    noDate: 'تاريخ العمل به غير مذكور',
    article: 'المادة', issuing: 'مادة الإصدار', annex: 'الملحق', of: 'من', gone: 'ملغاة',
    groups: { issuing: 'مواد الإصدار', article: 'مواد القانون', annex: 'الملاحق' },
    goneNote: 'هذه المادة ملغاة.',
    repealedNote: (date) => 'أُلغي هذا التشريع' + (date ? ' اعتبارًا من ' + date : '') + '. النص معروض للاطلاع فقط.',
    willRepealNote: (date) => 'يُلغى هذا التشريع اعتبارًا من ' + date + '.', repealedBy: 'التشريع الذي ألغاه',
    missingNote: (number) => 'المادة (' + number + ') غير موجودة في الصفحة الرسمية لهذا التشريع.',
    notYetNote: (date) => 'لم يبدأ العمل بهذا التشريع بعد. يُعمل به من ' + date + '.',
    noDateNote: 'تاريخ العمل بهذا التشريع غير مذكور في صفحته الرسمية.',
    imageNote: 'هذا الملحق منشور على الصفحة الرسمية في صورة، ولم يُنقل نصه إلى سند.',
    imageMention: 'تشير هذه المادة إلى ملحق، ومن ملاحق هذا التشريع ما هو منشور في صورة.',
    seeAnnex: 'عرض الملحق على الصفحة الرسمية', officialPage: 'الصفحة الرسمية', more: 'عرض المزيد',
    noNumbers: 'تعرض الصفحة الرسمية نص هذا التشريع تحت عناوين بلا أرقام مواد، فلم يمكن تقسيمه إلى مواد وعرضه هنا.',
    noText: (number) => 'المادة (' + number + ') معروضة في الصفحة الرسمية بلا نص، فلم يُعرض هذا التشريع هنا ناقصًا.',
    otherReason: 'تعذّرت قراءة نص هذا التشريع من صفحته الرسمية قراءةً موثوقة.', readOfficial: 'يمكنك قراءة نصه كاملًا على الصفحة الرسمية.',
    loadError: 'تعذّر تحميل القانون. حدّث الصفحة.',
  },
  en: {
    locale: 'en-GB', since: (date) => 'In force since ' + date,
    articles: (count) => count === 1 ? 'article' : 'articles',
    amendments: (count) => count === 1 ? 'amendment' : 'amendments',
    applies: (date) => 'Applies from ' + date, cameIntoForce: (date) => 'Came into force ' + date,
    noDate: 'Effective date not stated',
    article: 'Article', issuing: 'Issuing article', annex: 'Annex', of: 'of', gone: 'ملغاة',
    groups: { issuing: 'Issuing articles', article: 'Articles of the law', annex: 'Annexes' },
    goneNote: 'This article is repealed.',
    repealedNote: (date) => 'This law was repealed' + (date ? ' from ' + date : '') + '. The text is shown for reference only.',
    willRepealNote: (date) => 'This law is repealed from ' + date + '.', repealedBy: 'The law that repealed it',
    missingNote: (number) => 'Article (' + number + ') is missing from the official page of this law.',
    notYetNote: (date) => 'This law is not in force yet. It applies from ' + date + '.',
    noDateNote: 'The official page does not state when this law came into force.',
    imageNote: 'This annex is published on the official page as a picture. Its text is not in Sanad.',
    imageMention: 'This article mentions an annex, and this law has annexes published as pictures.',
    seeAnnex: 'See the annex on the official page', officialPage: 'Official page', more: 'Show more',
    noNumbers: 'The official page shows this law under headings without article numbers, so it could not be split into articles.',
    noText: (number) => 'Article (' + number + ') has no text on the official page, so this law is not shown here incomplete.',
    otherReason: 'The text of this law could not be read reliably from its official page.',
    readOfficial: 'You can read the whole text on the official page.',
    loadError: 'The law could not be loaded. Reload the page.',
  },
}[LANG];

// What the page is showing now.
const view = { law: null, items: [], at: 0, rows: [], blocks: [], block: 0, row: 0 };

// Decode a part of the address; a malformed one counts as empty.
function decodeAddress(text) {
  try {
    return decodeURIComponent(text);
  } catch (error) {
    console.warn(error);
    return '';
  }
}

// The document id written at the end of the address.
function docIdFromAddress() {
  return decodeAddress(location.pathname.split('/').filter(Boolean).pop());
}

// Ask the server for one whole law.
async function fetchLaw(docId) {
  const response = await fetch('/laws/' + encodeURIComponent(docId));
  if (!response.ok) throw new Error('GET /laws/' + docId + ' failed with status ' + response.status);
  return response.json();
}

// The official page in the language of the visitor.
function officialAddress(address) {
  return LANG === 'en' ? address.replace('/ar/', '/en/') : address;
}

// A date such as 2022-02-02 written in words.
function writeDate(date) {
  const format = { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' };
  return new Intl.DateTimeFormat(LAW_TEXT.locale, format).format(new Date(date));
}

// Write the name of the law, its last two words in the calligraphy face.
function writeName(law) {
  const heading = document.getElementById('name'), words = law.short_name.split(' ');
  const styled = Math.min(2, words.length - 1) || 1, plain = words.slice(0, -styled).join(' ');
  heading.replaceChildren(plain ? plain + ' ' : '', createElement('span', 'r', words.slice(-styled).join(' ')));
  heading.classList.toggle('long', law.short_name.length > LONG_NAME);
  document.title = (LANG === 'en' ? 'Sanad' : 'سند') + ' — ' + law.short_name;
}

// Point the language switch at the same law, and the same article, in the other language.
function writeLanguageLinks(docId, hash) {
  const other = LANG === 'en' ? '' : '/en';
  document.querySelectorAll('a[lang]').forEach((link) => { link.href = other + '/law/' + encodeURIComponent(docId) + hash; });
}

// Write the category link, the name, the number and the language switch.
function showCover(law) {
  writeLanguageLinks(law.doc_id, location.hash);
  const category = CATEGORIES.indexOf(law.category), link = document.getElementById('category');
  if (category >= 0) {
    link.textContent = categoryName(category);
    link.href = PREFIX + '/library?cat=' + category;
  }
  writeName(law);
  document.getElementById('number').textContent = TEXT.lawHead(law);
  document.querySelector('.heading').hidden = false;
}

// Make one large value of the cover with its small label.
function createFact(label, value) {
  const fact = createElement('div');
  fact.append(createElement('dt', '', label), createElement('dd', '', value));
  return fact;
}

// The label of the status: when the law came or comes into force.
function forceLabel(law, state) {
  if (!law.effective_date) return LAW_TEXT.noDate;
  const label = isFuture(law.effective_date) ? LAW_TEXT.applies
    : state === 'repealed' ? LAW_TEXT.cameIntoForce : LAW_TEXT.since;
  return label(writeDate(law.effective_date));
}

// Write the article count, the amendments and the status.
function showFacts(law) {
  const state = lawState(law), count = law.articles.length, amendments = law.amendments_count;
  const facts = [createFact(LAW_TEXT.articles(count), count)];
  if (amendments !== null) facts.push(createFact(LAW_TEXT.amendments(amendments), amendments));
  facts.push(createFact(forceLabel(law, state), TEXT[state]));
  document.getElementById('facts').replaceChildren(...facts);
}

// Make a link that opens in the same tab.
function createLink(address, text) {
  const link = createElement('a', '', text);
  link.href = address;
  return link;
}

// Make one grey box with a sentence and, when given, a link after it.
function createNote(text, link) {
  const note = createElement('p', 'note', text);
  if (link) note.append(' ', link);
  return note;
}

// Make the note of a repealed law and add the name of the law that repealed it.
function createRepealNote(law) {
  const { doc_id: docId, date } = law.repealed_by;
  const text = isFuture(date) ? LAW_TEXT.willRepealNote(writeDate(date))
    : LAW_TEXT.repealedNote(date ? writeDate(date) : '');
  const link = createLink(PREFIX + '/law/' + encodeURIComponent(docId), LAW_TEXT.repealedBy);
  fetchLaws().then((laws) => {
    const other = laws.find((entry) => entry.doc_id === docId);
    if (other) link.textContent = TEXT.lawHead(other);
  }).catch((error) => console.error(error));
  return createNote(text, link);
}

// Say what is special about this law: repealed, not yet in force, undated or incomplete.
function showLawNotes(law) {
  const notes = [];
  if (law.repealed_by) notes.push(createRepealNote(law));
  if (isFuture(law.effective_date)) notes.push(createNote(LAW_TEXT.notYetNote(writeDate(law.effective_date))));
  if (!law.effective_date) notes.push(createNote(LAW_TEXT.noDateNote));
  law.missing_articles.forEach((number) => notes.push(createNote(LAW_TEXT.missingNote(number),
    createLink(officialAddress(law.official_link), LAW_TEXT.officialPage))));
  document.getElementById('notices').replaceChildren(...notes);
}

// The first words of a text, to name an article that has no title.
function firstWords(lines) {
  const line = lines[0];
  const text = typeof line === 'string' ? line : line ? (line.table.rows[0] || line.table.columns).join(' ') : '';
  const words = text.trim().split(/\s+/);
  return words.slice(0, 6).join(' ') + (words.length > 6 ? '…' : '');
}

// Describe one article or annex as an entry of the list.
function createItem(kind, part, position, docId) {
  const id = (part.article_id || part.annex_id).slice(docId.length + 1);
  const number = kind === 'annex' ? position + 1 : part.number + (part.suffix ? ' ' + part.suffix : '');
  const repealed = kind !== 'annex' && part.lines.length === 1 && REPEALED_LINE.test(part.lines[0]);
  const name = part.title || firstWords(part.lines) || kindName(kind);
  return { kind, id, number: String(number), name, repealed, part };
}

// Every entry of the law in reading order: issuing articles, articles, then annexes.
function listItems(law) {
  const groups = [['issuing', law.issuing_articles], ['article', law.articles], ['annex', law.annexes]];
  return groups.flatMap(([kind, parts]) => parts.map((part, index) => createItem(kind, part, index, law.doc_id)));
}

// Make one row of the list of articles.
function createRow(item, index) {
  const row = createElement('button', 'row');
  row.type = 'button';
  row.setAttribute('aria-current', 'false');
  row.append(createElement('span', 'no', item.number), createElement('span', 'law', item.name));
  if (item.repealed) row.append(createElement('span', 'gone', LAW_TEXT.gone));
  row.addEventListener('click', () => openItem(index));
  return row;
}

// Fill the list, with a heading before each group when the law has more than articles.
function showList() {
  const grouped = view.items.some((item) => item.kind !== 'article'), children = [];
  view.rows = view.items.map(createRow);
  view.items.forEach((item, index) => {
    if (grouped && item.kind !== view.items[index - 1]?.kind) {
      const heading = createElement('p', 'group', LAW_TEXT.groups[item.kind]);
      heading.dir = document.documentElement.dir;
      children.push(heading);
    }
    children.push(view.rows[index]);
  });
  document.querySelector('.toc').prepend(...children);
}

// Keep in the list only the entries whose title or number holds the typed text.
function searchList(query) {
  const wanted = normalizeText(query.trim());
  let found = 0;
  view.items.forEach((item, index) => {
    const match = normalizeText(item.name + ' ' + item.number).includes(wanted);
    view.rows[index].hidden = !match;
    found += match;
  });
  document.querySelectorAll('.group').forEach((heading) => { heading.hidden = Boolean(wanted); });
  document.getElementById('no-match').hidden = found > 0;
  if (!wanted) centreList();
}

// Keep the open entry visible in the list.
function centreList() {
  const box = document.querySelector('.toc'), row = view.rows[view.at];
  const outside = row.offsetTop < box.scrollTop || row.offsetTop + row.offsetHeight > box.scrollTop + box.clientHeight;
  if (outside) box.scrollTop = row.offsetTop - box.clientHeight / 2 + row.offsetHeight / 2;
}

// Make one paragraph; a lettered clause is set in, a Latin line reads from the left.
function createParagraph(text) {
  const paragraph = createElement('p', /^[أ-ي]\s*[.\-)]/.test(text) ? 'sub' : '', text);
  if (/^\s*[A-Za-z]/.test(text)) paragraph.dir = 'auto';
  return paragraph;
}

// Smallest width of a column in pixels: room for its longest number on one line.
function minimumWidth(table, column) {
  const longest = table.rows.reduce((most, row) => {
    const numbers = String(row[column] ?? '').match(NUMBER) || [];
    return Math.max(most, ...numbers.map((number) => number.length));
  }, 0);
  return Math.max(MIN_COLUMN, longest * DIGIT_WIDTH + CELL_PADDING);
}

// Width of each column: a share from the length of its first cells, never under its minimum.
function measureColumns(table) {
  const sample = table.rows.slice(0, 50);
  const size = table.rows.reduce((most, row) => Math.max(most, row.length), table.columns.length);
  const weights = Array.from({ length: size }, (unused, column) => {
    const name = table.columns[column] ?? '';
    const length = sample.reduce((total, row) => total + String(row[column] ?? '').length, 0) / (sample.length || 1);
    return Math.sqrt(Math.max(4, length, name.length / 3));
  });
  const total = weights.reduce((sum, weight) => sum + weight, 0);
  return weights.map((weight, column) =>
    Math.round(Math.max(minimumWidth(table, column), USUAL_COLUMN * weights.length * weight / total)) + 'px');
}

// Make one table row, cell by cell.
function createCells(tag, values) {
  const row = createElement('tr');
  row.append(...values.map((value) => createElement(tag, '', value)));
  return row;
}

// Make one piece of a table: its column widths, the headings on the first piece, and some rows.
function createTablePiece(block, from, count) {
  const box = createElement('div', 'sheet'), table = createElement('table'), columns = createElement('colgroup');
  columns.append(...block.widths.map((width) => {
    const column = createElement('col');
    column.style.width = width;
    return column;
  }));
  table.append(columns);
  if (from === 0 && block.table.columns.some(Boolean)) {
    const head = createElement('thead');
    head.append(createCells('th', block.table.columns));
    table.append(head);
  }
  const body = createElement('tbody');
  body.append(...block.table.rows.slice(from, from + count).map((row) => createCells('td', row)));
  table.append(body);
  box.append(table);
  return box;
}

// Add the next batch of paragraphs and table rows under the ones already shown.
function showNextBatch() {
  const pieces = [];
  let room = BATCH_SIZE;
  while (room > 0 && view.block < view.blocks.length) {
    const block = view.blocks[view.block];
    if (typeof block === 'string') {
      pieces.push(createParagraph(block));
      room -= 1;
      view.block += 1;
      continue;
    }
    const count = Math.min(room, block.table.rows.length - view.row);
    pieces.push(createTablePiece(block, view.row, count));
    room -= Math.max(count, 1);
    view.row += count;
    if (view.row >= block.table.rows.length) {
      view.row = 0;
      view.block += 1;
    }
  }
  document.getElementById('lines').append(...pieces);
  document.getElementById('more').hidden = view.block >= view.blocks.length;
}

// Start the text of an entry from its first batch.
function showText(lines) {
  view.blocks = lines.map((line) => typeof line === 'string' ? line
    : { table: line.table, widths: measureColumns(line.table) });
  view.block = view.row = 0;
  document.getElementById('lines').replaceChildren();
  showNextBatch();
}

// The notes that belong to one entry: repealed, or an annex that is a picture.
function createItemNotes(item) {
  const notes = [], part = item.part;
  const seeAnnex = () => createLink(officialAddress(part.annex_url), LAW_TEXT.seeAnnex);
  if (item.repealed) notes.push(createNote(LAW_TEXT.goneNote));
  if (part.is_image) notes.push(createNote(LAW_TEXT.imageNote, seeAnnex()));
  else if (part.has_image_annex) notes.push(createNote(LAW_TEXT.imageMention, seeAnnex()));
  return notes;
}

// The word before the number of an entry.
function kindName(kind) {
  return kind === 'annex' ? LAW_TEXT.annex : kind === 'issuing' ? LAW_TEXT.issuing : LAW_TEXT.article;
}

// Write the open entry: its number, title, notes and text.
function showItem() {
  const item = view.items[view.at], title = document.getElementById('title');
  const missing = item.kind === 'article' ? view.law.missing_articles.length : 0;
  const count = view.items.filter((other) => other.kind === item.kind).length + missing;
  document.getElementById('kicker').textContent = kindName(item.kind) + ' (' + item.number + ')';
  title.textContent = item.name;
  title.classList.toggle('long', item.name.length > 70);
  document.getElementById('place').textContent = kindName(item.kind) + ' ' + item.number + ' ' + LAW_TEXT.of + ' ' + count;
  showText(item.part.lines);
  document.getElementById('lines').prepend(...createItemNotes(item));
  document.getElementById('previous').disabled = view.at === 0;
  document.getElementById('next').disabled = view.at === view.items.length - 1;
  view.rows.forEach((row, index) => row.setAttribute('aria-current', index === view.at));
}

// Let the new article slide in from the side it comes from.
function playTurn(forward) {
  const element = document.querySelector('.view'), side = forward ? -1 : 1;
  const frames = prefersReducedMotion() ? [{ opacity: 0 }, { opacity: 1 }]
    : [{ opacity: 0, transform: 'translateX(' + side * 22 + 'px)' }, { opacity: 1, transform: 'none' }];
  element.getAnimations().forEach((animation) => animation.id === 'turn' && animation.cancel());
  element.animate(frames, { id: 'turn', duration: 360, easing: 'cubic-bezier(.23,1,.32,1)' });
}

// Open or close the list on a small screen.
function setListOpen(open) {
  document.getElementById('fold').classList.toggle('open', open);
  document.querySelector('.pickart').setAttribute('aria-expanded', open);
}

// Keep the open article in the address and in the language switch.
function writeAddress() {
  const hash = '#' + view.items[view.at].id;
  history.replaceState(null, '', location.pathname + hash);
  writeLanguageLinks(view.law.doc_id, hash);
}

// Show another entry, chosen by its position in the law.
function openItem(index) {
  if (index < 0 || index >= view.items.length || index === view.at) return setListOpen(false);
  const forward = index > view.at, text = document.querySelector('.text');
  view.at = index;
  showItem();
  setListOpen(false);
  writeAddress();
  playTurn(forward);
  centreList();
  if (text.getBoundingClientRect().top < 0) text.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
}

// Position of the entry asked for in the address, such as #art-29 or ?article=29, or -1.
function itemFromAddress() {
  const asked = location.hash.slice(1) || new URLSearchParams(location.search).get('article') || '';
  if (!asked) return -1;
  const id = decodeAddress(asked).replace(view.law.doc_id + '-', '');
  return view.items.findIndex((item) => item.id === (/^\d+$/.test(id) ? 'art-' + id : id));
}

// Buttons, search, batches and links to another article.
function setupControls() {
  document.getElementById('previous').addEventListener('click', () => openItem(view.at - 1));
  document.getElementById('next').addEventListener('click', () => openItem(view.at + 1));
  document.getElementById('art').addEventListener('input', (event) => searchList(event.target.value));
  document.querySelector('.pickart').addEventListener('click', () => {
    setListOpen(!document.getElementById('fold').classList.contains('open'));
    centreList();
  });
  const more = document.getElementById('show-more');
  more.textContent = LAW_TEXT.more;
  more.addEventListener('click', showNextBatch);
  new IntersectionObserver(([entry]) => { if (entry.isIntersecting) showNextBatch(); }, { rootMargin: '600px' })
    .observe(document.getElementById('more'));
  window.addEventListener('hashchange', () => {
    const index = itemFromAddress();
    if (index >= 0) openItem(index);
  });
}

// Show the whole page of a law that has its text.
function showLaw(law) {
  view.law = law;
  view.items = listItems(law);
  showFacts(law);
  showLawNotes(law);
  showList();
  const asked = itemFromAddress();
  view.at = Math.max(asked, 0);
  document.querySelector('main').hidden = false;
  document.getElementById('official-link').href = officialAddress(law.official_link);
  showItem();
  setupControls();
  document.fonts.ready.then(centreList);
  if (asked < 0) return;
  writeAddress();
  document.querySelector('.text').scrollIntoView();
}

// Say in plain words why a stopped law has no text here.
function writeReason(reasons) {
  if (reasons.some((reason) => reason.includes('without an article number'))) return LAW_TEXT.noNumbers;
  const empty = reasons.find((reason) => reason.startsWith('article without text'));
  return empty ? LAW_TEXT.noText(empty.split(':')[1].trim()) : LAW_TEXT.otherReason;
}

// Show the short page of a stopped law: the reason and the official link.
function showStopped(law) {
  document.getElementById('reasons').append(createElement('p', '', writeReason(law.reasons)),
    createElement('p', '', LAW_TEXT.readOfficial));
  document.getElementById('stopped-link').href = officialAddress(law.official_link);
  document.getElementById('stopped').hidden = false;
}

// Say that the law did not load.
function showLoadError(error) {
  console.error(error);
  const message = document.getElementById('loading-error');
  message.textContent = LAW_TEXT.loadError;
  message.hidden = false;
}

// Load the law of this address and show it.
async function startLawPage() {
  setupMenu();
  const law = await fetchLaw(docIdFromAddress());
  showCover(law);
  if (law.stopped) showStopped(law);
  else showLaw(law);
}

startLawPage().catch(showLoadError);

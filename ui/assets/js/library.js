// Library page: the shelf as category chooser, the search box and the table of laws.

// Rows shown at first and added by each "show more".
const PAGE_SIZE = 10;

// What the page is showing now.
const view = { category: 1, query: '', shown: PAGE_SIZE, laws: [], books: [] };

// Text of one law that the search box looks in.
function buildSearchText(law) {
  const english = LANG === 'en' ? ' ' + TEXT.lawHead(law) : '';
  return normalizeText(law.short_name + ' ' + TEXTS.ar.lawHead(law) + english);
}

// The words typed in the search box.
function searchWords() {
  return normalizeText(view.query).trim().split(/\s+/).filter(Boolean);
}

// Laws to list: matches of the search in all the library, or the chosen category.
function findLaws(words) {
  if (words.length) return view.laws.filter((law) => words.every((word) => law.searchText.includes(word)));
  return view.laws.filter((law) => law.category === CATEGORIES[view.category]);
}

// Address of a law: its page here, or the official site when its text was stopped.
function lawAddress(law) {
  if (!law.stopped) return PREFIX + '/law/' + encodeURIComponent(law.doc_id);
  return LANG === 'en' ? law.official_link.replace('/ar/', '/en/') : law.official_link;
}

// Make the first cell of a row: spine colour, law name and number.
function createNameLink(law) {
  const link = createElement('a', 'name');
  link.href = lawAddress(law);
  const spine = createElement('span');
  spine.setAttribute('aria-hidden', 'true');
  spine.style.cssText = 'flex:none;width:9px;height:46px;border-radius:2px;background:' + TINTS[CATEGORIES.indexOf(law.category)];
  const name = createElement('strong', '', law.short_name);
  name.lang = 'ar';
  name.dir = 'rtl';
  name.style.textAlign = LANG === 'en' ? 'left' : 'right';
  const head = createElement('span', '', TEXT.lawHead(law));
  head.style.cssText = 'font-size:15px;color:#55605D';
  const words = createElement('span');
  words.style.minWidth = '0';
  words.append(name, head);
  link.append(spine, words);
  return link;
}

// The words of the status column.
function statusText(law) {
  if (law.stopped) return TEXT.stopped;
  const state = lawState(law);
  return state === 'active' && law.modified ? TEXT.amended : TEXT[state];
}

// Make one row of the table.
function createRow(law) {
  const row = createElement('tr'), nameCell = createElement('td');
  nameCell.append(createNameLink(law));
  const cells = [law.year || TEXT.unknownYear, law.article_count ?? '—', statusText(law)];
  row.append(nameCell, ...cells.map((value) => createElement('td', 'n', value)));
  return row;
}

// Press the book of the chosen category, unless a search is running.
function markChosenBook() {
  view.books.forEach((book, index) => book.setAttribute('aria-pressed', !view.query.trim() && index === view.category));
}

// Write the heading, the count and the rows, keeping the rows already on screen.
function renderList() {
  const words = searchWords(), found = findLaws(words), body = document.querySelector('#table tbody');
  document.getElementById('heading').textContent = words.length ? TEXT.searchResults : categoryName(view.category);
  document.getElementById('tally').textContent = TEXT.tally(found.length, view.laws.length);
  body.append(...found.slice(body.children.length, view.shown).map(createRow));
  document.getElementById('table').hidden = !found.length;
  document.getElementById('none').hidden = !(words.length && !found.length);
  document.getElementById('more').hidden = found.length <= view.shown;
}

// Start the list again after the category or the search changed.
function restartList() {
  view.shown = PAGE_SIZE;
  document.querySelector('#table tbody').replaceChildren();
  document.getElementById('wipe').hidden = !view.query;
  markChosenBook();
  renderList();
}

// On small screens the shelf scrolls sideways: bring the chosen book into view.
function revealChosenBook(behavior) {
  const box = document.querySelector('.wrap'), book = view.books[view.category];
  if (getComputedStyle(box).overflowX !== 'auto') return;
  const bookBox = book.getBoundingClientRect(), shelfBox = box.getBoundingClientRect();
  box.scrollBy({ left: bookBox.left + bookBox.width / 2 - shelfBox.left - shelfBox.width / 2, behavior });
}

// Let the new heading and table come in softly.
function playTurn() {
  const frames = prefersReducedMotion() ? [{ opacity: 0 }, { opacity: 1 }]
    : [{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'none' }];
  document.querySelectorAll('.turn').forEach((element) => {
    element.getAnimations().forEach((animation) => animation.id === 'turn' && animation.cancel());
    element.animate(frames, { id: 'turn', duration: 340, easing: 'cubic-bezier(.23,1,.32,1)' });
  });
}

// Show another category, clearing the search and keeping it in the address.
function chooseCategory(index) {
  const changed = index !== view.category;
  view.category = index;
  view.query = document.getElementById('find').value = '';
  history.replaceState(null, '', '?cat=' + index);
  restartList();
  if (!changed) return;
  playTurn();
  revealChosenBook(prefersReducedMotion() ? 'auto' : 'smooth');
}

// Search while typing, clear with the cross, and add rows with "show more".
function setupControls() {
  const find = document.getElementById('find');
  find.addEventListener('input', () => { view.query = find.value; restartList(); });
  document.getElementById('wipe').addEventListener('click', () => {
    view.query = find.value = '';
    restartList();
    find.focus();
  });
  document.getElementById('show-more').addEventListener('click', () => { view.shown += PAGE_SIZE; renderList(); });
}

// The category asked for in the address, when it is a real one.
function categoryFromAddress() {
  const asked = new URLSearchParams(location.search).get('cat');
  const index = Number(asked);
  return asked !== null && Number.isInteger(index) && CATEGORIES[index] ? index : view.category;
}

// Load the laws, then write the counts and the list.
async function showLaws() {
  view.laws = (await fetchLaws()).map((law) => ({ ...law, searchText: buildSearchText(law) }));
  fillBookCounts(view.books, countByCategory(view.laws));
  restartList();
}

// Set up the library page.
function startLibraryPage() {
  view.category = categoryFromAddress();
  view.books = buildShelf(document.querySelector('.scene'), chooseCategory);
  markChosenBook();
  revealChosenBook('auto');
  setupMenu();
  setupControls();
  showLaws().catch((error) => {
    console.error(error);
    document.getElementById('tally').textContent = TEXT.loadError;
  });
}

startLibraryPage();

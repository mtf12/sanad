// Home page: the shelf, the question box, the four steps and the sections that rise into view.

// Card colour of each of the four steps.
const STEP_COLORS = ['#4F6A93', '#5A6041', '#7A3A3D', '#4A3850'];

// Open the library on one category.
function openCategory(index) {
  location.href = PREFIX + '/library?cat=' + index;
}

// Keep the question for the chat page and go there, so it never appears in an address.
function askQuestion(question) {
  sessionStorage.setItem('sanad-question', question);
  location.href = PREFIX + '/chat';
}

// Make one of the six books of the phone shelf.
function createPhoneBook(box, index) {
  const [title, nameStyle] = PHONE_SPINES[LANG][index];
  const book = createLayer('button', 'pb', box, createLayer('span', 't', nameStyle, title), createElement('span', 'n'));
  book.type = 'button';
  book.addEventListener('click', () => openCategory(index));
  return book;
}

// Make one category chip of the small screen row.
function createChip(index) {
  const chip = createElement('button', 'p', categoryName(index));
  chip.type = 'button';
  chip.addEventListener('click', () => openCategory(index));
  return chip;
}

// Put the books on both shelves and the chips under them.
function buildHomeShelves() {
  const books = buildShelf(document.querySelector('.wide .scene'), openCategory);
  const phoneBooks = PHONE_BOXES.map(createPhoneBook);
  document.querySelector('.win').append(...phoneBooks);
  const chips = CATEGORIES.map((category, index) => createChip(index));
  document.querySelector('.cats').append(...chips);
  return { books, phoneBooks, chips };
}

// Load the laws and write the real counts on books and chips.
async function showCounts({ books, phoneBooks, chips }) {
  const counts = countByCategory(await fetchLaws());
  fillBookCounts(books, counts);
  phoneBooks.forEach((book, index) => {
    book.querySelector('.n').textContent = PHONE_SPINES[LANG][index][0] ? counts[index] : '';
    book.setAttribute('aria-label', TEXT.bookLabel(categoryName(index), counts[index]));
  });
  chips.forEach((chip, index) => { chip.textContent = categoryName(index) + ' · ' + counts[index]; });
}

// Send the typed question, or the example written in the empty box.
function setupQuestionBoxes() {
  document.querySelectorAll('.askbar').forEach((form) => form.addEventListener('submit', (event) => {
    event.preventDefault();
    const input = form.querySelector('input');
    askQuestion(input.value.trim() || input.placeholder);
  }));
  document.querySelectorAll('.tries button').forEach((button) => button.addEventListener('click', () => askQuestion(button.textContent)));
}

// Show one of the four steps: its tab, its sentence, its card and its colour.
function showStep(chosen) {
  document.querySelectorAll('[role=tab]').forEach((tab, index) => {
    tab.setAttribute('aria-selected', index === chosen);
    tab.tabIndex = index === chosen ? 0 : -1;
    tab.style.color = index === chosen ? '#16211F' : '#75807D';
  });
  [document.querySelectorAll('.stack > p'), document.querySelectorAll('.card > div')].forEach((panes) => panes.forEach((pane, index) => {
    pane.classList.toggle('past', index < chosen);
    pane.classList.toggle('next', index > chosen);
    pane.setAttribute('aria-hidden', index !== chosen);
  }));
  const card = document.querySelector('.card');
  card.style.background = STEP_COLORS[chosen];
  card.setAttribute('aria-labelledby', 'step' + chosen);
}

// Choose a step by pressing its tab or moving with the arrow keys.
function setupSteps() {
  const tabs = [...document.querySelectorAll('[role=tab]')];
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => showStep(index));
    tab.addEventListener('keydown', (event) => {
      const move = TEXT.nextStepKeys[event.key];
      if (!move) return;
      event.preventDefault();
      const chosen = (index + move + tabs.length) % tabs.length;
      showStep(chosen);
      tabs[chosen].focus();
    });
  });
}

// Sections below the fold rise once, as they come into sight.
function riseOnSight() {
  const eye = new IntersectionObserver((seen) => seen.forEach((entry) => {
    if (!entry.isIntersecting) return;
    entry.target.classList.remove('wait');
    eye.unobserve(entry.target);
  }), { rootMargin: '0px 0px -9% 0px', threshold: 0.12 });
  document.querySelectorAll('.rise').forEach((section) => {
    if (section.getBoundingClientRect().top <= innerHeight * 0.92) return;
    section.classList.add('wait');
    eye.observe(section);
  });
}

// Pressing the logo on the home page only scrolls back to the top.
function setupLogo() {
  document.querySelector('.logo').addEventListener('click', (event) => {
    event.preventDefault();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  });
}

// Set up the home page.
function startHomePage() {
  const shelves = buildHomeShelves();
  setupMenu();
  setupLogo();
  setupQuestionBoxes();
  setupSteps();
  riseOnSight();
  showCounts(shelves).catch((error) => console.error(error));
}

startHomePage();

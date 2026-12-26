// Build the books of the shelf from their layer positions.

// Make one layer of a book and put its inner layers in it.
function createLayer(tag, className, style, ...children) {
  const layer = createElement(tag, className);
  if (style) layer.style.cssText = style;
  layer.append(...children);
  return layer;
}

// The part of a book that rises: its top pages, face, spine title and count.
function createRisingPart(book, title, nameStyle) {
  const top = createLayer('span', 'top', book.top, createLayer('b', '', book.topa), createLayer('b', 'old', book.topr));
  const low = createLayer('span', 'low', book.low, createLayer('b', '', book.lowa), createLayer('b', 'old', book.lowr));
  const shade = createLayer('span', 'shade', '', createLayer('b', '', book.shade), createLayer('b', 'old', book.shader));
  const face = createLayer('i', 'face', book.seen, createLayer('b', 'cut', book.cut), shade, createLayer('b', 'cut line', book.cut));
  const name = createLayer('span', '', nameStyle, title);
  const volume = createLayer('span', 'vol', '', face, createLayer('i', 'rib', book.rib), createLayer('span', 'sp', '', name),
    createElement('span', 'num'));
  return createLayer('span', 'up', '', createLayer('i', 'keep', book.keep, top, low), volume);
}

// Make one whole book that can be pressed with the mouse or the keyboard.
function createBook(book, [title, , nameStyle], choose) {
  const hole = createLayer('i', 'hole', book.hole, createLayer('b', 'dusk', book.dusk));
  const element = createLayer('div', 'bk', book.box, hole, createLayer('i', 'glow', book.glow),
    createLayer('i', 'pair', '', createLayer('b', '', book.pair)), createRisingPart(book, title, nameStyle),
    ...book.hits.map((style) => createLayer('b', 'hit', style)));
  element.setAttribute('role', 'button');
  element.tabIndex = 0;
  element.addEventListener('click', choose);
  element.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' && event.key !== ' ') return;
    event.preventDefault();
    choose();
  });
  return element;
}

// Put the sixteen books on a shelf and return them in category order.
function buildShelf(scene, choose) {
  const books = BOOKS.map((book, index) => createBook(book, SPINES[LANG][index], () => choose(index)));
  scene.append(...books);
  return books;
}

// Name of a category as written in the headings of this language.
function categoryName(index) {
  return SPINES[LANG][index][1];
}

// Count the laws of every category, in shelf order.
function countByCategory(laws) {
  return CATEGORIES.map((category) => laws.filter((law) => law.category === category).length);
}

// Write the real number of laws on every book.
function fillBookCounts(books, counts) {
  books.forEach((book, index) => {
    book.querySelector('.num').textContent = counts[index];
    book.setAttribute('aria-label', TEXT.bookLabel(categoryName(index), counts[index]));
  });
}

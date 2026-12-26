// Draw the text of a law: paragraphs and tables in batches, used by the law page and the chat panel.

// Usual width of a table column in pixels, shared out by the length of the text.
const USUAL_COLUMN = 110;

// Narrowest a table column may get, and the pixels of one digit and of a cell's padding.
const MIN_COLUMN = 90, DIGIT_WIDTH = 10, CELL_PADDING = 22;

// A number with its separators, as written in a table cell.
const NUMBER = /[\d٠-٩][\d٠-٩.,\/\-:%]*/g;

// The official page in the language of the visitor.
function officialAddress(address) {
  return LANG === 'en' ? address.replace('/ar/', '/en/') : address;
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
function createTablePiece(block, from, count, boxClass) {
  const box = createElement('div', boxClass), table = createElement('table'), columns = createElement('colgroup');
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

// Give every table of the lines its column widths.
function measureBlocks(lines) {
  return lines.map((line) => typeof line === 'string' ? line : { table: line.table, widths: measureColumns(line.table) });
}

// Draw the next paragraphs and table rows of the blocks and remember in the state where it stopped.
function takeBatch(state, size, tableClass) {
  const pieces = [];
  let room = size;
  while (room > 0 && state.block < state.blocks.length) {
    const block = state.blocks[state.block];
    if (typeof block === 'string') {
      pieces.push(createParagraph(block));
      room -= 1;
      state.block += 1;
      continue;
    }
    const count = Math.min(room, block.table.rows.length - state.row);
    pieces.push(createTablePiece(block, state.row, count, tableClass));
    room -= Math.max(count, 1);
    state.row += count;
    if (state.row >= block.table.rows.length) {
      state.row = 0;
      state.block += 1;
    }
  }
  return pieces;
}

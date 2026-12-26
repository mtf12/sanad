// What every page needs: texts of both languages, loading the laws, the menu and page transitions.

// Language of this page, taken from its html tag.
const LANG = document.documentElement.lang;

// Start of every page address in this language.
const PREFIX = LANG === 'en' ? '/en' : '';

// Every text written by script, per language.
const TEXTS = {
  ar: {
    openMenu: 'فتح القائمة', closeMenu: 'إغلاق القائمة', searchResults: 'نتائج البحث', unknownYear: 'غير مذكورة',
    active: 'ساري', amended: 'ساري · معدّل', repealed: 'مُلغى', notYet: 'لم يبدأ بعد', stopped: 'على الموقع الرسمي', loadError: 'تعذّر تحميل القوانين. حدّث الصفحة.',
    bookLabel: (name, count) => name + '، ' + count + ' ' + arabicWord(count, ['تشريعًا', 'تشريعًا', 'تشريعات', 'تشريعًا']),
    tally: (found, all) => found + ' من ' + all + ' تشريعًا',
    lawHead: (law) => law.type + (law.number ? ' رقم (' + law.number + ')' : '') + (law.year ? ' لسنة ' + law.year : ''),
    nextStepKeys: { ArrowDown: 1, ArrowLeft: 1, ArrowUp: -1, ArrowRight: -1 },
  },
  en: {
    openMenu: 'Open menu', closeMenu: 'Close menu', searchResults: 'Search results', unknownYear: 'Not stated',
    active: 'Active', amended: 'Active · amended', repealed: 'Repealed', notYet: 'Not yet', stopped: 'On the official site',
    loadError: 'The laws could not be loaded. Reload the page.',
    bookLabel: (name, count) => name + ', ' + count + ' laws',
    tally: (found, all) => found + ' of ' + all + ' laws',
    lawHead: (law) => englishLawType(law.type) + (law.number ? ' No. (' + law.number + ')' : '') + (law.year ? ' of ' + law.year : ''),
    nextStepKeys: { ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1 },
  },
};

// Texts of this page.
const TEXT = TEXTS[LANG];

// English name of an Arabic legislation type.
function englishLawType(type) {
  const names = {
    'قرار مجلس الوزراء': 'Cabinet Resolution', 'مرسوم بقانون اتحادي': 'Federal Decree by Law', 'قانون اتحادي': 'Federal Law',
    'مرسوم اتحادي': 'Federal Decree', 'قرار وزاري': 'Ministerial Resolution', 'قرار رئيس الدولة': 'Presidential Resolution',
    'قرار وزير الصحة': 'Minister of Health Resolution', 'قرار المجلس الأعلى للاتحاد': 'Federal Supreme Council Resolution',
  };
  return names[type] || type;
}

// The Arabic word that follows a count: for one, two, three to ten, or more.
function arabicWord(count, [one, two, few, many]) {
  const rest = count % 100;
  return count === 1 ? one : count === 2 ? two : count === 0 || (rest >= 3 && rest <= 10) ? few : many;
}

// Make Arabic and English text comparable: no marks, one form of each letter, Latin digits.
function normalizeText(text) {
  return String(text).toLowerCase().replace(/[\u064B-\u0652()]/g, '').replace(/[أإآ]/g, 'ا').replace(/ة/g, 'ه')
    .replace(/ى/g, 'ي').replace(/[٠-٩]/g, (digit) => '٠١٢٣٤٥٦٧٨٩'.indexOf(digit));
}

// True when the date has not come yet.
function isFuture(date) {
  return Boolean(date) && date > new Date().toISOString().slice(0, 10);
}

// Whether a law is repealed, not yet in force or active today.
function lawState(law) {
  if (law.repealed_by && !isFuture(law.repealed_by.date)) return 'repealed';
  return isFuture(law.effective_date) ? 'notYet' : 'active';
}

// Make an element with a class and plain text.
function createElement(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

// Ask the server for the list of laws.
async function fetchLaws() {
  const response = await fetch('/laws');
  if (!response.ok) throw new Error('GET /laws failed with status ' + response.status);
  return response.json();
}

// True when the visitor asked for less movement.
function prefersReducedMotion() {
  return matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// Open and close the small screen menu, also by Escape or a press outside it.
function setupMenu() {
  const nav = document.querySelector('.nav'), menu = nav.querySelector('.menu'), burger = nav.querySelector('.burger');
  const setOpen = (open) => {
    menu.hidden = !open;
    burger.setAttribute('aria-expanded', open);
    burger.setAttribute('aria-label', open ? TEXT.closeMenu : TEXT.openMenu);
  };
  burger.addEventListener('click', () => setOpen(menu.hidden));
  menu.addEventListener('click', () => setOpen(false));
  document.addEventListener('keydown', (event) => { if (event.key === 'Escape') setOpen(false); });
  document.addEventListener('pointerdown', (event) => {
    if (menu.hidden || nav.contains(event.target)) return;
    setOpen(false);
    swallowNextClick();
  });
}

// Cancel the click that belongs to the press which only closed the menu.
function swallowNextClick() {
  const eat = (event) => { event.preventDefault(); event.stopPropagation(); };
  document.addEventListener('click', eat, { capture: true, once: true });
  setTimeout(() => document.removeEventListener('click', eat, true), 500);
}

// A press while the page is still moving ends the move at once and still counts.
function keepPressDuringTransition(transition) {
  const press = (event) => {
    if (event.target !== document.documentElement) return;
    transition.skipTransition();
    transition.finished.then(() => repeatPress(event.clientX, event.clientY));
  };
  document.addEventListener('click', press, true);
  transition.finished.catch(() => {}).then(() => document.removeEventListener('click', press, true));
}

// Press whatever now stands at this point of the screen.
function repeatPress(x, y) {
  const element = document.elementFromPoint(x, y), hit = element && element.closest('a,button,input,textarea,summary,[role=button]');
  if (!hit) return;
  if (hit.matches('input,textarea')) hit.focus({ preventScroll: true });
  else hit.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: x, clientY: y }));
}

// Arriving from another page: skip the first visit animation and keep presses working.
window.addEventListener('pagereveal', (event) => {
  if (!event.viewTransition) return;
  document.querySelector('.first')?.classList.remove('first');
  keepPressDuringTransition(event.viewTransition);
});

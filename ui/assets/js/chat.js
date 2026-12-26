// Chat page, new question: the question box, the examples and the theme. Answers are not built yet.

// Every text of the chat page written by script, per language.
const CHAT_TEXT = {
  ar: {
    dark: 'المظهر الداكن', light: 'المظهر الفاتح', browse: 'تصفّح مكتبة القوانين',
    notYet: 'الإجابة عن الأسئلة غير متاحة بعد، ويمكنك قراءة نصوص القوانين في المكتبة.',
  },
  en: {
    dark: 'Dark theme', light: 'Light theme', browse: 'Browse the law library',
    notYet: 'Answering questions is not available yet; you can read the texts of the laws in the library.',
  },
}[LANG];

// Make the question as the visitor wrote it and the reply under it.
function createTurn(question) {
  const turn = createElement('div', 'turn'), reply = createElement('article', 'reply');
  const said = createElement('div', 'said', question);
  said.dir = 'auto';
  const link = createElement('a', 'p quiet', CHAT_TEXT.browse);
  link.href = PREFIX + '/library';
  reply.append(createElement('p', '', CHAT_TEXT.notYet), link);
  turn.append(said, reply);
  return turn;
}

// Empty the question box, or fit its height to what is written in it.
function fitQuestionBox(field) {
  field.style.height = '';
  if (field.value) field.style.height = Math.min(172, Math.max(52, field.scrollHeight)) + 'px';
  document.querySelector('.go').setAttribute('aria-disabled', !field.value.trim());
}

// Add a question to the conversation and scroll to it.
function ask(question) {
  const field = document.getElementById('ask'), turn = createTurn(question);
  document.querySelector('.hello').hidden = true;
  document.querySelector('.thread').append(turn);
  field.value = '';
  fitQuestionBox(field);
  document.querySelector('.talk').scrollTo({ top: turn.offsetTop - 24, behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
}

// Send by the button or Enter; Shift and Enter start a new line.
function setupQuestionBox() {
  const form = document.querySelector('.bar'), field = document.getElementById('ask');
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (field.value.trim()) ask(field.value.trim());
    else field.focus();
  });
  field.addEventListener('input', () => fitQuestionBox(field));
  field.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    form.requestSubmit();
  });
}

// Ask an example question, or start again with an empty conversation.
function setupButtons() {
  document.querySelectorAll('.try').forEach((button) => button.addEventListener('click', () => ask(button.textContent)));
  document.querySelector('.fresh').addEventListener('click', () => {
    const field = document.getElementById('ask');
    document.querySelector('.thread').replaceChildren();
    document.querySelector('.hello').hidden = false;
    field.value = '';
    fitQuestionBox(field);
    field.focus();
  });
}

// Switch between the light and the dark colours.
function setupTheme() {
  const page = document.querySelector('.chat');
  const round = document.querySelector('.theme'), row = document.querySelector('.theme-row');
  const flip = () => {
    const dark = page.classList.toggle('dark');
    page.classList.toggle('light', !dark);
    const label = dark ? CHAT_TEXT.light : CHAT_TEXT.dark;
    round.setAttribute('aria-label', label);
    row.textContent = label;
  };
  round.addEventListener('click', flip);
  row.addEventListener('click', flip);
}

// Ask the question typed on the home page, once.
function askCarriedQuestion() {
  const question = sessionStorage.getItem('sanad-question');
  sessionStorage.removeItem('sanad-question');
  if (question) ask(question);
}

// Set up the chat page.
function startChatPage() {
  setupMenu();
  setupQuestionBox();
  setupButtons();
  setupTheme();
  askCarriedQuestion();
}

startChatPage();

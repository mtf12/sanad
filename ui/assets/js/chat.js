// Chat page: ask a question, show the checked answer word by word and keep the conversation.

// Milliseconds of one word, and the longest time the whole answer may take.
const WORD_MS = 40, REVEAL_LIMIT_MS = 4000;

// Which of the three waiting sentences each stage of the server shows.
const STAGE_SENTENCE = { understand: 0, search: 1, write: 1, check: 2 };

// Names under which the browser keeps the conversation and the question from the home page.
const CONVERSATION_KEY = 'sanad-conversation', CARRIED_KEY = 'sanad-question';

// Every text of the chat page written by script, per language.
const CHAT_TEXTS = {
  ar: {
    dark: 'المظهر الداكن', light: 'المظهر الفاتح', browse: 'تصفّح مكتبة القوانين',
    stages: ['يصوغ السؤال بلغة القانون', 'يقرأ المواد الأقرب إلى سؤالك', 'يراجع الأرقام على النص الأصلي'],
    unreachable: 'تعذّر الوصول إلى سند الآن.',
    saved: 'سؤالك محفوظ هنا. تحقّق من اتصالك بالإنترنت ثم أعد المحاولة.', again: 'إعادة المحاولة',
    article: 'المادة', annex: 'الملحق', clause: 'بند', comma: '،', readLaw: 'قراءة القانون كاملًا', official: 'الصفحة الرسمية',
    copy: 'نسخ', copied: 'تم النسخ', copyFailed: 'تعذّر النسخ', helpful: 'مفيد', unhelpful: 'غير مفيد',
    authority: (name) => 'الجهة المختصة هي ' + name + '.',
  },
  en: {
    dark: 'Dark theme', light: 'Light theme', browse: 'Browse the law library',
    stages: ['Putting the question in legal terms', 'Reading the closest articles',
      'Checking the numbers against the original text'],
    unreachable: 'Sanad cannot be reached right now.',
    saved: 'Your question is saved here. Check your internet connection, then try again.', again: 'Try again',
    article: 'Article', annex: 'Annex', clause: 'clause', comma: ',', readLaw: 'Read the full law', official: 'Official page',
    copy: 'Copy', copied: 'Copied', copyFailed: 'Could not copy', helpful: 'Helpful', unhelpful: 'Not helpful',
    authority: (name) => 'The authority in charge is ' + name + '.',
  },
};

// The texts in the language of the page.
const CHAT_TEXT = CHAT_TEXTS[LANG];

// The request of the question being answered, or null when the page is free.
const chat = { running: null };

// Make a copy of a piece of markup written in the page.
function copyTemplate(id) {
  return document.getElementById(id).content.firstElementChild.cloneNode(true);
}

// Make a button in the style of the design.
function createButton(className, text, onPress) {
  const button = createElement('button', 'p ' + className, text);
  button.type = 'button';
  button.addEventListener('click', onPress);
  return button;
}

// Make a quiet link; an outside one carries the arrow.
function createQuietLink(address, text, outside) {
  const link = createElement('a', 'p quiet', text);
  link.href = address;
  if (outside) link.append(copyTemplate('arrow-icon'));
  return link;
}

// Make a row of buttons or links.
function createRowOf(children) {
  const row = createElement('div', 'row-of');
  row.append(...children);
  return row;
}

// Make the question as the visitor wrote it, with room for the reply under it.
function createTurn(question) {
  const turn = createElement('div', 'turn'), said = createElement('div', 'said', question);
  said.dir = 'auto';
  turn.append(said);
  document.querySelector('.hello').hidden = true;
  document.querySelector('.thread').append(turn);
  return turn;
}

// Put a new reply under the question in place of the one before.
function setReply(turn, reply) {
  if (turn.children[1]) turn.children[1].replaceWith(reply);
  else turn.append(reply);
}

// Bring the start of a turn to the top of the conversation.
function scrollToTurn(turn) {
  const behavior = prefersReducedMotion() ? 'auto' : 'smooth';
  document.querySelector('.talk').scrollTo({ top: turn.offsetTop - 24, behavior });
}

// Show the moving books and the first waiting sentence.
function showWaiting(turn) {
  const wait = copyTemplate('wait-mark');
  wait.lastElementChild.textContent = CHAT_TEXT.stages[0];
  setReply(turn, wait);
  return (stage) => { wait.lastElementChild.textContent = CHAT_TEXT.stages[STAGE_SENTENCE[stage] ?? 0]; };
}

// Show that the question was not answered, with the button to ask it again when that can help.
function showFailure(turn, question, failure) {
  const reply = createElement('article', 'reply');
  reply.setAttribute('role', 'alert');
  reply.append(createElement('p', 'd lead', failure.message || CHAT_TEXT.unreachable));
  if (!failure.message) reply.append(createElement('p', 'body', CHAT_TEXT.saved));
  if (failure.retry) reply.append(createRowOf([createButton('quiet', CHAT_TEXT.again, () => answerTurn(turn, question))]));
  setReply(turn, reply);
}

// Join the words of one part of the answer.
function joinWords(words, part) {
  return words.filter((word) => word.part === part).map((word) => word.text);
}

// The sentence naming the competent authority, after the words of the server.
function addAuthority(words, done) {
  if (!done.authority) return words;
  const sentence = CHAT_TEXTS[done.language].authority(done.authority.name).split(' ');
  return [...words, ...sentence.map((text) => ({ part: 'body', text }))];
}

// Add the words one by one, never longer than the limit; all at once with reduced motion.
function revealWords(queue, turn) {
  const write = ([element, text]) => element.append((element.textContent ? ' ' : '') + text);
  if (prefersReducedMotion()) queue.forEach(write);
  if (prefersReducedMotion() || !queue.length) return Promise.resolve();
  const step = Math.min(WORD_MS, REVEAL_LIMIT_MS / queue.length), started = performance.now();
  let shown = 0;
  return new Promise((finish) => {
    const timer = setInterval(() => {
      const due = Math.min(queue.length, Math.floor((performance.now() - started) / step) + 1);
      while (shown < due) write(queue[shown++]);
      if (shown < queue.length && turn.isConnected) return;
      clearInterval(timer);
      finish();
    }, 20);
  });
}

// Make the empty lead and body and show the words in them.
async function writeAnswer(turn, reply, words, animate) {
  const queue = [];
  [['lead', 'd lead'], ['body', 'body']].forEach(([part, className]) => {
    const texts = joinWords(words, part);
    if (!texts.length) return;
    const paragraph = createElement('p', className);
    paragraph.dir = 'auto';
    reply.append(paragraph);
    queue.push(...texts.map((text) => [paragraph, text]));
  });
  if (animate) return revealWords(queue, turn);
  queue.forEach(([element, text]) => element.append((element.textContent ? ' ' : '') + text));
}

// Name a source by its article number, or as the annex of its law.
function sourceName(source) {
  if (source.article_number) return CHAT_TEXT.article + ' ' + source.article_number;
  const annex = source.article_id.match(/-annex-(\d+)$/);
  return annex ? CHAT_TEXT.annex + ' ' + annex[1] : CHAT_TEXT.annex;
}

// The number of an article for a button, with its law when the answer cites several laws.
function citationLabel(source, index, sources) {
  const several = new Set(sources.map((other) => other.doc_id)).size > 1;
  const follows = index > 0 && sources[index - 1].article_id === source.article_id;
  const named = /^\d+$/.test(source.clause) || (LANG === 'ar' && !follows);
  const clause = source.clause && (named ? CHAT_TEXT.clause + ' ' + source.clause : source.clause);
  if (follows && clause) return clause;
  const law = several ? source.doc_id.split('-').slice(-2).join('/') : '';
  return [sourceName(source), clause, law].filter(Boolean).join(' · ');
}

// Make one button for every different article and clause that can be shown.
function createCitations(sources) {
  const shown = sources.filter((source) => source.article_id && source.doc_id);
  const unique = [...new Map(shown.map((source) => [sourceKey(source), source])).values()];
  return unique.map((source, index) => {
    const button = createButton('cite', citationLabel(source, index, unique), () => openArticle(source));
    button.dataset.key = sourceKey(source);
    button.setAttribute('aria-pressed', 'false');
    return button;
  });
}

// The links of a reply that has no article to show: the authority, the law or the library.
function createLinks(answer) {
  const { status, authority } = answer.done, links = [];
  if (status === 'article_not_found') {
    const law = answer.citations[0];
    if (law?.doc_id) links.push(createQuietLink(PREFIX + '/law/' + encodeURIComponent(law.doc_id), CHAT_TEXT.readLaw));
    if (safeLink(law?.link)) links.push(createQuietLink(officialAddress(law.link), CHAT_TEXT.official, true));
  }
  if (status === 'not_found') {
    if (safeLink(authority?.link)) links.push(createQuietLink(authority.link, authority.name, true));
    links.push(createQuietLink(PREFIX + '/library', CHAT_TEXT.browse));
  }
  return links;
}

// The text that the copy button puts on the clipboard.
function copyText(reply, answer) {
  const text = [...reply.querySelectorAll('.lead, .body')].map((paragraph) => paragraph.textContent).join(' ');
  const source = answer.citations.find((entry) => entry.article_id);
  if (!source) return text;
  return text + ' (' + sourceName(source) + CHAT_TEXT.comma + ' ' + source.law_name + ')';
}

// Make the copy button, which says for a moment whether it worked.
function createCopyButton(reply, answer) {
  const label = createElement('span', '', CHAT_TEXT.copy);
  const button = createButton('act', '', async () => {
    try {
      await navigator.clipboard.writeText(copyText(reply, answer));
      label.textContent = CHAT_TEXT.copied;
    } catch (error) {
      console.warn(error);
      label.textContent = CHAT_TEXT.copyFailed;
    }
    setTimeout(() => { label.textContent = CHAT_TEXT.copy; }, 1600);
  });
  button.append(copyTemplate('copy-icon'), label);
  return button;
}

// Save the judgement of an answer; the button is released when saving fails.
async function sendFeedback(messageId, helpful, buttons) {
  buttons.forEach((button, index) => button.setAttribute('aria-pressed', (index === 0) === helpful));
  try {
    const response = await fetch('/feedback', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message_id: messageId, helpful }),
    });
    if (!response.ok) throw new Error('POST /feedback failed with status ' + response.status);
  } catch (error) {
    console.warn(error);
    buttons.forEach((button) => button.setAttribute('aria-pressed', 'false'));
  }
}

// Make the row of copy, helpful and not helpful under a saved answer.
function createActions(reply, answer) {
  const buttons = [CHAT_TEXT.helpful, CHAT_TEXT.unhelpful].map((text, index) => {
    const button = createButton('act', text, () => sendFeedback(answer.done.message_id, index === 0, buttons));
    button.setAttribute('aria-pressed', 'false');
    return button;
  });
  const row = createElement('div', 'actions');
  row.append(createCopyButton(reply, answer), ...buttons);
  return row;
}

// Show the answer, and only after its last word the articles, links and actions.
async function showAnswer(turn, answer, animate) {
  const reply = createElement('article', 'reply'), { done } = answer;
  setReply(turn, reply);
  if (animate) scrollToTurn(turn);
  reply.setAttribute('aria-busy', 'true');
  await writeAnswer(turn, reply, addAuthority(answer.words, done), animate);
  const sources = done.status === 'fallback' ? done.found_articles : answer.citations;
  const citations = done.status === 'article_not_found' ? [] : createCitations(sources);
  const links = createLinks(answer);
  if (citations.length) reply.append(createRowOf(citations));
  if (links.length) reply.append(createRowOf(links));
  if (done.message_id) reply.append(createActions(reply, answer));
  reply.removeAttribute('aria-busy');
}

// Open the first cited article beside an answer, on wide screens only.
function openFirstCitation(answer) {
  const source = answer.citations.find((entry) => entry.article_id && entry.doc_id);
  if (answer.done.status === 'answered' && source && !matchMedia(SMALL_SCREEN).matches) return openArticle(source);
}

// Block or free the send button while a question is being answered.
function setRunning(controller) {
  chat.running = controller;
  updateSendButton();
}

// The send button is ready when there is a question and nothing is running.
function updateSendButton() {
  const empty = !document.getElementById('ask').value.trim();
  document.querySelector('.go').setAttribute('aria-disabled', empty || Boolean(chat.running));
}

// Ask the server for the answer of a turn and show it, unless a new conversation was started meanwhile.
async function answerTurn(turn, question) {
  if (chat.running) return;
  const controller = new AbortController();
  setRunning(controller);
  closePanel();
  const showStage = showWaiting(turn);
  scrollToTurn(turn);
  const answer = await requestAnswer(question, sessionStorage.getItem(CONVERSATION_KEY), controller, showStage);
  if (chat.running !== controller) return;
  if (answer.failure) showFailure(turn, question, answer.failure);
  else {
    if (answer.done.conversation_id) sessionStorage.setItem(CONVERSATION_KEY, answer.done.conversation_id);
    await showAnswer(turn, answer, true);
    if (chat.running !== controller) return;
    openFirstCitation(answer)?.then(() => scrollToTurn(turn));
  }
  setRunning(null);
}

// Empty the question box, or fit its height to what is written in it.
function fitQuestionBox(field) {
  field.style.height = '';
  if (field.value) field.style.height = Math.min(172, Math.max(52, field.scrollHeight)) + 'px';
  updateSendButton();
}

// Add a question to the conversation and answer it; nothing happens while another is running.
function ask(question) {
  if (chat.running) return;
  const field = document.getElementById('ask');
  field.value = '';
  fitQuestionBox(field);
  answerTurn(createTurn(question), question);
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

// Leave the conversation: stop what is running and show the empty page.
function startNewConversation() {
  chat.running?.abort();
  setRunning(null);
  closePanel();
  sessionStorage.removeItem(CONVERSATION_KEY);
  document.querySelector('.thread').replaceChildren();
  document.querySelector('.hello').hidden = false;
  const field = document.getElementById('ask');
  field.value = '';
  fitQuestionBox(field);
  if (!matchMedia(SMALL_SCREEN).matches) field.focus();
}

// Ask an example question, or start again with an empty conversation.
function setupButtons() {
  document.querySelectorAll('.try').forEach((button) => button.addEventListener('click', () => ask(button.textContent)));
  document.querySelector('.fresh').addEventListener('click', startNewConversation);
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

// Turn a saved answer into the shape of a new one.
function restoreAnswer(message, conversationId) {
  const words = ['lead', 'body'].flatMap((part) => message[part]
    .flatMap((sentence) => sentence.split(' ').map((text) => ({ part, text }))));
  const found = message.status === 'fallback' ? message.citations : [];
  const done = { message_id: message.id, conversation_id: conversationId, status: message.status,
    authority: null, found_articles: found };
  return { words, citations: message.citations, done };
}

// Draw the saved messages of the conversation and open its last article.
async function showMessages(conversation) {
  let turn = null, last = null;
  for (const message of conversation.messages) {
    if (message.role === 'user') turn = createTurn(message.text);
    else if (turn) {
      last = restoreAnswer(message, conversation.conversation_id);
      await showAnswer(turn, last, false);
    }
  }
  if (!turn) return;
  scrollToTurn(turn);
  if (last) openFirstCitation(last)?.then(() => scrollToTurn(turn));
}

// Bring back the conversation of this tab after a reload.
async function restoreConversation() {
  const conversationId = sessionStorage.getItem(CONVERSATION_KEY);
  if (!conversationId) return;
  const controller = new AbortController();
  setRunning(controller);
  try {
    const address = '/conversations/' + encodeURIComponent(conversationId);
    const response = await fetch(address, { signal: controller.signal });
    if (response.status === 404) sessionStorage.removeItem(CONVERSATION_KEY);
    else if (!response.ok) throw new Error('GET ' + address + ' failed with status ' + response.status);
    else await showMessages(await response.json());
  } catch (error) {
    console.warn(error);
  }
  if (chat.running === controller) setRunning(null);
}

// Ask the question typed on the home page as a new conversation, or bring back the last one.
function openConversation() {
  const question = sessionStorage.getItem(CARRIED_KEY);
  sessionStorage.removeItem(CARRIED_KEY);
  if (!question) return restoreConversation();
  sessionStorage.removeItem(CONVERSATION_KEY);
  ask(question);
}

// Set up the chat page.
function startChatPage() {
  setupMenu();
  setupQuestionBox();
  setupButtons();
  setupTheme();
  setupPanel();
  openConversation();
}

startChatPage();

// Send one question to /ask and read the stream of events that answers it.

// Longest silence before the page gives up; the server pings while it works.
const SILENCE_LIMIT_MS = 130000;

// Limits that only end tomorrow, so trying again now is useless.
const DAY_LIMITS = ['ip_day', 'day_all', 'big_requests'];

// Post the question with its conversation.
function postQuestion(question, conversationId, signal) {
  return fetch('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, conversation_id: conversationId, language: LANG }),
    signal,
  });
}

// Describe an answer that is an error before the stream starts.
async function readRefusal(response) {
  const body = await response.json().catch(() => ({}));
  const detail = body.detail || {};
  const retry = !DAY_LIMITS.includes(detail.limit) && response.status !== 413 && response.status !== 422;
  return { message: detail.message || null, retry };
}

// Read the name and the data of one event.
function parseEvent(block) {
  const lines = block.split('\n');
  const name = lines.find((line) => line.startsWith('event: '));
  const data = lines.find((line) => line.startsWith('data: '));
  return name && data ? { name: name.slice(7), data: JSON.parse(data.slice(6)) } : null;
}

// Collect the words and citations until the closing event; a stream that just ends is a failure.
async function collectAnswer(reader, keepWaiting, onStage) {
  const decoder = new TextDecoder(), answer = { words: [], citations: [] };
  let text = '';
  while (true) {
    const { value, done } = await reader.read();
    if (done) return { failure: { message: null, retry: true } };
    keepWaiting();
    text += decoder.decode(value, { stream: true });
    const blocks = text.split('\n\n');
    text = blocks.pop();
    for (const event of blocks.map(parseEvent).filter(Boolean)) {
      if (event.name === 'stage') onStage(event.data.stage);
      else if (event.name === 'word') answer.words.push(event.data);
      else if (event.name === 'citations') answer.citations = event.data.citations;
      else if (event.name === 'done') return { ...answer, done: event.data };
      else if (event.name === 'error') {
        return { failure: { message: event.data.message, retry: !DAY_LIMITS.includes(event.data.limit) } };
      }
    }
  }
}

// Ask the server and give the whole answer, or what failed.
async function requestAnswer(question, conversationId, controller, onStage) {
  let timer;
  const keepWaiting = () => {
    clearTimeout(timer);
    timer = setTimeout(() => controller.abort(), SILENCE_LIMIT_MS);
  };
  try {
    keepWaiting();
    const response = await postQuestion(question, conversationId, controller.signal);
    if (response.status === 404 && conversationId) return await requestAnswer(question, null, controller, onStage);
    if (!response.ok) return { failure: await readRefusal(response) };
    return await collectAnswer(response.body.getReader(), keepWaiting, onStage);
  } catch (error) {
    console.warn(error);
    return { failure: { message: null, retry: true } };
  } finally {
    clearTimeout(timer);
  }
}

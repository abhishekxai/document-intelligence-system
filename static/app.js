'use strict';

const $ = selector => document.querySelector(selector);
const all = selector => [...document.querySelectorAll(selector)];
const icons = {
  help: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.83q-1 .4-1 2.17M12 17h.01',
  folder: 'M2 7V6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2zM2 10h20',
  upload: 'M12 16V3m-5 5 5-5 5 5M3 14v4q0 3 3 3h12q3 0 3-3v-4',
  pause: 'M8 5v14M16 5v14',
  play: 'M6 4v16l14-8z',
  chat: 'M21 11.5a9 9 0 0 1-9 9q-2.3 0-4.2-1L3 21l1.4-4.7A9 9 0 1 1 21 11.5ZM8 10h8m-8 4h5',
  summary: 'M5 4a2 2 0 0 1 2-2h7l5 5v13a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2ZM14 2v6h5M9 12h6m-6 4h5',
  compare: 'M3 4h7v16H3zM14 4h7v16h-7z',
  flow: 'M3 4h6v6H3zM15 14h6v6h-6zM6 10v4q0 3 3 3h6',
  trash: 'M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6m4-6v6',
  globe: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M2 12h20M12 2q-8 10 0 20 8-10 0-20',
  down: 'M6 9l6 6 6-6',
  date: 'M4 5h16v16H4zM4 10h16M8 3v4m8-4v4',
  chart: 'M5 19v-6m7 6V4m7 15V9',
  copy: 'M9 9h12v12H9zM5 15H3V3h12v2',
  check: 'M4 12l5 5L20 6',
  newChat: 'M13 5H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h10a3 3 0 0 0 3-3v-7M9 15l4-1 9-9-3-3-9 9z',
  expand: 'M4 10V4h6m4 0h6v6M4 14v6h6m4 0h6v-6',
  reduce: 'M10 4v6H4m10-6v6h6M4 14h6v6m4 0v-6h6',
  arrow: 'M12 20V4m-7 7 7-7 7 7',
  plus: 'M12 4v16M4 12h16',
  close: 'M6 6l12 12M6 18 18 6',
  book: 'M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14'
};
function setIcon(target, name) {
  target.innerHTML = '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><path d="' + icons[name] + '"/></svg>';
}
all('[data-icon]').forEach(el => setIcon(el, el.dataset.icon));

const desk = $('#desk');
const mask = $('#mask');
const video = $('video');
const reduced = matchMedia('(prefers-reduced-motion: reduce)');
let paused = reduced.matches;

function syncMotion() {
  document.body.classList.toggle('paused', paused);
  const label = paused ? 'Play animation' : 'Pause animation';
  $('#motion').setAttribute('aria-label', label);
  $('#motion').title = label;
  setIcon($('#motion i'), paused ? 'play' : 'pause');
  setIcon($('#flowMotion i'), paused ? 'play' : 'pause');
  $('#flowMotion span').textContent = paused ? 'Play' : 'Pause';
  $('#flowMotion').setAttribute('aria-label', label);
  pipeline.pause(paused);
  if (paused || document.hidden || desk.classList.contains('expanded')) video.pause();
  else video.play().catch(() => {});
}
$('#motion').onclick = $('#flowMotion').onclick = () => { paused = !paused; syncMotion(); };
reduced.onchange = () => { paused = reduced.matches; syncMotion(); };
document.addEventListener('visibilitychange', syncMotion);
syncMotion();

$('main').onpointermove = event => {
  if (paused || event.pointerType !== 'mouse') return;
  const bounds = mask.getBoundingClientRect();
  mask.style.setProperty('--mx', (event.clientX - bounds.left) + 'px');
  mask.style.setProperty('--my', (event.clientY - bounds.top) + 'px');
};
function align() {
  $('main').style.setProperty('--seam', desk.offsetTop + 'px');
  const tab = $('.tabs [aria-pressed=true]');
  $('#line').style.width = tab.offsetWidth + 'px';
  $('#line').style.transform = 'translateX(' + tab.offsetLeft + 'px)';
}
const observer = new ResizeObserver(align);
observer.observe($('.hero'));
observer.observe($('.tabs'));
align();

let token = sessionStorage.getItem('workspace') || '';
let config, busy = true, mode = 'chat', web = false;
let docs = [], turns = [], choices = {};
const answers = new Map();
const question = $('#question');
const compact = matchMedia('(max-width: 640px)');
function updatePlaceholder() {
  question.placeholder = turns.length ? 'Ask a follow-up…' : web ? 'Ask with web search…' :
    compact.matches ? 'Ask DocIntel…' : 'Ask anything about your documents…';
}
compact.onchange = updatePlaceholder;
const focusInput = $('#focus');
const results = $('#results');

function node(tag, content, className) {
  const el = document.createElement(tag);
  if (content !== undefined) el.textContent = content;
  if (className) el.className = className;
  return el;
}
function message(text = '') {
  $('#messages').textContent = text;
  $('#messages').classList.toggle('busy', busy);
}
async function api(action, data = {}, onProgress) {
  const upload = action === 'upload';
  const response = await fetch('/api/' + action, {
    method: 'POST',
    headers: {
      'X-Workspace': token,
      'Accept': onProgress ? 'application/x-ndjson' : 'application/json',
      'Content-Type': upload ? 'application/octet-stream' : 'application/json',
      ...(upload ? {'X-Filename': encodeURIComponent(data.name)} : {})
    },
    body: upload ? data : JSON.stringify(data)
  });
  if (response.ok && response.headers.get('content-type')?.includes('application/x-ndjson')) {
    const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
    let buffer = '';
    try {
      while (true) {
        const {value, done} = await reader.read();
        if (done) break;
        const frames = (buffer + value).split('\n');
        buffer = frames.pop();
        for (const line of frames) {
          if (!line.trim()) continue;
          const event = JSON.parse(line);
          if (event.error) throw new Error(event.error);
          if (event.answer) return event.answer;
          onProgress(event);
        }
      }
      throw new Error('Connection interrupted. Please retry.');
    } finally {
      reader.releaseLock();
    }
  }
  const value = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(value.error || 'Request failed. Check the server and retry.');
  return value;
}
function showDesk() {
  if (desk.classList.contains('expanded')) return;
  if (desk.getBoundingClientRect().bottom > innerHeight || desk.getBoundingClientRect().top < 0)
    desk.scrollIntoView({behavior: paused ? 'instant' : 'smooth', block: 'start'});
}
async function task(status, operation) {
  if (busy) return;
  busy = true;
  controls();
  message(status);
  try {
    const notice = await operation();
    message(notice || '');
  } catch (error) {
    message(error.message);
  } finally {
    busy = false;
    $('#messages').classList.remove('busy');
    controls();
    if ($('#messages').textContent) showDesk();
  }
}

function resetLibrary(files) {
  docs = files;
  choices = {chat: docs.map(d => d.id), summary: docs.slice(0,1).map(d => d.id), compare: docs.slice(0,2).map(d => d.id)};
  turns = [];
  answers.clear();
}
function library() {
  const list = $('#fileList');
  list.replaceChildren();
  if (!docs.length) list.append(node('p','No documents uploaded yet.'));
  for (const doc of docs) {
    const row = node('div', undefined, 'row');
    const remove = node('button', undefined, 'round');
    remove.setAttribute('aria-label', 'Remove ' + doc.name);
    setIcon(remove, 'trash');
    remove.disabled = busy;
    remove.onclick = () => {
      $('#library').close();
      task('Updating library…', async () => {
        const response = await api('remove', {id:doc.id});
        resetLibrary(response.documents);
        render();
      });
    };
    row.append(node('span', [doc.name, ...doc.notes].join('\n')), remove);
    list.append(row);
  }
  $('#library').showModal();
}
$('#libraryButton').onclick = library;
$('#helpButton').onclick = () => {
  setMode('how');
  desk.scrollIntoView({behavior: paused ? 'instant' : 'smooth', block: 'start'});
};
all('[data-close]').forEach(button => button.onclick = () => button.closest('dialog').close());
all('dialog').forEach(dialog => dialog.onclick = event => {
  if (event.target === dialog && !dialog.matches(':hover')) dialog.close();
});

function upload(files) {
  if (!files.length || busy) return;
  $('dialog[open]')?.close();
  if (mode === 'how') setMode('chat');
  showDesk();
  task('Reading files…', async () => {
    const notices = [];
    for (const file of files) {
      message('Reading ' + file.name + '…');
      try {
        if (file.size > 25 * 1024 * 1024) throw new Error('Maximum file size is 25 MB.');
        const response = await api('upload',file);
        if (!response.changed) notices.push(file.name + ' is already in the library.');
        else {
          resetLibrary(response.documents);
          const added = docs.at(-1);
          notices.push(...added.notes.map(note => added.name + ' — ' + note));
        }
      } catch (error) {
        notices.push(file.name + ' — ' + error.message);
      }
    }
    render();
    showDesk();
    return notices.join('\n');
  });
}
all('[data-upload]').forEach(button => button.onclick = () => $('#files').click());
$('#files').onchange = event => {
  upload([...event.target.files]);
  event.target.value = '';
};
document.addEventListener('dragover', event => {
  if (!event.dataTransfer.types.includes('Files')) return;
  event.preventDefault();
  if (!busy) $('#drop').hidden = false;
});
document.addEventListener('dragleave', event => { if (!event.relatedTarget) $('#drop').hidden = true; });
document.addEventListener('drop', event => {
  event.preventDefault();
  $('#drop').hidden = true;
  upload([...event.dataTransfer.files]);
});

function renderChoices() {
  const single = mode === 'summary';
  $('#selectionLabel').textContent = {
    chat: 'Search in', summary: 'Document to summarize', compare: 'Compare 2–' + config.maxCompare + ' documents'
  }[mode];
  $('#choices').replaceChildren();
  for (const doc of docs) {
    const label = node('label');
    const input = node('input');
    input.type = single ? 'radio' : 'checkbox';
    input.name = 'source';
    input.checked = choices[mode].includes(doc.id);
    input.onchange = () => {
      choices[mode] = single ? [doc.id] : input.checked ? [...choices[mode],doc.id] : choices[mode].filter(id => id !== doc.id);
      message();
      controls();
      updateScope();
      if (mode === 'chat') updateWelcome();
      else renderResults();
    };
    label.title = doc.name;
    label.append(input,node('span',doc.name));
    $('#choices').append(label);
  }
}
function updateScope() {
  const selected = docs.filter(d => choices.chat.includes(d.id));
  const title = selected.length === 1 ? selected[0].name : selected.length + ' files';
  $('#scope span').textContent = title;
  $('#scope').title = 'Choose documents · ' + title;
  $('#scope').hidden = !docs.length;
}
$('#scope').onclick = () => $('#picker').showModal();
let savedScroll = 0;
$('#expand').onclick = () => {
  const expanded = desk.classList.toggle('expanded');
  if (expanded) savedScroll = window.scrollY;
  const label = expanded ? 'Exit expanded view' : 'Expand workspace';
  $('#expand').title = label;
  $('#expand').setAttribute('aria-label',label);
  $('#expand').setAttribute('aria-pressed',expanded);
  setIcon($('#expand i'),expanded ? 'reduce' : 'expand');
  document.body.classList.toggle('focused',expanded);
  if (expanded) video.pause();
  else {
    syncMotion();
    window.scrollTo(0,savedScroll);
  }
  align();
};
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !$('dialog[open]') && desk.classList.contains('expanded')) $('#expand').click();
});
all('[data-prompt]').forEach(button => button.onclick = () => {
  question.value = button.dataset.prompt;
  question.oninput();
  question.focus();
});
function updateWelcome() {
  $('#welcome').hidden = mode !== 'chat' || turns.length > 0 || (!docs.length && !web);
  $('#suggestions').hidden = !choices.chat.length;
  $('#welcome h2').textContent = choices.chat.length ? 'What would you like to know?' :
    web ? 'What should I search for?' : 'Choose a document to start';
}
function assistant() {
  const el = node('article');
  const brand = node('div', {chat:'DocIntel', summary:'Summary', compare:'Comparison'}[mode], 'byline');
  if (mode === 'chat') {
    const logo = node('img');
    logo.alt = '';
    logo.src = '/mark.svg';
    brand.prepend(logo);
  } else {
    const icon = node('i');
    setIcon(icon, mode);
    brand.prepend(icon);
    const selected = docs.filter(doc => choices[mode].includes(doc.id));
    brand.append(node('span',mode === 'summary' ? selected[0]?.name : selected.length + ' files','report-name'));
  }
  el.append(brand);
  return el;
}
// Shows each step the server reports. The current step pulses and finished steps get a check mark.
function progressSteps(label) {
  const el = node('ul',undefined,'thinking');
  let current, provisional = true, started;
  function start(text) {
    if (current) {
      current.className = 'done';
      setIcon(current.firstChild,'check');
      current.lastChild.remove();
    }
    current = node('li');
    const time = node('small');
    time.setAttribute('aria-hidden','true');
    current.append(node('i'),node('span',text),time);
    el.append(current);
    started = Date.now();
  }
  start(label);
  const timer = setInterval(() => {
    const seconds = Math.floor((Date.now() - started) / 1000);
    if (seconds >= 2) current.lastChild.textContent = seconds + 's';
  },250);
  return {
    el,
    update(event) {
      if (event.status && !provisional) start(event.status);
      else if (event.status || event.update) current.children[1].textContent = event.status || event.update;
      if (event.status) provisional = false;
    },
    stop() { clearInterval(timer); }
  };
}
function openSources(sources, index = 0) {
  const list = $('#references');
  list.replaceChildren();
  sources.forEach((s,i) => {
    const item = node('section');
    const heading = node('strong', (i + 1) + '. ' + (s.filename || s.title));
    item.append(heading);
    if (s.url) {
      const link = node('a',new URL(s.url).hostname + ' ↗');
      link.href = s.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      item.append(link);
    } else item.append(node('small',s.location));
    item.append(node('p',[s.context,s.text].filter(Boolean).join('\n')));
    list.append(item);
  });
  $('#evidence').showModal();
  list.scrollTop = list.children[index].offsetTop;
}
function cite(body, sources) {
  // Replace only references that resolved to real sources. Leave code blocks untouched.
  const walker = document.createTreeWalker(body,NodeFilter.SHOW_TEXT);
  const nodes = [];
  while (walker.nextNode()) nodes.push(walker.currentNode);
  for (const text of nodes) {
    if (text.parentElement.closest('pre,code')) continue;
    const pieces = text.data.split(/(\[[SW]\d+\])/g);
    if (pieces.length === 1) continue;
    text.replaceWith(...pieces.map((part,i) => {
      if (i % 2 === 0) return part;
      const index = sources.findIndex(s => s.ref === part.slice(1,-1));
      if (index < 0) return part;
      const source = sources[index];
      const badge = node('button',index + 1,'citation');
      badge.title = source.title || source.filename + ' · ' + source.location;
      badge.setAttribute('aria-label', 'View source ' + (index + 1) + ', ' + badge.title);
      badge.onclick = () => openSources(sources,index);
      return badge;
    }));
  }
}
// Older sessions may still have inline references and model-written footers.
function cleanChat(body, question) {
  const keepNotes = /\b(caveats?|limitations?|disclaimers?|notes?|sources?|references?|risks?)\b/i.test(question);
  for (const block of [...body.children]) {
    if (block.matches('pre,table')) continue;
    if (!keepNotes && block.previousElementSibling &&
        /^(caveats?|limitations?|disclaimers?|(?:additional |important )?notes?|sources?|references?):?$/i.test(block.textContent.trim())) {
      while (block.nextElementSibling) block.nextElementSibling.remove();
      block.remove();
      break;
    }
    const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const text = walker.currentNode;
      if (!text.parentElement.closest('code')) text.data = text.data.replace(/[ \t]*\[[SW]\d+\]/g, '');
    }
    if (block.matches('p') && !block.textContent.trim()) block.remove();
  }
}
function formatReply(body) {
  const single = body.querySelector(':scope > p:only-child > strong:only-child');
  body.classList.toggle('fact',Boolean(single && single.textContent === body.textContent.trim()
    && single.textContent.length < 75));
  for (const table of body.querySelectorAll('table')) {
    const scroll = node('div',undefined,'table-scroll');
    table.replaceWith(scroll);
    scroll.append(table);
  }
}
function article(answer, question) {
  const el = assistant();
  const body = node('div',undefined,'reply');
  // Rendered server-side with raw HTML, images and arbitrary links disabled.
  body.innerHTML = answer.html;
  const sources = [...answer.sources,...answer.web_sources];
  if (question !== undefined || mode === 'summary') cleanChat(body, question || '');
  else cite(body,sources);
  formatReply(body);
  el.append(body);
  if (answer.notice && question === undefined) el.append(node('p',answer.notice,'notice'));
  const actions = node('div',undefined,'reply-tools');
  const copy = node('button');
  copy.title = 'Copy answer';
  copy.setAttribute('aria-label',copy.title);
  const copyIcon = node('i');
  const copyText = node('span','Copy');
  setIcon(copyIcon,'copy');
  copy.append(copyIcon,copyText);
  copy.onclick = async () => {
    const clean = body.cloneNode(true);
    clean.querySelectorAll('.citation').forEach(b => b.remove());
    try {
      clean.querySelectorAll('p,li,tr,h1,h2,h3,pre').forEach(block => block.append('\n'));
      clean.querySelectorAll('th,td').forEach(cell => cell.append('\t'));
      await navigator.clipboard.writeText(clean.textContent.trim().replace(/ +([.,!?])/g,'$1').replace(/\n{3,}/g,'\n\n'));
      setIcon(copyIcon,'check');
      copyText.textContent = 'Copied';
      setTimeout(() => {setIcon(copyIcon,'copy');copyText.textContent = 'Copy';},1500);
    } catch {
      message('Clipboard unavailable. Select the answer to copy it.');
    }
  };
  actions.append(copy);
  if (sources.length) {
    const show = node('button',sources.length + (sources.length === 1 ? ' source' : ' sources'),'source-link');
    const icon = node('i');
    setIcon(icon,'book');
    show.prepend(icon);
    show.onclick = () => {
      openSources(sources);
      if (answer.notice) $('#references').prepend(node('p',answer.notice,'notice'));
    };
    actions.append(show);
  }
  el.append(actions);
  return el;
}
function resultKey() {
  return JSON.stringify([mode, choices[mode], mode === 'compare' ? focusInput.value.trim() : '']);
}
function renderResults() {
  results.replaceChildren();
  if (mode === 'chat') {
    for (const [q,answer] of turns) results.append(node('div',q,'question'),article(answer,q));
  } else if (answers.has(resultKey())) results.append(article(answers.get(resultKey())));
  $('#clear').hidden = !turns.length;
  $('#empty').hidden = Boolean(docs.length || (mode === 'chat' && (web || turns.length)));
  updatePlaceholder();
  updateWelcome();
  if (mode === 'chat') results.scrollTop = results.scrollHeight;
}
function controls() {
  const n = choices[mode]?.length || 0;
  all('[data-upload],[data-mode],[data-prompt],#helpButton,#scope,#clear,#focus,#web,#question').forEach(el => el.disabled = busy);
  all('#choices input').forEach(el => el.disabled = busy || (mode === 'compare' && !el.checked && n >= config.maxCompare));
  $('#send').disabled = busy || !question.value.trim();
  $('#run').disabled = busy || n < (mode === 'compare' ? 2 : 1);
}
function render() {
  $('#count').textContent = docs.length;
  const how = mode === 'how';
  $('#panel').hidden = how;
  $('#how').hidden = !how;
  pipeline.show(how);
  if (how) {
    desk.dataset.mode = mode;
    all('.tabs [data-mode]').forEach(tab => tab.setAttribute('aria-pressed', tab.dataset.mode === mode));
    controls();
    align();
    return;
  }
  const prompt = {chat:'Drop documents here or ',summary:'Drop a file to summarize or ',compare:'Drop 2–5 files to compare or '};
  $('#dropLabel').replaceChildren(prompt[mode], node('u','browse files'));
  all('.tabs [data-mode]').forEach(tab => tab.setAttribute('aria-pressed', tab.dataset.mode === mode));
  desk.dataset.mode = mode;
  $('#selection').hidden = !docs.length || mode === 'chat';
  $(mode === 'chat' ? '#pickerContent' : '#selection').append($('#choices'));
  $('#ask').hidden = mode !== 'chat';
  if (mode === 'chat') $('#panel').append($('#composer'));
  else results.before($('#composer'));
  $('#web').setAttribute('aria-pressed', web);
  updateScope();
  $('#actions').hidden = mode === 'chat' || !docs.length;
  $('#focus').hidden = mode !== 'compare';
  $('#run').textContent = mode === 'compare' ? 'Compare documents' : 'Generate summary';
  renderChoices();
  renderResults();
  controls();
  align();
}
function setMode(next) {
  if (busy || mode === next) return;
  mode = next;
  message();
  render();
  if (!paused) $(mode === 'how' ? '#how' : '#panel').animate([{opacity:.35,transform:'translateY(4px)'},{opacity:1,transform:'none'}],{duration:240});
}
all('.tabs [data-mode]').forEach(tab => tab.onclick = () => setMode(tab.dataset.mode));
$('#web').onclick = () => {
  if (!config.web) return message('Set TAVILY_API_KEY in .env and restart the server to enable web search.');
  web = !web;
  message();
  render();
  question.focus();
};
$('#clear').onclick = () => task('Clearing chat…',async () => {
  await api('clear');
  turns = [];
  render();
});
focusInput.oninput = renderResults;
question.oninput = () => {
  question.style.height = 'auto';
  question.style.height = question.scrollHeight + 'px';
  controls();
};
question.onkeydown = event => {
  if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $('#composer').requestSubmit();
  }
};
$('#composer').onsubmit = event => {
  event.preventDefault();
  const chat = mode === 'chat';
  const q = question.value.trim();
  if (busy || (chat && !q)) return;
  if (chat && !web && !choices.chat.length) {
    message('Choose a document or turn on web search to ask a question.');
    showDesk();
    return;
  }
  const status = {chat: 'Sending your question', summary: 'Opening the document', compare: 'Opening the documents'};
  task('', async () => {
    const pending = assistant();
    const steps = progressSteps(status[mode]);
    const live = node('div', undefined, 'reply streaming');
    live.hidden = true;
    pending.setAttribute('aria-busy','true');
    pending.append(steps.el,live);
    if (chat) {
      $('#welcome').hidden = true;
      question.value = '';
      question.style.height = 'auto';
      results.append(node('div',q,'question enter'),pending);
      results.scrollTop = results.scrollHeight;
    } else results.replaceChildren(pending);
    showDesk();
    const params = {ids:choices[mode]};
    if (chat) Object.assign(params,{question:q,web});
    if (mode === 'compare') params.focus = focusInput.value.trim();
    let answer;
    let firstFrame = true;
    try {
      answer = await api(mode, params, event => {
        const follow = results.scrollHeight - results.clientHeight - results.scrollTop < 50;
        steps.update(event);
        if (!event.html) {
          if (chat && follow) results.scrollTop = results.scrollHeight;
          return;
        }
        const oldScroll = live.querySelector('.table-scroll')?.scrollLeft || 0;
        steps.stop();
        steps.el.hidden = true;
        live.hidden = false;
        // The server renders only sanitized Markdown. Each frame replaces the current reply.
        live.innerHTML = event.html;
        formatReply(live);
        if (firstFrame && !desk.classList.contains('expanded')) {
          desk.scrollIntoView({block:'start',behavior:paused ? 'instant' : 'smooth'});
        }
        firstFrame = false;
        if (oldScroll && live.querySelector('.table-scroll')) live.querySelector('.table-scroll').scrollLeft = oldScroll;
        if (chat && follow) results.scrollTop = results.scrollHeight;
      });
    } catch (error) {
      if (chat) {
        question.value = q;
        question.style.height = question.scrollHeight + 'px';
      }
      renderResults();
      throw error;
    } finally {
      steps.stop();
    }
    const follow = results.scrollHeight - results.clientHeight - results.scrollTop < 50;
    if (chat) {
      turns.push([q,answer]);
      $('#clear').hidden = false;
      updatePlaceholder();
    } else answers.set(resultKey(), answer);
    const final = article(answer, chat ? q : undefined);
    pending.replaceWith(final);
    if (chat && follow) results.scrollTop = results.scrollHeight;
    if (firstFrame || (chat && follow)) showDesk();
  }).then(() => {
    if (chat && !compact.matches) question.focus({preventScroll:true});
  });
};

controls();
api('session').then(state => {
  config = state;
  token = state.token;
  sessionStorage.setItem('workspace', token);
  resetLibrary(state.documents);
  turns = state.turns;
  busy = false;
  render();
  if (!state.ai) message('Set ANTHROPIC_API_KEY in .env and restart the server to enable analysis.');
}).catch(() => {
  busy = false;
  message('Could not open the workspace. Check the local server and reload.');
});


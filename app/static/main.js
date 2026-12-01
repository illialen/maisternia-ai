'use strict';
const byId = id => document.getElementById(id);
const input = byId('question');
let current = null, busy = false, retryable = null, sequence = 0;
const stages = {queued:'У черзі',search:'Шукаємо правила',model:'Вибираємо джерело',validate:'Перевіряємо результат'};
const modes = {model:'Модель',mock:'Демонстраційний режим',recorded:'Записаний режим',retrieval:'Пошук у довіднику'};
const esc = value => encodeURIComponent(value);
function setBusy(value) {
  busy = value;
  byId('submit').disabled = value;
  byId('cancel').hidden = !value || !current;
  input.readOnly = value;
}
function show(title, explanation) {
  byId('state-title').textContent = title;
  byId('status').textContent = explanation;
  byId('result').replaceChildren();
}
function textNode(tag, text, cls) {
  const node=document.createElement(tag); node.textContent=text;
  if (cls) node.className=cls;
  return node;
}
async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const err = Object.assign(new Error(data.message), data);
    err.wait = Number(response.headers.get('Retry-After') || 0);
    throw err;
  }
  return data;
}
function displayError(err, fallbackText) {
  show('Пошук не завершено', err.message || 'Перевір з’єднання і спробуй ще раз.');
  if (err.request_id) byId('result').append(textNode('p','Запит ' + err.request_id,'meta'));
  if (err.fields?.question) {
    byId('field-error').textContent=err.fields.question;
    input.setAttribute('aria-invalid','true');
    input.focus();
  }
  byId('retry').hidden = !err.retryable || !fallbackText;
  if (!byId('retry').hidden) {
    retryable = fallbackText;
    byId('retry').disabled = Number(err.wait)>0;
    setTimeout(() => {byId('retry').disabled=false;}, (Number(err.wait)||0)*1000);
  }
}
function draw(job) {
  if (job.state === 'completed') {
    const r=job.result;
    show(r.source ? r.source.title : 'Недостатньо даних', r.source ? 'Витяг із правила' : 'Спробуй коротше або уточни тему.');
    byId('result').append(textNode('p',r.answer));
    if (r.source) {
      const details=document.createElement('details');
      details.append(textNode('summary','Джерело · ' + r.source.title),textNode('p',r.source.content));
      byId('result').append(details);
    }
    byId('result').append(textNode('p',modes[r.mode]+(r.cached?' · з кешу':'')+
      (r.reason?' · модель тимчасово недоступна':'')+' · '+job.request_id,'meta'));
  } else if (job.state === 'failed') {
    displayError(job.error, input.value.trim());
  } else if (job.state === 'cancelled') {
    show('Скасовано', 'Можеш змінити запитання й повторити пошук.');
  }
}
async function history() {
  const rows=await request('/api/jobs');
  const list=byId('history'); list.replaceChildren(); byId('empty').hidden=rows.length>0;
  rows.forEach(row => {
    const li=document.createElement('li');
    const btn=textNode('button',row.result?.source?.title || stages[row.stage] ||
      ({cancelled:'Скасовано',failed:'Помилка',completed:'Недостатньо даних'}[row.state]) || 'Запит');
    btn.type='button';
    btn.addEventListener('click',() => {
      if (busy) return;
      byId('retry').hidden=true;
      if (['queued','running'].includes(row.state)) {
        current=row.id; localStorage.setItem('workshopJob',current); setBusy(true); poll(++sequence);
      } else draw(row);
    });
    li.append(btn); list.append(li);
  });
}
async function poll(marker) {
  try {
    const job=await request('/api/jobs/'+esc(current));
    if (marker!==sequence) return;
    if (['queued','running'].includes(job.state)) {
      show('Пошук триває',stages[job.stage] || 'Обробляємо запитання');
      setTimeout(() => poll(marker),500);
    } else {
      localStorage.removeItem('workshopJob'); current=null; setBusy(false); draw(job); await history();
    }
  } catch (err) {
    if (marker!==sequence) return;
    setBusy(false); displayError(err,'');
    if (!err.kind && current) {
      byId('status').textContent='З’єднання перервано. Онови сторінку, щоб перевірити стан запиту.';
    }
  }
}
async function start(fresh=false) {
  if (busy) return;
  const question=input.value.trim();
  if (question.length<Number(input.minLength) || question.length>Number(input.maxLength)) {
    byId('field-error').textContent='Перевір довжину запитання.';
    input.setAttribute('aria-invalid','true'); input.focus(); return;
  }
  byId('field-error').textContent=''; input.removeAttribute('aria-invalid'); byId('retry').hidden=true;
  const marker=++sequence;
  current=null; setBusy(true); show('Пошук триває','Надсилаємо запитання');
  try {
    const job=await request('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},
      body:JSON.stringify({question,fresh})});
    current=job.id; localStorage.setItem('workshopJob',current); setBusy(true); poll(marker);
  } catch (err) {setBusy(false); displayError(err,question);}
}
byId('ask').addEventListener('submit',e=>{e.preventDefault();start();});
byId('retry').addEventListener('click',()=>{if(retryable){input.value=retryable;start(true);}});
byId('cancel').addEventListener('click',async ()=>{
  if(!current)return;
  try {await request('/api/jobs/'+esc(current)+'/cancel',{method:'POST'});} catch(err){displayError(err,'');}
});
document.querySelectorAll('.example').forEach(button=>button.addEventListener('click',()=>{
  if (!busy) {input.value=button.dataset.question;input.focus();}
}));
input.addEventListener('input',()=>{byId('field-error').textContent='';input.removeAttribute('aria-invalid');});
request('/api/config').then(cfg=>{input.minLength=cfg.min_question;input.maxLength=cfg.max_question;}).catch(()=>{});
current=localStorage.getItem('workshopJob');
if(current){setBusy(true);poll(++sequence);}
history().catch(()=>{});

const tg = window.Telegram?.WebApp;
tg?.ready(); tg?.expand();
const $ = s => document.querySelector(s);
let source = 'youtube', results = [], cart = [], busy = false, pollTimer;
const status = text => { $('#status').textContent = text; };
let toastTimer;
function toast(text) { $('#toast').textContent = text; $('#toast').hidden = false; clearTimeout(toastTimer); toastTimer = setTimeout(() => $('#toast').hidden = true, 2800); }
async function api(path, method='GET', body) {
  if (!tg?.initData) throw new Error('Открой приложение через кнопку в Telegram-боте.');
  const response = await fetch('/api/' + path, {method, headers: {'Authorization': 'tma ' + tg.initData, 'Content-Type':'application/json'}, body: body ? JSON.stringify(body) : undefined});
  const data = await response.json();
  if (!response.ok) { const error = new Error(typeof data.detail === 'string' ? data.detail : 'Не удалось выполнить запрос. Попробуй ещё раз.'); error.status = response.status; throw error; }
  return data;
}
function tab(name) {
  ['search','cart'].forEach(n => { $(`#${n}-panel`).hidden = n !== name; $(`#${n}-tab`).classList.toggle('active', n === name); });
  status('');
}
$('#search-tab').onclick = () => tab('search');
$('#cart-tab').onclick = () => tab('cart');
document.querySelectorAll('.source').forEach(btn => btn.onclick = () => {
  source = btn.dataset.source;
  document.querySelectorAll('.source').forEach(b => b.classList.toggle('selected', b === btn));
});
function renderTracks(target, tracks, inCart=false) {
  target.replaceChildren();
  if (inCart && !tracks.length) { const p = document.createElement('p'); p.className='caption'; p.textContent='Здесь появятся треки, которые ты добавишь из поиска.'; target.append(p); }
  for (const track of tracks) {
    const row = document.createElement('div'); row.className='track';
    const art = document.createElement('div'); art.className='art'; art.textContent='♫';
    const info = document.createElement('div'); info.className='track-info';
    const title = document.createElement('div'); title.className='track-title'; title.textContent=track.title;
    const meta = document.createElement('div'); meta.className='track-meta';
    const duration = track.duration ? `${Math.floor(track.duration/60)}:${String(track.duration%60).padStart(2,'0')}` : '';
    meta.textContent=[track.artist,track.source,duration,track.spotify_match ? 'подбор Spotify' : ''].filter(Boolean).join(' · ');
    info.append(title,meta);
    const link = document.createElement('a'); link.href=track.url; link.target='_blank'; link.rel='noopener noreferrer'; link.textContent='↗'; link.setAttribute('aria-label','Открыть источник');
    const btn = document.createElement('button'); const added = cart.some(t=>t.id===track.id);
    btn.textContent = inCart ? '−' : added ? '✓' : '+'; btn.classList.toggle('in-cart',added && !inCart);
    btn.setAttribute('aria-label',inCart ? 'Убрать из корзины' : 'Добавить в корзину');
    btn.disabled = !inCart && added;
    btn.onclick = async () => {
      btn.disabled=true;
      try {
        const data = await api(inCart ? 'cart/'+track.id : 'cart', inCart ? 'DELETE':'POST', inCart ? undefined:{id:track.id});
        cart=data.tracks; render(); tg?.HapticFeedback?.impactOccurred('light');
      } catch(e) { toast(e.message); btn.disabled=false; }
    };
    row.append(art,info,link,btn); target.append(row);
  }
}
function render() {
  $('#count').textContent=cart.length;
  $('#checkout').disabled=!cart.length || busy;
  renderTracks($('#search-results'),results);
  renderTracks($('#cart-results'),cart,true);
}
$('#search-form').onsubmit = async e => {
  e.preventDefault(); $('#search-button').disabled=true; status('Ищем твою музыку…');
  try {
    const data = await api('search','POST',{query:$('#query').value,source});
    results=data.tracks; $('#empty').hidden=results.length>0; render();
    status(results.length ? `Найдено: ${results.length}` : 'Ничего не найдено. Попробуй другое название.');
  } catch(e) { status(e.message); }
  finally { $('#search-button').disabled=false; }
};
async function pollJob(id) {
  try {
    const job = await api('jobs/'+id);
    const sent=job.items.filter(i=>i.status==='sent').length;
    $('#job').hidden=false;
    $('#job').textContent=`Отправлено в чат: ${sent} из ${job.items.length}`;
    if (['completed','interrupted'].includes(job.status)) {
      busy=false; localStorage.removeItem('active-job');
      const failed=job.items.filter(i=>i.status==='failed');
      $('#job').textContent=job.status==='interrupted' ? 'Загрузка прервалась. Неотправленные треки можно скачать снова.' : failed.length ? `Отправлено ${sent} из ${job.items.length}. Неотправленные треки остались в корзине. ${failed[0].error}` : 'Всё готово. Музыка уже в чате с ботом ♫';
      cart=(await api('cart')).tracks; render(); return;
    }
  } catch(e) { status(e.message); if ([401,404].includes(e.status)) { busy=false; localStorage.removeItem('active-job'); render(); return; } }
  pollTimer=setTimeout(()=>pollJob(id),3000);
}
$('#checkout').onclick=async()=>{
  if(busy)return; busy=true; render();
  try { const job=await api('checkout','POST'); localStorage.setItem('active-job',job.id); status('Готовим MP3. Можно свернуть приложение.'); pollJob(job.id); }
  catch(e) { busy=false; render(); status(e.message); }
};
(async()=>{
  render();
  if (!tg?.initData) { status('Предпросмотр интерфейса. Для поиска и загрузки открой приложение из Telegram-бота.'); return; }
  try { cart=(await api('cart')).tracks; render(); const id=localStorage.getItem('active-job'); if(id){busy=true;render();pollJob(id);} }
  catch(e) { status(e.message); }
})();

import asyncio
import json
import logging
import tempfile
import uuid
import httpx
from . import media
from .config import PUBLIC_URL, DATA

log = logging.getLogger(__name__)

class Telegram:
    def __init__(self, token):
        self.base = f'https://api.telegram.org/bot{token}/'
        self.client = httpx.AsyncClient(timeout=65)

    async def call(self, method, data=None, files=None):
        # Never log request URLs: Bot API URLs contain the token.
        for attempt in range(3):
            response = await self.client.post(self.base+method, data=data if files else None, json=None if files else (data or {}), files=files)
            payload = response.json()
            if payload.get('ok'):
                return payload['result']
            if response.status_code == 429 and attempt < 2:
                await asyncio.sleep(min(payload.get('parameters',{}).get('retry_after', 3), 30))
                continue
            raise RuntimeError('Telegram отклонил запрос. Проверьте доступ бота к чату.')

    async def message(self, user, text, keyboard=None):
        data = {'chat_id':user, 'text':text}
        if keyboard:
            data['reply_markup'] = {'inline_keyboard':keyboard}
        return await self.call('sendMessage', data)

class Service:
    def __init__(self, store, telegram):
        self.store, self.tg = store, telegram
        self.tasks = set()
        self.search_slots = asyncio.Semaphore(3)
        self.download_slots = asyncio.Semaphore(2)
        self.searching = set()

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def find(self, query, source):
        if self.search_slots.locked():
            raise media.MediaError('Поиск занят. Попробуйте через несколько секунд.')
        async with self.search_slots:
            return [self.store.save_track(t) for t in await media.search(query, source)]

    def checkout(self, user):
        active = self.store.db.execute("SELECT id FROM jobs WHERE user=? AND status IN ('queued','running')",(user,)).fetchone()
        if active:
            raise ValueError('Предыдущая загрузка ещё идёт.')
        if self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0] >= 20:
            raise ValueError('Очередь заполнена. Попробуйте позже.')
        tracks = self.store.cart(user)
        if not tracks:
            raise ValueError('Корзина пуста.')
        ident = uuid.uuid4().hex
        items = [dict(track=t, status='queued', error=None) for t in tracks]
        self.store.db.execute('INSERT INTO jobs VALUES (?,?,?,?)',(ident,user,'queued',json.dumps(items)))
        self.store.db.commit()
        self.spawn(self.deliver(ident,user,items))
        return ident

    async def deliver(self, ident, user, items):
        try:
            async with self.download_slots:
                self.store.update_job(ident,'running',items)
                for item in items:
                    item['status']='downloading'
                    self.store.update_job(ident,'running',items)
                    try:
                        with tempfile.TemporaryDirectory(prefix='track-',dir=DATA) as tmp:
                            path = await media.download(item['track'],tmp)
                            track = item['track']
                            with path.open('rb') as audio:
                                await self.tg.call('sendAudio', {'chat_id':str(user),'title':track['title'][:64], 'performer':track['artist'][:64], 'caption':track['source']}, {'audio':(f'{track["id"]}.mp3',audio,'audio/mpeg')})
                        item['status']='sent'
                        self.store.remove(user,track['id'])
                    except Exception as e:
                        item['status']='failed'
                        item['error']=str(e) if isinstance(e,media.MediaError) else 'Не удалось отправить MP3. Повторите загрузку.'
                    self.store.update_job(ident,'running',items)
                self.store.update_job(ident,'completed',items)
                sent = sum(i['status']=='sent' for i in items)
                failed = [i for i in items if i['status']=='failed']
                text = f'Готово: {sent} из {len(items)} треков отправлено.'
                if failed:
                    text += '\nНеотправленные треки остались в корзине.\n' + '\n'.join(f'{i["track"]["title"][:60]}: {i["error"]}' for i in failed)
                await self.tg.message(user,text)
        except asyncio.CancelledError:
            self.store.update_job(ident,'interrupted',items)
            raise
        except Exception:
            log.warning('Job notification failed; details omitted to protect credentials')

    def cart_keyboard(self, user):
        return [[{'text':f'✕ {t["title"][:45]}','callback_data':f'rm:{t["id"]}'}] for t in self.store.cart(user)] + [[{'text':'Скачать MP3 ↓','callback_data':'download'}]]

    async def handle(self, update):
        cb = update.get('callback_query')
        msg = update.get('message') or (cb or {}).get('message')
        if not msg or msg.get('chat',{}).get('type') != 'private':
            return
        user = msg['chat']['id']
        if cb:
            await self.tg.call('answerCallbackQuery',{'callback_query_id':cb['id']})
            action = cb.get('data','')
            try:
                if action.startswith('add:'):
                    self.store.add(user,action[4:])
                    await self.tg.message(user,'Добавлено в корзину.',[[{'text':'Корзина','callback_data':'cart'}]])
                elif action == 'cart' or action.startswith('rm:'):
                    if action.startswith('rm:'):
                        self.store.remove(user,action[3:])
                    await self.tg.message(user,f'В корзине: {len(self.store.cart(user))} треков',self.cart_keyboard(user))
                elif action == 'download':
                    self.checkout(user)
                    await self.tg.message(user,'Загружаю. MP3 появятся в этом чате.')
            except ValueError as e:
                await self.tg.message(user,str(e))
            return
        text = msg.get('text','').strip()
        command = text.split(' ',1)[0].split('@')[0]
        if command in ('/start','/help'):
            keyboard = [[{'text':'Корзина','callback_data':'cart'}]]
            if PUBLIC_URL:
                keyboard.insert(0,[{'text':'Открыть музыкальную библиотеку','web_app':{'url':PUBLIC_URL}}])
            await self.tg.message(user,'Привет! Пришли название трека или ссылку SoundCloud, YouTube Music, YouTube или Spotify.\n\nДобавь найденные треки в корзину и нажми «Скачать MP3».\n\n/sc название — поиск SoundCloud\n/cart — корзина\n/download — скачать корзину\n\nSpotify: поиск версии на YouTube по названию. До 20 треков, каждый до 20 минут.',keyboard)
        elif command == '/cart':
            await self.tg.message(user,f'В корзине: {len(self.store.cart(user))} треков',self.cart_keyboard(user))
        elif command == '/download':
            try:
                self.checkout(user)
                await self.tg.message(user,'Загружаю. MP3 появятся в этом чате.')
            except ValueError as e:
                await self.tg.message(user,str(e))
        elif text:
            if user in self.searching:
                await self.tg.message(user,'Предыдущий поиск ещё идёт.')
                return
            self.searching.add(user)
            self.spawn(self.chat_search(user,text))

    async def chat_search(self, user, text):
        try:
            await self.tg.message(user,'Ищу треки…')
            source = 'soundcloud' if text.startswith('/sc ') else 'youtube'
            query = text.split(' ',1)[1] if text.startswith(('/sc ','/search ')) else text
            tracks = await self.find(query,source)
            if not tracks:
                await self.tg.message(user,'Ничего не найдено. Попробуй другую формулировку.')
            for t in tracks[:8]:
                note = '\nПодобрано по названию Spotify; проверь исполнителя.' if t['spotify_match'] else ''
                await self.tg.message(user,f'{t["title"]}\n{t["artist"]} · {t["source"]}{note}',[[{'text':'+ В корзину','callback_data':f'add:{t["id"]}'}]])
        except media.MediaError as e:
            await self.tg.message(user,str(e))
        except Exception:
            log.warning('Search unavailable; details omitted')
        finally:
            self.searching.discard(user)

    async def poll(self):
        row = self.store.db.execute("SELECT value FROM settings WHERE key='offset'").fetchone()
        offset = int(row[0]) if row else 0
        while True:
            try:
                updates = await self.tg.call('getUpdates',{'offset':offset,'timeout':45,'allowed_updates':['message','callback_query']})
                for update in updates:
                    try:
                        await self.handle(update)
                    except Exception:
                        log.warning('Update handling failed; details omitted')
                    offset = update['update_id']+1
                    self.store.db.execute("INSERT OR REPLACE INTO settings VALUES ('offset',?)",(str(offset),))
                    self.store.db.commit()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning('Telegram connection unavailable; retrying')
                await asyncio.sleep(5)

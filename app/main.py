import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Depends, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .auth import validate_init_data
from .config import token, PUBLIC_URL
from .store import Store
from .service import Service, Telegram
from .media import MediaError

logging.basicConfig(level=logging.INFO)
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)

@asynccontextmanager
async def lifespan(app):
    secret = token()
    app.state.token = secret
    store = Store()
    tg = Telegram(secret)
    service = Service(store,tg)
    app.state.service = service
    task = None
    if os.getenv('BOT_POLLING','1') == '1':
        try:
            me = await tg.call('getMe')
            logging.info('Bot connected: @%s',me['username'])
            await tg.call('setMyCommands',{'commands':[{'command':'start','description':'Начать'},{'command':'cart','description':'Корзина'},{'command':'download','description':'Скачать MP3'},{'command':'sc','description':'Поиск SoundCloud'}]})
            if PUBLIC_URL:
                await tg.call('setChatMenuButton',{'menu_button':{'type':'web_app','text':'Музыка','web_app':{'url':PUBLIC_URL}}})
        except Exception:
            logging.warning('Bot setup unavailable; polling will retry connection')
        task = asyncio.create_task(service.poll())
    yield
    if task:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
    for t in list(service.tasks):
        t.cancel()
    await asyncio.gather(*service.tasks,return_exceptions=True)
    await tg.client.aclose()
    store.db.close()

app = FastAPI(title='Тихо · Music bot',lifespan=lifespan)
static = Path(__file__).parent/'static'
app.mount('/static',StaticFiles(directory=static),name='static')

@app.get('/')
def index():
    return FileResponse(static/'index.html')

@app.get('/health')
def health():
    return {'status':'ok'}

async def user(authorization: str = Header(default='')):
    try:
        if not authorization.startswith('tma '):
            raise ValueError()
        return validate_init_data(authorization[4:],app.state.token)
    except (ValueError,KeyError,TypeError):
        raise HTTPException(401,'Откройте приложение через бота заново.')

class Search(BaseModel):
    query: str = Field(min_length=1,max_length=300)
    source: Literal['youtube','soundcloud'] = 'youtube'

class Add(BaseModel):
    id: str = Field(pattern='^[a-f0-9]{32}$')

@app.post('/api/search')
async def search(body: Search, uid: int = Depends(user)):
    try:
        return {'tracks':await app.state.service.find(body.query,body.source)}
    except MediaError as e:
        raise HTTPException(400,str(e))

@app.get('/api/cart')
async def cart(uid: int = Depends(user)):
    return {'tracks':app.state.service.store.cart(uid)}

@app.post('/api/cart')
async def add(body: Add, uid: int = Depends(user)):
    try:
        app.state.service.store.add(uid,body.id)
        return await cart(uid)
    except ValueError as e:
        raise HTTPException(400,str(e))

@app.delete('/api/cart/{ident}')
async def remove(ident: str, uid: int = Depends(user)):
    app.state.service.store.remove(uid,ident)
    return await cart(uid)

@app.post('/api/checkout')
async def checkout(uid: int = Depends(user)):
    try:
        return {'id':app.state.service.checkout(uid)}
    except ValueError as e:
        raise HTTPException(409,str(e))

@app.get('/api/jobs/{ident}')
async def job(ident: str, uid: int = Depends(user)):
    result = app.state.service.store.job(ident,uid)
    if not result:
        raise HTTPException(404,'Загрузка не найдена')
    return result

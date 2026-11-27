import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlparse
import httpx

ALLOWED = {'youtube.com','www.youtube.com','music.youtube.com','m.youtube.com','youtu.be','soundcloud.com','www.soundcloud.com','on.soundcloud.com','open.spotify.com'}

class MediaError(Exception):
    pass

def validate_url(url):
    try:
        p = urlparse(url)
        port = p.port
    except ValueError as e:
        raise MediaError('Некорректная ссылка.') from e
    if p.scheme != 'https' or p.hostname not in ALLOWED or p.username or p.password or port not in (None,443):
        raise MediaError('Поддерживаются HTTPS-ссылки YouTube, YouTube Music, SoundCloud и Spotify.')
    return url

async def run_ytdlp(args, timeout=75):
    proc = await asyncio.create_subprocess_exec(sys.executable, '-m', 'yt_dlp', '--ignore-config', '--js-runtimes', 'node', '--no-warnings', '--no-playlist', '--socket-timeout','15','--retries','1', *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=8*1024*1024)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except BaseException:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        raise
    if proc.returncode:
        raise MediaError('Источник недоступен. Попробуйте другую ссылку или повторите позже.')
    return out.decode()

async def search(query, source='youtube'):
    query = query.strip()
    if not query or len(query)>300:
        raise MediaError('Введите название или ссылку длиной до 300 символов.')
    fallback = False
    if query.startswith(('http:', 'https:')):
        validate_url(query)
        if urlparse(query).hostname == 'open.spotify.com':
            if '/track/' not in urlparse(query).path:
                raise MediaError('Пока поддерживаются только отдельные треки Spotify.')
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get('https://open.spotify.com/oembed', params={'url':query})
                if r.status_code != 200:
                    raise MediaError('Не удалось получить название трека Spotify.')
                query = r.json().get('title', '')
                if not query:
                    raise MediaError('Spotify не вернул название трека.')
            query = f'ytsearch5:{query} audio'
            fallback = True
    else:
        query = f'{"scsearch" if source == "soundcloud" else "ytsearch"}8:{query}'
    try:
        output = await run_ytdlp(['--flat-playlist','--dump-single-json','--playlist-end','8',query])
        result = json.loads(output)
    except (asyncio.TimeoutError, json.JSONDecodeError) as e:
        raise MediaError('Поиск занял слишком много времени. Попробуйте ещё раз.') from e
    entries = result.get('entries', [result])
    tracks = []
    for item in entries or []:
        if not item or item.get('is_live'):
            continue
        url = item.get('webpage_url') or item.get('url','')
        if not url.startswith('https://') and item.get('id'):
            url = 'https://www.youtube.com/watch?v=' + item['id']
        try:
            validate_url(url)
        except (MediaError, ValueError):
            continue
        duration = item.get('duration') or 0
        if duration and duration > 1200:
            continue
        tracks.append({'url':url,'title':item.get('title','Без названия'), 'artist':item.get('artist') or item.get('uploader') or item.get('channel') or '', 'duration':int(duration), 'source':'SoundCloud' if 'soundcloud.com' in urlparse(url).hostname else 'YouTube Music', 'spotify_match':fallback})
    return tracks

async def download(track, directory):
    validate_url(track['url'])
    try:
        await run_ytdlp(['-f','bestaudio/best','--max-filesize','45M','--match-filter','!is_live & duration <= 1200','--extract-audio','--audio-format','mp3','--audio-quality','192K','--no-progress','-o',str(Path(directory)/'audio.%(ext)s'),track['url']], timeout=240)
    except asyncio.TimeoutError as e:
        raise MediaError('Время загрузки истекло.') from e
    path = Path(directory)/'audio.mp3'
    if not path.exists():
        raise MediaError('Трек недоступен или превышает лимит в 20 минут.')
    if path.stat().st_size > 49*1024*1024:
        raise MediaError('MP3 превышает лимит Telegram в 50 МБ.')
    return path

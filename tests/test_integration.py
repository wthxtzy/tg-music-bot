import asyncio
import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

READY = all(importlib.util.find_spec(m) for m in ('httpx','fastapi'))

@unittest.skipUnless(READY,'Install requirements.txt to run service integration tests')
class DeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from app.store import Store
        from app.service import Service
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name)/'test.db')
        self.tg = AsyncMock()
        self.service = Service(self.store,self.tg)
        self.one = self.store.save_track({'title':'One','artist':'Artist','source':'SoundCloud','url':'https://soundcloud.com/artist/one'})
        self.two = self.store.save_track({'title':'Two','artist':'Artist','source':'SoundCloud','url':'https://soundcloud.com/artist/two'})
        for t in (self.one,self.two): self.store.add(1,t['id'])

    async def asyncTearDown(self):
        await asyncio.gather(*self.service.tasks,return_exceptions=True)
        self.store.db.close()
        self.tmp.cleanup()

    async def test_partial_failure_keeps_failed_track(self):
        from app.media import MediaError
        async def download(track, directory):
            if track['id'] == self.two['id']: raise MediaError('Source unavailable')
            path=Path(directory)/'audio.mp3';path.write_bytes(b'mp3');return path
        with patch('app.media.download',side_effect=download):
            ident=self.service.checkout(1)
            await asyncio.gather(*self.service.tasks)
        job=self.store.job(ident,1)
        self.assertEqual(job['status'],'completed')
        self.assertEqual([i['status'] for i in job['items']],['sent','failed'])
        self.assertEqual([t['id'] for t in self.store.cart(1)],[self.two['id']])
        self.assertEqual(self.tg.call.await_count,1)
        self.assertEqual(self.tg.call.call_args.args[1]['chat_id'],'1')

    async def test_duplicate_checkout_is_rejected(self):
        with patch('app.media.download',side_effect=RuntimeError('offline')):
            self.service.checkout(1)
            with self.assertRaises(ValueError): self.service.checkout(1)
            await asyncio.gather(*self.service.tasks)

    async def test_failed_telegram_upload_keeps_cart(self):
        async def download(track,directory):
            path=Path(directory)/'audio.mp3';path.write_bytes(b'mp3');return path
        self.tg.call.side_effect=RuntimeError('upload failed')
        with patch('app.media.download',side_effect=download):
            ident=self.service.checkout(1)
            await asyncio.gather(*self.service.tasks)
        self.assertEqual(len(self.store.cart(1)),2)
        self.assertTrue(all(i['status']=='failed' for i in self.store.job(ident,1)['items']))

@unittest.skipUnless(READY,'Install requirements.txt to run API integration tests')
class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_unsigned_request_cannot_access_cart(self):
        import httpx
        from app.main import app
        app.state.token='test-token'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            for method,path in [('GET','/api/cart'),('POST','/api/checkout'),('GET','/api/jobs/other')]:
                response=await client.request(method,path)
                self.assertEqual(response.status_code,401)

    async def test_url_allowlist(self):
        from app.media import validate_url,MediaError
        for url in ('http://youtube.com/watch?v=a','https://youtube.com.attacker.test/a','https://127.0.0.1/a','https://user@youtube.com/a','https://youtube.com:8080/a'):
            with self.assertRaises(MediaError):validate_url(url)
        self.assertEqual(validate_url('https://music.youtube.com/watch?v=a'),'https://music.youtube.com/watch?v=a')

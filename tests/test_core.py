import hashlib
import hmac
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlencode
from app.auth import validate_init_data
from app.store import Store

TOKEN = '123456:testing-token-for-signature'

def signed(fields):
    check = '\n'.join(f'{k}={v}' for k,v in sorted(fields.items()))
    secret = hmac.new(b'WebAppData',TOKEN.encode(),hashlib.sha256).digest()
    return urlencode(dict(fields,hash=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()))

class AuthTests(unittest.TestCase):
    def setUp(self):
        self.fields = {'auth_date':'1000','user':json.dumps({'id':42,'first_name':'Тест'})}

    def test_valid(self):
        self.assertEqual(validate_init_data(signed(self.fields),TOKEN,now=1010),42)

    def test_tampered(self):
        raw = signed(self.fields).replace('auth_date=1000','auth_date=1001')
        with self.assertRaises(ValueError): validate_init_data(raw,TOKEN,now=1010)

    def test_expired_and_future(self):
        for now in (90000,900):
            with self.assertRaises(ValueError): validate_init_data(signed(self.fields),TOKEN,now=now)

    def test_duplicate(self):
        with self.assertRaises(ValueError): validate_init_data(signed(self.fields)+'&auth_date=1000',TOKEN,now=1010)

    def test_invalid_user(self):
        self.fields['user']=json.dumps({'id':-1})
        with self.assertRaises(ValueError): validate_init_data(signed(self.fields),TOKEN,now=1010)

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/'test.sqlite'
        self.store=Store(self.path)
        self.track=self.store.save_track({'url':'https://youtu.be/example','title':'Track'})

    def tearDown(self):
        self.store.db.close()
        self.tmp.cleanup()

    def test_cart_isolation_and_deduplication(self):
        self.store.add(1,self.track['id']);self.store.add(1,self.track['id'])
        self.assertEqual(len(self.store.cart(1)),1)
        self.assertEqual(self.store.cart(2),[])
        self.store.remove(2,self.track['id'])
        self.assertEqual(len(self.store.cart(1)),1)

    def test_missing_track(self):
        with self.assertRaises(ValueError): self.store.add(1,'missing')

    def test_cart_limit(self):
        for n in range(20):
            t=self.store.save_track({'url':f'https://youtu.be/{n}','title':str(n)})
            self.store.add(1,t['id'])
        with self.assertRaises(ValueError):self.store.add(1,self.track['id'])

    def test_job_ownership_and_restart(self):
        self.store.db.execute('INSERT INTO jobs VALUES (?,?,?,?)',('job',1,'running','[]'))
        self.store.db.commit()
        self.assertIsNone(self.store.job('job',2))
        self.store.db.close();self.store=Store(self.path)
        self.assertEqual(self.store.job('job',1)['status'],'interrupted')

    def test_cart_persists(self):
        self.store.add(1,self.track['id'])
        self.store.db.close();self.store=Store(self.path)
        self.assertEqual(self.store.cart(1)[0]['title'],'Track')

if __name__=='__main__': unittest.main()

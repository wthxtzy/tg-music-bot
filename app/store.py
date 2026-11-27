import json
import sqlite3
import uuid
from .config import DATA

class Store:
    def __init__(self, path=DATA / 'bot.sqlite3'):
        self.db = sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS tracks(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS cart(user INTEGER, track TEXT, PRIMARY KEY(user, track));
          CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, user INTEGER, status TEXT, items TEXT);
          CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        ''')
        # Work interrupted by a restart must be visible rather than stuck forever.
        self.db.execute("UPDATE jobs SET status='interrupted' WHERE status IN ('queued','running')")
        self.db.commit()

    def save_track(self, track):
        ident = uuid.uuid5(uuid.NAMESPACE_URL, track['url']).hex
        track = dict(track, id=ident)
        self.db.execute('INSERT OR REPLACE INTO tracks VALUES (?,?)', (ident, json.dumps(track)))
        self.db.commit()
        return track

    def track(self, ident):
        row = self.db.execute('SELECT payload FROM tracks WHERE id=?', (ident,)).fetchone()
        return json.loads(row[0]) if row else None

    def cart(self, user):
        return [json.loads(r[0]) for r in self.db.execute('SELECT payload FROM cart JOIN tracks ON track=id WHERE user=? ORDER BY cart.rowid', (user,))]

    def add(self, user, ident):
        if not self.track(ident):
            raise ValueError('Трек не найден. Повторите поиск.')
        if len(self.cart(user)) >= 20:
            raise ValueError('В корзине может быть до 20 треков.')
        self.db.execute('INSERT OR IGNORE INTO cart VALUES (?,?)', (user, ident))
        self.db.commit()

    def remove(self, user, ident):
        self.db.execute('DELETE FROM cart WHERE user=? AND track=?', (user, ident))
        self.db.commit()

    def job(self, ident, user):
        row = self.db.execute('SELECT status,items FROM jobs WHERE id=? AND user=?', (ident,user)).fetchone()
        return {'id':ident, 'status':row[0], 'items':json.loads(row[1])} if row else None

    def update_job(self, ident, status, items):
        self.db.execute('UPDATE jobs SET status=?,items=? WHERE id=?', (status,json.dumps(items),ident))
        self.db.commit()

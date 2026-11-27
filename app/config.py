import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

def token():
    value = os.getenv('BOT_TOKEN', '')
    if not value and (ROOT / 'BOT_TOKEN.md').exists():
        value = (ROOT / 'BOT_TOKEN.md').read_text().strip()
    match = re.search(r'\b\d{5,}:[A-Za-z0-9_-]{30,}\b', value)
    if not match:
        raise RuntimeError('Укажите BOT_TOKEN или положите токен в BOT_TOKEN.md')
    return match.group()

PUBLIC_URL = os.getenv('PUBLIC_URL', '').rstrip('/')
DATA = Path(os.getenv('DATA_DIR', str(ROOT / 'data')))
DATA.mkdir(parents=True, exist_ok=True)

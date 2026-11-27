import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl


def validate_init_data(raw, token, now=None):
    pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True)
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError('Duplicate fields')
    received = data.pop('hash', '')
    secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
    check = '\n'.join(f'{k}={v}' for k,v in sorted(data.items()))
    expected = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(received, expected):
        raise ValueError('Invalid signature')
    age = (time.time() if now is None else now) - int(data.get('auth_date', 0))
    if age < -30 or age > 86400:
        raise ValueError('Expired session')
    user = json.loads(data['user'])
    if not isinstance(user, dict) or type(user.get('id')) is not int or user['id'] <= 0:
        raise ValueError('Invalid user')
    return user['id']

"""Generate private local credentials once. Never overwrites an existing .env."""
import os
import secrets
from pathlib import Path


def main():
    path = Path(__file__).resolve().parents[1] / '.env'
    values = {key: secrets.token_urlsafe(32) for key in (
        'POSTGRES_ADMIN_PASSWORD', 'INGEST_PASSWORD', 'READER_PASSWORD',
        'GRAFANA_ADMIN_PASSWORD')}
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'w') as stream:
        stream.write(''.join(f'{key}={value}\n' for key, value in values.items()))
        stream.write('USER_TIMEZONE=UTC\nOURA_CLIENT_ID=\nOURA_CLIENT_SECRET=\n')
    print('Created .env (mode 0600). Keep it private; add your Oura app credentials when ready.')


if __name__ == '__main__':
    main()

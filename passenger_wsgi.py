"""Passenger entry point for the blog on Serv00."""
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

env_file = os.path.join(BASE_DIR, '.env')
if os.path.exists(env_file):
    with open(env_file, encoding='utf-8') as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            os.environ.setdefault(key.strip(), value.strip())

from app import app as application  # noqa: E402

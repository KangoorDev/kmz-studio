"""Translate interface text only; user content stays in the source language."""
import json
from pathlib import Path
import os

def language():
    try:
        folder=Path(os.environ.get('LOCALAPPDATA') or Path.home()/'.cache')/'KMZStudio'
        return json.loads((folder/'studio134.json').read_text('utf8')).get('language','en')
    except (ValueError,OSError,AttributeError):return 'en'

EN=language()=='en'
MESSAGES=json.loads(Path(__file__).with_name('english.json').read_text('utf8')) if EN else {}

def tr(text):
    if not EN:return text
    if text in MESSAGES:return MESSAGES[text]
    if text.startswith('\n'):return '\n'+tr(text[1:])
    return text

def both(pl,en):return en if EN else pl

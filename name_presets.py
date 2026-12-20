from studio_text import tr, both
"""Shared route name suggestions for dialogs and the map editor."""
import json
import os
from pathlib import Path
import tempfile
import unicodedata

ADD_ROUTE_NAME = tr('Dodaj nową nazwę…')


def read_custom_names(path):
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    return {
        layer: [name for name in names if isinstance(name, str) and name.strip() and name != ADD_ROUTE_NAME]
        for layer, names in saved.items() if isinstance(names, list)
    }


def write_custom_names(path, names):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            json.dump(names, output, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def layer_name_category(layer='',color=''):
    plain=layer.casefold()
    category=next((label for label,key in [('Schody','schod'),('Strome zjazdy','strom'),('Obiekty','obiekt'),('Niebieski','niebies'),('Czerwony','czerwon'),('Zielony','zielon'),('Fioletowy','fiolet')] if key in plain),None)
    return category or {'ffd18802':'Niebieski','ff5252ff':'Czerwony','ff589d0f':'Zielony','ffb0279c':'Fioletowy','ffa21f7b':'Fioletowy','ffb73a67':'Fioletowy','ffb654a6':'Fioletowy'}.get((color or '').lower())


def name_category(layer='',color='',name=''):
    category=layer_name_category(layer)
    normalized=''.join(c for c in unicodedata.normalize('NFKD',name.casefold()) if not unicodedata.combining(c))
    if category is None and normalized.startswith('schod'):category='Schody'
    if category is None and 'strom' in normalized and 'zjazd' in normalized:category='Strome zjazdy'
    return category or layer_name_category('',color) or 'Niebieski'

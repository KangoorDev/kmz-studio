"""Install the bundled unpacked Street View extension in a persistent user folder."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import tempfile

FILES=('mapa.js','okno.js','manifest.json')  # Commit the manifest last.
BUNDLED=Path(__file__).resolve().with_name('chrome-extension')


@dataclass(frozen=True)
class Installation:
    folder: Path
    version: str
    status: str
    error: str=''


def version(manifest):
    obj=json.loads(manifest)
    if (not isinstance(obj,dict) or obj.get('name')!='KMZ Studio – Street View'
            or obj.get('manifest_version')!=3
            or obj.get('background')!={'service_worker':'okno.js'}):
        raise ValueError('manifest.json')
    value=obj.get('version')
    if not isinstance(value,str):raise ValueError('version')
    parts=value.split('.')
    if not 1<=len(parts)<=4 or any(not p.isascii() or not p.isdigit() or int(p)>65535 for p in parts):
        raise ValueError('version')
    return value,tuple(map(int,parts))+(0,)*(4-len(parts))


def _write(path,data):
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            temp=Path(f.name)
            f.write(data)
        os.replace(temp,path)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)


def sync_files(source,target,managed=False):
    bundle={n:(source/n).read_bytes() for n in FILES}
    latest,number=version(bundle['manifest.json'])
    if any(not data for data in bundle.values()):raise ValueError('Street View')
    target.mkdir(parents=True,exist_ok=True)
    before={n:(target/n).read_bytes() if (target/n).exists() else None for n in FILES}
    old=before['manifest.json']
    if old is not None:
        try:installed,old_number=version(old)
        except ValueError:
            if not managed:raise
        else:
            if old_number>number:return Installation(target,installed,'newer')
    elif not managed and any(v is not None for v in before.values()):
        raise ValueError(str(target))
    changes=[n for n in FILES if before[n]!=bundle[n]]
    if not changes:return Installation(target,latest,'current')
    replaced=[]
    try:
        for name in changes:
            _write(target/name,bundle[name])
            replaced.append(name)
    except OSError:
        for name in reversed(replaced):
            if before[name] is None:(target/name).unlink(missing_ok=True)
            else:_write(target/name,before[name])
        raise
    return Installation(target,latest,'updated' if old is not None else 'installed')


def install(source=BUNDLED,local=None,home=None):
    home=Path(home or Path.home())
    base=Path(local or os.environ.get('LOCALAPPDATA') or home/'AppData'/'Local')
    root=base/'KMZ Studio'
    target=root/'Street View'
    # Remember only a location identifier, never an arbitrary writable path.
    marker=root/'street-view-location.txt'
    legacy=home/'Documents'/'Codex'/'KMZ Studio - Street View'
    try:
        saved=marker.read_text('ascii').strip() if marker.is_file() else ''
        if saved=='documents':
            target=legacy
        elif (not saved and not target.exists() and base==home/'AppData'/'Local'
              and (legacy/'manifest.json').is_file()):
            try:version((legacy/'manifest.json').read_bytes())
            except (OSError,ValueError):pass
            else:target=legacy
        result=sync_files(Path(source),target,saved in ('local','documents'))
        location='documents' if target==legacy else 'local'
        if saved!=location:
            root.mkdir(parents=True,exist_ok=True)
            _write(marker,location.encode('ascii'))
        return result
    except (OSError,ValueError) as exc:
        # Failure to update an optional add-on must not block opening a map.
        return Installation(target,'','error',str(exc))

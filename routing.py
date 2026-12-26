from studio_text import tr, both
"""OSRM and GraphHopper clients and route sketch state. No UI or third-party packages."""
import json
from itertools import repeat
import math
import threading
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from route_tools import checked_point, meters

PROFILES = {tr('Rower'): 'trekking', tr('Pieszo / bieganie'): 'hiking-mountain'}


def anchor(point):
    point=checked_point(*point[:2])
    return tuple(round(v,12) for v in point[:2])


def leg_key(profile,a,b):
    return profile,anchor(a),anchor(b)


OSRM_PROFILES = {'trekking': 'bike', 'hiking-mountain': 'foot'}
_osrm_lock = threading.Lock()
_next_osrm = 0.


def _check_cancel(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Anulowano trasowanie.')


def _reserve_osrm(cancel):
    global _next_osrm
    with _osrm_lock:
        delay = _next_osrm - time.monotonic()
        if delay > 0:
            if cancel is None:
                time.sleep(delay)
            else:
                cancel.wait(delay)
        _check_cancel(cancel)
        _next_osrm = time.monotonic() + 1.05


class Unavailable(ValueError):
    """Temporary server problem rather than an unroutable pair of points."""


class CreditLimit(ValueError):
    pass


class GraphHopperBalance:
    """One per active API key. Worker publishes immutable snapshots for Tk."""
    def __init__(self):
        self.state = (None, 0., 0.)

    def read(self):
        remaining, reset, pause = self.state
        now = time.monotonic()
        if reset and now >= reset:
            return None, False
        return remaining, now < pause

    def update(self, headers, limited=False):
        headers = {key.lower():value for key,value in (headers or {}).items()}
        def number(name, default=None):
            try:
                value = float(headers[name])
                return value if math.isfinite(value) else default
            except (KeyError, TypeError, ValueError):
                return default
        now = time.monotonic()
        remaining = number('x-ratelimit-remaining')
        cost = number('x-ratelimit-credits', 0 if limited else 1)
        if remaining is not None:
            remaining = max(0., round(remaining-cost, 6))
        elif limited:
            remaining = self.read()[0]
        seconds = number('x-ratelimit-reset')
        reset = now+max(1,seconds) if seconds is not None else self.state[1]
        if remaining == 0 and reset <= now:
            reset = now+60
        pause = now+max(1,number('retry-after',60)) if limited else 0.
        self.state = remaining, reset, pause


def _request(a,b,profile,engine,opener,timeout,cancel,api_key,balance):
    if engine == 'OSRM':
        mode = OSRM_PROFILES[profile]
        coords = ';'.join(f'{lon},{lat}' for lon,lat in (a,b))
        url = (f'https://routing.openstreetmap.de/routed-{mode}/route/v1/{mode}/{coords}'
               '?overview=full&geometries=geojson&steps=false')
    elif engine == 'GraphHopper':
        if not api_key:
            raise ValueError('Kliknij GraphHopper i wpisz klucz API.')
        query=urllib.parse.urlencode([
            ('point',f'{a[1]},{a[0]}'),('point',f'{b[1]},{b[0]}'),
            ('profile',OSRM_PROFILES[profile]),('points_encoded','false'),
            ('instructions','false'),('elevation','true'),('key',api_key)])
        url='https://graphhopper.com/api/1/route?'+query
    request=urllib.request.Request(url,headers={
        'User-Agent':'KMZ-Studio/148 (Windows desktop route planner)',
        'Accept':'application/geo+json, application/json'})
    if engine == 'OSRM':
        _reserve_osrm(cancel)
    _check_cancel(cancel)
    try:
        with (opener or urllib.request.urlopen)(request,timeout=timeout) as response:
            if engine=='GraphHopper':
                balance.update(getattr(response,'headers',None))
            raw=response.read(8*1024*1024+1)
        if len(raw)>8*1024*1024:
            raise ValueError('Trasa jest zbyt duża. Podziel ją na krótsze odcinki.')
        data=json.loads(raw)
        if engine == 'OSRM':
            if data.get('code') != 'Ok':
                raise ValueError(tr('Nie znaleziono połączenia po drogach.'))
            lines=[data['routes'][0]['geometry']['coordinates']]
        elif engine=='GraphHopper':
            lines=[data['paths'][0]['points']['coordinates']]
        if len(lines)!=1 or not 2<=len(lines[0])<=100000:
            raise ValueError('Serwer nie zwrócił poprawnej trasy.')
        points=[checked_point(*p[:3]) for p in lines[0]]
        if meters(points[0],a)>500 or meters(points[-1],b)>500:
            raise ValueError(tr('Przesuń punkty bliżej drogi.'))
        if sum(meters(x,y) for x,y in zip(points,points[1:]))<1:
            raise ValueError('Punkty prowadzą do tego samego miejsca na drodze. Odsuń je od siebie.')
        return points
    except urllib.error.HTTPError as error:
        error.close()
        if engine=='GraphHopper':
            if error.code in (401,403):
                raise ValueError(tr('Sprawdź klucz API i uprawnienia. Kliknij GraphHopper, aby zmienić klucz.')) from None
            if error.code==429:
                balance.update(error.headers,limited=True)
                raise CreditLimit('Limit GraphHopper.') from None
        if error.code==429 or error.code>=500:
            raise Unavailable(tr('Serwer jest zajęty. Spróbuj ponownie później.')) from None
        raise ValueError(tr('Nie znaleziono trasy. Przesuń punkty bliżej dróg.')) from None
    except (OSError,http.client.HTTPException):
        raise Unavailable(tr('Brak odpowiedzi serwera. Sprawdź internet i kliknij „Przelicz”.')) from None
    except (json.JSONDecodeError,UnicodeError,KeyError,AttributeError,TypeError,IndexError,OverflowError):
        raise Unavailable('Serwer nie zwrócił poprawnej trasy.') from None


def fetch_leg(a,b,profile,opener=None,*,cancel=None,report=None,api_key=None,balance=None):
    engine,sep,mode=profile.partition(':')
    if not sep:
        engine,mode='Auto',profile
    if mode not in PROFILES.values() or engine not in ('Auto','OSRM','GraphHopper'):
        raise ValueError('Nieznany profil trasowania.')
    a,b=anchor(a),anchor(b)
    if meters(a,b)<1:
        raise ValueError('Punkty są zbyt blisko siebie. Przesuń je co najmniej o metr.')
    if meters(a,b)>100000:
        raise ValueError('Między kolejnymi punktami może być najwyżej 100 km. Dodaj punkt pośredni.')
    engines=['OSRM']
    if engine=='GraphHopper' or (engine=='Auto' and api_key):
        balance = balance or GraphHopperBalance()
        remaining, paused = balance.read()
        if not paused and remaining != 0:
            engines=['GraphHopper','OSRM']
    errors=[]
    for provider in engines:
        _check_cancel(cancel)
        if report:
            report(provider)
        try:
            timeout = 4 if engine=='Auto' and provider=='GraphHopper' else 25
            return _request(a,b,mode,provider,opener,timeout,cancel,api_key if provider=="GraphHopper" else None,balance)
        except CreditLimit:
            continue
        except ValueError as exc:
            if engine=='GraphHopper' and provider=='GraphHopper':
                raise
            errors.append(f'{provider} — {exc}')
    raise ValueError(' '.join(errors))


def seed_existing(points,profile,with_legs=False):
    """Anchor existing geometry without sending it to a router or changing it."""
    points=[tuple(p) for p in points]
    total=sum(meters(a,b) for a,b in zip(points,points[1:]))
    spacing=max(200,total/40)
    indices=[0]
    distance=0
    for i in range(1,len(points)-1):
        distance+=meters(points[i-1],points[i])
        if distance>=spacing and meters(points[i],points[-1])>=20:
            if anchor(points[i])!=anchor(points[indices[-1]]):
                indices.append(i)
                distance=0
    indices.append(len(points)-1)
    anchors=[anchor(points[i]) for i in indices]
    legs=[points[start:end+1] for start,end in zip(indices,indices[1:])]
    cache={leg_key(profile,a,b):leg for a,b,leg in zip(anchors,anchors[1:],legs)}
    # Keep separate originals for repeated anchor pairs in loops/backtracking.
    return (anchors,cache,legs) if with_legs else (anchors,cache)


def combine(anchors,profile,cache):
    if len(anchors)<2:
        return None
    result=[]
    profiles=repeat(profile) if isinstance(profile,str) else profile
    for selected,a,b in zip(profiles,anchors,anchors[1:]):
        leg=cache.get(leg_key(selected,a,b))
        if not leg:
            return None
        result.extend(leg[1:] if result and result[-1]==leg[0] else leg)
    return result

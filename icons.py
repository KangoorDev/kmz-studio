"""KML point styles and bounded icon image loading (embedded PNG/GIF or HTTP)."""
import math
import posixpath
import urllib.request
from urllib.parse import urlparse,unquote

K='{http://www.opengis.net/kml/2.2}'


def point_style(model,mark):
    reference=mark.findtext(K+'styleUrl','');seen=set();style=None
    while reference.startswith('#') and reference not in seen:
        seen.add(reference);style=model.styles.get(reference[1:])
        if style is None:break
        if style.tag==K+'Style':break
        pair=next((p for p in style.findall(K+'Pair') if p.findtext(K+'key')=='normal'),None)
        reference='' if pair is None else pair.findtext(K+'styleUrl','')
    result={'href':'','color':'ffffffff','scale':1.0,'hotspot':(.5,.5)}
    for candidate in (style,mark.find(K+'Style')):
        if candidate is None:continue
        icon=candidate.find(K+'IconStyle')
        if icon is None:continue
        anchor=icon.find(K+'hotSpot')
        if anchor is not None and anchor.get('xunits')=='fraction' and anchor.get('yunits')=='fraction':
            try:
                x,y=float(anchor.get('x','.5')),float(anchor.get('y','.5'))
                if math.isfinite(x) and math.isfinite(y):result['hotspot']=(x,y)
            except ValueError:pass
        for key,path in (('href','Icon/href'),('color','color'),('scale','scale')):
            value=icon.findtext(K+path.replace('/', '/'+K))
            if value is not None:result[key]=value
    try:
        scale=float(result['scale']);result['scale']=min(2,max(.5,scale)) if math.isfinite(scale) else 1
    except (TypeError,ValueError):result['scale']=1
    color=result['color']
    try:
        if len(color)!=8:raise ValueError()
        int(color,16)
    except (TypeError,ValueError):color='ffffffff'
    result['kml_color']=color
    result['color']='#'+color[6:8]+color[4:6]+color[2:4]
    result['direction_marker']=posixpath.basename(result['href']).startswith('kmz-direction-')
    return result


def read_icon(model,href):
    parsed=urlparse(href)
    if parsed.scheme in ('http','https'):
        request=urllib.request.Request(href,headers={'User-Agent':'KMZ-Studio/148'})
        with urllib.request.urlopen(request,timeout=6) as response:data=response.read(2*1024*1024+1)
    elif not parsed.scheme:
        path=posixpath.normpath(posixpath.join(posixpath.dirname(model.kml_name),unquote(href).replace('\\','/')))
        data=next((data for info,data in model.members if info.filename==path),b'')
    else:raise ValueError('Nieobsługiwany adres ikony.')
    if len(data)>2*1024*1024:raise ValueError('Obraz ikony jest zbyt duży.')
    if data.startswith(b'\x89PNG\r\n\x1a\n') and len(data)>=24:
        w,h=int.from_bytes(data[16:20],'big'),int.from_bytes(data[20:24],'big')
    elif data.startswith((b'GIF87a',b'GIF89a')) and len(data)>=10:
        w,h=int.from_bytes(data[6:8],'little'),int.from_bytes(data[8:10],'little')
    else:raise ValueError('Podgląd ikony obsługuje PNG i GIF.')
    if not 0<w<=2048 or not 0<h<=2048:raise ValueError('Zbyt duże wymiary ikony.')
    return data

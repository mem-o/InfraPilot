"""Detached map projections of complete, already frozen workspace datasets.

GeoJSON coordinates are x/y (longitude/latitude for WGS84), not EPSG axis order.
Only explicit WGS84/EPSG:4326 and bounded EPSG:3857 are supported. Unknown data
stays visible in the unlocated list; no centroid, CRS or chainage is inferred.
"""
from copy import deepcopy
import json
import html
import math
from urllib.parse import urlsplit

from services.infra.contracts import content_hash

RADIUS = 6378137.0
MERCATOR_LIMIT = math.pi * RADIUS
MERCATOR_LATITUDE = math.degrees(math.atan(math.sinh(math.pi)))


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError('Coordinates require finite numeric values')
    return float(value)


def to_wgs84(x, y, crs):
    """Explicit x/y source -> WGS84 lon/lat; EPSG:3857 uses metres.

    Spherical Mercator inverse follows the PROJ webmerc definition, with WGS84
    semi-major axis 6378137 m. Reject outside the normal square instead of clamp.
    """
    x, y = _number(x), _number(y)
    if crs in ('EPSG:4326', 'WGS84'):
        if not -180 <= x <= 180 or not -90 <= y <= 90:
            raise ValueError('Coordinates outside WGS84 range')
        return x, y
    if crs == 'EPSG:3857':
        if abs(x) > MERCATOR_LIMIT or abs(y) > MERCATOR_LIMIT:
            raise ValueError('Coordinates outside supported EPSG:3857 square')
        # Source bounds are checked first. Normalize only floating-point
        # overshoot at the antimeridian, where degrees(pi) can exceed 180.
        longitude = max(-180.0, min(180.0, math.degrees(x / RADIUS)))
        return longitude, math.degrees(math.atan(math.sinh(y / RADIUS)))
    raise ValueError('Unsupported or missing CRS')


def display_coordinate(lon, lat, crs):
    lon, lat = to_wgs84(lon, lat, 'EPSG:4326')
    if crs in ('EPSG:4326', 'WGS84'):
        return f'{lon:.6f}, {lat:.6f} ° · {crs}'
    if crs == 'EPSG:3857' and abs(lat) <= MERCATOR_LATITUDE:
        x = RADIUS * math.radians(lon)
        y = RADIUS * math.asinh(math.tan(math.radians(lat)))
        return f'{x:.3f}, {y:.3f} m · EPSG:3857'
    return '坐标超出 EPSG:3857 可显示范围'


def _coordinate(value, crs):
    if not isinstance(value, list) or len(value) not in (2, 3):
        raise ValueError('Invalid geometry coordinate')
    if len(value) == 3:
        _number(value[2])  # Optional altitude is validated, not used as latitude.
    lon, lat = to_wgs84(value[0], value[1], crs)
    # Qt Location's itemsoverlay uses Web Mercator. Do not silently clamp poles.
    if abs(lat) > MERCATOR_LATITUDE:
        raise ValueError('Coordinate outside supported map projection latitude')
    return {'longitude':lon, 'latitude':lat}


def project_snapshot(data, dataset_id):
    """Validate the existing digest contract; never read the DB or use previews."""
    data = deepcopy(data)
    snapshot, rows, query = data['snapshot'], data['full_rows'], data['query']
    if (not isinstance(dataset_id, str) or not dataset_id or query['entity'] != 'assets'
            or not isinstance(rows, list) or len(rows) != snapshot['total_count']
            or query['filters'] != snapshot['filters']):
        raise ValueError('Incomplete asset snapshot')
    ids = [row['id'] for row in rows]
    if any(not isinstance(ident, str) or not ident for ident in ids) or len(ids) != len(set(ids)):
        raise ValueError('Asset snapshot identities are invalid')
    digest = content_hash({'entity':query['entity'],'filters':query['filters'],
        'group_by':query['group_by'],'aggregates':query['aggregates'],
        'rows':rows,'source_counts':snapshot['source_counts']})
    if digest != snapshot['content_hash']:
        raise ValueError('Asset snapshot hash mismatch')
    result = {'snapshot':snapshot,'dataset_id':dataset_id,'markers':[],'lines':[],
              'unlocated':[], 'assets':[], 'located_count':0}
    for row in rows:
        item = {'asset_id':row['id'],'name':row['name'],'asset_type':row['asset_type'],
                'source_id':row['source_id'],'crs':row.get('crs') or ''}
        try:
            geometry = row.get('geometry_json')
            if geometry is None or geometry == '':
                raise ValueError('Missing geometry / 无位置')
            geometry = json.loads(geometry) if isinstance(geometry, str) else geometry
            if not isinstance(geometry, dict):
                raise ValueError('Invalid geometry object')
            kind, coords = geometry.get('type'), geometry.get('coordinates')
            if kind == 'Point':
                result['markers'].append({**item, **_coordinate(coords,row.get('crs'))})
            elif kind in ('LineString','MultiLineString'):
                parts = [coords] if kind == 'LineString' else coords
                if not isinstance(parts,list) or not parts:
                    raise ValueError('Empty geometry lines')
                projected=[]
                for part in parts:
                    if not isinstance(part,list) or len(part)<2:
                        raise ValueError('geometry LineString requires at least two points')
                    projected.append({**item,'path':[_coordinate(c,row.get('crs')) for c in part]})
                result['lines'].extend(projected)
            else:
                raise ValueError('Unsupported geometry type: '+str(kind))
            result['located_count'] += 1
            item['location_status']='已定位'
        except (ValueError, TypeError, OverflowError) as error:
            item['location_status']='无位置'
            result['unlocated'].append({**item,'reason':str(error)})
        result['assets'].append(item)
    return result


def provider_config(provider, crs, attribution, tile_host):
    if provider not in ('itemsoverlay','osm') or crs not in ('EPSG:4326','WGS84','EPSG:3857'):
        raise ValueError('Unsupported provider or coordinate presentation CRS')
    if not isinstance(attribution,str) or len(attribution)>1000:
        raise ValueError('Invalid attribution')
    if not isinstance(tile_host,str):
        raise ValueError('Invalid tile host')
    if provider == 'osm':
        url=urlsplit(tile_host)
        if (url.scheme!='https' or not url.hostname or url.username or url.password
                or url.query or url.fragment or not attribution.strip()):
            raise ValueError('Custom basemap requires HTTPS host and attribution, without credentials/query')
    return {'provider':provider,'coordinate_crs':crs,'attribution':attribution.strip(),
            'copyright_html':html.escape(attribution.strip()),
            'tile_host':tile_host if provider=='osm' else ''}


def replay_tracks(records):
    """Separate recorded sequences; a chainage-only observation breaks its line."""
    groups={}; lines=[]
    for record in records:
        key=tuple(record.get(k) for k in ('asset_ref','component_ref','direction','lane'))
        line=groups.setdefault(key,[])
        try:
            point=_coordinate([record.get('longitude'),record.get('latitude')],record.get('crs'))
        except ValueError:
            if len(line)>=2:lines.append({'asset_id':key[0],'path':line})
            groups[key]=[]
        else:
            line.append(point)
    for key,line in groups.items():
        if len(line)>=2:lines.append({'asset_id':key[0],'path':line})
    return lines

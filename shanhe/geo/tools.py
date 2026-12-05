from __future__ import annotations

import hashlib
import json
import math
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile


PROJECT = Path(__file__).resolve().parents[1]
DATA = PROJECT.parent / 'xuxiake-data'
ASSETS = PROJECT / 'runtime' / 'geo'


class QueryError(ValueError):
    def __init__(self, code: str, message: str, correction: str = ''):
        super().__init__(message)
        self.code = code
        self.correction = correction

    def as_dict(self):
        return {'code': self.code, 'message': str(self), 'correction': self.correction}


def schema(description, required, **properties):
    return {
        'description': description,
        'inputSchema': {
            'type': 'object', 'properties': properties, 'required': required,
            'additionalProperties': False,
        },
    }


STRING = {'type': 'string', 'minLength': 1}
BBOX = {'type': 'array', 'items': {'type': 'number'}, 'minItems': 4, 'maxItems': 4}
LIMIT = {'type': 'integer', 'minimum': 1, 'maximum': 200}
SCHEMAS = {
    'lookup_sentence': schema('Retrieve one exact historical sentence and source URL.',
                              ['sentence_id'], sentence_id=STRING),
    'search_diary': schema('Find exact text or phrases in the source edition or translation.', ['query'],
                           query=STRING, chapter_id=STRING, limit=LIMIT),
    'timeline_days': schema('Retrieve day entries with their original date labels and point IDs.',
                            ['chapter_id'], chapter_id=STRING, year={'type': 'integer'}, limit=LIMIT),
    'spatial_query': schema('Find original map candidates within a WGS84 lon/lat bounding box.', ['bbox'],
                            bbox=BBOX, chapter_id=STRING, year={'type': 'integer'}, limit=LIMIT),
    'buffer_points': schema('Find candidate points inside a metric buffer from an existing point ID.',
                             ['center_id', 'radius_m'], center_id=STRING,
                             radius_m={'type': 'number', 'exclusiveMinimum': 0, 'maximum': 500000},
                             chapter_id=STRING, limit=LIMIT),
    'asset_info': schema('Get a local source or derived artifact and its provenance.', ['asset_id'],
                         asset_id=STRING),
    'raster_stats': schema('Calculate real raster band statistics excluding NoData and report coverage.',
                           ['asset_id'], asset_id=STRING, bbox=BBOX,
                           band={'type': 'integer', 'minimum': 1}),
    'slope_stats': schema('Compute slope in degrees on a DEM warped to a local metric CRS.', ['asset_id'],
                           asset_id=STRING, bbox=BBOX),
    'clip_raster': schema('Write a georeferenced GeoTIFF window retaining its source data mask.',
                           ['asset_id', 'bbox'], asset_id=STRING, bbox=BBOX),
    'crop_image': schema('Crop an image to [left, top, right, bottom] fractions between 0 and 1.',
                          ['asset_id', 'bbox'], asset_id=STRING, bbox=BBOX),
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def normalized(value):
    return unicodedata.normalize('NFKC', str(value)).casefold()


def ordered_box(bbox, geographic=True):
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or any(isinstance(v, bool) for v in bbox):
        raise QueryError('BAD_BBOX', 'bbox must have four numeric coordinates')
    try:
        x0, y0, x1, y1 = [float(value) for value in bbox]
    except (TypeError, ValueError) as error:
        raise QueryError('BAD_BBOX', 'bbox coordinates must be numeric') from error
    if geographic:
        valid = -180 <= x0 < x1 <= 180 and -90 <= y0 < y1 <= 90
        correction = 'Provide [west, south, east, north] in longitude and latitude (EPSG:4326).'
    else:
        valid = 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1
        correction = 'Provide [left, top, right, bottom] as fractions of the image dimensions.'
    if not valid:
        raise QueryError('BAD_BBOX', 'bbox coordinates are out of range or unordered', correction)
    return x0, y0, x1, y1


def metric_epsg(lon, lat):
    if not -80 <= lat <= 84:
        raise QueryError('OUTSIDE_UTM', 'Latitude is outside standard UTM coverage.')
    zone = max(1, min(60, int((lon + 180) // 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def limit_rows(count):
    if type(count) is not int or not 1 <= count <= 200:
        raise QueryError('BAD_LIMIT', 'limit must be an integer between 1 and 200')
    return count


class GeoTools:
    schemas = SCHEMAS

    def __init__(self, data_root=None, asset_dir=None):
        self.data_root = Path(data_root or DATA).resolve()
        self.asset_dir = Path(asset_dir or ASSETS).resolve()
        self._sentences = None
        self._points = None
        self._timeline = None
        self._assets = None

    @property
    def sentences(self):
        if self._sentences is None:
            path = self.data_root / 'museum-text' / '逐句文白语料.jsonl'
            with path.open(encoding='utf-8-sig') as source:
                self._sentences = {record['id']: record for line in source if (record := json.loads(line))}
        return self._sentences

    @property
    def points(self):
        if self._points is None:
            extras = read_json(self.data_root / 'museum-extras' / '地图点位与语料关联.json')
            links = {record['pointId']: record['sentenceId'] for record in extras['records']}
            points = {}
            for name, kind in [('classmate-selected-places.geojson', 'curated'),
                               ('museum-xuxiake-candidates.geojson', 'candidate')]:
                for feature in read_json(self.data_root / name)['features']:
                    properties = feature['properties']
                    point_id = feature['id']
                    points[point_id] = {
                        'id': point_id, 'kind': kind, 'coordinates': feature['geometry']['coordinates'],
                        'place': properties['placeName'], 'chapter_id': properties.get('chapterId'),
                        'year': properties.get('year'), 'date': properties.get('sourceDateLabel'),
                        'sentence_id': links.get(point_id),
                        'source': properties.get('sourceSentenceUrl') or properties.get('sourceUrl'),
                    }
            self._points = points
        return self._points

    @property
    def timeline(self):
        if self._timeline is None:
            self._timeline = read_json(self.data_root / 'museum-extras' / '逐日时间轴.json')['records']
        return self._timeline

    @property
    def assets(self):
        if self._assets is None:
            index = self.asset_dir / 'assets.json'
            self._assets = read_json(index) if index.exists() else {}
        return self._assets

    def call(self, name, arguments):
        if name not in self.schemas:
            raise QueryError('UNKNOWN_TOOL', f'No registered tool named {name}')
        if not isinstance(arguments, dict):
            raise QueryError('BAD_ARGUMENTS', 'Tool arguments must be an object.')
        contract = self.schemas[name]['inputSchema']
        if set(arguments) - set(contract['properties']) or set(contract['required']) - set(arguments):
            raise QueryError('BAD_ARGUMENTS', f'Expected {contract["required"]} for {name}')
        return getattr(self, name)(**arguments)

    def lookup_sentence(self, sentence_id):
        if not isinstance(sentence_id, str) or sentence_id not in self.sentences:
            raise QueryError('UNKNOWN_SENTENCE', f'Unknown source sentence {sentence_id!r}',
                             'Use a sentence ID returned by search_diary or spatial_query.')
        return self._sentence_result(self.sentences[sentence_id])

    @staticmethod
    def _sentence_result(record):
        return {
            'id': record['id'], 'chapter_id': record['chapterId'], 'chapter': record['chapter'],
            'paragraph_id': record['paragraphId'], 'year': record['year'],
            'original': record['original'], 'translation': record['translation'],
            'translation_status': record['translationStatus'], 'source': record['sourceSentenceUrl'],
        }

    def search_diary(self, query, chapter_id=None, limit=8):
        limit_rows(limit)
        term = normalized(query).strip() if isinstance(query, str) else ''
        if not term or len(term) > 120:
            raise QueryError('BAD_QUERY', 'Expected a nonempty exact search phrase up to 120 characters.')
        matches = []
        for row in self.sentences.values():
            if chapter_id is not None and row['chapterId'] != chapter_id:
                continue
            exact = term in normalized(row['original'])
            if exact or term in normalized(row['translation'] or ''):
                matches.append((0 if exact else 1, row))
        matches.sort(key=lambda pair: pair[0])
        return {'query': query, 'count': len(matches),
                'hits': [self._sentence_result(row) for _, row in matches[:limit]]}

    def timeline_days(self, chapter_id, year=None, limit=50):
        limit_rows(limit)
        rows = [row for row in self.timeline if row['chapterId'] == chapter_id
                and (year is None or row['year'] == year)]
        return {'chapter_id': chapter_id, 'count': len(rows), 'hits': rows[:limit]}

    def _candidates(self, chapter_id=None, year=None):
        return (row for row in self.points.values() if row['kind'] == 'candidate'
                and (chapter_id is None or row['chapter_id'] == chapter_id)
                and (year is None or row['year'] == year))

    def spatial_query(self, bbox, chapter_id=None, year=None, limit=50):
        x0, y0, x1, y1 = ordered_box(bbox)
        limit_rows(limit)
        hits = [row for row in self._candidates(chapter_id, year)
                if x0 <= row['coordinates'][0] <= x1 and y0 <= row['coordinates'][1] <= y1]
        return {'bbox': [x0, y0, x1, y1], 'crs': 'EPSG:4326', 'count': len(hits), 'hits': hits[:limit]}

    def buffer_points(self, center_id, radius_m, chapter_id=None, limit=50):
        from pyproj import Transformer

        limit_rows(limit)
        if not isinstance(radius_m, (float, int)) or isinstance(radius_m, bool) or not 0 < radius_m <= 500000:
            raise QueryError('BAD_RADIUS', 'radius_m must be between 0 and 500000.',
                             'Convert the requested distance to metres, for example 5 km = 5000 m.')
        if not isinstance(center_id, str) or center_id not in self.points:
            raise QueryError('UNKNOWN_POINT', f'Point ID {center_id!r} was not found.')
        center = self.points[center_id]
        lon, lat = center['coordinates']
        epsg = metric_epsg(lon, lat)
        project = Transformer.from_crs(4326, epsg, always_xy=True)
        unproject = Transformer.from_crs(epsg, 4326, always_xy=True)
        cx, cy = project.transform(lon, lat)
        candidates = list(self._candidates(chapter_id))
        xy = [row['coordinates'] for row in candidates]
        xs, ys = project.transform([x for x, _ in xy], [y for _, y in xy])
        hits = []
        for row, x, y in zip(candidates, xs, ys):
            distance = math.hypot(x - cx, y - cy)
            if distance <= radius_m:
                hits.append((distance, row))
        hits.sort(key=lambda item: (item[0], item[1]['id']))
        ring = [unproject.transform(cx + radius_m * math.cos(i * math.tau / 64),
                                    cy + radius_m * math.sin(i * math.tau / 64)) for i in range(64)]
        ring.append(ring[0])
        return {
            'center': center, 'radius_m': radius_m, 'analysis_crs': f'EPSG:{epsg}', 'count': len(hits),
            'hits': [{**row, 'distance_m': round(distance, 2)} for distance, row in hits[:limit]],
            'geometry': {'type': 'Polygon', 'coordinates': [[list(position) for position in ring]]},
            'geometry_crs': 'EPSG:4326',
        }

    def _asset_record(self, asset_id):
        if not isinstance(asset_id, str):
            raise QueryError('ASSET_UNAVAILABLE', 'An asset ID must be a string.')
        if asset_id not in self.assets:
            index = self.asset_dir / 'assets.json'
            if index.exists():
                self.assets.update(read_json(index))
        if asset_id.startswith(('crop-', 'clip-')) and len(asset_id) == 29 and all(
                value in '0123456789abcdef' for value in asset_id[5:]):
            directory = 'crops' if asset_id.startswith('crop-') else 'raster-clips'
            metadata = self.asset_dir / directory / f'{asset_id}.json'
            if asset_id not in self.assets and metadata.is_file():
                self.assets[asset_id] = read_json(metadata)
        if asset_id not in self.assets:
            raise QueryError('ASSET_UNAVAILABLE', f'Local asset {asset_id!r} is unavailable.',
                             'Prepare the source data or select a registered asset.')
        return self.assets[asset_id]

    def artifact_path(self, asset_id):
        path = (self.asset_dir / self._asset_record(asset_id)['path']).resolve()
        if not path.is_relative_to(self.asset_dir) or not path.is_file():
            raise QueryError('ASSET_UNAVAILABLE', f'Local file for {asset_id!r} is unavailable.')
        return path

    def asset_info(self, asset_id):
        self.artifact_path(asset_id)
        return {'id': asset_id, **self.assets[asset_id]}

    def raster_stats(self, asset_id, bbox=None, band=1):
        from .raster import raster_stats

        return raster_stats(self.artifact_path(asset_id), asset_id, bbox, band)

    def slope_stats(self, asset_id, bbox=None):
        from .raster import slope_stats

        if self.asset_info(asset_id)['kind'] != 'dem':
            raise QueryError('EXPECTED_DEM', 'Slope requires an elevation raster in metres.')
        return slope_stats(self.artifact_path(asset_id), asset_id, bbox)

    def _register_artifact(self, asset_id, output, record):
        record['path'] = output.relative_to(self.asset_dir).as_posix()
        record['sha256'] = hashlib.sha256(output.read_bytes()).hexdigest()
        metadata = output.with_suffix('.json')
        if not metadata.exists():
            with NamedTemporaryFile(dir=output.parent, suffix='.json', mode='w', encoding='utf-8',
                                    delete=False) as stream:
                tmp = Path(stream.name)
                json.dump(record, stream, ensure_ascii=False)
            tmp.replace(metadata)
        self.assets[asset_id] = record
        return {'id': asset_id, **record}

    def clip_raster(self, asset_id, bbox):
        from .raster import write_clip

        bounds = ordered_box(bbox)
        source = self.artifact_path(asset_id)
        record = self.assets[asset_id]
        if record['kind'] not in ('dem', 'optical_raster'):
            raise QueryError('EXPECTED_RASTER', 'The asset is not a registered georeferenced raster.')
        key = hashlib.sha256(json.dumps([asset_id, record.get('sha256'), bounds]).encode()).hexdigest()[:24]
        clip_id = f'clip-{key}'
        cached = self.asset_dir / 'raster-clips' / f'{clip_id}.json'
        if cached.is_file():
            return self.asset_info(clip_id)
        output = cached.with_suffix('.tif')
        output.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=output.parent, suffix='.tif', delete=False) as stream:
            temp = Path(stream.name)
        try:
            details = write_clip(source, temp, bounds)
            temp.replace(output)
        finally:
            temp.unlink(missing_ok=True)
        return self._register_artifact(clip_id, output, {'kind': record['kind'], 'source_asset_id': asset_id,
                                                         'bbox': list(bounds), **details})

    def crop_image(self, asset_id, bbox):
        from PIL import Image, UnidentifiedImageError

        fractions = ordered_box(bbox, geographic=False)
        source = self.artifact_path(asset_id)
        source_record = self.assets[asset_id]
        if source_record.get('preview_id'):
            return self.crop_image(source_record['preview_id'], bbox)
        key = hashlib.sha256(json.dumps([asset_id, source_record.get('sha256'), fractions]).encode()).hexdigest()[:24]
        child_id = f'crop-{key}'
        relative = Path('crops') / f'{child_id}.png'
        output = self.asset_dir / relative
        try:
            with Image.open(source) as image:
                width, height = image.size
                crop_box = (math.floor(fractions[0] * width), math.floor(fractions[1] * height),
                            math.ceil(fractions[2] * width), math.ceil(fractions[3] * height))
                if not output.exists():
                    output.parent.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(dir=output.parent, suffix='.png', delete=False) as stream:
                        tmp = Path(stream.name)
                        image.convert('RGB').crop(crop_box).save(stream, format='PNG')
                    tmp.replace(output)
        except (OSError, UnidentifiedImageError) as error:
            raise QueryError('IMAGE_DECODE_FAILED', f'Cannot decode image {asset_id!r}.') from error
        record = {
            'kind': 'crop', 'source_asset_id': asset_id,
            'pixel_bbox': list(crop_box), 'width': crop_box[2] - crop_box[0], 'height': crop_box[3] - crop_box[1],
        }
        return self._register_artifact(child_id, output, record)

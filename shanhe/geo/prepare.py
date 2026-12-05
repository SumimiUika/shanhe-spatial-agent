"""Prepare offline maps or download and crop Guilin's public raster assets."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .tools import ASSETS, GeoTools, metric_epsg


GUILIN_BBOX = [110.17, 25.17, 110.40, 25.38]
DALI_BBOX = [100.05, 25.61, 100.30, 25.84]
MAPS = {
    'guilin-map': (GUILIN_BBOX, '桂林 · 游记点位候选', None),
    'huangshan-map': ([117.87, 29.94, 118.54, 30.37], '黄山 · 游记点位候选', None),
    'tiantai-map': ([120.80, 28.80, 121.53, 29.40], '天台 · 游记点位候选', 'tiantai'),
    'yandang-map': ([120.75, 28.00, 121.38, 28.79], '雁荡 · 游记点位候选', 'yandang'),
    'lushan-map': ([115.78, 29.49, 116.32, 29.90], '庐山 · 游记点位候选', 'lushan'),
    'songshan-map': ([112.15, 34.28, 113.78, 34.82], '嵩山 · 游记点位候选', 'songshan'),
    'taihua-map': ([109.75, 33.55, 110.9, 34.76], '太华 · 游记点位候选', 'taihua'),
    'liuzhou-map': ([109.22, 24.16, 109.66, 24.62], '柳州 · 游记点位候选', None),
    'kunming-map': ([102.48, 24.79, 102.99, 25.31], '昆明 · 游记点位候选', None),
    'jiangshan-map': ([118.34, 28.45, 118.91, 28.99], '江山 · 游记点位候选', None),
}
DEM_ID = 'Copernicus_DSM_COG_10_N25_00_E110_00_DEM'
DALI_DEM_ID = 'Copernicus_DSM_COG_10_N25_00_E100_00_DEM'
STAC_SEARCH = 'https://earth-search.aws.element84.com/v1/search'
SENTINEL_HOSTS = {'sentinel-cogs.s3.us-west-2.amazonaws.com', 'sentinel-cogs.s3.amazonaws.com'}
LICENSE_DEM = 'https://registry.opendata.aws/copernicus-dem/#license'
LICENSE_SENTINEL = 'https://sentinels.copernicus.eu/documents/247904/690755/Sentinel_Data_Legal_Notice'


def record_file(file, **metadata):
    return {'path': file.name, 'sha256': hashlib.sha256(file.read_bytes()).hexdigest(), **metadata}


def save_index(directory, records):
    path = directory / 'assets.json'
    existing = json.loads(path.read_bytes()) if path.exists() else {}
    with NamedTemporaryFile(dir=directory, suffix='.json', mode='w', encoding='utf-8', delete=False) as stream:
        tmp = Path(stream.name)
        json.dump({**existing, **records}, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    tmp.replace(path)


def make_map(geo, target, aoi, title, chapter_id=None):
    from PIL import Image, ImageDraw, ImageFont

    width, height = 1120, 900
    image = Image.new('RGB', (width, height), '#faf6eb')
    draw = ImageDraw.Draw(image)
    options = [Path.home().drive + '/Windows/Fonts/msyh.ttc', 'C:/Windows/Fonts/simsun.ttc',
               '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc']
    font_name = next((p for p in options if Path(p).is_file()), None)
    font = ImageFont.truetype(font_name, 23) if font_name else ImageFont.load_default()
    heading = ImageFont.truetype(font_name, 34) if font_name else font
    left, top, right, bottom = 132, 98, width - 86, height - 108
    x0, y0, x1, y1 = aoi

    def pixel(x, y):
        return (round(left + (x - x0) / (x1 - x0) * (right - left)),
                round(top + (y1 - y) / (y1 - y0) * (bottom - top)))

    draw.rectangle((left, top, right, bottom), fill='#f0f2e9', outline='#687d71', width=2)
    draw.text((left, 32), title, font=heading, fill='#1b4136')
    for index in range(1, 5):
        lng, lat = x0 + index * (x1 - x0) / 5, y0 + index * (y1 - y0) / 5
        x, y = pixel(lng, lat)
        draw.line((x, top, x, bottom), fill='#cbd4c8', width=1)
        draw.line((left, y, right, y), fill='#cbd4c8', width=1)
        draw.text((x - 34, bottom + 12), f'{lng:.2f} E', font=font, fill='#38594b')
        draw.text((35, y - 12), f'{lat:.2f} N', font=font, fill='#38594b')
    features = geo.spatial_query(aoi, chapter_id=chapter_id, limit=200)['hits']
    unique = {}
    for feature in features:
        unique.setdefault(tuple(feature['coordinates']), feature)
    labels = []
    occupied = []
    for index, (coordinate, feature) in enumerate(unique.items(), 1):
        x, y = pixel(*coordinate)
        draw.ellipse((x - 7, y - 7, x + 7, y + 7), fill='#a24a2e', outline='white', width=2)
        label = f'{index} {feature["place"]}'
        label_bbox = draw.textbbox((0, 0), label, font=font)
        label_width, label_height = label_bbox[2], label_bbox[3] + 2
        lx = x + 14 if x + 14 + label_width < right else x - 14 - label_width
        ly = max(top + 6, min(y - 16, bottom - label_height))
        box = (lx, ly, lx + label_width, ly + label_height)
        if any(box[0] < bx[2] and box[2] > bx[0] and box[1] < bx[3] and box[3] > bx[1] for bx in occupied):
            continue
        occupied.append(box)
        draw.text((lx, ly), label, font=font, fill='#173e32', stroke_width=2, stroke_fill='#f0f2e9')
        labels.append({'id': feature['id'], 'label': label, 'place': feature['place'], 'pixel': [x, y],
                       'normalized_label_box': [box[0] / width, box[1] / height,
                                                box[2] / width, box[3] / height]})
    draw.text((left, height - 57), '游记点位候选 · WGS84 · 同坐标取首条标注', font=font, fill='#38594b')
    image.save(target, optimize=True)
    return record_file(target, kind='candidate_map', title=title, bbox=aoi, crs='EPSG:4326',
                       source='xuxiake-data/museum-xuxiake-candidates.geojson',
                       labels=labels, point_ids=[feature['id'] for feature in features])


def offline_assets(geo, records):
    for name, (extent, title, chapter) in MAPS.items():
        if name in records and records[name].get('bbox') == extent:
            continue
        records[name] = make_map(geo, geo.asset_dir / f'{name}.png', extent, title, chapter)
    save_index(geo.asset_dir, records)


def sentinel_items():
    payload = {
        'collections': ['sentinel-2-l2a'], 'bbox': GUILIN_BBOX,
        'datetime': '2024-01-01T00:00:00Z/2025-12-31T23:59:59Z', 'limit': 30,
        'query': {'eo:cloud_cover': {'lt': 12}},
    }
    request = Request(STAC_SEARCH, data=json.dumps(payload).encode(), method='POST',
                      headers={'Content-Type': 'application/json', 'User-Agent': 'shanhe/0.1'})
    with urlopen(request, timeout=30) as response:
        hits = json.load(response)['features']
    west, south, east, north = GUILIN_BBOX

    def rank(item):
        x0, y0, x1, y1 = item['bbox']
        covers = x0 <= west and y0 <= south and x1 >= east and y1 >= north
        return (not covers, item['properties'].get('eo:cloud_cover', 100), item['id'])

    return sorted(hits, key=rank)


def _clip(source_path, target, scale, bands, bbox):
    import math

    from .raster import raster_window, window_transform

    import numpy as np
    import rasterio
    from rasterio.enums import Resampling

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='35',
                      GDAL_HTTP_MAX_RETRY='2', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif'):
        with rasterio.open(source_path) as source:
            window = raster_window(source, bbox, max_pixels=15000000)
            if window.width < 10 or window.height < 10:
                raise RuntimeError('Unexpected source window dimensions.')
            shape = (len(bands), math.ceil(window.height / scale), math.ceil(window.width / scale))
            content = source.read(bands, out_shape=shape, window=window, masked=True,
                                  resampling=Resampling.bilinear)
            validity = ~np.ma.getmaskarray(content).any(axis=0)
            if validity.mean() < 0.87:
                raise RuntimeError(f'Insufficient valid raster coverage: {validity.mean():.3f}')
            transform = window_transform(source, window, shape[2], shape[1])
            profile = dict(driver='GTiff', height=shape[1], width=shape[2], count=len(bands),
                           dtype=content.dtype, crs=source.crs, transform=transform, compress='deflate',
                           nodata=source.nodata)
            tmp = target.with_suffix('.part.tif')
            with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(tmp, 'w', **profile) as dest:
                dest.write(content.filled(source.nodata if source.nodata is not None else 0))
                dest.write_mask(validity.astype('uint8') * 255)
            tmp.replace(target)
            return {'bbox': bbox, 'crs': source.crs.to_string(), 'pixel_size': [transform.a, -transform.e],
                    'width': shape[2], 'height': shape[1], 'valid_fraction': round(float(validity.mean()), 5)}


def clip_remote(url, target, scale, bands, bbox=GUILIN_BBOX, range_first=True):
    from rasterio.errors import RasterioIOError

    if range_first:
        try:
            return _clip(url, target, scale, bands, bbox)
        except RasterioIOError as error:
            print(f'Range read failed ({error}). Retrying with bounded source download.', flush=True)
    cap = 350 * 1024 * 1024
    tmp = None
    try:
        with NamedTemporaryFile(dir=target.parent, suffix='.tif', prefix='source-', delete=False) as stream:
            tmp = Path(stream.name)
            request = Request(url, headers={'User-Agent': 'shanhe/0.1'})
            with urlopen(request, timeout=60) as response:
                expected = response.headers.get('Content-Length')
                if expected and int(expected) > cap:
                    raise RuntimeError('The source download exceeds the configured size limit.')
                size = 0
                while content := response.read(1024 * 1024):
                    size += len(content)
                    if size > cap:
                        raise RuntimeError('The source download exceeds the configured size limit.')
                    stream.write(content)
        return _clip(tmp, target, scale, bands, bbox)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def preview(path, output, elevation=False):
    import numpy as np
    import rasterio
    from PIL import Image

    with rasterio.open(path) as source:
        if not elevation:
            pixels = np.moveaxis(source.read([1, 2, 3]), 0, 2).astype('uint8')
            image = Image.fromarray(pixels, mode='RGB')
        else:
            data = source.read(1, masked=True).astype('float32').filled(np.nan)
            valid = np.isfinite(data)
            low, high = np.percentile(data[valid], (2, 98))
            display = np.nan_to_num(np.clip((data - low) / max(high - low, 1.0), 0, 1))
            green = (60 + 180 * display).astype('uint8')
            image = Image.fromarray(np.stack((green, green, green), axis=-1), mode='RGB')
        image.thumbnail((1120, 1120), Image.Resampling.LANCZOS)
        image.save(output, optimize=True)
        return {'width': image.width, 'height': image.height}


def terrain_image(path, output, bbox):
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.crs import CRS
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    with rasterio.open(path) as source:
        west, south, east, north = bbox
        target = CRS.from_epsg(metric_epsg((west + east) / 2, (south + north) / 2))
        transform, width, height = calculate_default_transform(source.crs, target, source.width,
                                                                source.height, *source.bounds)
        data = source.read(1, masked=True).astype('float32').filled(np.nan)
        metric = np.full((height, width), np.nan, dtype='float32')
        reproject(data, metric, src_transform=source.transform, src_crs=source.crs, src_nodata=np.nan,
                  dst_transform=transform, dst_crs=target, dst_nodata=np.nan, resampling=Resampling.bilinear)
        dy, dx = np.gradient(metric, abs(transform.e), transform.a)
        norm = np.sqrt(dx ** 2 + dy ** 2 + 1)
        light = (0.5 * dx - 0.5 * dy + 0.7071) / norm
        shade = np.nan_to_num(light, nan=0)
        gray = (255 * np.clip(shade, 0, 1)).astype('uint8')
        image = Image.fromarray(gray, mode='L')
        image.thumbnail((1120, 1120), Image.Resampling.LANCZOS)
        image.save(output, optimize=True)
        return {'width': image.width, 'height': image.height, 'analysis_crs': target.to_string()}


def prepare_dem(directory, records, prefix, bbox, scene_id):
    asset_id = f'{prefix}-dem'
    dem_file = directory / f'{asset_id}.tif'
    if asset_id in records and dem_file.exists():
        return
    source = f'https://copernicus-dem-30m.s3.amazonaws.com/{scene_id}/{scene_id}.tif'
    info = clip_remote(source, dem_file, 1, [1], bbox=bbox, range_first=False)
    preview_id = f'{asset_id}-preview'
    shade_id = f'{prefix}-hillshade'
    dem_preview = directory / f'{preview_id}.png'
    terrain_file = directory / f'{shade_id}.png'
    assets = {
        preview_id: record_file(dem_preview, **preview(dem_file, dem_preview, elevation=True),
                                kind='elevation_preview', source_asset_id=asset_id),
        shade_id: record_file(terrain_file, **terrain_image(dem_file, terrain_file, bbox),
                              kind='hillshade', source_asset_id=asset_id),
        asset_id: record_file(dem_file, **info, kind='dem', source=source, scene_id=scene_id,
                              nominal_resolution_m=30, vertical_unit='m',
                              dataset='Copernicus GLO-30 digital surface model', preview_id=preview_id,
                              license=LICENSE_DEM, retrieved_at=datetime.now(timezone.utc).isoformat()),
    }
    records.update(assets)
    save_index(directory, assets)


def remote_assets(directory, records):
    prepare_dem(directory, records, 'guilin', GUILIN_BBOX, DEM_ID)
    now = datetime.now(timezone.utc).isoformat()
    sentinel_file = directory / 'guilin-sentinel.tif'
    if 'guilin-sentinel' in records and sentinel_file.exists():
        return
    failures = []
    for item in sentinel_items()[:5]:
        visual = item['assets'].get('visual', {}).get('href')
        if not visual or urlsplit(visual).hostname not in SENTINEL_HOSTS:
            continue
        try:
            info = clip_remote(visual, sentinel_file, 2, [1, 2, 3])
        except Exception as error:
            failures.append(f'{item["id"]}: {error}')
            continue
        item_file = directory / 'guilin-sentinel-item.json'
        item_file.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding='utf-8')
        image_file = directory / 'guilin-sentinel-preview.png'
        records['guilin-sentinel-preview'] = record_file(image_file, **preview(sentinel_file, image_file),
                                                       kind='sentinel_rgb', source_asset_id='guilin-sentinel')
        records['guilin-sentinel'] = record_file(sentinel_file, **info, kind='optical_raster',
                                                stac_item=item_file.name, scene_id=item['id'], source=visual,
                                                date=item['properties']['datetime'],
                                                cloud_cover=item['properties'].get('eo:cloud_cover'),
                                                nominal_resolution_m=20, preview_id='guilin-sentinel-preview',
                                                license=LICENSE_SENTINEL, retrieved_at=now)
        save_index(directory, records)
        return
    raise RuntimeError('No qualified Sentinel-2 scene could be cropped. ' + ' | '.join(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, default=ASSETS)
    parser.add_argument('--download', action='store_true')
    parser.add_argument('--training-dem', action='store_true', help='Prepare geographically independent Dali elevation assets.')
    args = parser.parse_args()
    geo = GeoTools(asset_dir=args.out)
    geo.asset_dir.mkdir(parents=True, exist_ok=True)
    records = geo.assets
    if any(records.get(name, {}).get('bbox') != parameters[0] for name, parameters in MAPS.items()):
        offline_assets(geo, records)
    if args.download:
        remote_assets(geo.asset_dir, records)
    if args.training_dem:
        prepare_dem(geo.asset_dir, records, 'dali', DALI_BBOX, DALI_DEM_ID)
    for asset_id, row in records.items():
        print(f'{asset_id}: {row["kind"]} {row.get("width", "")}x{row.get("height", "")}', flush=True)


if __name__ == '__main__':
    main()

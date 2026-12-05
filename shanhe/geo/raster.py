from __future__ import annotations

import math
import sys

from .tools import ASSETS, QueryError, metric_epsg, ordered_box


# The workspace's legacy Rasterio can use the isolated Affine pin from data preparation.
_affine_compat = ASSETS / '_compat'
if 'affine' not in sys.modules and (_affine_compat / 'affine' / '__init__.py').is_file():
    sys.path.insert(0, str(_affine_compat))
    try:
        import affine
    finally:
        sys.path.pop(0)

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds
from rasterio.windows import Window

def raster_window(source, bbox, max_pixels=6000000):
    if source.crs is None:
        raise QueryError('MISSING_CRS', 'Raster has no coordinate reference system.')
    transform = source.transform
    if transform.b or transform.d or transform.a <= 0 or transform.e >= 0:
        raise QueryError('ROTATED_RASTER', 'Prepare a north-up raster before spatial analysis.')
    extent = Window(0, 0, source.width, source.height)
    if bbox is None:
        window = extent
    else:
        west, south, east, north = transform_bounds('EPSG:4326', source.crs, *ordered_box(bbox))
        left = math.floor((west - transform.c) / transform.a)
        right = math.ceil((east - transform.c) / transform.a)
        top = math.floor((north - transform.f) / transform.e)
        bottom = math.ceil((south - transform.f) / transform.e)
        try:
            window = Window(left, top, right - left, bottom - top).intersection(extent)
        except rasterio.errors.WindowError as error:
            raise QueryError('NO_RASTER_OVERLAP', 'The requested region does not intersect the raster.') from error
    if window.width * window.height > max_pixels:
        raise QueryError('RASTER_WINDOW_TOO_LARGE', 'The requested raster region is too large.',
                         'Use a smaller area of interest.')
    return window


def window_transform(source, window, width, height):
    from affine import Affine

    transform = source.transform
    return Affine(transform.a * window.width / width, 0, transform.c + window.col_off * transform.a,
                  0, transform.e * window.height / height, transform.f + window.row_off * transform.e)


def _describe(data):
    valid = data[np.isfinite(data)]
    if not valid.size:
        raise QueryError('NO_VALID_PIXELS', 'The study window contains no valid pixels.')
    return {
        'min': round(float(valid.min()), 4), 'max': round(float(valid.max()), 4),
        'mean': round(float(valid.mean(dtype=np.float64)), 4),
        'stddev': round(float(valid.std(dtype=np.float64)), 4), 'valid_pixels': int(valid.size),
        'invalid_pixels': int(data.size - valid.size), 'valid_fraction': round(valid.size / data.size, 6),
    }


def raster_stats(path, asset_id, bbox, band):
    with rasterio.open(path) as source:
        if type(band) is not int or not 1 <= band <= source.count:
            raise QueryError('BAD_BAND', f'Expected raster band 1 to {source.count}.')
        window = raster_window(source, bbox)
        values = source.read(band, window=window, masked=True).astype('float32').filled(np.nan)
        return {
            'asset_id': asset_id, 'band': band, 'bbox_wgs84': bbox, 'crs': source.crs.to_string(),
            'nodata': source.nodatavals[band - 1],
            'pixel_size': [source.transform.a, abs(source.transform.e)], **_describe(values),
        }


def write_clip(source_path, target, bbox):
    with rasterio.open(source_path) as source:
        window = raster_window(source, bbox)
        width, height = int(window.width), int(window.height)
        transform = window_transform(source, window, width, height)
        profile = {
            'driver': 'GTiff', 'count': source.count, 'dtype': source.dtypes[0],
            'crs': source.crs, 'transform': transform, 'width': width, 'height': height,
            'nodata': source.nodata, 'compress': 'deflate',
        }
        valid = source.dataset_mask(window=window)
        with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True), rasterio.open(target, 'w', **profile) as output:
            output.write(source.read(window=window))
            output.write_mask(valid)
        return {'crs': source.crs.to_string(), 'width': width, 'height': height,
                'valid_fraction': round(float((valid != 0).mean()), 6)}


def slope_stats(path, asset_id, bbox):
    with rasterio.open(path) as source:
        window = raster_window(source, bbox, max_pixels=3000000)
        elevations = source.read(1, window=window, masked=True).astype('float32').filled(np.nan)
        height, width = elevations.shape
        source_transform = window_transform(source, window, width, height)
        bounds = (source_transform.c, source_transform.f + source_transform.e * height,
                  source_transform.c + source_transform.a * width, source_transform.f)
        west, south, east, north = transform_bounds(source.crs, 'EPSG:4326', *bounds)
        target_crs = CRS.from_epsg(metric_epsg((west + east) / 2, (south + north) / 2))
        target_transform, target_width, target_height = calculate_default_transform(
            source.crs, target_crs, width, height, *bounds,
        )
        if min(target_width, target_height) < 3:
            raise QueryError('RASTER_WINDOW_TOO_SMALL', 'Slope requires at least three pixels along each axis.')
        if target_width * target_height > 6000000:
            raise QueryError('RASTER_WINDOW_TOO_LARGE', 'The projected raster region is too large.')
        metric = np.full((target_height, target_width), np.nan, dtype='float32')
        reproject(elevations, metric, src_transform=source_transform, src_crs=source.crs,
                  src_nodata=np.nan, dst_transform=target_transform, dst_crs=target_crs,
                  dst_nodata=np.nan, resampling=Resampling.bilinear)
        vertical, horizontal = np.gradient(metric, abs(target_transform.e), target_transform.a)
        slope = np.degrees(np.arctan(np.hypot(horizontal, vertical)))
        slope[(~np.isfinite(metric))] = np.nan
        slope[[0, -1], :] = np.nan
        slope[:, [0, -1]] = np.nan
        return {
            'asset_id': asset_id, 'bbox_wgs84': bbox, 'analysis_crs': target_crs.to_string(), 'unit': 'degrees',
            'pixel_size_m': [target_transform.a, abs(target_transform.e)], **_describe(slope),
        }

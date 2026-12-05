"""Prepare disjoint tool-call exercises from the project's real DEM scenes."""

import argparse
import json
from pathlib import Path

from shanhe.geo import GeoTools
from shanhe.trajectories import replay


ASSET_SPLITS = {'dali-dem': 'train', 'guilin-dem': 'test'}


def tasks_for(asset_id, asset, geo):
    west, south, east, north = asset['bbox']
    column_width = (east - west) / 3
    row_height = (north - south) / 2
    for row, latitude in enumerate(('南部', '北部')):
        for column, longitude in enumerate(('西', '中', '东')):
            extent = [round(value, 6) for value in
                      (west + column * column_width, south + row * row_height,
                       west + (column + 1) * column_width, south + (row + 1) * row_height)]
            location = f'{latitude}{longitude}侧分区'
            jobs = (
                ('slope_stats', '在局部米制坐标系计算坡度并以度为单位，忽略 NoData。', {}),
                ('raster_stats', '计算真实高程栅格第 1 波段的统计，剔除 NoData，保留有效覆盖比例。', {'band': 1}),
            )
            for tool, objective, additional in jobs:
                expected = {'tool': tool, 'arguments': {'asset_id': asset_id, 'bbox': extent, **additional}}
                verification = replay(geo, json.dumps(expected), expected)
                if not verification['ok']:
                    raise RuntimeError(f'Expected raster tool does not execute for {asset_id}/{location}: {verification}')
                yield {'id': f'{asset_id}:{row}-{column}:{tool}', 'split': ASSET_SPLITS[asset_id],
                       'task_group': f"raster:{asset['scene_id']}", 'parent_asset': asset['scene_id'],
                       'family': 'spatial', 'source': asset['source'], 'source_sha256': asset['sha256'],
                       'prompt': f'对 {asset_id} 的{location}分析，WGS84 研究范围为 {extent}。{objective}'
                                 ' 选择 slope_stats 或 raster_stats 工具，传 asset_id、bbox 和必要参数。',
                       'expected': expected, 'expected_execution': verification['result_sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', type=Path, default=Path('shanhe/runtime/geo/assets.json'))
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--asset', choices=ASSET_SPLITS, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_bytes())
    asset = manifest[args.asset]
    if asset['kind'] != 'dem':
        raise ValueError('Expected a real digital elevation asset')
    rows = list(tasks_for(args.asset, asset, GeoTools()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    print(f'{len(rows)} verified raster tool exercises written to {args.output}')


if __name__ == '__main__':
    main()

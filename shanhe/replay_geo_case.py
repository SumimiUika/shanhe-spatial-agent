"""Replay the recorded Guilin Code Agent request with the GIS compiler."""

import argparse
import json
import sqlite3
from pathlib import Path

from .app.flow import GeoProgramPlan, compile_geo_program
from .app.tools import list_assets, run_program
from .live_demo import CASES


def replay(runtime):
    cases = json.loads((runtime / 'live-case-runs.json').read_bytes())
    run_id = next(row['response']['id'] for row in cases if row['case'] == 'guilin')
    with sqlite3.connect(runtime / 'events.sqlite') as db:
        rows = [json.loads(data) for (data,) in db.execute("SELECT payload FROM events WHERE run=? AND name='delegate'", (run_id,))]
    request = next(row for row in rows if row['agent'] == 'code')
    bbox = CASES['guilin']['bbox']
    assets = list_assets(bbox)['records']
    prompt = CASES['guilin']['prompt'] + ' ' + request['goal']
    program, operations = compile_geo_program(GeoProgramPlan(), bbox, assets, prompt)
    measured = run_program(program)
    output = runtime / 'release' / 'demo' / 'guilin-code-replay.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    artifact = {'mode': 'recorded_agent_request_replay', 'source_run': run_id, 'delegation': request, 'bbox': bbox,
                'operations': operations, 'program': program, 'execution': measured}
    output.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding='utf-8')
    return output


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--runtime', type=Path, default=Path(__file__).resolve().parent / 'runtime')
    print(replay(cli.parse_args().runtime))

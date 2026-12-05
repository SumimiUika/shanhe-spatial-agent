"""Evaluate evidence retrieval on pre-held-out source sentences and study areas."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from time import perf_counter

from .neural_retrieval import NeuralRetrieval
from .retrieval import Retriever
from .trajectories import read_rows


def build_queries(retriever, tasks):
    rows = []
    point_by_sentence = {}
    for point, record in retriever.links.items():
        if record.get('literalNameInSentence'):
            point_by_sentence.setdefault(record['sentenceId'], point)
    for task in tasks:
        target = task['expected']
        if target['tool'] != 'lookup_sentence':
            continue
        sentence = retriever.sentences[target['arguments']['sentence_id']]
        point_id = point_by_sentence[sentence['id']]
        selected = retriever.features[point_id]
        name = selected['properties']['placeName']
        longitude, latitude = selected['geometry']['coordinates']
        year = sentence.get('year')
        row = {'id': task['id'], 'query': f'《{sentence["chapter"]}》里写到{name}的原文是哪一段？',
               'source_sentence': sentence['id'], 'expected_paragraph': sentence['paragraphId'],
               'bbox': [longitude - .06, latitude - .06, longitude + .06, latitude + .06],
               'years': [year, year] if year else None}
        rows.append(row)
    return rows


def measure(retriever, workload, *, filters):
    started = perf_counter()
    outcomes = []
    for item in workload:
        result = retriever.search(item['query'], bbox=item['bbox'] if filters else None,
                                  years=item['years'] if filters else None, limit=10)
        hits = [hit['id'] for hit in result['hits']]
        rank = hits.index(item['expected_paragraph']) + 1 if item['expected_paragraph'] in hits else None
        outcomes.append({'query': item['query'], 'expected': item['expected_paragraph'], 'rank': rank, 'retrieved': hits})
    return {'queries': len(outcomes), 'hit_at_5': sum(row['rank'] is not None and row['rank'] <= 5 for row in outcomes),
            'hit_at_10': sum(row['rank'] is not None for row in outcomes), 'seconds': round(perf_counter() - started, 2),
            'outcomes': outcomes}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--data', type=Path, default=Path('xuxiake-data'))
    cli.add_argument('--runtime', type=Path, default=Path('shanhe/runtime'))
    cli.add_argument('--neural', action='store_true')
    cli.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    args = cli.parse_args()
    runtime = args.runtime.resolve()
    retriever = Retriever(args.data, runtime / 'retrieval')
    queries = build_queries(retriever, read_rows(runtime / 'batch01' / 'tasks-test.jsonl')[:60])
    report = {'local_text_graph': measure(retriever, queries, filters=False),
              'local_text_graph_spatiotemporal': measure(retriever, queries, filters=True)}
    if args.neural:
        retriever.neural = NeuralRetrieval(runtime / 'retrieval-models', runtime / 'retrieval-cache', device=args.device)
        report['neural_text_graph_spatiotemporal'] = measure(retriever, queries, filters=True)
    output = runtime / 'holdout-batch01' / 'retrieval-report.json'
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({mode: {k: v for k, v in result.items() if k != 'outcomes'} for mode, result in report.items()}, ensure_ascii=False))

"""Evidence retrieval shared by the workbench and evaluation."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from pathlib import Path


def load(path):
    return json.loads(path.read_bytes())


def records(path):
    return load(path)['records']


def source_text(value):
    text = (value or '').strip()
    return text if text and not re.match(r'^(?:Category|分类|分類|导航|導覽)\s*[:：]', text, re.IGNORECASE) else ''


def words(value):
    value = unicodedata.normalize('NFKC', value).lower()
    tokens = []
    for part in re.findall(r'[\u3400-\u9fff]+|[a-z0-9]+', value):
        if '\u3400' <= part[0] <= '\u9fff':
            tokens.extend(part)
            tokens.extend(part[index:index + 2] for index in range(len(part) - 1))
        else:
            tokens.append(part)
    return ' '.join(tokens)


class Retriever:
    def __init__(self, data_dir, index_dir=None, neural=None):
        self.data = Path(data_dir)
        self.index_dir = Path(index_dir) if index_dir else None
        self.neural = neural
        self.sentences = {}
        self.paragraphs = defaultdict(list)
        with (self.data / 'museum-text' / '逐句文白语料.jsonl').open(encoding='utf-8-sig') as stream:
            for line in stream:
                sentence = json.loads(line)
                self.sentences[sentence['id']] = sentence
                if source_text(sentence['original']):
                    self.paragraphs[sentence['paragraphId']].append(sentence)
        self.features = {item['id']: item for item in load(self.data / 'museum-xuxiake-candidates.geojson')['features']}
        self.curated = {item['id']: item for item in load(self.data / 'classmate-selected-places.geojson')['features']}
        self.extras = self.data / 'museum-extras'
        self.links = {row['pointId']: row for row in records(self.extras / '地图点位与语料关联.json')}
        self.paragraph_points = defaultdict(list)
        for row in self.links.values():
            self.paragraph_points[row['paragraphId']].append(row['pointId'])
        self.docs = {}
        self.edges = defaultdict(list)
        self.entities = defaultdict(set)
        self._build_graph()
        self._index = self._database()

    def _edge(self, parent, relation, child, source):
        self.edges[parent].append({'from': parent, 'relation': relation, 'to': child, 'source': source})

    def _entity(self, name, paragraph):
        if name and paragraph in self.docs:
            self.entities[name].add(paragraph)

    def _build_graph(self):
        urls = {row['sourceSentenceUrl']: row for row in self.sentences.values()}
        for paragraph_id, sentences in self.paragraphs.items():
            first = sentences[0]
            self.docs[paragraph_id] = {
                'id': paragraph_id, 'text': ''.join(sentence['original'] for sentence in sentences),
                'translation': ''.join(sentence.get('translation') or '' for sentence in sentences),
                'chapter': first['chapter'], 'chapter_id': first['chapterId'],
                'year': next((sentence['year'] for sentence in sentences if sentence.get('year')), None),
                'source': first['sourceSentenceUrl'], 'kind': 'historical_text',
                'sentence_ids': [sentence['id'] for sentence in sentences],
            }
            self._edge(paragraph_id, 'chapter', first['chapterId'], first['sourceSentenceUrl'])
            for sentence in sentences:
                self._edge(paragraph_id, 'contains', sentence['id'], sentence['sourceSentenceUrl'])
        for point, row in self.links.items():
            self._edge(row['sentenceId'], 'candidate_location_mention', point, row['sourceSentenceUrl'])
            self._edge(row['paragraphId'], 'candidate_location_mention', point, row['sourceSentenceUrl'])
            self._entity(row['placeName'], row['paragraphId'])
        for source_file, relation, label in [('岩洞考察.json', 'cave_mention', 'caveName'), ('人物原句索引.json', 'person_mention', 'person')]:
            for index, row in enumerate(records(self.extras / source_file)):
                sentence = urls.get(row.get('sourceSentenceUrl'))
                if sentence is not None:
                    name = row.get(label) or f'{relation}:{index}'
                    self._edge(sentence['id'], relation, name, sentence['sourceSentenceUrl'])
                    self._entity(name, sentence['paragraphId'])
        for row in records(self.extras / '专题选段索引.json'):
            sentence = self.sentences.get(row['sentenceId'])
            if sentence is not None:
                self._edge(sentence['id'], 'featured_in', row['exhibitId'], row['exhibitUrl'])
                self._entity(row['exhibit'], sentence['paragraphId'])
        chapters = defaultdict(list)
        for document_id, document in self.docs.items():
            chapters[document['chapter_id']].append(document_id)
        for row in records(self.extras / '名山重游对照.json'):
            self._edge(row['chapterId'], 'revisit_topic', row['topicId'], row['sourceUrl'])
            for paragraph in chapters[row['chapterId']]:
                self._entity(row['topic'], paragraph)
        for index, row in enumerate(records(self.extras / '逐日时间轴.json')):
            event = f'day:{row["chapterId"]}:{index}'
            for point in row.get('mapCandidateIds', []):
                link = self.links.get(point)
                if link:
                    self._edge(link['paragraphId'], 'source_day', event, row['sourceUrl'])
                    self._edge(event, 'candidate_location_mention', point, row['sourceUrl'])

    def _database(self):
        db = sqlite3.connect(':memory:', check_same_thread=False)
        db.execute('CREATE VIRTUAL TABLE text_index USING fts5(id UNINDEXED, terms)')
        db.executemany('INSERT INTO text_index VALUES (?, ?)', (
            (doc['id'], words(' '.join((doc['chapter'], doc['text'], doc['translation'], ' '.join(self.features[point]['properties']['placeName'] for point in self.paragraph_points[doc['id']])))))
            for doc in self.docs.values()
        ))
        db.execute('CREATE TABLE point_ref(rowid INTEGER PRIMARY KEY, id TEXT)')
        db.execute('CREATE VIRTUAL TABLE point_bounds USING rtree(rowid, min_x, max_x, min_y, max_y)')
        for row_id, (point_id, point) in enumerate(self.features.items(), 1):
            x, y = point['geometry']['coordinates']
            db.execute('INSERT INTO point_ref VALUES(?, ?)', (row_id, point_id))
            db.execute('INSERT INTO point_bounds VALUES(?, ?, ?, ?, ?)', (row_id, x, x, y, y))
        return db

    def _area(self, bbox):
        xmin, ymin, xmax, ymax = bbox
        if not (-180 <= xmin < xmax <= 180 and -90 <= ymin < ymax <= 90):
            raise ValueError('bbox must contain ordered WGS84 bounds')
        point_ids = self._index.execute(
            'SELECT id FROM point_bounds JOIN point_ref USING(rowid) WHERE max_x >= ? AND min_x <= ? AND max_y >= ? AND min_y <= ?',
            (xmin, xmax, ymin, ymax),
        )
        return {point_id for (point_id,) in point_ids if self._in_bbox(self.features[point_id], bbox)}

    @staticmethod
    def _in_bbox(point, bbox):
        x, y = point['geometry']['coordinates']
        return bbox[0] <= x <= bbox[2] and bbox[1] <= y <= bbox[3]

    def search(self, text, bbox=None, years=None, image=None, limit=8, *, adaptive=False):
        if not 1 <= limit <= 30:
            raise ValueError('limit must be 1–30')
        terms = list(dict.fromkeys(words(text).split()))
        query = ' OR '.join(f'"{term}"' for term in terms[:96])
        lexical = [item[0] for item in self._index.execute('SELECT id FROM text_index WHERE text_index MATCH ? ORDER BY bm25(text_index) LIMIT 150', (query,))] if query else []
        permitted = set(self.docs)
        allowed_points = self._area(bbox) if bbox else None
        if allowed_points is not None:
            permitted.intersection_update(self.links[point]['paragraphId'] for point in allowed_points)
        if years:
            permitted = {doc_id for doc_id in permitted if any(years[0] <= (sentence.get('year') or 0) <= years[1] for sentence in self.paragraphs[doc_id])}
        exact_entity = any(len(entity) >= 2 and entity in text for entity in self.entities)
        use_dense = bool(self.neural and text and (not adaptive or image or not exact_entity or len(text) > 26))
        dense = self.neural.text_candidates(text, self.docs) if use_dense else []
        scores = defaultdict(float)
        for search_result in (lexical, dense):
            for rank, document_id in enumerate(search_result, 1):
                if document_id in permitted:
                    scores[document_id] += 1 / (60 + rank)
        for entity, linked in self.entities.items():
            if len(entity) >= 2 and entity in text:
                score = .045 / max(1, len(linked) ** .25)
                for document_id in linked.intersection(permitted):
                    scores[document_id] += score
        phrases = re.findall(r'[\u3400-\u9fff]{2,12}', text)
        for document_id in permitted:
            doc = self.docs[document_id]
            for phrase in phrases:
                if phrase in doc['chapter']:
                    scores[document_id] += .05
                elif phrase in doc['text']:
                    scores[document_id] += .02
        ranked = sorted(scores, key=lambda document_id: (-scores[document_id], document_id))
        if not ranked and (bbox or years):
            ranked = sorted(permitted)
        if use_dense:
            reranked = self.neural.rerank_text(text, [self.docs[doc_id] for doc_id in ranked[:16]])
            ranked = reranked + ranked[16:]
        hits, edges = [], []
        for document_id in ranked[:limit]:
            doc = dict(self.docs[document_id])
            doc['score'] = scores.get(document_id, 0)
            doc['locations'] = [self.features[point] for point in self.paragraph_points[document_id] if allowed_points is None or point in allowed_points]
            doc['sentences'] = [self.sentences[sentence_id] for sentence_id in doc['sentence_ids']]
            hits.append(doc)
            direct = self.edges[document_id]
            edges.extend(direct)
            edges.extend(edge for link in direct for edge in self.edges.get(link['to'], ()))
        warnings = []
        images = []
        wants_visual = image is not None or any(word in text for word in ('地图', '书影', '影像', '卫星', '遥感', '图幅', '照片', '图像', '晕渲'))
        if self.neural and self.index_dir and wants_visual:
            linked_docs = []
            if image:
                if bbox or years:
                    visual_ids = sorted(permitted)
                else:
                    visual_ids = sorted(paragraph for paragraph in self.paragraph_points if paragraph in self.docs and self.paragraph_points[paragraph])
                linked_docs = [self.docs[document_id] for document_id in visual_ids]
            assets = self.visual_assets()
            if bbox:
                assets = [asset for asset in assets if not asset.get('bbox') or self._overlap(bbox, asset['bbox'])]
            visual_results = self.neural.visual(text, image, assets, limit=min(limit, 8), text_documents=linked_docs)
            images = [result for result in visual_results if result.get('path')]
            known = {hit['id'] for hit in hits}
            for result in visual_results:
                if result['id'] in self.docs and result['id'] not in known:
                    document_id = result['id']
                    hits.append({**result, 'sentences': self.paragraphs[document_id], 'locations': [self.features[point] for point in self.paragraph_points[document_id] if allowed_points is None or point in allowed_points]})
                    edges.extend(self.edges[document_id])
        elif image:
            warnings.append('跨模态模型尚未配置。当前未运行像素检索。')
        if not self.neural:
            warnings.append('当前使用本地词法、图谱与时空检索。稠密编码与重排尚未启用。')
        return {'hits': hits, 'edges': list({json.dumps(edge, sort_keys=True): edge for edge in edges}.values()), 'images': images, 'warnings': warnings,
                'mode': {'dense': use_dense, 'spatial': bbox is not None, 'temporal': years is not None,
                         'visual': bool(self.neural and self.index_dir and wants_visual)}}

    @staticmethod
    def _overlap(left, right):
        return left[0] <= right[2] and left[2] >= right[0] and left[1] <= right[3] and left[3] >= right[1]

    def visual_assets(self):
        assets = []
        for row in records(self.extras / '书影目录.json'):
            path = (self.extras / row['localFile']).resolve()
            if path.is_file():
                assets.append({'id': 'book:' + path.stem, 'title': row['title'], 'path': str(path), 'source': row['commonsUrl'], 'kind': 'book_image'})
        manifest = self.index_dir / 'visual-assets.json'
        if manifest.is_file():
            for asset in load(manifest):
                path = (self.index_dir / asset['path']).resolve()
                if path.is_file():
                    assets.append({**asset, 'path': str(path)})
        return [{**asset, 'sha256': hashlib.sha256(Path(asset['path']).read_bytes()).hexdigest()} for asset in assets]

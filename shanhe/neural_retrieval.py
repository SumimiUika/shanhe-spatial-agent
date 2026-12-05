"""Local dense and pixel-level retrieval using published Qwen and BGE models."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile


MODELS = {
    'bge-m3': 'BAAI/bge-m3',
    'bge-reranker-v2-m3': 'BAAI/bge-reranker-v2-m3',
    'Qwen3-VL-Embedding-2B': 'Qwen/Qwen3-VL-Embedding-2B',
    'Qwen3-VL-Reranker-2B': 'Qwen/Qwen3-VL-Reranker-2B',
}
REVISIONS = {
    'bge-m3': '5617a9f61b028005a4858fdac845db406aefb181',
    'bge-reranker-v2-m3': '953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e',
    'Qwen3-VL-Embedding-2B': '9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda',
    'Qwen3-VL-Reranker-2B': '4bd860ac4f15ad1897a214615cccc700f8f71818',
}


class NeuralRetrieval:
    def __init__(self, model_dir, cache_dir, device='cpu'):
        self.models = Path(model_dir)
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.device = device
        self.text_models = {}

    def _model(self, key, reranker=False):
        if key in self.text_models:
            return self.text_models[key]
        from sentence_transformers import CrossEncoder, SentenceTransformer

        path = self.models / key
        if not (path / 'config.json').is_file():
            raise FileNotFoundError(f'Model is not available locally: {path}')
        implementation = CrossEncoder if reranker else SentenceTransformer
        model = implementation(str(path), device=self.device, local_files_only=True)
        if key.startswith('bge-'):
            self.text_models[key] = model
        return model

    @staticmethod
    def _units(values):
        import numpy as np

        values = np.asarray(values, dtype=np.float32)
        return values / np.linalg.norm(values, axis=-1, keepdims=True).clip(1e-12)

    def _encoding_cache(self, name, identifiers, model, documents, dimensions=None):
        import numpy as np

        key = hashlib.sha256(json.dumps(identifiers, ensure_ascii=False).encode()).hexdigest()
        path = self.cache / f'{name}-{key}.npy'
        if path.exists():
            return np.load(path, allow_pickle=False)
        encoded = model.encode(documents, batch_size=1 if dimensions else 8, normalize_embeddings=True, show_progress_bar=False)
        encoded = self._units(encoded[:, :dimensions] if dimensions else encoded)
        with NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as stream:
            pending = Path(stream.name)
            np.save(stream, encoded, allow_pickle=False)
        pending.replace(path)
        return encoded

    def text_candidates(self, query, docs):
        if not docs:
            return []
        model = self._model('bge-m3')
        ids = list(docs)
        values = [f'{doc["chapter"]}\n{doc["text"]}\n{doc["translation"]}' for doc in docs.values()]
        vectors = self._encoding_cache('bge', [ids, values], model, values)
        probe = model.encode([query], normalize_embeddings=True, show_progress_bar=False)[0]
        return [ids[index] for index in (vectors @ probe).argsort()[-120:][::-1]]

    def rerank_text(self, text, documents):
        if not documents:
            return []
        encoder = self._model('bge-reranker-v2-m3', reranker=True)
        scores = encoder.predict([(text, doc['text'] + '\n' + doc['translation']) for doc in documents], batch_size=4, show_progress_bar=False)
        return [documents[index]['id'] for index in sorted(range(len(documents)), key=lambda index: -float(scores[index]))]

    @staticmethod
    def _pixels(path):
        from PIL import Image, ImageOps

        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original).convert('RGB')
            image.thumbnail((512, 512))
        return image

    def visual(self, text, image, assets, limit=8, text_documents=()):
        documents = [{'text': asset['title'], 'image': self._pixels(asset['path'])} for asset in assets]
        documents.extend(doc['text'] for doc in text_documents)
        if not documents:
            return []
        identifiers = [[asset['id'], asset['title'], asset['sha256']] for asset in assets]
        identifiers.extend([doc['id'], doc['text']] for doc in text_documents)
        probe = {'text': text, 'image': self._pixels(image)} if image else text
        encoder = self._model('Qwen3-VL-Embedding-2B')
        vectors = self._encoding_cache('qwen-vl', identifiers, encoder, documents, dimensions=512)
        query = self._units(encoder.encode([probe], batch_size=1, show_progress_bar=False)[:, :512])[0]
        similarities = vectors @ query
        shortlist = similarities.argsort()[-max(8, limit):][::-1]
        del encoder
        reranker = self._model('Qwen3-VL-Reranker-2B', reranker=True)
        scores = reranker.predict([(probe, documents[index]) for index in shortlist], batch_size=1,
                                  prompt='Retrieve images or historical text relevant to the geography query.', show_progress_bar=False)
        candidates = [*assets, *text_documents]
        paired = sorted(zip(shortlist, scores), key=lambda pair: -float(pair[1]))[:limit]
        return [{**candidates[index], 'dense_score': float(similarities[index]), 'rerank_score': float(score)} for index, score in paired]


def download(directory, only=None):
    from huggingface_hub import snapshot_download

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    pending = only or MODELS
    for label in pending:
        model = MODELS[label]
        snapshot_download(model, revision=REVISIONS[label], local_dir=directory / label, max_workers=2,
                          allow_patterns=('*.json', '*.safetensors', 'pytorch_model*.bin', '*.txt', '*.jinja', '*.py', 'README.md', 'LICENSE', '1_Pooling/*'))
        print(f'Retrieved {model}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--download', type=Path, required=True)
    parser.add_argument('--only', choices=MODELS, action='append')
    args = parser.parse_args()
    download(args.download, args.only)

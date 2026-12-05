"""Role-scoped skill loading and reusable, verified tool sequences."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path


PATH = Path(__file__).with_name('skills')
ROLE_SKILLS = {
    'historian': ('historical-evidence', 'revisit-comparison'),
    'data': ('geodata-acquisition',),
    'spatial': ('terrain-analysis',),
    'code': ('terrain-analysis',),
    'vision': ('visual-observation',),
    'verifier': ('evidence-verification',),
    'cartographer': ('historical-evidence',),
}


def skills_for(role):
    return '\n\n'.join((PATH / name / 'SKILL.md').read_text(encoding='utf-8').split('---', 2)[-1].strip()
                       for name in ROLE_SKILLS.get(role, ()))


class VerifiedExperience:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.path) as db:
            db.execute('CREATE TABLE IF NOT EXISTS experience(id TEXT PRIMARY KEY, role TEXT, task TEXT, records TEXT)')

    def remember(self, role, task, records, evidence_ids, *, verified=False):
        if not verified or not evidence_ids or not records:
            return None
        sequence = [{'tool': row['tool'], 'schema': sorted(row['arguments']), 'evidence_refs': row.get('evidence_refs', [])} for row in records]
        note = {'sequence': sequence, 'verified_evidence': sorted(set(evidence_ids)), 'scope': 'method_only'}
        content = json.dumps(note, sort_keys=True, ensure_ascii=False)
        key = hashlib.sha256((role + '\n' + content).encode()).hexdigest()[:24]
        with sqlite3.connect(self.path) as db:
            db.execute('INSERT OR IGNORE INTO experience VALUES (?, ?, ?, ?)', (key, role, task, content))
        return key

    def retrieve(self, role, task, limit=2):
        def bigrams(text):
            return set(zip(text, text[1:]))

        wanted = bigrams(task)
        with sqlite3.connect(self.path) as db:
            rows = list(db.execute('SELECT id,task,records FROM experience WHERE role = ?', (role,)))
        matched = sorted(((len(wanted.intersection(bigrams(label))), key, body) for key, label, body in rows), reverse=True)
        return [{'experience_id': key, **json.loads(body)} for overlap, key, body in matched[:limit] if overlap]

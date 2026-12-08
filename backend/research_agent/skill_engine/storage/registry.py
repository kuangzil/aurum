import json
from pathlib import Path
from threading import RLock
from uuid import uuid4

import yaml

from backend.research_agent.context_build_up.bm25 import terms
from backend.research_agent.skill_engine.schema import Skill
from backend.research_agent.storage.embeddings import Embeddings
from backend.research_agent.storage.sqlite import Database

FILE_LOCK = RLock()
FOLDERS = {'active': 'active', 'candidate': 'candidates'}


def render(skill: Skill) -> str:
    metadata = yaml.safe_dump(skill.metadata(), allow_unicode=True, sort_keys=False)
    return f'---\n{metadata}---\n\n{skill.instructions}\n'


def parse(document: str) -> Skill:
    if not document.startswith('---\n'):
        raise ValueError('SKILL.md must start with YAML front matter')
    metadata, instructions = document[4:].split('\n---\n', 1)
    return Skill.model_validate({**yaml.safe_load(metadata), 'instructions': instructions.strip()})


class Registry:
    def __init__(self, db: Database, directory: Path, embeddings: Embeddings):
        self.db, self.directory, self.embeddings = db, directory, embeddings
        for folder in FOLDERS.values():
            (directory / folder).mkdir(parents=True, exist_ok=True)
        with db.connect() as conn:
            conn.executescript('''
                CREATE TABLE IF NOT EXISTS skill_registry (
                    skill_id TEXT PRIMARY KEY, status TEXT NOT NULL,
                    record_json TEXT NOT NULL, search_text TEXT NOT NULL,
                    embedding_json TEXT NOT NULL, model_id TEXT NOT NULL
                );
                CREATE VIRTUAL TABLE IF NOT EXISTS skill_fts USING fts5(skill_id UNINDEXED, content);
                CREATE TABLE IF NOT EXISTS skill_evolution (
                    round_id TEXT PRIMARY KEY, outcome_json TEXT
                );
            ''')

    def path(self, skill: Skill) -> Path:
        return self.directory / FOLDERS[skill.status] / skill.skill_id / 'SKILL.md'

    def sync(self) -> None:
        """Files are authoritative; refresh changed records and remove deleted files from indexes."""
        with FILE_LOCK:
            skills = {}
            for folder in FOLDERS.values():
                for path in sorted((self.directory / folder).glob('*/SKILL.md')):
                    skill = parse(path.read_text(encoding='utf-8'))
                    if path != self.path(skill) or skill.skill_id in skills:
                        raise ValueError(f'Skill path/status mismatch or duplicate ID: {path}')
                    skills[skill.skill_id] = skill
            with self.db.connect() as conn:
                previous = {row['skill_id']: dict(row) for row in conn.execute('SELECT * FROM skill_registry')}
            changed = [skill for sid, skill in skills.items() if sid not in previous
                       or previous[sid]['search_text'] != skill.searchable_text()
                       or previous[sid]['model_id'] != self.embeddings.model_id]
            vectors = self.embeddings.embed([skill.searchable_text() for skill in changed]) if changed else []
            embeddings = {skill.skill_id: json.dumps(vector) for skill, vector in zip(changed, vectors, strict=True)}
            with self.db.connect() as conn:
                for sid in previous.keys() - skills.keys():
                    conn.execute('DELETE FROM skill_registry WHERE skill_id=?', (sid,))
                    conn.execute('DELETE FROM skill_fts WHERE skill_id=?', (sid,))
                for sid, skill in skills.items():
                    record = skill.model_dump_json()
                    if sid in previous and previous[sid]['record_json'] == record and sid not in embeddings:
                        continue
                    vector = embeddings[sid] if sid in embeddings else previous[sid]['embedding_json']
                    conn.execute('''INSERT INTO skill_registry VALUES (?,?,?,?,?,?)
                        ON CONFLICT(skill_id) DO UPDATE SET status=excluded.status,
                        record_json=excluded.record_json, search_text=excluded.search_text,
                        embedding_json=excluded.embedding_json, model_id=excluded.model_id''',
                        (sid, skill.status, record, skill.searchable_text(), vector, self.embeddings.model_id))
                    conn.execute('DELETE FROM skill_fts WHERE skill_id=?', (sid,))
                    conn.execute('INSERT INTO skill_fts VALUES (?,?)', (sid, ' '.join(terms(skill.searchable_text()))))

    def records(self) -> list[dict]:
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute('SELECT * FROM skill_registry ORDER BY skill_id')]

    def get(self, skill_id: str) -> Skill:
        with self.db.connect() as conn:
            row = conn.execute('SELECT record_json FROM skill_registry WHERE skill_id=?', (skill_id,)).fetchone()
        if row is None:
            raise KeyError(skill_id)
        return Skill.model_validate_json(row['record_json'])

    def save(self, skill: Skill) -> Path:
        with FILE_LOCK:
            path = self.path(skill)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix('.' + uuid4().hex + '.tmp')
            temporary.write_text(render(skill), encoding='utf-8')
            temporary.replace(path)
            other_status = 'active' if skill.status == 'candidate' else 'candidate'
            self.path(skill.model_copy(update={'status': other_status})).unlink(missing_ok=True)
            self.sync()
            return path

    def activate(self, skill_id: str) -> Path:
        with FILE_LOCK:
            self.sync()
            skill = self.get(skill_id)
            return self.save(skill.model_copy(update={'status': 'active'}))

    def load(self, skill_id: str, tools: set[str], facts: dict[str, str | bool]) -> str:
        with FILE_LOCK:
            skill = self.get(skill_id)
            document = self.path(skill).read_text(encoding='utf-8')
            if parse(document) != skill:
                raise ValueError('Skill changed during selection; sync and retrieve again')
            if skill.status != 'active' or not skill.eligible(tools, facts):
                raise ValueError('Selected skill is not active or its requirements are not satisfied')
            return document

    def claim_evolution(self, round_id: str) -> bool:
        with self.db.connect() as conn:
            return conn.execute('INSERT INTO skill_evolution(round_id) VALUES (?) ON CONFLICT DO NOTHING',
                                (round_id,)).rowcount == 1

    def finish_evolution(self, round_id: str, outcome: str) -> None:
        with self.db.connect() as conn:
            conn.execute('UPDATE skill_evolution SET outcome_json=? WHERE round_id=?', (outcome, round_id))

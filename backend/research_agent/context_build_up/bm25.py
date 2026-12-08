import re
import sqlite3
from contextlib import closing


def terms(text: str) -> list[str]:
    return re.findall(r'[\u3400-\u9fff]|[^\W_]+', text.casefold())


def retrieve(query: str, messages: list[dict]) -> list[dict]:
    tokens = terms(query)
    if not messages or not tokens:
        return []
    with closing(sqlite3.connect(':memory:')) as conn:
        conn.execute('CREATE VIRTUAL TABLE history USING fts5(content)')
        conn.executemany('INSERT INTO history(rowid, content) VALUES (?, ?)',
                         [(index, ' '.join(terms(message['content'])))
                          for index, message in enumerate(messages)])
        match = ' OR '.join(f'"{token}"' for token in dict.fromkeys(tokens))
        rows = conn.execute('''SELECT rowid, bm25(history) FROM history
            WHERE history MATCH ? ORDER BY bm25(history), rowid LIMIT 50''', (match,)).fetchall()
    return [dict(messages[index], bm25_score=-score) for index, score in rows]

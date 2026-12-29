"""A daily limit on what the web chat can spend on the LLM.

Before each question we set aside the most it could cost, and after it we write down the real price. So the limit holds
also when more people ask at once. If the file can't be written, nobody can ask: better no answers than no limit.
"""

import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from snemovna.download import PROJECT_DIR

DATABASE = PROJECT_DIR / "data" / "spending.db"
# About the worst case: all lookups used, nothing read from the cache, and one correction. A usual answer costs $0.002.
MOST_FOR_ANSWER = 0.06
# If the gatekeeper failed, the agent never started. An estimate for three short requests.
MOST_FOR_CHECK = 0.001
PRAGUE = ZoneInfo("Europe/Prague")


class SpendingLimit:
    def __init__(self, dollars_a_day: float, path: Path = DATABASE) -> None:
        self.dollars_a_day = dollars_a_day
        self.path = path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Without automatic transactions, because reserve needs its own.
        database = sqlite3.connect(self.path, isolation_level=None, timeout=10)
        database.execute("CREATE TABLE IF NOT EXISTS spending (id TEXT PRIMARY KEY, day TEXT NOT NULL, dollars REAL NOT NULL)")
        return database

    def reserve(self) -> str | None:
        """Set money aside for one answer. Returns its id, or None if today's limit is used up."""
        id, day = uuid4().hex, f"{datetime.now(PRAGUE):%Y-%m-%d}"
        with closing(self.connect()) as database:
            # From here on nobody else can write, so two questions can't both take the last money.
            database.execute("BEGIN IMMEDIATE")
            spent = database.execute("SELECT coalesce(sum(dollars), 0) FROM spending WHERE day = ?", (day,)).fetchone()[0]
            is_enough = spent + MOST_FOR_ANSWER <= self.dollars_a_day
            if is_enough:
                database.execute("INSERT INTO spending VALUES (?, ?, ?)", (id, day, MOST_FOR_ANSWER))
            database.execute("COMMIT")
        return id if is_enough else None

    def settle(self, id: str, dollars: float) -> None:
        """Replace the money set aside with the real price."""
        with closing(self.connect()) as database:
            database.execute("UPDATE spending SET dollars = ? WHERE id = ?", (dollars, id))

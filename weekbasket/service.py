"""SQLite-backed shopping sessions with versioned, idempotent confirmation."""

from contextlib import contextmanager
from dataclasses import asdict
import json
import logging
import sqlite3
import time
from uuid import uuid4

from .planning import Goal, apply_patch, draft, parse

logger = logging.getLogger("weekbasket")


class Conflict(ValueError):
    pass


def load_goal(raw):
    values = json.loads(raw)
    values["exclusions"] = set(values["exclusions"])
    return Goal(**values)


def dump_goal(goal):
    return json.dumps(asdict(goal) | {"exclusions": sorted(goal.exclusions)})


def diff(before, after):
    old = {line["sku"]: line for line in before["lines"]}
    new = {line["sku"]: line for line in after["lines"]}
    return [{"sku": sku, "before": old.get(sku), "after": new.get(sku)}
            for sku in sorted(old.keys() | new.keys()) if old.get(sku) != new.get(sku)]


class Service:
    def __init__(self, database, hybrid=False, model=None):
        self.database = database
        self.hybrid = hybrid
        self.model = model
        with self.transaction() as db:
            db.execute("CREATE TABLE IF NOT EXISTS sessions "
                       "(id TEXT PRIMARY KEY, version INTEGER, snapshot INTEGER, goal TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS confirmations "
                       "(session TEXT, key TEXT, version INTEGER, result TEXT, PRIMARY KEY(session,key))")

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.database)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db
        finally:
            db.close()

    def create(self):
        session = uuid4().hex
        with self.transaction() as db:
            db.execute("INSERT INTO sessions VALUES (?, 1, 1, ?)", (session, dump_goal(Goal())))
        return self.read(session)

    def _load(self, db, session):
        row = db.execute("SELECT version,snapshot,goal FROM sessions WHERE id=?", (session,)).fetchone()
        if row is None:
            raise KeyError("Unknown session.")
        return row[0], row[1], load_goal(row[2])

    def _view(self, session, version, snapshot, goal):
        return {"session": session, "version": version, "goal": json.loads(dump_goal(goal)),
                "draft": draft(goal, snapshot)}

    def read(self, session):
        with self.transaction() as db:
            return self._view(session, *self._load(db, session))

    def edit(self, session, version, text, model_assist=False):
        started = time.perf_counter()
        trace = uuid4().hex
        context = self.read(session)
        if context["version"] != version:
            raise Conflict("Draft changed. Review the current version.")
        goal = load_goal(json.dumps(context["goal"]))
        source = "rules"
        try:
            patch = parse(text, self.hybrid)
        except ValueError:
            if self.model is None or not model_assist:
                raise
            source = "model"
            try:
                patch = self.model(text, goal)
            except (ValueError, OSError, KeyError) as error:
                logger.info("trace=%s stage=intent outcome=fallback", trace)
                raise ValueError("Use explicit meal commands. Your draft is unchanged.") from error
        goal = apply_patch(goal, patch)
        with self.transaction() as db:
            current, snapshot, _ = self._load(db, session)
            if current != version:
                raise Conflict("Draft changed. Review the current version.")
            db.execute("UPDATE sessions SET version=?,goal=? WHERE id=?",
                       (version + 1, dump_goal(goal), session))
            result = self._view(session, version + 1, snapshot, goal)
        result["changes"] = diff(context["draft"], result["draft"])
        result["trace"] = trace
        logger.info("trace=%s stage=edit source=%s snapshot=%s reason=%s elapsed_ms=%.2f",
                    trace, source, snapshot, result["draft"]["reason"],
                    (time.perf_counter() - started) * 1000)
        return result

    def refresh(self, session, version):
        with self.transaction() as db:
            current, snapshot, goal = self._load(db, session)
            if current != version:
                raise Conflict("Draft changed. Review the current version.")
            result = self._view(session, version + 1, 2, goal)
            result["changes"] = diff(draft(goal, snapshot), result["draft"])
            db.execute("UPDATE sessions SET version=?,snapshot=2 WHERE id=?", (version + 1, session))
        return result

    def confirm(self, session, version, key):
        with self.transaction() as db:
            saved = db.execute("SELECT version,result FROM confirmations WHERE session=? AND key=?",
                               (session, key)).fetchone()
            if saved:
                if saved[0] != version:
                    raise Conflict("This approval key already belongs to another version.")
                return json.loads(saved[1])
            current, snapshot, goal = self._load(db, session)
            if current != version:
                raise Conflict("Draft changed. Review and confirm the current version.")
            result = self._view(session, current, snapshot, goal)
            if not result["draft"]["ready"]:
                raise Conflict("Resolve the outstanding basket issue before approval.")
            result["status"] = "approved_simulated_draft"
            db.execute("INSERT INTO confirmations VALUES (?, ?, ?, ?)",
                       (session, key, version, json.dumps(result)))
            return result

"""SQLite persistence. Jobs and assets are stored as JSON blobs with a few indexed columns."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

import aiosqlite

from .schemas import AssetMeta, Job, JobStatus

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL, data TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS assets_created ON assets(created_at);
CREATE INDEX IF NOT EXISTS assets_source_id ON assets(CAST(json_extract(data,'$.source_asset_id') AS TEXT));
CREATE TABLE IF NOT EXISTS tags (name TEXT PRIMARY KEY);
INSERT OR IGNORE INTO tags(name)
    SELECT DISTINCT j.value FROM assets, json_each(assets.data, '$.tags') j WHERE j.type = 'text' AND j.value != '';
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.conn: aiosqlite.Connection | None = None
        self.write_lock = asyncio.Lock()
        self.metadata_lock = asyncio.Lock()

    async def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    async def _one(self, sql: str, args: tuple = ()) -> str | None:
        async with self.conn.execute(sql, args) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def _all(self, sql: str, args: tuple = ()) -> list[str]:
        async with self.conn.execute(sql, args) as cur:
            return [r[0] for r in await cur.fetchall()]

    # ---- jobs
    async def save_job(self, job: Job) -> None:
        async with self.write_lock:
            await self.conn.execute(
                "INSERT INTO jobs(id,status,created_at,data) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET status=excluded.status, data=excluded.data",
                (job.id, job.status.value, job.created_at.isoformat(), job.model_dump_json()),
            )
            await self.conn.commit()

    async def get_job(self, job_id: str) -> Job | None:
        data = await self._one("SELECT data FROM jobs WHERE id=?", (job_id,))
        return Job.model_validate_json(data, extra="ignore") if data else None

    async def list_jobs(self, limit: int = 50) -> list[Job]:
        rows = await self._all("SELECT data FROM jobs ORDER BY rowid DESC LIMIT ?", (limit,))
        return [Job.model_validate_json(r, extra="ignore") for r in rows]

    async def next_queued(self) -> Job | None:
        data = await self._one("SELECT data FROM jobs WHERE status=? ORDER BY rowid LIMIT 1", (JobStatus.queued.value,))
        return Job.model_validate_json(data, extra="ignore") if data else None

    async def fail_running(self, message: str) -> None:
        for data in await self._all("SELECT data FROM jobs WHERE status=?", (JobStatus.running.value,)):
            job = Job.model_validate_json(data, extra="ignore")
            job.status, job.error = JobStatus.failed, message
            await self.save_job(job)

    # ---- assets
    async def insert_asset(self, meta: AssetMeta) -> None:
        async with self.write_lock:
            await self.conn.execute(
                "INSERT INTO assets(id,job_id,kind,created_at,data) VALUES(?,?,?,?,?)",
                (meta.id, meta.job_id, meta.kind.value, meta.created_at.isoformat(), meta.model_dump_json()),
            )
            await self.conn.executemany("INSERT OR IGNORE INTO tags(name) VALUES(?)", [(t,) for t in meta.tags])
            await self.conn.commit()

    async def set_rating(self, asset_id: str, rating: int) -> AssetMeta | None:
        async with self.write_lock:
            meta = await self.get_asset(asset_id)
            if meta is None:
                return None
            meta.rating = rating
            await self.conn.execute("UPDATE assets SET data=? WHERE id=?", (meta.model_dump_json(), asset_id))
            await self.conn.commit()
            return meta

    async def set_tags(self, asset_id: str, tags: list[str]) -> AssetMeta | None:
        async with self.write_lock:
            meta = await self.get_asset(asset_id)
            if meta is None:
                return None
            meta.tags = tags
            await self.conn.execute("UPDATE assets SET data=? WHERE id=?", (meta.model_dump_json(), asset_id))
            await self.conn.executemany("INSERT OR IGNORE INTO tags(name) VALUES(?)", [(t,) for t in tags])
            await self.conn.commit()
            return meta

    async def set_source(self, asset_id: str, source_id: str | None) -> AssetMeta | None:
        async with self.write_lock:
            meta = await self.get_asset(asset_id)
            if meta is None:
                return None
            meta.source_asset_id = source_id
            await self.conn.execute("UPDATE assets SET data=? WHERE id=?", (meta.model_dump_json(), asset_id))
            await self.conn.commit()
            return meta

    async def tag_counts(self) -> list[tuple[str, int]]:
        sql = ("SELECT tags.name, COALESCE(counts.n, 0) FROM tags LEFT JOIN "
               "(SELECT value, COUNT(*) AS n FROM assets, json_each(assets.data,'$.tags') GROUP BY value) counts "
               "ON counts.value=tags.name ORDER BY COALESCE(counts.n, 0) DESC, tags.name")
        async with self.write_lock:
            async with self.conn.execute(sql) as cur:
                return [(r[0], r[1]) for r in await cur.fetchall()]

    async def add_tag(self, tag: str) -> bool:
        async with self.write_lock:
            cur = await self.conn.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (tag,))
            await self.conn.commit()
            return cur.rowcount > 0

    async def change_tag(self, old: str, new: str | None) -> list[AssetMeta] | None:
        async with self.write_lock:
            if not await self._one("SELECT name FROM tags WHERE name=?", (old,)):
                return None
            try:
                await self.conn.execute("BEGIN")
                rows = await self._all(
                    "SELECT data FROM assets WHERE EXISTS (SELECT 1 FROM json_each(assets.data,'$.tags') WHERE value=?)",
                    (old,),
                )
                changed = []
                for data in rows:
                    meta = AssetMeta.model_validate_json(data)
                    replaced = (new if t == old else t for t in meta.tags)
                    meta.tags = list(dict.fromkeys(t for t in replaced if t is not None))
                    changed.append(meta)
                await self.conn.executemany("UPDATE assets SET data=? WHERE id=?",
                                            [(meta.model_dump_json(), meta.id) for meta in changed])
                if new is not None:
                    await self.conn.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (new,))
                await self.conn.execute("DELETE FROM tags WHERE name=?", (old,))
                await self.conn.commit()
                return changed
            except BaseException:
                await self.conn.rollback()
                raise

    async def character_counts(self) -> list[tuple[str, int]]:
        sql = ("SELECT name, COUNT(*) FROM (SELECT json_extract(data,'$.params.reference_refmod') AS name FROM assets "
               "UNION ALL SELECT json_extract(j.value,'$.name') FROM assets, json_each(assets.data,'$.params.refmods') j) "
               "WHERE name IS NOT NULL GROUP BY name ORDER BY COUNT(*) DESC, name")
        async with self.conn.execute(sql) as cur:
            return [(r[0], r[1]) for r in await cur.fetchall()]

    async def get_asset(self, asset_id: str) -> AssetMeta | None:
        data = await self._one("SELECT data FROM assets WHERE id=?", (asset_id,))
        return AssetMeta.model_validate_json(data) if data else None

    @staticmethod
    def _cursor(before: str) -> str:
        """Cursors come back from the API as '...Z' but are stored as '...+00:00'; compare like with like."""
        return datetime.fromisoformat(before.replace("Z", "+00:00")).isoformat()

    async def list_assets(self, kind: str | None = None, limit: int = 50, before: str | None = None,
                          rating: int | None = None, tag: str | None = None, character: str | None = None,
                          since: str | None = None, until: str | None = None) -> list[AssetMeta]:
        sql, args = "SELECT data FROM assets WHERE 1=1", []
        if since:
            sql += " AND created_at>=?"
            args.append(self._cursor(since))
        if until:
            sql += " AND created_at<?"
            args.append(self._cursor(until))
        if tag:
            sql += " AND EXISTS (SELECT 1 FROM json_each(assets.data,'$.tags') WHERE value=?)"
            args.append(tag)
        if rating is not None:
            sql += " AND COALESCE(json_extract(data,'$.rating'), 0)=?"
            args.append(rating)
        if character:
            sql += (" AND (json_extract(data,'$.params.reference_refmod')=? OR EXISTS (SELECT 1 FROM json_each(assets.data,'$.params.refmods') "
                    "WHERE json_extract(value,'$.name')=?))")
            args += [character, character]
        if kind == "image":
            sql += " AND kind IN ('image','edit')"
        elif kind:
            sql += " AND kind=?"
            args.append(kind)
        if before:
            sql += " AND created_at<?"
            args.append(self._cursor(before))
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(limit)
        return [AssetMeta.model_validate_json(r) for r in await self._all(sql, tuple(args))]

    async def random_videos(self, limit: int = 20, rating: int | None = None, tag: str | None = None,
                            character: str | None = None, exclude: list[str] | None = None,
                            avoid_first: str | None = None) -> list[AssetMeta]:
        sql, args = "SELECT data FROM assets WHERE kind='video'", []
        if tag:
            sql += " AND EXISTS (SELECT 1 FROM json_each(assets.data,'$.tags') WHERE value=?)"
            args.append(tag)
        if character:
            sql += (" AND (json_extract(data,'$.params.reference_refmod')=? OR EXISTS (SELECT 1 FROM json_each(assets.data,'$.params.refmods') "
                    "WHERE json_extract(value,'$.name')=?))")
            args += [character, character]
        if rating is not None:
            sql += " AND COALESCE(json_extract(data,'$.rating'), 0)=?"
            args.append(rating)
        if exclude:
            sql += " AND id NOT IN (SELECT value FROM json_each(?))"
            args.append(json.dumps(exclude))
        if avoid_first:
            sql += " ORDER BY CASE WHEN id=? THEN 1 ELSE 0 END, RANDOM() LIMIT ?"
            args.append(avoid_first)
        else:
            sql += " ORDER BY RANDOM() LIMIT ?"
        rows = await self._all(sql, (*args, limit))
        return [AssetMeta.model_validate_json(r) for r in rows]

    async def list_roots(self, limit: int = 50, before: str | None = None) -> list[tuple[AssetMeta, str]]:
        """Root assets with the time of their newest descendant, ordered by that time (so new derived work on an old root surfaces it)."""
        sql = (
            "WITH RECURSIVE tree(root, id, created) AS ("
            " SELECT id, id, created_at FROM assets WHERE json_extract(data,'$.source_asset_id') IS NULL"
            " OR json_extract(data,'$.source_asset_id') NOT IN (SELECT id FROM assets)"
            " UNION ALL SELECT t.root, a.id, a.created_at FROM tree t CROSS JOIN assets a INDEXED BY assets_source_id"
            " WHERE CAST(json_extract(a.data,'$.source_asset_id') AS TEXT)=t.id),"
            " act(root, last) AS (SELECT root, MAX(created) FROM tree GROUP BY root)"
            " SELECT assets.data, act.last FROM assets JOIN act ON act.root=assets.id"
        )
        args: list = []
        if before:
            sql += " WHERE act.last<?"
            args.append(self._cursor(before))
        sql += " ORDER BY act.last DESC, assets.rowid DESC LIMIT ?"
        args.append(limit)
        async with self.conn.execute(sql, tuple(args)) as cur:
            return [(AssetMeta.model_validate_json(r[0]), r[1]) for r in await cur.fetchall()]
    async def list_children(self, parent_ids: list[str]) -> list[AssetMeta]:
        """Assets derived from any of parent_ids (video from image, edit from image), oldest first."""
        if not parent_ids:
            return []
        marks = ",".join("?" * len(parent_ids))
        rows = await self._all(
            f"SELECT data FROM assets WHERE CAST(json_extract(data,'$.source_asset_id') AS TEXT) IN ({marks}) ORDER BY created_at, rowid",
            tuple(parent_ids),
        )
        return [AssetMeta.model_validate_json(r) for r in rows]

    async def delete_asset(self, asset_id: str) -> None:
        async with self.write_lock:
            await self.conn.execute("DELETE FROM assets WHERE id=?", (asset_id,))
            await self.conn.commit()

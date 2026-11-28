"""Deciding what a delete removes and what it leaves behind."""
from __future__ import annotations

from dataclasses import dataclass, field

from .db import Database
from .schemas import AssetMeta, JobKind


@dataclass
class DeletePlan:
    doomed: list[AssetMeta]
    reattach: dict[str, str | None] = field(default_factory=dict)  # surviving asset id -> its new source_asset_id


async def plan_delete(db: Database, ids: list[str]) -> DeletePlan:
    """Images take what was derived from them along (videos, edits). Videos take nothing:
    remixes of a video sit beside it in the UI, so they move up to the deleted video's own source."""
    found: dict[str, AssetMeta] = {}
    for i in dict.fromkeys(ids):
        if (m := await db.get_asset(i)) is not None:
            found[m.id] = m
    level = [i for i, m in found.items() if m.kind is not JobKind.video]
    while level:
        kids = [k for k in await db.list_children(level) if k.id not in found]
        found.update({k.id: k for k in kids})
        level = [k.id for k in kids if k.kind is not JobKind.video]

    videos = [m.id for m in found.values() if m.kind is JobKind.video]
    reattach: dict[str, str | None] = {}
    for kid in await db.list_children(videos):
        if kid.id in found:
            continue
        up = kid.source_asset_id
        while up in found:
            up = found[up].source_asset_id
        reattach[kid.id] = up
    return DeletePlan(list(found.values()), reattach)

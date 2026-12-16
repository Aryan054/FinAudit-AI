from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    WRITES_IDX_MAP,
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
    get_checkpoint_id,
    get_checkpoint_metadata,
)
from sqlalchemy import delete, select

from app.db import session as db_session
from app.db.models import LangGraphBlob, LangGraphCheckpoint, LangGraphWrite


class SQLAlchemyCheckpointSaver(BaseCheckpointSaver):
    """
    Durable LangGraph checkpointer persisted in PostgreSQL (or SQLite in tests).
    Allows a Celery worker to pause at interrupt() and FastAPI in a separate process
    to retrieve the checkpoint and resume via Command(resume=...).
    """

    def _load_blobs(
        self, db, thread_id: str, checkpoint_ns: str, versions: ChannelVersions
    ) -> dict[str, Any]:
        if not versions:
            return {}
        rows = db.scalars(
            select(LangGraphBlob).where(
                LangGraphBlob.thread_id == thread_id,
                LangGraphBlob.checkpoint_ns == checkpoint_ns,
                LangGraphBlob.channel.in_(list(versions.keys())),
            )
        ).all()
        by_key = {(r.channel, r.version): r for r in rows}
        channel_values: dict[str, Any] = {}
        for channel, version in versions.items():
            blob_row = by_key.get((channel, str(version)))
            if blob_row and blob_row.type != "empty" and blob_row.blob is not None:
                channel_values[channel] = self.serde.loads_typed((blob_row.type, blob_row.blob))
        return channel_values

    def _load_writes(
        self, db, thread_id: str, checkpoint_ns: str, checkpoint_id: str
    ) -> list[tuple[str, str, Any]]:
        rows = db.scalars(
            select(LangGraphWrite)
            .where(
                LangGraphWrite.thread_id == thread_id,
                LangGraphWrite.checkpoint_ns == checkpoint_ns,
                LangGraphWrite.checkpoint_id == checkpoint_id,
            )
            .order_by(LangGraphWrite.idx.asc())
        ).all()
        return [
            (r.task_id, r.channel, self.serde.loads_typed((r.type, r.value)))
            for r in rows
        ]

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        checkpoint_id = get_checkpoint_id(config)

        with db_session.SessionLocal() as db:
            stmt = select(LangGraphCheckpoint).where(
                LangGraphCheckpoint.thread_id == thread_id,
                LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(LangGraphCheckpoint.checkpoint_id == checkpoint_id)
            else:
                stmt = stmt.order_by(LangGraphCheckpoint.checkpoint_id.desc()).limit(1)

            row = db.scalars(stmt).first()
            if row is None:
                return None

            cp_data: Checkpoint = self.serde.loads_typed((row.type, row.checkpoint))
            cp_data["channel_values"] = self._load_blobs(
                db, thread_id, checkpoint_ns, cp_data.get("channel_versions", {})
            )
            metadata = self.serde.loads_typed((row.metadata_type, row.metadata_bytes))
            pending_writes = self._load_writes(db, thread_id, checkpoint_ns, row.checkpoint_id)

            resolved_config: RunnableConfig = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": checkpoint_ns,
                    "checkpoint_id": row.checkpoint_id,
                }
            }
            parent_config: RunnableConfig | None = (
                {
                    "configurable": {
                        "thread_id": thread_id,
                        "checkpoint_ns": checkpoint_ns,
                        "checkpoint_id": row.parent_checkpoint_id,
                    }
                }
                if row.parent_checkpoint_id
                else None
            )
            return CheckpointTuple(
                config=resolved_config,
                checkpoint=cp_data,
                metadata=metadata,
                parent_config=parent_config,
                pending_writes=pending_writes,
            )

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        if not config:
            return
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        with db_session.SessionLocal() as db:
            stmt = (
                select(LangGraphCheckpoint)
                .where(
                    LangGraphCheckpoint.thread_id == thread_id,
                    LangGraphCheckpoint.checkpoint_ns == checkpoint_ns,
                )
                .order_by(LangGraphCheckpoint.checkpoint_id.desc())
            )
            if before and get_checkpoint_id(before):
                stmt = stmt.where(LangGraphCheckpoint.checkpoint_id < get_checkpoint_id(before))
            if limit:
                stmt = stmt.limit(limit)
            rows = db.scalars(stmt).all()
            for row in rows:
                cp_data: Checkpoint = self.serde.loads_typed((row.type, row.checkpoint))
                cp_data["channel_values"] = self._load_blobs(
                    db, thread_id, checkpoint_ns, cp_data.get("channel_versions", {})
                )
                metadata = self.serde.loads_typed((row.metadata_type, row.metadata_bytes))
                if filter and not all(metadata.get(k) == v for k, v in filter.items()):
                    continue
                pending_writes = self._load_writes(db, thread_id, checkpoint_ns, row.checkpoint_id)
                yield CheckpointTuple(
                    config={
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": checkpoint_ns,
                            "checkpoint_id": row.checkpoint_id,
                        }
                    },
                    checkpoint=cp_data,
                    metadata=metadata,
                    parent_config=(
                        {
                            "configurable": {
                                "thread_id": thread_id,
                                "checkpoint_ns": checkpoint_ns,
                                "checkpoint_id": row.parent_checkpoint_id,
                            }
                        }
                        if row.parent_checkpoint_id
                        else None
                    ),
                    pending_writes=pending_writes,
                )

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        cp_copy = checkpoint.copy()
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        checkpoint_id = str(checkpoint["id"])
        parent_id = config["configurable"].get("checkpoint_id")

        values: dict[str, Any] = cp_copy.pop("channel_values", {})  # type: ignore[assignment]
        cp_type, cp_bytes = self.serde.dumps_typed(cp_copy)
        meta_type, meta_bytes = self.serde.dumps_typed(get_checkpoint_metadata(config, metadata))

        with db_session.SessionLocal() as db:
            for channel, version in new_versions.items():
                ver_str = str(version)
                if channel in values:
                    b_type, b_bytes = self.serde.dumps_typed(values[channel])
                else:
                    b_type, b_bytes = "empty", b""

                existing_blob = db.get(LangGraphBlob, (thread_id, checkpoint_ns, channel, ver_str))
                if existing_blob is None:
                    db.add(
                        LangGraphBlob(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            channel=channel,
                            version=ver_str,
                            type=b_type,
                            blob=b_bytes,
                        )
                    )
                else:
                    existing_blob.type = b_type
                    existing_blob.blob = b_bytes

            existing_cp = db.get(LangGraphCheckpoint, (thread_id, checkpoint_ns, checkpoint_id))
            if existing_cp is None:
                db.add(
                    LangGraphCheckpoint(
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        parent_checkpoint_id=str(parent_id) if parent_id else None,
                        type=cp_type,
                        checkpoint=cp_bytes,
                        metadata_type=meta_type,
                        metadata_bytes=meta_bytes,
                    )
                )
            else:
                existing_cp.type = cp_type
                existing_cp.checkpoint = cp_bytes
                existing_cp.metadata_type = meta_type
                existing_cp.metadata_bytes = meta_bytes

            db.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        thread_id = str(config["configurable"]["thread_id"])
        checkpoint_ns = str(config["configurable"].get("checkpoint_ns", ""))
        checkpoint_id = str(config["configurable"]["checkpoint_id"])

        with db_session.SessionLocal() as db:
            for idx, (channel, val) in enumerate(writes):
                mapped_idx = WRITES_IDX_MAP.get(channel, idx)
                existing = db.get(
                    LangGraphWrite,
                    (thread_id, checkpoint_ns, checkpoint_id, task_id, mapped_idx),
                )
                if mapped_idx >= 0 and existing is not None:
                    continue
                val_type, val_bytes = self.serde.dumps_typed(val)
                if existing is None:
                    db.add(
                        LangGraphWrite(
                            thread_id=thread_id,
                            checkpoint_ns=checkpoint_ns,
                            checkpoint_id=checkpoint_id,
                            task_id=task_id,
                            idx=mapped_idx,
                            channel=channel,
                            type=val_type,
                            value=val_bytes,
                            task_path=task_path,
                        )
                    )
                else:
                    existing.channel = channel
                    existing.type = val_type
                    existing.value = val_bytes
                    existing.task_path = task_path
            db.commit()

    def delete_thread(self, thread_id: str) -> None:
        with db_session.SessionLocal() as db:
            db.execute(delete(LangGraphWrite).where(LangGraphWrite.thread_id == thread_id))
            db.execute(delete(LangGraphBlob).where(LangGraphBlob.thread_id == thread_id))
            db.execute(delete(LangGraphCheckpoint).where(LangGraphCheckpoint.thread_id == thread_id))
            db.commit()


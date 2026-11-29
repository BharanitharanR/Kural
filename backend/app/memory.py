from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx


class KuralMemory:
    """Tiny Kural-specific adapter over the MemBannk HTTP API."""

    def __init__(self) -> None:
        self.url = os.getenv("MEMBANNK_URL", "http://membannk:8000").rstrip("/")
        self.shared_dir = Path(os.getenv("KURAL_MEMORY_DIR", "/memory"))
        self.shared_dir.mkdir(parents=True, exist_ok=True)

    async def append_turn(
        self,
        conversation_id: str,
        role: str,
        content: str,
        metadata: dict | None = None,
    ) -> None:
        safe_id = re.sub(r"[^a-zA-Z0-9_.-]", "_", conversation_id)
        folder = self.shared_dir / "conversations" / safe_id
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        path = folder / f"{stamp}-{role}-{uuid4().hex[:8]}.md"
        lines = [f"# Kural conversation {conversation_id}", "", f"role: {role}"]
        if metadata:
            lines.append(f"metadata: {metadata}")
        lines += ["", content]
        path.write_text("\n".join(lines), encoding="utf-8")

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"{self.url}/ingest",
                    json={"paths": [str(path)]},
                )
        except Exception:
            # Memory must never take Kural down. The source turn remains on the shared volume.
            pass

    async def recall(
        self,
        conversation_id: str,
        query: str,
        limit: int = 5,
    ) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    f"{self.url}/search",
                    params={
                        "query": f"Kural conversation {conversation_id} {query}",
                        "limit": limit,
                    },
                )
                response.raise_for_status()
                results = response.json().get("results", [])
                return [str(item.get("text", item)) for item in results]
        except Exception:
            return []


memory = KuralMemory()

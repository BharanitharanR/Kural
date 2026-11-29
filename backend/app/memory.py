from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx


_PHONE = re.compile(r"(?<!\d)(\+?\d[\d \-]{8,}\d)(?!\d)")


def mask_phones(text: str) -> str:
    """'+91 98765 43210' -> '…10': phone numbers never go into memory."""
    def repl(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        return "…" + digits[-2:] if len(digits) >= 10 else m.group(1)
    return _PHONE.sub(repl, text or "")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40]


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


    async def save_fact(self, kind: str, text: str, tags: list[str] | None = None) -> None:
        """A fact Kural should know next time (a shop's quote, research for an area, the family's limits, a job's
        outcome), as a tagged markdown note indexed by MemBannk. Never raises; phone numbers are masked."""
        try:
            folder = self.shared_dir / "facts"
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
            path = folder / f"{stamp}-{slug(kind)}-{uuid4().hex[:6]}.md"
            tag_list = [t for t in dict.fromkeys(["kural", slug(kind)] + [slug(t) for t in (tags or [])]) if t]
            path.write_text("\n".join([f"# Kural {kind}", "", f"date: {datetime.now(timezone.utc).date().isoformat()}",
                                        f"tags: {', '.join(tag_list)}", "", mask_phones(text)[:8000]]), encoding="utf-8")
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(f"{self.url}/ingest", json={"paths": [str(path)]})
        except Exception:
            pass  # memory must never take Kural down

    async def recall_context(self, query: str, limit: int = 6) -> list[str]:
        """What Kural knows that matches this query (any conversation or job), as short lines for a prompt."""
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.get(f"{self.url}/search", params={"query": query[:300], "limit": limit})
                response.raise_for_status()
                results = response.json().get("results", [])
        except Exception:
            return []
        lines = []
        for item in results:
            text = str(item.get("text", item) if isinstance(item, dict) else item)
            text = re.sub(r"^#.*$|^tags:.*$|^role:.*$|^metadata:.*$", "", text, flags=re.M)
            text = " ".join(text.split())
            if text:
                lines.append(text[:300])
        return list(dict.fromkeys(lines))


memory = KuralMemory()

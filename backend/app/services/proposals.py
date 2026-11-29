"""Render and save proposal files outside the HTTP event loop."""

import asyncio
from typing import Any

from app.core.config import Settings
from app.documents.service import ProposalService
from app.services.storage import LocalDocumentStorage


class ProposalExporter:
    def __init__(self, settings: Settings) -> None:
        self.renderer = ProposalService(settings)
        self.storage = LocalDocumentStorage(settings.storage_path)

    async def export_proposal(
        self,
        proposal_id: str,
        listing: dict[str, Any],
        calculation: dict[str, Any],
        version: int,
    ) -> str:
        content = await asyncio.to_thread(
            self.renderer.render_pdf,
            listing,
            calculation,
            version=version,
        )
        return await asyncio.to_thread(self.storage.save, f"{proposal_id}.pdf", content)

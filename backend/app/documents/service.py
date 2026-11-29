"""Jinja/WeasyPrint proposal renderer with a deny-by-default resource fetcher."""

import io
import re
import uuid
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from weasyprint import HTML

from app.core.config import Settings
from app.documents.photos import proposal_photo
from app.domain.errors import InvalidDocument
from app.domain.schemas import CarListing, PriceCalculation

# Both image resources are served from memory.
PLACEHOLDER_SVG = b"""<svg xmlns="http://www.w3.org/2000/svg" width="720" height="200"
viewBox="0 0 720 200">
<rect width="720" height="200" fill="#edf2f7"/>
<path d="M230 125 L250 90 L290 65 H410 L450 90 L475 125 V145 H230Z" fill="#9aafc4"/>
<circle cx="275" cy="145" r="22" fill="#324b62"/>
<circle cx="430" cy="145" r="22" fill="#324b62"/></svg>"""
PLACEHOLDER_URL = "https://proposal.invalid/local-placeholder.svg"
PHOTO_URL = "https://proposal.invalid/listing-photo.jpg"


def fetch_local_resource(url: str, *, photo: bytes | None = None, **kwargs: Any) -> dict[str, Any]:
    if url == PHOTO_URL and photo is not None:
        return {"file_obj": io.BytesIO(photo), "mime_type": "image/jpeg", "redirected_url": url}
    if url != PLACEHOLDER_URL:
        raise InvalidDocument("External and filesystem resource loading is prohibited")
    return {
        "file_obj": io.BytesIO(PLACEHOLDER_SVG),
        "mime_type": "image/svg+xml",
        "redirected_url": PLACEHOLDER_URL,
    }


def snapshot_listing(
    listing: CarListing | dict[str, Any], calculation: PriceCalculation
) -> CarListing:
    snapshot = calculation.assumptions.get("listing_snapshot")
    listing = CarListing.model_validate(snapshot if snapshot is not None else listing)
    if (listing.source, listing.external_id) != (
        calculation.listing_source,
        calculation.listing_external_id,
    ):
        raise InvalidDocument("calculation does not belong to this listing")
    return listing


class ProposalService:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        templates_path: str | Path | None = None,
        storage_path: str | Path | None = None,
        company_contact: str | None = None,
    ) -> None:
        default_templates = Path(__file__).resolve().parents[3] / "templates"
        self.templates_path = Path(
            templates_path or (settings.templates_path if settings else default_templates)
        )
        self.storage_path = Path(
            storage_path or (settings.storage_path if settings else "/data/documents")
        )
        self.company_contact = company_contact or getattr(settings, "company_contact", "AST Auto")
        self.environment = Environment(
            loader=FileSystemLoader(self.templates_path),
            autoescape=select_autoescape(["html", "xml"]),
            undefined=StrictUndefined,
        )

    def render_html(
        self,
        listing: CarListing | dict[str, Any],
        calculation: PriceCalculation | dict[str, Any],
        *,
        company_contact: str | None = None,
        version: int = 1,
    ) -> str:
        calculation = PriceCalculation.model_validate(calculation)
        return self._render_template(
            snapshot_listing(listing, calculation),
            calculation,
            company_contact,
            version,
            has_photo=False,
        )

    def _render_template(
        self,
        listing: CarListing,
        calculation: PriceCalculation,
        company_contact: str | None,
        version: int,
        *,
        has_photo: bool,
    ) -> str:
        return self.environment.get_template("proposal.html").render(
            listing=listing,
            calculation=calculation,
            company_contact=company_contact or self.company_contact,
            version=version,
            image_url=PHOTO_URL if has_photo else PLACEHOLDER_URL,
            has_photo=has_photo,
            valid_until=calculation.calculated_at + timedelta(hours=24),
            policy_version=calculation.assumptions.get("policy_version", calculation.version),
            rate_date=calculation.assumptions.get("rate_date", calculation.calculated_at.date()),
            destination_country=calculation.assumptions.get("destination_country", "RU"),
            destination_city=calculation.assumptions.get("destination_city", "Москва"),
        )

    def render_pdf(
        self,
        listing: CarListing | dict[str, Any],
        calculation: PriceCalculation | dict[str, Any],
        *,
        company_contact: str | None = None,
        version: int = 1,
    ) -> bytes:

        calculation = PriceCalculation.model_validate(calculation)
        current = CarListing.model_validate(listing)
        listing = snapshot_listing(current, calculation)
        urls = listing.photos
        if not urls and (current.source, current.external_id) == (
            listing.source,
            listing.external_id,
        ):
            urls = current.photos
        photo = proposal_photo(urls)
        html = self._render_template(
            listing,
            calculation,
            company_contact=company_contact,
            version=version,
            has_photo=photo is not None,
        )
        return HTML(string=html, url_fetcher=partial(fetch_local_resource, photo=photo)).write_pdf()

    def render(
        self,
        listing: CarListing | dict[str, Any],
        calculation: PriceCalculation | dict[str, Any],
        *,
        filename: str | None = None,
        company_contact: str | None = None,
        version: int = 1,
    ) -> str:
        filename = filename or f"proposal-{uuid.uuid4().hex}.pdf"
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,150}\.pdf", filename):
            raise InvalidDocument("filename must be a safe PDF basename")
        content = self.render_pdf(
            listing, calculation, company_contact=company_contact, version=version
        )
        self.storage_path.mkdir(parents=True, exist_ok=True)
        path = self.storage_path.resolve() / filename
        # Exclusive creation prevents following a pre-existing symlink or overwriting a proposal.
        with path.open("xb") as stream:
            stream.write(content)
        return str(path)

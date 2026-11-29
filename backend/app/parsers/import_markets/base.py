"""Public listing HTML helpers shared by the import markets."""

import re
from abc import ABC, abstractmethod
from typing import Any, ClassVar
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from app.domain.errors import InvalidListing
from app.domain.schemas import CarListing, CarSearchFilters
from app.domain.urls import validate_public_url
from app.parsers.normalization import normalize_listing


def txt(root: Tag, selector: str) -> str:
    node = root.select_one(selector)
    return " ".join(node.stripped_strings).strip() if node else ""


def attr(root: Tag, selector: str, key: str) -> str:
    node = root.select_one(selector)
    return str(node.get(key, "")) if node else ""


def paired(root: Tag, selector: str) -> dict[str, str]:
    facts = {}
    for key in root.select(selector):
        value = key.find_next_sibling(["td", "dd"])
        if value:
            facts[key.get_text(strip=True)] = value.get_text("", strip=True)
    return facts


def photos(*values: str) -> list[str]:
    result = []
    for value in values:
        try:
            url = validate_public_url("https:" + value if value.startswith("//") else value)
        except ValueError:
            continue
        if url not in result:
            result.append(url)
    return result[:30]


def slug(value: str | None) -> str:
    token = (value or "").casefold().replace(" ", "-")
    return token if re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", token) else ""


class Market(ABC):
    name: str
    country: str
    host: str
    search_path: str
    card_selector: str
    path_pattern: str
    empty_text: ClassVar[tuple[str, ...]] = ()

    @property
    def origin(self) -> str:
        return "https://" + self.host

    def search_url(self, filters: CarSearchFilters) -> str:
        return self.origin + self.search_path

    def link(self, url: str) -> tuple[str, str]:
        parts = urlsplit(validate_public_url(url, {self.host}))
        match = re.fullmatch(self.path_pattern, parts.path, re.ASCII)
        if not match:
            raise InvalidListing(f"{self.name}: нужна ссылка на объявление")
        return self.origin + parts.path, match[1]

    @abstractmethod
    def card(self, root: Tag) -> dict[str, Any] | None: ...

    @abstractmethod
    def detail(self, root: Tag, url: str) -> dict[str, Any] | None: ...

    def listing(self, record: dict[str, Any]) -> CarListing:
        url, external_id = self.link(urljoin(self.origin, record["url"]))
        record.update(
            url=url,
            external_id=external_id,
            provenance={
                "provider": self.name,
                "method": "public_html",
                "verification": "seller_claims_unverified",
            },
        )
        return normalize_listing(record, source=self.name, country=self.country)

    def parse(self, html: str | bytes, url: str | None = None) -> list[CarListing]:
        root = BeautifulSoup(html, "html.parser")
        if url:
            record = self.detail(root, url)
            if record:
                listing = self.listing(record)
                if listing.source_url == url:
                    return [listing]
            raise InvalidListing(f"{self.name}: карточка по указанной ссылке недоступна")
        result: dict[str, CarListing] = {}
        cards = root.select(self.card_selector)
        skipped = 0
        for card in cards:
            try:
                record = self.card(card)
                if record is None:  # Recognized advertisement without a cash price.
                    skipped += 1
                    continue
                listing = self.listing(record)
            except (ValueError, KeyError, TypeError):
                continue
            result.setdefault(listing.external_id, listing)
        if result or (cards and skipped == len(cards)):
            return list(result.values())
        if any(marker in root.get_text(" ", strip=True) for marker in self.empty_text):
            return []
        raise InvalidListing(f"{self.name}: неизвестная разметка выдачи")

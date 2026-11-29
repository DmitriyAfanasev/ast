from io import BytesIO

import pytest
from pypdf import PdfReader
from weasyprint import HTML


def test_real_pdf_supports_cyrillic_and_price_table(tmp_path):
    output = tmp_path / "runtime.pdf"
    HTML(
        string="""<!doctype html><html lang="ru"><meta charset="utf-8">
    <style>@page { size: A4; margin: 20mm } body { font-family: DejaVu Sans }
    table { width: 100%; border-collapse: collapse } td { padding: 8px; border: 1px solid #ddd }
    </style><h1>Коммерческое предложение</h1><p>AST Auto</p>
    <table><tr><td>Автомобиль</td><td>Toyota Camry</td></tr>
    <tr><td>Итого</td><td>2 500 000 ₽</td></tr></table>
    <p>Данные требуют проверки перед покупкой.</p></html>"""
    ).write_pdf(output)
    data = output.read_bytes()
    assert data.startswith(b"%PDF-")
    reader = PdfReader(BytesIO(data))
    assert len(reader.pages) == 1
    text = reader.pages[0].extract_text()
    assert "Коммерческое предложение" in text
    assert "ToyotaCamry" in "".join(text.split())
    assert "2 500 000" in text


async def test_application_proposal_renders_real_pdf(tmp_path):
    from pathlib import Path

    from app.documents.service import ProposalService
    from app.domain.schemas import CarSearchFilters
    from app.pricing.engine import PricingEngine

    from backend.tests.helpers import FixtureProvider

    listing = (await FixtureProvider().search(CarSearchFilters(countries=["DE"])))[0]
    calculation = PricingEngine().calculate(listing)
    service = ProposalService(
        templates_path="templates",
        storage_path=tmp_path,
        company_contact="AST Auto · Контакты: demo@example.test",
    )
    path = Path(service.render(listing, calculation, filename="application.pdf"))
    reader = PdfReader(path)
    text = " ".join(page.extract_text() for page in reader.pages)
    compact = "".join(text.split())
    assert "BMW" in text and "X5" in text
    assert "demo@example.test" in compact
    assert len(reader.pages) <= 3
    with pytest.raises(FileExistsError):
        service.render(listing, calculation, filename="application.pdf")


async def test_pdf_embeds_listing_photo_even_if_snapshot_predates_photos(tmp_path, monkeypatch):
    from app.documents.service import ProposalService
    from app.domain.schemas import CarSearchFilters
    from app.pricing.engine import PricingEngine
    from PIL import Image

    from backend.tests.helpers import FixtureProvider

    listing = (await FixtureProvider().search(CarSearchFilters(countries=["DE"])))[0]
    calculation = PricingEngine().calculate(listing)
    calculation.assumptions["listing_snapshot"] = listing.model_dump(mode="json")
    listing.photos = ["https://example.com/missing.jpg", "https://example.com/car.png"]
    png = BytesIO()
    Image.new("RGB", (420, 230), (32, 120, 185)).save(png, "PNG")

    def download(url, deadline):
        return png.getvalue() if url.endswith("car.png") else b"unavailable"

    monkeypatch.setattr("app.documents.photos.download_photo", download)
    service = ProposalService(templates_path="templates", storage_path=tmp_path)
    path = service.render(listing, calculation, filename="with-photo.pdf")
    first = PdfReader(path).pages[0]
    assert "Фото из объявления" in first.extract_text()
    (image,) = first.images
    assert image.image.size == (420, 230)
    assert abs(image.image.getpixel((40, 40))[2] - 185) <= 2

    listing.photos = listing.photos[:1]
    fallback = PdfReader(BytesIO(service.render_pdf(listing, calculation))).pages[0]
    assert "Фото объявления недоступно" in fallback.extract_text()
    assert not list(fallback.images)

import json

import httpx
import pytest
from app.domain.schemas import CarSearchFilters
from app.providers.base import ProviderAccessRestricted, ProviderUnavailable
from app.providers.import_markets import ImportMarketProvider
from app.providers.registry import get_provider

EID = "1npSdyvC3N46jAp0LYcL4_g=="
ISEE = (
    '<script type="application/ld+json">'
    + json.dumps(
        {
            "@type": "Vehicle",
            "name": "2020 BMW X5 - 10,000 mi",
            "brand": "BMW",
            "model": "X5",
            "mileageFromOdometer": 10000,
            "offers": {"price": 25000, "priceCurrency": "USD"},
        }
    )
    + f'</script><div class="article-search-result" data-listing-eid="{EID}"></div>'
)
BOBAE = """<li class="product-item"><p class="tit"><a
href="/cyber/CyberCar_view.php?no=782564&amp;gubun=I">BMW X5 xDrive30d</a></p>
<div class="mode-cell price">4,300 만원</div><div class="mode-cell km">4만km</div></li>"""
KUFAR = """<a href="https://auto.kufar.by/vi/cars/12345?page=1"><h2>BMW X5 IV (G05)</h2>
<span data-testid="card-price">35 000 р.</span><div class="abc_description">
<p>2020 г.</p><p>110 000 км</p></div></a>"""
AUTO_GE = """<article class="item"><li class="title"><a
href="/en/auto/bmw/xseries/x5/bmw-x-series-x5-12345.html">BMW, X series, X5</a></li>
<li class="fields"><span>Sale</span><span>2019</span><span>62000 km</span>
<span>Tbilisi</span></li><span class="price-tag">23,500.00 $</span></article>"""
CARSENSOR = """<div class="cassette"><div class="cassetteMain__carInfoContainer"><p>ＢＭＷ</p>
<h3 class="cassetteMain__title"><a href="/usedcar/detail/AU7446345266/index.html">X5&nbsp;4WD</a>
</h3></div><p class="basePrice__content">104<span>.9</span>万円</p>
<dt>走行距離</dt><dd>3.5万km</dd></div>"""


@pytest.mark.parametrize(
    "source,country,html,price,currency,km",
    [
        ("iseecars", "US", ISEE, 25000, "USD", 16093),
        ("bobaedream", "KR", BOBAE, 43000000, "KRW", 40000),
        ("kufar", "BY", KUFAR, 35000, "BYN", 110000),
        ("auto_ge", "GE", AUTO_GE, 23500, "USD", 62000),
        ("carsensor", "JP", CARSENSOR, 1049000, "JPY", 35000),
    ],
)
async def test_search_real_markup_shapes_and_country_routing(
    source, country, html, price, currency, km
):
    seen = []

    def serve(request):
        seen.append(request.url)
        return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})

    assert isinstance(get_provider(source), ImportMarketProvider)
    provider = ImportMarketProvider(source, transport=httpx.MockTransport(serve))
    assert await provider.search(CarSearchFilters(countries=["RU"])) == []
    filters = CarSearchFilters(countries=[country], brand="BMW", model="X5")
    (car,) = await provider.search(filters)
    assert (car.source, car.country, car.price, car.currency, car.mileage_km) == (
        source,
        country,
        price,
        currency,
        km,
    )
    assert car.source_url and provider.validate_url(car.source_url) == car.source_url
    assert len(seen) == 1
    with pytest.raises(ValueError):
        await provider.get_listing_by_url("https://example.com/vehicle/1")
    assert len(seen) == 1


@pytest.mark.parametrize(
    "status,error", [(403, ProviderAccessRestricted), (200, ProviderUnavailable)]
)
async def test_unrecognized_page_and_restriction_are_source_errors(status, error):
    transport = httpx.MockTransport(
        lambda _: httpx.Response(
            status, text="<html>changed</html>", headers={"Content-Type": "text/html"}
        )
    )
    with pytest.raises(error):
        await ImportMarketProvider("kufar", transport=transport).search(CarSearchFilters())


async def test_import_iseecars_share_link_selects_requested_listing(client, monkeypatch):
    def serve(request):
        assert request.url.params["id"] == EID
        other_vehicle = ISEE.replace(EID, "1anotherListingID==").replace("25000", "18000")
        return httpx.Response(200, text=other_vehicle + ISEE, headers={"Content-Type": "text/html"})

    provider = ImportMarketProvider("iseecars", transport=httpx.MockTransport(serve))
    monkeypatch.setattr("app.services.imports.ImportMarketProvider", lambda name: provider)
    rid = (await client.post("/api/v1/requests", json={"filters": {}})).json()["id"]
    response = await client.post(
        f"/api/v1/requests/{rid}/import",
        json={
            "url": "https://www.iseecars.com/cars-for-sale#id=" + EID,
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["external_id"] == EID
    assert response.json()["price"] == "25000"


@pytest.mark.parametrize(
    "source,html",
    [
        ("bobaedream", BOBAE.replace("4,300 만원", "운용리스")),
        ("bobaedream", BOBAE.replace("4,300 만원", "팔림")),
        ("auto_ge", AUTO_GE.replace("Sale", "Rent")),
    ],
)
async def test_leases_and_rentals_do_not_supply_purchase_prices(source, html):
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, text=html, headers={"Content-Type": "text/html"})
    )
    assert await ImportMarketProvider(source, transport=transport).search(CarSearchFilters()) == []

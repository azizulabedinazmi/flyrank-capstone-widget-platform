"""IP -> geolocation with a fallback chain: provider A, then B, then nothing.

Enrichment is a nice-to-have. Whatever happens in here (timeouts, 429s, junk JSON, a provider switched off), the
caller gets a GeoResult or None, never an exception.
"""

import hashlib
import logging
import threading
import time
from dataclasses import dataclass

import httpx

from app.config import get_settings
from app.security import is_private_ip

log = logging.getLogger("app.geo")


@dataclass(frozen=True)
class GeoResult:
    country: str | None
    country_code: str | None
    city: str | None
    provider: str


class ProviderError(Exception):
    pass


class Provider:
    name = "base"

    def lookup(self, ip: str) -> GeoResult:  # raises ProviderError
        raise NotImplementedError


class IpApiCom(Provider):
    """ip-api.com: free, no key, 45 req/min, HTTP only on the free tier."""

    name = "ip_api"

    def lookup(self, ip: str) -> GeoResult:
        if is_private_ip(ip):
            raise ProviderError("private address, nothing to look up")
        r = httpx.get(
            f"http://ip-api.com/json/{ip}",
            params={"fields": "status,message,country,countryCode,city"},
            timeout=get_settings().geo_timeout_sec,
        )
        r.raise_for_status()
        body = r.json()
        if body.get("status") != "success":
            raise ProviderError(body.get("message", "lookup failed"))
        return GeoResult(body.get("country"), body.get("countryCode"), body.get("city"), self.name)


class IpApiCo(Provider):
    """ipapi.co: free tier ~1,000 lookups/day, no card."""

    name = "ipapi_co"

    def lookup(self, ip: str) -> GeoResult:
        if is_private_ip(ip):
            raise ProviderError("private address, nothing to look up")
        r = httpx.get(
            f"https://ipapi.co/{ip}/json/",
            headers={"User-Agent": "widget-platform/1.0"},
            timeout=get_settings().geo_timeout_sec,
        )
        r.raise_for_status()
        body = r.json()
        if body.get("error"):
            raise ProviderError(body.get("reason", "lookup failed"))
        return GeoResult(body.get("country_name"), body.get("country_code"), body.get("city"), self.name)


_MOCK_TABLE = [
    ("Bangladesh", "BD", "Dhaka"),
    ("Germany", "DE", "Berlin"),
    ("Brazil", "BR", "São Paulo"),
    ("Japan", "JP", "Tokyo"),
    ("United States", "US", "Austin"),
]


class MockProvider(Provider):
    """Deterministic stand-in for proofs and tests: the same IP always maps to the same place.

    It answers for private IPs too, so localhost demos get geo data. Switch it off with the dev faults endpoint.
    """

    def __init__(self, name: str):
        self.name = name

    def lookup(self, ip: str) -> GeoResult:
        idx = int(hashlib.sha256(ip.encode()).hexdigest(), 16) % len(_MOCK_TABLE)
        country, code, city = _MOCK_TABLE[idx]
        return GeoResult(country, code, city, self.name)


def build_provider(name: str) -> Provider:
    if name == "ip_api":
        return IpApiCom()
    if name == "ipapi_co":
        return IpApiCo()
    if name.startswith("mock"):
        return MockProvider(name)
    raise ValueError(f"unknown geo provider '{name}'")


class GeoEnricher:
    def __init__(self, providers: list[Provider], cache_ttl: int):
        self.providers = providers
        self.cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, GeoResult]] = {}
        self._lock = threading.Lock()

    def lookup(self, ip: str, down: set[str] | frozenset = frozenset()) -> GeoResult | None:
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(ip)
        if hit and hit[0] > now and hit[1].provider not in down:
            return hit[1]

        for provider in self.providers:
            if provider.name in down:
                log.warning("geo provider %s is switched off, trying next", provider.name)
                continue
            try:
                result = provider.lookup(ip)
            except Exception as exc:  # any failure of an upstream = try the next one
                log.warning("geo provider %s failed (%s: %s), trying next", provider.name, type(exc).__name__, exc)
                continue
            with self._lock:
                if len(self._cache) > 50_000:
                    self._cache.clear()
                self._cache[ip] = (now + self.cache_ttl, result)
            return result

        log.warning("all geo providers failed; storing submission without geo")
        return None

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()


_enricher: GeoEnricher | None = None


def get_enricher() -> GeoEnricher:
    global _enricher
    if _enricher is None:
        s = get_settings()
        _enricher = GeoEnricher([build_provider(n) for n in s.geo_provider_list], s.geo_cache_ttl_sec)
    return _enricher

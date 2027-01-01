"""Revalidate selected raster menu assets using private representation descriptors.

A 304 is useful only when every page already has a validated local reading.
No original image or prepared visual tile is retained in this cache.
"""

from dataclasses import dataclass
from pathlib import Path

from tabetai.application.menu_muse_cache import MenuAsset, MenuMuseRequest
from tabetai.application.menu_muse_scope import source_scope
from tabetai.ports.menu_asset import InvalidMenuBody, REPRESENTATION_VERSION, validators


@dataclass(frozen=True)
class ReusedImage:
    asset: MenuAsset
    pages: tuple[dict, ...]
    conditional: dict


class MenuImageRefresh:
    def __init__(self, cache, restaurant_id, provider, locale, contract, attribution, fetch_response):
        self.cache = cache
        self.restaurant_id = restaurant_id
        self.provider = provider
        self.locale = locale
        self.contract = contract
        self.attribution = attribution
        self.fetch_response = fetch_response
        self.reused = {}
        self.pending = {}
        self.no_store_scopes = set()

    def scope_key(self, url):
        return source_scope(url, self.attribution.get(url))

    def scope(self, url):
        return {"version": REPRESENTATION_VERSION, "restaurant_id": self.restaurant_id,
                "provider": self.provider, "contract": self.contract, "url": url,
                "source_scope": self.scope_key(url)}

    def prior(self, url, source_id):
        """Validate both descriptor and complete fresh page readings before requesting 304."""
        try:
            raw = self.cache.get_image_descriptor(self.restaurant_id, self.scope(url))
            if type(raw) is not dict or set(raw) != {"sha256", "page_count", "page_sha256", "conditional"}:
                return None
            if type(raw["page_sha256"]) is not list or type(raw["conditional"]) is not dict:
                return None
            conditional = validators(**raw["conditional"])
            if not conditional or conditional != raw["conditional"]:
                return None
            asset = MenuAsset(source_id, url, raw["sha256"], raw["page_count"], tuple(raw["page_sha256"]), self.scope_key(url))
            if not asset.page_sha256:
                return None
            request = MenuMuseRequest(self.restaurant_id, self.provider, self.locale, self.contract, (asset,))
            pages = []
            for page in range(1, asset.page_count + 1):
                prior = self.cache.get_page(request, source_id, page)
                if prior is None:
                    return None
                pages.append({"asset_id": source_id, "page": page, "items": prior["items"]})
            return ReusedImage(asset, tuple(pages), conditional)
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            return None

    def _ask(self, url, row, conditional):
        try:
            response = self.fetch_response(url, row, conditional)
        except InvalidMenuBody:
            self.cache.delete_image_descriptor(self.restaurant_id, self.scope(url))
            raise
        # Any fresh body supersedes the old validator. Write its replacement
        # only after complete preparation, not on a redirect or no-store.
        if type(response) is dict:
            if response.get("no_store") is True:
                self.no_store_scopes.add(self.scope_key(url))
            if response.get("status") == 200 or response.get("no_store") is True:
                self.cache.delete_image_descriptor(self.restaurant_id, self.scope(url))
        return response

    def read(self, url, row, source_id, fetch, *, force=False):
        """Return fresh bytes, or None when the exact cached representation was revalidated."""
        if self.fetch_response is None:
            return fetch(url, row)
        if force:
            self.reused.pop(source_id,None)
            self.pending.pop(source_id,None)
        prior = None if force or self.no_store_scopes else self.prior(url, source_id)
        conditional = prior.conditional if prior else {}
        response = self._ask(url, row, conditional)
        if type(response) is not dict:
            raise ValueError("invalid menu asset response")
        if response.get("status") == 304:
            # A redirect, mismatched validator, absent/corrupt descriptor or an
            # unsolicited 304 cannot establish the original representation.
            if (prior and response.get("no_store") is not True and response.get("exact_url") is True and response.get("data") is None
                    and all(response.get(k) in (None, v) for k, v in conditional.items())):
                self.reused[source_id] = prior
                return None
            response = self._ask(url, row, {})
        if type(response) is not dict or response.get("status") != 200:
            raise ValueError("menu asset has no fresh representation")
        data = response.get("data")
        if not isinstance(data, bytes):
            raise ValueError("invalid menu asset body")
        conditional = validators(response.get("etag"), response.get("last_modified"))
        if conditional and response.get("exact_url") is True and not self.no_store_scopes:
            self.pending[source_id] = conditional
        return data

    def observe(self, group, asset, sources):
        """Persist metadata for complete raster pages, not PDF/native text or visual files."""
        if self.no_store_scopes or not asset.page_sha256 or group.get("limitations") or group.get("unprepared_pages"):
            return
        source_types = {s["source_id"]: Path(s["path"]).suffix for s in sources}
        for ref in group["sources"]:
            source_id, url = ref["source_id"], ref["source_url"]
            conditional = self.pending.get(source_id)
            if not conditional or source_types.get(source_id) not in {".png", ".jpg", ".webp", ".tiff"}:
                continue
            descriptor = {"sha256": asset.sha256, "page_count": asset.page_count,
                          "page_sha256": list(asset.page_sha256), "conditional": conditional}
            try:
                self.cache.put_image_descriptor(self.restaurant_id, self.scope(url), descriptor)
            except (OSError, ValueError, TypeError, RecursionError):
                # Cache metadata is optional; keep a successfully prepared source.
                pass

    def merge_assets(self, prepared):
        """Deduplicate identical bytes in source order, preferring fresh page descriptors."""
        by_hash = {(asset.scope_sha256, asset.sha256): asset for asset in prepared}
        for entry in self.reused.values():
            asset = entry.asset
            key = (asset.scope_sha256, asset.sha256)
            previous = by_hash.get(key)
            if previous is None:
                by_hash[key] = asset
            elif int(asset.asset_id[1:]) < int(previous.asset_id[1:]):
                by_hash[key] = MenuAsset(asset.asset_id, asset.source_url, previous.sha256,
                                         previous.page_count, previous.page_sha256, asset.scope_sha256)
        return sorted(by_hash.values(), key=lambda asset: int(asset.asset_id[1:]))

    def known_pages(self, asset):
        """Use the validated snapshot from the 304, not a second cache read."""
        if asset.scope_sha256 in self.no_store_scopes:
            return []
        for entry in self.reused.values():
            if (entry.asset.scope_sha256, entry.asset.sha256, entry.asset.page_sha256) != (
                    asset.scope_sha256, asset.sha256, asset.page_sha256):
                continue
            return [{"asset_id": asset.asset_id, "page": page["page"], "items": [
                {**item, "sources": [{**ref, "asset_id": asset.asset_id} for ref in item["sources"]]}
                for item in page["items"]]} for page in entry.pages]
        return []

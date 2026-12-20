"""HTTP client for the local PhoneBlock API."""

import asyncio
from typing import Any

import aiohttp


class PhoneBlockError(Exception):
    """Represent a local API error with a stable error code."""

    def __init__(self, code: str) -> None:
        """Store the API error code."""
        self.code = code
        super().__init__(code)


class PhoneBlockClient:
    """Access the local API without following redirects."""

    def __init__(
        self, session: aiohttp.ClientSession, base_url: str, *, is_app: bool
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._base_url = base_url
        self._is_app = is_app

    async def request(
        self, method: str, path: str, data: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Request a JSON object and translate transport and API errors."""
        try:
            async with asyncio.timeout(10):
                async with self._session.request(
                    method,
                    self._base_url + path,
                    data=data,
                    allow_redirects=False,
                ) as response:
                    if response.status == 401:
                        raise PhoneBlockError("access_protection")
                    if response.status == 403:
                        raise PhoneBlockError(
                            "app_too_old" if self._is_app else "device_forbidden"
                        )
                    try:
                        payload = await response.json(content_type=None)
                    except (ValueError, aiohttp.ContentTypeError):
                        raise PhoneBlockError("invalid_response") from None
                    if not isinstance(payload, dict):
                        raise PhoneBlockError("invalid_response")
                    if response.status >= 300 or payload.get("ok") is False:
                        code = payload.get("code")
                        raise PhoneBlockError(
                            code if isinstance(code, str) else "unknown"
                        )
                    return payload
        except (aiohttp.ClientError, TimeoutError) as err:
            raise PhoneBlockError("cannot_connect") from err

    async def status(self) -> dict[str, Any]:
        """Fetch status for connectivity and action availability."""
        return await self.request("GET", "/api/status")

    async def calls(self, limit: int) -> dict[str, Any]:
        """Fetch the newest calls and the total count."""
        return await self.request("GET", f"/api/calls?limit={limit}")

    async def phonebooks(self) -> dict[str, Any]:
        """Fetch the available Fritz!Box phonebooks on demand."""
        return await self.request("GET", "/api/phonebooks")

    async def add_contact(
        self,
        number: str,
        name: str,
        type: str,
        vip: bool,
        phonebook_id: str | None = None,
        phonebook_name: str | None = None,
    ) -> None:
        """Add a contact to the selected Fritz!Box phonebook."""
        data = {
            "number": number,
            "name": name,
            "type": type,
            "vip": "1" if vip else "0",
        }
        if phonebook_id is not None and phonebook_name is not None:
            data.update(phonebook_id=phonebook_id, phonebook_name=phonebook_name)
        await self.request("POST", "/api/phonebook/add", data)

    async def rate(self, number: str, *, spam: bool) -> None:
        """Submit a spam rating or a personal whitelist entry."""
        data = {"number": number}
        if spam:
            data["rating"] = "B_MISSED"
        await self.request("POST", "/api/rate" if spam else "/api/whitelist", data)

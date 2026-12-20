"""Shared contact operations."""

from homeassistant.config_entries import ConfigEntry

from .api import PhoneBlockError


async def add_contact(
    entry: ConfigEntry,
    number: str,
    name: str,
    number_type: str,
    vip: bool,
    phonebook_id: str | None = None,
    phonebook_name: str | None = None,
    *,
    lookup_name: bool = False,
) -> None:
    """Add a contact and refresh the status and calls."""
    coordinator = entry.runtime_data
    if phonebook_id is not None and lookup_name:
        result = await coordinator.client.phonebooks()
        books = result.get("phonebooks")
        if not isinstance(books, list):
            raise PhoneBlockError("invalid_response")
        book = next(
            (
                item
                for item in books
                if isinstance(item, dict) and str(item.get("id")) == phonebook_id
            ),
            None,
        )
        if book is None:
            raise PhoneBlockError("invalid")
        if book.get("writable") is not True:
            raise PhoneBlockError("not_writable")
        phonebook_name = book.get("name")
        if not isinstance(phonebook_name, str):
            raise PhoneBlockError("invalid_response")
    await coordinator.client.add_contact(
        number, name, number_type, vip, phonebook_id, phonebook_name
    )
    coordinator.invalidate_status()
    coordinator.force_full_fetch()
    await coordinator.async_refresh()

from typing import Annotated

from fastapi import APIRouter, Depends
from langgraph.store.base import BaseStore

from agrivibe.dependencies import get_store

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get("/{user_id}")
async def read_memory(user_id: str, store: Annotated[BaseStore, Depends(get_store)]) -> dict:
    """What AgriVibe remembers about one farmer: their field, crop, variety and sowing date."""
    saved = await store.aget(("farmers", user_id), "farm")
    return {"user_id": user_id, "facts": saved.value if saved else {}}


@router.delete("/{user_id}", status_code=204)
async def forget_farmer(user_id: str, store: Annotated[BaseStore, Depends(get_store)]) -> None:
    """Forget everything saved about one farmer. Other farmers are untouched."""
    for item in await store.asearch(("farmers", user_id), limit=100):
        await store.adelete(item.namespace, item.key)

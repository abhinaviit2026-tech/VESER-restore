"""VESPER API key management (JWT-authenticated dashboard plane)."""
from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import CurrentUserDep, get_key_service
from app.db.models.api_key import ApiKey
from app.schemas.keys import (
    CreatedKeyResponse,
    CreateKeyRequest,
    KeyResponse,
)
from app.services.key_service import IssuedKey, KeyService

router = APIRouter(prefix="/v1/keys", tags=["api-keys"])


def _to_response(key: ApiKey) -> KeyResponse:
    return KeyResponse(
        id=str(key.id), name=key.name, masked=key.masked, last4=key.last4,
        created_at=key.created_at, expires_at=key.expires_at,
        revoked_at=key.revoked_at, last_used_at=key.last_used_at,
    )


def _to_created(issued: IssuedKey) -> CreatedKeyResponse:
    base = _to_response(issued.record)
    return CreatedKeyResponse(**base.model_dump(), api_key=issued.plaintext)


@router.post("", response_model=CreatedKeyResponse, status_code=status.HTTP_201_CREATED)
async def create_key(
    body: CreateKeyRequest,
    user: CurrentUserDep,
    keys: Annotated[KeyService, Depends(get_key_service)],
) -> CreatedKeyResponse:
    issued = await keys.create(user.id, name=body.name,
                               expires_in_days=body.expires_in_days)
    return _to_created(issued)


@router.get("", response_model=list[KeyResponse])
async def list_keys(
    user: CurrentUserDep,
    keys: Annotated[KeyService, Depends(get_key_service)],
) -> list[KeyResponse]:
    return [_to_response(k) for k in await keys.list(user.id)]


@router.post("/{key_id}/rotate", response_model=CreatedKeyResponse)
async def rotate_key(
    key_id: uuid.UUID,
    user: CurrentUserDep,
    keys: Annotated[KeyService, Depends(get_key_service)],
) -> CreatedKeyResponse:
    issued = await keys.rotate(user.id, key_id)
    return _to_created(issued)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT,
               response_class=Response)
async def delete_key(
    key_id: uuid.UUID,
    user: CurrentUserDep,
    keys: Annotated[KeyService, Depends(get_key_service)],
) -> Response:
    await keys.revoke(user.id, key_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

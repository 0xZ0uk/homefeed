from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Path, Response, status
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from homefeed_core import curation, ratings
from homefeed_core.db import get_session_factory
from homefeed_core.gateway import (
    Gateway,
    GatewayError,
    UnavailableError,
    UnsupportedUrlError,
    create_gateway,
)
from homefeed_core.grades import Grade


def operation_id(route: APIRoute) -> str:
    """Use the handler name as the OpenAPI operation id, so the generated client reads well."""
    return route.name


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    get_session_factory()  # create and migrate the database before serving
    yield


app = FastAPI(title="Homefeed API", generate_unique_id_function=operation_id, lifespan=lifespan)


def get_session() -> Iterator[Session]:
    """A session whose transaction commits when the handler returns, or rolls back on error."""
    with get_session_factory().begin() as session:
        yield session


@lru_cache
def get_gateway() -> Gateway:
    """The process-wide Gateway (shared so its rate limiting applies across requests).

    Tests override this dependency with a `FakeGateway`.
    """
    return create_gateway()


SessionDep = Annotated[Session, Depends(get_session)]
GatewayDep = Annotated[Gateway, Depends(get_gateway)]
VideoId = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{11}$", description="YouTube video id")]
ChannelId = Annotated[
    str, Path(pattern=r"^UC[A-Za-z0-9_-]{22}$", description="YouTube channel id (UC...)")
]


class Health(BaseModel):
    status: Literal["ok"]


@app.get("/health")
def health() -> Health:
    return Health(status="ok")


class RatingInput(BaseModel):
    grade: Grade


@app.put("/ratings/{video_id}", tags=["ratings"])
def rate_video(video_id: VideoId, body: RatingInput, session: SessionDep) -> ratings.Rating:
    """Create or update the rating for a video."""
    return ratings.set_rating(session, video_id, body.grade)


@app.delete(
    "/ratings/{video_id}",
    tags=["ratings"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "The video has no rating"}},
)
def delete_rating(video_id: VideoId, session: SessionDep) -> Response:
    """Remove the rating for a video."""
    if not ratings.delete_rating(session, video_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Rating not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class SubscribeInput(BaseModel):
    url: str = Field(
        min_length=1,
        max_length=2000,
        description="A channel URL in any form (/@handle, /channel/UC..., /c/..., /user/...) "
        "or a bare @handle",
    )


class ChannelPrefsInput(BaseModel):
    """Preferences to change; omitted fields keep their current value."""

    prior: curation.Prior | None = None
    pinned: bool | None = None
    muted: bool | None = None


class ErrorDetail(BaseModel):
    detail: str


CHANNEL_NOT_FOUND: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail, "description": "The channel is not subscribed"}
}


@app.get("/channels", tags=["channels"])
def list_channels(session: SessionDep) -> list[curation.SubscribedChannel]:
    """All subscribed channels with their preferences, pinned first, then by title."""
    return curation.list_channels(session)


@app.post(
    "/channels",
    tags=["channels"],
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": curation.SubscribedChannel, "description": "Already subscribed"},
        404: {"model": ErrorDetail, "description": "The channel doesn't exist"},
        502: {"model": ErrorDetail, "description": "YouTube could not be reached"},
    },
)
def subscribe_channel(
    body: SubscribeInput, session: SessionDep, gateway: GatewayDep, response: Response
) -> curation.SubscribedChannel:
    """Subscribe to a channel by URL.

    Subscribing again returns 200 and keeps the channel's preferences. A URL that isn't a
    YouTube channel link (or a video/playlist link) is a 422 with a string `detail`.
    """
    try:
        channel, created = curation.subscribe(session, gateway, body.url)
    except (curation.NotAChannelUrlError, UnsupportedUrlError) as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    except UnavailableError as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(error)) from error
    except GatewayError as error:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(error)) from error
    if not created:
        response.status_code = status.HTTP_200_OK
    return channel


@app.patch("/channels/{channel_id}", tags=["channels"], responses=CHANNEL_NOT_FOUND)
def update_channel(
    channel_id: ChannelId, body: ChannelPrefsInput, session: SessionDep
) -> curation.SubscribedChannel:
    """Change a subscribed channel's prior, pin or mute."""
    channel = curation.update_channel(
        session, channel_id, prior=body.prior, pinned=body.pinned, muted=body.muted
    )
    if channel is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not subscribed")
    return channel


@app.delete(
    "/channels/{channel_id}",
    tags=["channels"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=CHANNEL_NOT_FOUND,
)
def unsubscribe_channel(channel_id: ChannelId, session: SessionDep) -> Response:
    """Unsubscribe from a channel, dropping its preferences."""
    if not curation.unsubscribe(session, channel_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not subscribed")
    return Response(status_code=status.HTTP_204_NO_CONTENT)

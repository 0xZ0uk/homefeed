"""Scoring feed candidates (PLAN.md section 7). Pure: no I/O, everything is passed in.

`rank` drops candidates that fail a hard filter, scores the rest and returns them best
first. Each score comes with a breakdown whose parts sum to it:

    final = alpha * model + channel + sum(topics)

Until a model exists `alpha` and `model` are 0. The channel score is a Bayesian average
of the channel's rating values shrunk toward its curation prior with weight `k = 5`.

Topic boosts: each topic adds `weight * max(0, cos_sim(video, topic) - 0.3) / 0.7` (see
`topic_boost`), with the topic's effective (decayed) weight. `breakdown.topics` maps a
topic's name to its boost, holding only the topics with a nonzero boost; videos without
an embedding (not enriched yet) get no topic boosts.

Unknown metadata passes the hard filters. Subscription candidates come from RSS, which
has no duration or live status, so most candidates have neither until they are enriched;
filtering them out would empty the feed. Shorts are still caught through `is_short`
(RSS marks them by their /shorts/ link) and, once known, a duration under 60 seconds.

Keyword mutes are matched against the title and description (see `KeywordMutes`).
"""

import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from homefeed_core.curation import DEFAULT_PRIOR, PRIOR_VALUES, Prior, TopicVector
from homefeed_core.embeddings import Embedding, cosine_similarity

# Weight of the prior in the channel score, in "ratings' worth" (PLAN.md section 7).
CHANNEL_PRIOR_WEIGHT = 5
# Videos shorter than this are treated as Shorts.
SHORT_MAX_SECONDS = 60
# Number of explicit ratings at which a model's score gets half the weight.
ALPHA_HALF_RATINGS = 50
# Topic similarity below this gives no boost; the boost grows linearly from here to 1.
TOPIC_SIMILARITY_FLOOR = 0.3
# live_status values that are not (yet) a regular video.
LIVE_STATUSES = frozenset({"is_live", "is_upcoming"})


class FilterReason(StrEnum):
    SHORT = "short"
    LIVE = "live"
    TOO_SHORT = "too_short"
    TOO_LONG = "too_long"
    MUTED_CHANNEL = "muted_channel"
    MUTED_KEYWORD = "muted_keyword"
    WATCHED = "watched"
    DISMISSED = "dismissed"


@dataclass(frozen=True)
class RankCandidate:
    """A candidate video with the metadata the ranker needs. `None` means unknown."""

    video_id: str
    channel_id: str
    source: str
    source_detail: str | None = None
    title: str = ""
    description: str | None = None
    duration_seconds: int | None = None
    live_status: str | None = None
    is_short: bool = False
    published_at: str | None = None  # ISO 8601 UTC
    first_seen_at: str | None = None  # ISO 8601 UTC


@dataclass(frozen=True)
class ChannelCuration:
    prior: Prior = DEFAULT_PRIOR
    pinned: bool = False
    muted: bool = False


# Curation by channel id. Channels without an entry get the defaults (neutral prior).
Curation = Mapping[str, ChannelCuration]


@dataclass(frozen=True)
class DurationBounds:
    """Inclusive duration limits in seconds; `None` leaves that side open."""

    min_seconds: int | None = None
    max_seconds: int | None = None


NO_BOUNDS = DurationBounds()


class KeywordMutes:
    """Muted keywords, matched in a video's title and description ignoring case.

    A keyword matches as a whole word or phrase: "art" mutes "Pixel art" but not "Start
    here", and spaces in a phrase match any whitespace (titles wrap, descriptions break
    lines). Built once per ranking, since it compiles the keywords into one pattern.
    """

    def __init__(self, keywords: Iterable[str] = ()) -> None:
        alternatives = sorted(
            {r"\s+".join(map(re.escape, words)) for k in keywords if (words := k.split())}
        )
        self._pattern = (
            re.compile(rf"(?<!\w)(?:{'|'.join(alternatives)})(?!\w)", re.IGNORECASE)
            if alternatives
            else None
        )

    def matches(self, *texts: str | None) -> bool:
        if self._pattern is None:
            return False
        return any(text and self._pattern.search(text) for text in texts)


NO_KEYWORD_MUTES = KeywordMutes()


@dataclass(frozen=True)
class History:
    """What the user has already done with videos, for the watched/dismissed filters."""

    watched: Collection[str] = frozenset()
    dismissed: Collection[str] = frozenset()
    # Explicit rating values (-1 to 1) by channel id, for the channel score.
    channel_ratings: Mapping[str, Sequence[float]] = field(default_factory=dict)
    # Total number of explicit ratings, for alpha.
    n_ratings: int = 0


@dataclass(frozen=True)
class ScoreBreakdown:
    model: float = 0.0
    alpha: float = 0.0
    channel: float = 0.0
    topics: Mapping[str, float] = field(default_factory=dict)

    @property
    def final(self) -> float:
        return self.alpha * self.model + self.channel + sum(self.topics.values())

    def to_dict(self) -> dict[str, object]:
        return {
            "model": self.model,
            "alpha": self.alpha,
            "channel": self.channel,
            "topics": dict(self.topics),
            "final": self.final,
        }


@dataclass(frozen=True)
class ScoredCandidate:
    candidate: RankCandidate
    breakdown: ScoreBreakdown
    channel_prior: Prior
    channel_rating_count: int

    @property
    def score(self) -> float:
        return self.breakdown.final


# Scores a candidate in the same [-1, 1] space as rating values (Milestone 3).
Model = Callable[[RankCandidate], float]


def channel_score(prior: Prior, ratings: Sequence[float], k: int = CHANNEL_PRIOR_WEIGHT) -> float:
    """`(sum(ratings) + prior * k) / (n + k)`: the prior until ratings outweigh it."""
    return (sum(ratings) + PRIOR_VALUES[prior] * k) / (len(ratings) + k)


def alpha(n_ratings: int, *, has_model: bool) -> float:
    """The model's weight in the blend: `n / (n + 50)`, or 0 without a model."""
    if not has_model or n_ratings <= 0:
        return 0.0
    return n_ratings / (n_ratings + ALPHA_HALF_RATINGS)


def topic_boost(weight: float, similarity: float) -> float:
    """`weight * max(0, similarity - 0.3) / 0.7`: 0 up to the floor, `weight` at 1."""
    return weight * max(0.0, similarity - TOPIC_SIMILARITY_FLOOR) / (1 - TOPIC_SIMILARITY_FLOOR)


def topic_boosts(embedding: Embedding | None, topics: Iterable[TopicVector]) -> dict[str, float]:
    """Each topic's boost for a video with `embedding`, by topic name; zeros left out."""
    if embedding is None:
        return {}
    boosts: dict[str, float] = {}
    for topic in topics:
        boost = topic_boost(topic.weight, cosine_similarity(embedding, topic.embedding))
        if boost != 0:
            boosts[topic.name] = boost
    return boosts


def filter_reason(
    candidate: RankCandidate,
    *,
    curation: Curation,
    history: History,
    bounds: DurationBounds = NO_BOUNDS,
    keyword_mutes: KeywordMutes = NO_KEYWORD_MUTES,
) -> FilterReason | None:
    """Why the candidate is dropped before scoring, or `None` if it passes."""
    duration = candidate.duration_seconds
    if candidate.is_short or (duration is not None and duration < SHORT_MAX_SECONDS):
        return FilterReason.SHORT
    if candidate.live_status in LIVE_STATUSES:
        return FilterReason.LIVE
    if duration is not None and bounds.min_seconds is not None and duration < bounds.min_seconds:
        return FilterReason.TOO_SHORT
    if duration is not None and bounds.max_seconds is not None and duration > bounds.max_seconds:
        return FilterReason.TOO_LONG
    if curation.get(candidate.channel_id, ChannelCuration()).muted:
        return FilterReason.MUTED_CHANNEL
    if keyword_mutes.matches(candidate.title, candidate.description):
        return FilterReason.MUTED_KEYWORD
    if candidate.video_id in history.watched:
        return FilterReason.WATCHED
    if candidate.video_id in history.dismissed:
        return FilterReason.DISMISSED
    return None


def rank(
    candidates: Iterable[RankCandidate],
    *,
    curation: Curation,
    history: History,
    bounds: DurationBounds = NO_BOUNDS,
    keyword_mutes: KeywordMutes = NO_KEYWORD_MUTES,
    model: Model | None = None,
    topics: Sequence[TopicVector] = (),
    embeddings: Mapping[str, Embedding] | None = None,
) -> list[ScoredCandidate]:
    """Filter and score `candidates`, best first (ties keep the input order).

    `embeddings` holds the candidates' video embeddings by video id, for topic boosts.
    """
    embeddings = embeddings or {}
    blend = alpha(history.n_ratings, has_model=model is not None)
    channel_scores: dict[str, float] = {}
    scored: list[ScoredCandidate] = []
    for candidate in candidates:
        if filter_reason(
            candidate,
            curation=curation,
            history=history,
            bounds=bounds,
            keyword_mutes=keyword_mutes,
        ):
            continue
        channel_id = candidate.channel_id
        prior = curation.get(channel_id, ChannelCuration()).prior
        ratings = history.channel_ratings.get(channel_id, ())
        if channel_id not in channel_scores:
            channel_scores[channel_id] = channel_score(prior, ratings)
        breakdown = ScoreBreakdown(
            model=model(candidate) if model is not None else 0.0,
            alpha=blend,
            channel=channel_scores[channel_id],
            topics=topic_boosts(embeddings.get(candidate.video_id), topics) if topics else {},
        )
        scored.append(ScoredCandidate(candidate, breakdown, prior, len(ratings)))
    scored.sort(key=lambda item: item.score, reverse=True)
    return scored

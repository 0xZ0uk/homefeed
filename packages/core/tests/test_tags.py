from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from homefeed_core.db import open_database
from homefeed_core.tags import (
    ProposedTag,
    Tag,
    VideoTag,
    clean_label,
    find_tag,
    get_tag,
    get_video_tags,
    is_usable,
    resolve_tag,
    set_llm_tags,
    slugify,
)

NOW = datetime(2026, 10, 13, 6, 0, tzinfo=UTC)
VIDEO = "aaaaaaaaaaa"
OTHER = "bbbbbbbbbbb"


@pytest.fixture
def sessions(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    factory = open_database(tmp_path / "homefeed.sqlite")
    with factory.begin() as session:
        session.execute(text("INSERT INTO channels (id, title) VALUES ('UCx', 'Channel')"))
        for video_id in (VIDEO, OTHER):
            session.execute(
                text("INSERT INTO videos (id, channel_id, title) VALUES (:id, 'UCx', :id)"),
                {"id": video_id},
            )
    yield factory
    bind = factory.kw["bind"]
    assert isinstance(bind, Engine)
    bind.dispose()


def aliases(session: Session) -> dict[str, str]:
    """alias -> slug of its tag."""
    rows = session.execute(
        text("SELECT a.alias, t.slug FROM tag_aliases AS a JOIN tags AS t ON t.id = a.tag_id")
    )
    return {alias: slug for alias, slug in rows}


def links(session: Session, video_id: str) -> list[tuple[str, str, float, int | None, bool]]:
    """(slug, source, confidence, prompt_version, removed) of every link, tombstones too."""
    rows = session.execute(
        text(
            """
            SELECT t.slug, vt.source, vt.confidence, vt.prompt_version, vt.removed_at IS NOT NULL
            FROM video_tags AS vt JOIN tags AS t ON t.id = vt.tag_id
            WHERE vt.video_id = :video_id ORDER BY t.slug
            """
        ),
        {"video_id": video_id},
    )
    return [
        (slug, source, conf, version, bool(removed))
        for slug, source, conf, version, removed in rows
    ]


# Normalization


@pytest.mark.parametrize(
    ("spelling", "slug"),
    [
        ("rust", "rust"),
        ("Rust", "rust"),
        ("  Dovetail   Joints ", "dovetail-joints"),
        ("#woodworking", "woodworking"),
        ("F1", "f1"),
        ("Formula 1", "formula-1"),
        ("Pokémon", "pokemon"),
        ("C++", "c-plus-plus"),
        ("C#", "c-sharp"),
        ("rock & roll", "rock-and-roll"),
        ("Node.js", "node-js"),
        ("women's football", "womens-football"),
        ("snake_case", "snake-case"),
        ("ゲーム", "ゲーム"),  # kana voicing marks are kept
        ("!!!", ""),
    ],
)
def test_slugify(spelling: str, slug: str) -> None:
    assert slugify(spelling) == slug


def test_labels_and_usable_spellings() -> None:
    assert clean_label("  #Dovetail\n joints ") == "Dovetail joints"
    assert is_usable("rust")
    assert not is_usable("  ")
    assert not is_usable("?!")
    assert not is_usable("x" * 51)


# Resolution


def test_new_spellings_create_tags(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        tag = resolve_tag(session, " Dovetail joints ", now=NOW)

        assert tag is not None
        assert (tag.slug, tag.label) == ("dovetail-joints", "Dovetail joints")
        assert get_tag(session, "dovetail-joints") == tag
        assert resolve_tag(session, "!!!") is None


def test_the_same_slug_resolves_to_the_same_tag(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        first = resolve_tag(session, "Rust")
        again = resolve_tag(session, "rust")

        assert again == first
        assert session.execute(text("SELECT count(*) FROM tags")).scalar() == 1
        assert aliases(session) == {}


def test_aliases_resolve_to_their_tag(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        rust = resolve_tag(session, "rust")
        assert rust is not None
        session.execute(
            text(
                "INSERT INTO tag_aliases (alias, tag_id, source) VALUES ('rust-lang', :id, 'user')"
            ),
            {"id": rust.id},
        )

        assert resolve_tag(session, "Rust Lang") == rust
        assert find_tag(session, "rust-lang") == rust
        assert session.execute(text("SELECT count(*) FROM tags")).scalar() == 1


def test_spellings_differing_in_hyphens_share_a_tag_and_become_aliases(
    sessions: sessionmaker[Session],
) -> None:
    with sessions.begin() as session:
        woodworking = resolve_tag(session, "woodworking")
        assert find_tag(session, "wood working") == woodworking  # found, nothing written
        assert aliases(session) == {}

        assert resolve_tag(session, "Wood-Working") == woodworking
        assert aliases(session) == {"wood-working": "woodworking"}
        # Later spellings match through the alias as well as the slug.
        nodejs = resolve_tag(session, "node-js")
        assert resolve_tag(session, "nodejs") == nodejs
        assert aliases(session) == {"wood-working": "woodworking", "nodejs": "node-js"}


def test_find_tag_does_not_create(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        assert find_tag(session, "rust") is None
        assert session.execute(text("SELECT count(*) FROM tags")).scalar() == 0


# Video tags


def test_set_llm_tags_links_resolved_tags(sessions: sessionmaker[Session]) -> None:
    proposals = [
        ProposedTag("hand tools", 0.6),
        ProposedTag("Woodworking", 0.9),
        ProposedTag("wood-working", 0.7),  # the same tag: the higher confidence stays
        ProposedTag("???", 0.8),  # unusable
    ]
    with sessions.begin() as session:
        tags = set_llm_tags(session, VIDEO, proposals, prompt_version=2, now=NOW)

        assert [tag.slug for tag in tags] == ["woodworking", "hand-tools"]
        assert links(session, VIDEO) == [
            ("hand-tools", "llm", 0.6, 2, False),
            ("woodworking", "llm", 0.9, 2, False),
        ]
        assert get_video_tags(session, [VIDEO, OTHER]) == {
            VIDEO: [
                VideoTag(tags[0].id, "woodworking", "Woodworking", "llm", 0.9),
                VideoTag(tags[1].id, "hand-tools", "hand tools", "llm", 0.6),
            ]
        }


def test_retagging_replaces_llm_tags(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        set_llm_tags(
            session, VIDEO, [ProposedTag("rust", 0.9), ProposedTag("cargo", 0.5)], prompt_version=2
        )
        set_llm_tags(
            session,
            VIDEO,
            [ProposedTag("rust", 0.8), ProposedTag("embedded", 0.7)],
            prompt_version=3,
        )

        assert links(session, VIDEO) == [
            ("embedded", "llm", 0.7, 3, False),
            ("rust", "llm", 0.8, 3, False),
        ]
        # The tag itself stays in the vocabulary.
        assert get_tag(session, "cargo") is not None

        set_llm_tags(session, VIDEO, [], prompt_version=3)
        assert links(session, VIDEO) == []


def test_retagging_keeps_manual_tags_and_tombstones(sessions: sessionmaker[Session]) -> None:
    with sessions.begin() as session:
        set_llm_tags(
            session, VIDEO, [ProposedTag("rust", 0.9), ProposedTag("cargo", 0.5)], prompt_version=2
        )
        manual = resolve_tag(session, "embedded")
        assert isinstance(manual, Tag)
        session.execute(
            text(
                """
                INSERT INTO video_tags (video_id, tag_id, source, confidence)
                VALUES (:video, :tag, 'manual', 1)
                """
            ),
            {"video": VIDEO, "tag": manual.id},
        )
        cargo = get_tag(session, "cargo")
        assert cargo is not None
        session.execute(
            text(
                "UPDATE video_tags SET removed_at = '2026-10-12T00:00:00.000Z' WHERE tag_id = :id"
            ),
            {"id": cargo.id},
        )

        set_llm_tags(
            session,
            VIDEO,
            [ProposedTag("cargo", 0.9), ProposedTag("embedded", 0.4)],
            prompt_version=3,
        )

        assert links(session, VIDEO) == [
            ("cargo", "llm", 0.5, 2, True),  # still removed, unchanged
            ("embedded", "manual", 1.0, None, False),  # still manual
        ]
        assert [tag.slug for tag in get_video_tags(session, [VIDEO])[VIDEO]] == ["embedded"]

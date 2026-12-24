"""Unit tests for the cross-feature file-claim overlap registry."""

from __future__ import annotations

import pytest

from sky_tower_orchestrator.supervisor import file_claims


@pytest.fixture(autouse=True)
def _reset():
    file_claims._claims.clear()
    yield
    file_claims._claims.clear()


def test_disjoint_claims_coexist():
    assert file_claims.try_claim("A", ["src/api/x.py"]) is None
    assert file_claims.try_claim("B", ["studio/src/y.tsx"]) is None  # disjoint -> ok


def test_same_file_conflicts():
    assert file_claims.try_claim("A", ["src/x.py"]) is None
    assert file_claims.try_claim("B", ["src/x.py"]) == "A"


def test_directory_containment_overlaps():
    assert file_claims.try_claim("A", ["src/api"]) is None
    assert (
        file_claims.try_claim("B", ["src/api/routes.py"]) == "A"
    )  # dir covers the file


def test_undeclared_is_wildcard():
    assert file_claims.try_claim("A", []) is None  # no files -> wildcard
    assert file_claims.try_claim("B", ["anything.py"]) == "A"  # wildcard overlaps all


def test_release_frees_the_claim():
    file_claims.try_claim("A", ["src/x.py"])
    file_claims.release("A")
    assert file_claims.try_claim("B", ["src/x.py"]) is None  # A gone -> B may claim


def test_reclaim_same_scope_refreshes():
    assert file_claims.try_claim("A", ["src/a.py"]) is None
    assert (
        file_claims.try_claim("A", ["src/b.py"]) is None
    )  # same scope -> refresh, no self-conflict
    assert file_claims.active()["A"] == ["src/b.py"]


def test_register_stores_an_overlapping_claim():
    assert file_claims.try_claim("A", ["src/x.py"]) is None
    file_claims.register("B", ["src/x.py"])  # no overlap check
    assert file_claims.active() == {"A": ["src/x.py"], "B": ["src/x.py"]}


def test_try_claim_overlapping_a_registered_claim_is_refused_with_its_key():
    file_claims.register("B", ["src/api"])
    assert file_claims.try_claim("C", ["src/api/routes.py"]) == "B"
    assert "C" not in file_claims.active()


def test_register_refreshes_the_same_key_and_normalises_like_try_claim():
    file_claims.register("B", ["src/a.py"])
    file_claims.register("B", [" src\\b\\ ", ""])
    assert file_claims.active() == {"B": ["src/b"]}
    file_claims.register("D", [])
    assert file_claims.active()["D"] == [file_claims.WILDCARD]


def test_files_that_name_the_root_claim_everything():
    """`/`, `./` and `.` are not a path named "": they claim everything (cleanup 23)."""
    from sky_tower_orchestrator.supervisor import file_claims

    for root in ("/", "./", "."):
        assert file_claims.overlaps([root], ["src/a.py"]), root


@pytest.mark.parametrize("entry", ["././", "./.", ".//"])
def test_a_repeated_dot_prefix_still_names_the_root(entry):
    assert file_claims.claims_everything([entry])
    assert file_claims.overlaps([entry], ["src/a.py"])


def test_a_dot_prefixed_file_overlaps_the_plain_one():
    assert file_claims.overlaps(["././src/a.py"], ["src/a.py"])

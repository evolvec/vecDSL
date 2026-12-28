"""The hybrid-leg cases of T-SEM-1: which targets have them, their programs, and what they expect."""

from __future__ import annotations

import re

from tcklib import execute


def test_every_leg_target_has_one_case_whose_program_holds_the_expected_statements() -> None:
    for target in execute.LEG_TARGETS:
        cases = [case for case in execute.build("T-SEM-1", [target]) if case.case == f"legs@{target}"]
        assert len(cases) == 1
        keys = cases[0].expect["expect"]["keys"]
        labels = set(re.findall(r"^(\w+): ", execute.PROGRAMS[execute.legs_program(target)], re.MULTILINE))
        assert set(keys) <= labels and set(execute.LEG_KEYS) <= set(keys)
    assert not [case for case in execute.build("T-SEM-1", ["chroma"]) if case.case.startswith("legs")]


def test_the_bound_keeps_the_records_whose_similarity_reaches_it() -> None:
    vectors = {1: (1.0, 0.0), 2: (0.8, 0.6), 3: (0.6, 0.8), 4: (0.0, 1.0)}
    nearest = {key for key, (x, y) in vectors.items() if x / (x * x + y * y) ** 0.5 >= 0.7}
    assert sorted(nearest | {4}) == execute.LEG_KEYS["boundedLeg"]

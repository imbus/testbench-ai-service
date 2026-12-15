from testbench_ai_service.jobs.claims import RootClaims

THEME = ("generate_test_ideas", "1", "iTB-TT-4091")


def test_a_free_root_can_be_claimed():
    claims = RootClaims()

    claim = claims.try_claim(THEME)

    assert claim is not None
    assert claims.held() == {THEME}


def test_a_held_root_cannot_be_claimed_again():
    claims = RootClaims()
    claims.try_claim(THEME)

    assert claims.try_claim(THEME) is None


def test_another_root_or_project_or_agent_is_independent():
    claims = RootClaims()
    claims.try_claim(THEME)

    assert claims.try_claim(("generate_test_ideas", "1", "iTB-TT-1")) is not None
    assert claims.try_claim(("generate_test_ideas", "2", "iTB-TT-4091")) is not None
    assert claims.try_claim(("test_case_set_describer", "1", "iTB-TT-4091")) is not None


def test_a_released_root_can_be_claimed_again():
    claims = RootClaims()
    claim = claims.try_claim(THEME)
    assert claim is not None

    claim.release()

    assert claims.held() == set()
    assert claims.try_claim(THEME) is not None


def test_releasing_twice_does_not_free_a_later_claim():
    claims = RootClaims()
    first = claims.try_claim(THEME)
    assert first is not None
    first.release()
    second = claims.try_claim(THEME)

    first.release()

    assert second is not None
    assert claims.held() == {THEME}

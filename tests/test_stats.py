"""stats.py against values computed independently (R / scipy reference values)."""
import math

from pokelab import stats


def test_wilson_known_values():
    lo, hi = stats.wilson(50, 100)
    assert math.isclose(lo, 0.40383, abs_tol=1e-4)
    assert math.isclose(hi, 0.59617, abs_tol=1e-4)
    lo, hi = stats.wilson(0, 10)
    assert lo == 0.0 and math.isclose(hi, 0.27753, abs_tol=1e-4)
    assert stats.wilson(0, 0) == (0.0, 1.0)


def test_inverse_normal():
    assert math.isclose(stats._z(0.975), 1.959964, abs_tol=1e-5)
    assert math.isclose(stats._z(0.8), 0.841621, abs_tol=1e-5)
    assert math.isclose(stats._z(0.01), -2.326348, abs_tol=1e-5)


def test_required_n_matches_readme_claim():
    # README: "a 5-point improvement needs ~1,570 battles per arm"
    assert stats.required_n(0.05) == 1570
    assert stats.required_n(0) == 10 ** 9


def test_two_proportion():
    # z = 0.2 / sqrt(0.25 * 0.02) = 2.8284 -> p = 0.004678
    assert math.isclose(stats.two_proportion_p(60, 100, 40, 100), 0.004678, abs_tol=2e-5)
    assert stats.two_proportion_p(0, 0, 1, 1) == 1.0


def test_benjamini_hochberg():
    assert stats.benjamini_hochberg([0.01, 0.04, 0.03, 0.005]) == [True] * 4
    assert stats.benjamini_hochberg([0.01, 0.02, 0.03, 0.5]) == [True, True, True, False]
    assert stats.benjamini_hochberg([0.2, 0.3]) == [False, False]
    assert stats.benjamini_hochberg([]) == []

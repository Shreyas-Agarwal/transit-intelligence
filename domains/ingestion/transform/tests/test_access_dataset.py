from __future__ import annotations

import polars as pl
import pytest

from ingestion.transform.access_dataset import _network, gini, thin


def test_equal_values_have_gini_zero() -> None:
    g, curve = gini([5.0, 5.0, 5.0, 5.0], [1.0, 1.0, 1.0, 1.0])
    assert g == pytest.approx(0.0)
    assert curve[-1] == (1.0, 1.0)


def test_all_in_one_of_n_has_gini_n_minus_one_over_n() -> None:
    g, _ = gini([0.0, 0.0, 0.0, 9.0], [1.0, 1.0, 1.0, 1.0])
    assert g == pytest.approx(0.75)


def test_weights_act_as_repeated_values() -> None:
    weighted, _ = gini([0.0, 4.0], [3.0, 1.0])
    repeated, _ = gini([0.0, 0.0, 0.0, 4.0], [1.0, 1.0, 1.0, 1.0])
    assert weighted == pytest.approx(repeated)


def test_nothing_to_share_is_zero() -> None:
    assert gini([0.0, 0.0], [1.0, 2.0])[0] == 0.0


def test_thinned_lorenz_curve_has_even_steps_and_stays_below_the_diagonal() -> None:
    _, curve = gini([1.0, 2.0, 3.0, 10.0], [1.0, 1.0, 1.0, 1.0])
    points = thin(curve, 5)
    assert [p[0] for p in points] == [0.0, 0.25, 0.5, 0.75, 1.0]
    assert all(y <= x + 1e-9 for x, y in points)


def test_network_share_leaves_out_the_own_place_and_foreign_places() -> None:
    places = pl.DataFrame({"place_idx": [0, 1, 2], "in_switzerland": [True, True, False]})
    stations = pl.DataFrame(
        {
            "place_idx": [0, 1],
            "canton": ["ZH", "ZH"],
            "typical30": [1, 0],
            "typical60": [1, 1],
            "typical90": [1, 1],
        }
    )
    # two destination places; each origin's own place is not one of its destinations
    national = _network(stations, places)["national"]
    assert isinstance(national, dict)
    assert national["possible_pairs"] == 2
    assert national["share_30"] == pytest.approx(0.5)
    assert national["share_60"] == pytest.approx(1.0)

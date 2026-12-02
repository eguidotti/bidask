"""
Regression test tying `spread(method="EDGE")` (``bidask._edge.EDGE``, built on
the R-parity windowing engine in ``_common.py``) to the pre-existing public
`edge` / `edge_rolling` / `edge_expanding` functions (``bidask/edge*.py``).

These are two independent implementations of the same statistic: `_edge.py`
was written from scratch to match R's `data.table`-based rolling/`na.rm`
semantics for `spread()`, while `edge.py`/`edge_rolling.py`/`edge_expanding.py`
predate this PR and are checked only against the pseudocode fixtures in
`test_edge.py`. Nothing previously asserted that the two codebases agree with
each other, so a bug fixed in one could silently reappear, or never get
introduced, in the other without anyone noticing.

On data with no missing values, `na_rm` is irrelevant (there is nothing to
drop), so `spread(..., method="EDGE")` must match `edge`/`edge_rolling`/
`edge_expanding` exactly (to floating-point tolerance), full sample, rolling
and expanding alike, signed and unsigned.

On data with missing values, the two codebases are allowed to diverge: the
public `edge`/`edge_rolling` always drop missing observations row-by-row
(equivalent to `na_rm=True`), while `spread`'s default is `na_rm=False`
(poisons the whole window). This is documented in the top-level README FAQ
("Do the functions edge and edge_rolling produce the same results?"). The
test below pins down that documented relationship instead of leaving it
unverified: `spread(..., na_rm=True)` should track `edge`/`edge_rolling`
closely (though not necessarily bit-for-bit, per the FAQ), while
`spread(..., na_rm=False)` is expected to diverge (more missing output).
"""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from bidask import edge, edge_expanding, edge_rolling, spread

FIX = Path(__file__).parent / "fixtures" / "inputs"
TOL = 1e-10

# datasets with no missing values and no non-positive prices
CLEAN_DATASETS = ["synth", "msft_minute", "msft_daily"]


def load(name):
    return pd.read_csv(FIX / f"{name}.csv")


# --- full sample: spread(width=None) vs. edge() -----------------------------

@pytest.mark.parametrize("dataset", CLEAN_DATASETS)
@pytest.mark.parametrize("sign", [False, True])
def test_spread_edge_matches_edge_full_sample(dataset, sign):
    df = load(dataset)
    got = spread(df, method="EDGE", sign=sign)["EDGE"].iloc[0]
    want = edge(df.Open, df.High, df.Low, df.Close, sign=sign)
    assert got == pytest.approx(want, rel=TOL, abs=TOL)


# --- rolling: spread(width=w) vs. edge_rolling() ----------------------------

@pytest.mark.parametrize("dataset", CLEAN_DATASETS)
@pytest.mark.parametrize("window", [3, 5, 21])
@pytest.mark.parametrize("sign", [False, True])
def test_spread_edge_matches_edge_rolling(dataset, window, sign):
    df = load(dataset)
    if window - 1 > len(df):
        pytest.skip(f"window {window} exceeds len({dataset}) + 1")
    out = spread(df, width=window, method="EDGE", sign=sign)
    want = edge_rolling(df, window=window, sign=sign)
    np.testing.assert_allclose(
        out["EDGE"].to_numpy(),
        want.loc[out.index].to_numpy(),
        rtol=TOL, atol=TOL,
    )


# --- expanding: spread(width=1..n) vs. edge_expanding() --------------------

@pytest.mark.parametrize("dataset", CLEAN_DATASETS)
@pytest.mark.parametrize("sign", [False, True])
def test_spread_edge_matches_edge_expanding(dataset, sign):
    df = load(dataset)
    out = spread(df, width=range(1, len(df) + 1), method="EDGE", sign=sign)
    want = edge_expanding(df, min_periods=1, sign=sign)
    np.testing.assert_allclose(
        out["EDGE"].to_numpy(),
        want.loc[out.index].to_numpy(),
        rtol=TOL, atol=TOL,
    )


# --- missing values: documented divergence, not silence --------------------

def test_spread_na_rm_true_tracks_edge_rolling_with_missing_values():
    """
    With missing values, `edge_rolling` always drops NaNs row-by-row inside
    the window (there is no na_rm argument), the same semantics as
    `spread(..., na_rm=True)`. The two are not guaranteed bit-identical (see
    the README FAQ), but should be close. `spread(..., na_rm=False)`, which
    poisons any window containing a NaN, must differ materially instead of
    accidentally matching.
    """
    df = load("halted")
    window = 21

    rm_true = spread(df, width=window, method="EDGE", na_rm=True)["EDGE"]
    rm_false = spread(df, width=window, method="EDGE", na_rm=False)["EDGE"]
    rolling = edge_rolling(df, window=window)

    aligned_rolling = rolling.loc[rm_true.index]
    both_defined = rm_true.notna() & aligned_rolling.notna()
    assert both_defined.sum() > 0, "expected some overlapping defined windows"
    np.testing.assert_allclose(
        rm_true[both_defined].to_numpy(),
        aligned_rolling[both_defined].to_numpy(),
        rtol=1e-6, atol=1e-6,
    )

    # na_rm=False must poison strictly more windows than na_rm=True does
    assert rm_false.isna().sum() > rm_true.isna().sum()

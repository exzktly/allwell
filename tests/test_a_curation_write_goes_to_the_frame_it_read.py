"""Hand exclusions are written to the frame they were matched against, never to one read again meanwhile.

The verdicts are assigned by row label, so a second read of the well in another row order would take them on other
cells (``review.data.curation.apply_curation_to_cache``).
"""

from __future__ import annotations

from types import SimpleNamespace

import pandas as pd

from review.core.dataset_state import DatasetState
from review.data.curation import CURATION_COLUMN, apply_curation_to_cache, cell_key_tuples_for_dataframe


def _frame(nuclei):
    return pd.DataFrame({"fov": "1", "timepoint": "0", "nucleus_id": nuclei, "Included": 1})


def _excluded(df) -> set:
    if CURATION_COLUMN not in df.columns:
        return set()
    keys = cell_key_tuples_for_dataframe(df[df[CURATION_COLUMN] == 0])
    return set() if keys is None else set(keys)


def test_a_frame_replaced_between_taking_and_writing_gets_no_other_cell_s_verdict():
    taken, again = _frame([1, 2, 3]), _frame([3, 2, 1])
    key = cell_key_tuples_for_dataframe(taken).iloc[0]
    held = {"A01": taken}
    dataset = DatasetState()
    dataset.well_paths = {"A01": "A01.csv"}
    ctx = SimpleNamespace(
        state=SimpleNamespace(dataset=dataset, repo=SimpleNamespace(rows_or_none=held.get)),
        runtime=SimpleNamespace(review=SimpleNamespace(included_overrides={("A01", *key): 0})))

    def read_again_after_the_first_step(step) -> bool:
        step()
        held["A01"] = again       # the well is evicted and read again, in another row order
        return True

    apply_curation_to_cache(ctx, guarded=read_again_after_the_first_step)

    assert _excluded(taken) == {key}
    assert _excluded(again) == set()
    assert again["Included"].tolist() == [1, 1, 1]

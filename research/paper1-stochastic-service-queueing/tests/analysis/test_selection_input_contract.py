"""Small counterexamples for the pre-FINAL SELECTION evidence boundary."""

import pytest

from analysis.main.evaluate import _partition_selection_cells
from analysis.main.service_model import FinalSplitLeakageError


@pytest.mark.parametrize("split", ["TRAIN", "DEVELOPMENT", "FINAL", "", None])
def test_selection_partition_rejects_explicit_non_selection_split(split):
    with pytest.raises((ValueError, FinalSplitLeakageError), match="SELECTION"):
        _partition_selection_cells([{"run_id": "r1", "split": split}])


@pytest.mark.parametrize("completed", ["false", "true", 1, 0, None])
def test_selection_partition_rejects_non_boolean_completion(completed):
    with pytest.raises(ValueError, match="completed"):
        _partition_selection_cells([
            {"run_id": "r1", "split": "SELECTION", "completed": completed}
        ])


def test_selection_partition_rejects_duplicate_request_identity():
    with pytest.raises(ValueError, match="request_id"):
        _partition_selection_cells([
            {"run_id": "r1", "split": "SELECTION", "request_id": "same", "attempt_index": i}
            for i in range(2)
        ])


def test_selection_partition_rejects_unlabelled_split():
    """A missing split label is never defaulted to SELECTION."""
    with pytest.raises(ValueError, match="SELECTION"):
        _partition_selection_cells([{"run_id": "r1", "request_id": "a", "attempt_index": 0}])

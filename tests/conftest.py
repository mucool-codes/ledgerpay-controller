import pytest

from controller.match import load_evidence


@pytest.fixture()
def ev():
    return load_evidence("dev")

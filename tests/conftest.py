import pytest

from contract_review.playbook import load_playbook


@pytest.fixture
def playbook():
    return load_playbook()

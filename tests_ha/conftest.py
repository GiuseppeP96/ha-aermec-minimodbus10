"""Fixtures for tests that run against a real Home Assistant core."""
import pathlib
import sys

import pytest

# Make the repository root importable so `custom_components` is discovered.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Allow Home Assistant to load the integration under test."""
    yield

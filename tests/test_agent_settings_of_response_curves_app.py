"""Every setting of Response Curves, given in a request, does what the app's own control does (``tests/_agent_settings_cases.py``)."""

from __future__ import annotations

import pytest

from tests._agent_settings_cases import every_setting_does_what_its_control_does, plate  # noqa: F401 - plate is a fixture

KIND = "Response Curves"


# Every control of the plot is moved and drawn: minutes, where the runner gives a test 90 s.
@pytest.mark.timeout(1200)
def test_a_setting_does_what_the_apps_control_does(plate):  # noqa: F811 - the fixture
    every_setting_does_what_its_control_does(plate, KIND)

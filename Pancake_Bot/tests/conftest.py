import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pancakebot.config import MachineConfig  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    """Tests never read or write the real data/ folder (calibrations, learned params)."""
    import pancakebot.design.compose
    import pancakebot.learning.training
    import pancakebot.runner

    monkeypatch.setattr(pancakebot.design.compose, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(pancakebot.learning.training, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(pancakebot.runner, "DATA_DIR", tmp_path)


@pytest.fixture
def cfg():
    return MachineConfig()


@pytest.fixture
def grbl_cfg():
    c = MachineConfig()
    c.gcode.dialect, c.gcode.extruder_axis, c.gcode.home_cmd = "grbl", "Z", "$H"   # grbl-Mega-5X on the Arduino Mega
    c.layer_dwell_s = {"dark": 1.0, "medium": 0.5, "light": 0.0}
    return c

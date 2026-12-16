from pathlib import Path

from app.models.config_models import AppConfig, app_config_from_dict, load_app_config, save_app_config


def test_app_config_keeps_defaults_for_missing_keys():
    config = app_config_from_dict({"o6": {"side": "left"}, "ui": {"show_effort": False}})

    assert config.o6.side == "left"
    assert config.o6.interface_name == "PCAN_USBBUS1"
    assert config.o6.default_torque == 50
    assert config.ui.show_effort is False
    assert config.safety.max_step_per_frame == 0.04


def test_save_and_load_app_config(tmp_path: Path):
    path = tmp_path / "config.json"
    config = AppConfig()
    config.ui.show_temperature = True
    save_app_config(path, config)

    loaded = load_app_config(path)

    assert loaded.ui.show_temperature is True


def test_load_app_config_falls_back_to_defaults_on_corrupt_file(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text("{not valid json", encoding="utf-8")

    assert load_app_config(path) == AppConfig()

    path.write_text("[]", encoding="utf-8")
    assert load_app_config(path) == AppConfig()

from app.services.o6_service import O6Service


class FakeAngle:
    def __init__(self):
        self.commands = []
        self.current = None

    def set_angles(self, angles):
        self.commands.append(list(angles))

    def get_current_angles(self):
        return self.current


class FakeMotionManager:
    def __init__(self):
        self.commands = []

    def set_torques(self, values):
        self.commands.append(list(values))

    def set_accelerations(self, values):
        self.commands.append(list(values))

    def set_speeds(self, values):
        self.commands.append(list(values))


class FakeO6:
    def __init__(self, *args, **kwargs):
        self.angle = FakeAngle()
        self.torque = FakeMotionManager()
        self.acceleration = FakeMotionManager()
        self.speed = FakeMotionManager()
        self.stop_polling_calls = 0
        self.close_calls = 0
        self.events: list[str] = []

    def stop_polling(self):
        self.stop_polling_calls += 1
        self.events.append("stop_polling")

    def close(self):
        self.close_calls += 1
        self.events.append("close")


def test_connect_stops_auto_polling(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service()
    assert service.connect() is True
    assert created[0].stop_polling_calls == 1


def test_disconnect_stops_polling_before_close(monkeypatch):
    monkeypatch.setattr("app.services.o6_service.O6", lambda *args, **kwargs: FakeO6())

    service = O6Service()
    service.connect()
    hand = service._hand
    service.disconnect()

    assert hand.stop_polling_calls >= 2
    assert hand.close_calls == 1
    assert hand.events == ["stop_polling", "stop_polling", "close"]
    assert service.is_connected is False


def test_set_angles_failure_stops_polling_before_close(monkeypatch):
    class BrokenAngle(FakeAngle):
        def set_angles(self, angles):
            raise RuntimeError("send failed")

    class BrokenO6(FakeO6):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.angle = BrokenAngle()

    monkeypatch.setattr("app.services.o6_service.O6", lambda *args, **kwargs: BrokenO6())

    service = O6Service()
    assert service.connect() is True
    hand = service._hand
    assert service.set_angles([1, 2, 3, 4, 5, 6]) is False

    assert hand.stop_polling_calls >= 2
    assert hand.close_calls == 1
    assert hand.events == ["stop_polling", "stop_polling", "close"]
    assert service.is_connected is False


def test_set_angles_speed_protection_interpolates(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service(max_sdk_step_per_command=10.0, command_interval_s=0.0)
    assert service.connect() is True
    assert service.set_angles([100, 100, 100, 100, 100, 100]) is True
    assert service.set_angles([70, 100, 100, 100, 100, 100]) is True

    assert len(created[0].angle.commands) == 4
    assert created[0].angle.commands[0] == [100, 100, 100, 100, 100, 100]
    assert created[0].angle.commands[-1] == [70, 100, 100, 100, 100, 100]
    for previous, current in zip(created[0].angle.commands, created[0].angle.commands[1:]):
        assert max(abs(a - b) for a, b in zip(previous, current)) <= 10.0 + 1e-9


def test_execute_preset_uses_speed_protected_interpolation(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        hand.angle.current = [100.0] * 6
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service(max_sdk_step_per_command=10.0, command_interval_s=0.0)
    assert service.connect() is True
    assert service.execute_preset("open_hand") is True
    assert service.execute_preset("close_hand") is True

    commands = created[0].angle.commands
    assert commands[0] == [100.0] * 6
    assert commands[-1] == [12.0, 42.0, 12.0, 12.0, 12.0, 12.0]
    assert len(commands) == 10  # ceil(88 / 10) + 1 初始确认帧
    for previous, current in zip(commands, commands[1:]):
        assert max(abs(a - b) for a, b in zip(previous, current)) <= 10.0 + 1e-9


def test_connect_failure_stops_polling_and_closes_hand(monkeypatch):
    created = []

    class FailingDefaultsO6(FakeO6):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            created.append(self)

            def boom(values):
                raise RuntimeError("speed write failed")

            self.speed.set_speeds = boom

    monkeypatch.setattr("app.services.o6_service.O6", lambda *args, **kwargs: FailingDefaultsO6())

    service = O6Service()
    assert service.connect() is False

    hand = created[0]
    assert hand.events == ["stop_polling", "stop_polling", "close"]
    assert hand.close_calls == 1
    assert service.is_connected is False
    assert service._hand is None
    assert "speed write failed" in (service.connection_error or "")


def test_set_angles_rejects_nonfinite_or_out_of_range_targets(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service()
    assert service.connect() is True
    assert service.set_angles([float("nan"), 50, 50, 50, 50, 50]) is False
    assert created[0].angle.commands == []
    assert created[0].events == ["stop_polling", "stop_polling", "close"]
    assert service.is_connected is False

    assert service.connect() is True
    assert service.set_angles([101, 50, 50, 50, 50, 50]) is False
    assert created[1].angle.commands == []
    assert service.is_connected is False
    assert service.set_angles([50] * 6) is False


def test_connect_applies_motion_defaults(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service(default_speed=80, default_acceleration=60, default_torque=50)
    assert service.connect() is True

    hand = created[0]
    assert hand.torque.commands == [[50.0] * 6]
    assert hand.acceleration.commands == [[60.0] * 6]
    assert hand.speed.commands == [[80.0] * 6]

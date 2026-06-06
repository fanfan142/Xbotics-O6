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

    def stop_polling(self):
        self.stop_polling_calls += 1

    def close(self):
        self.close_calls += 1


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
    assert created[0].angle.commands[-1] == [70, 100, 100, 100, 100, 100]


def test_execute_preset_sends_single_legacy_command(monkeypatch):
    created = []

    def fake_o6(*args, **kwargs):
        hand = FakeO6()
        created.append(hand)
        return hand

    monkeypatch.setattr("app.services.o6_service.O6", fake_o6)

    service = O6Service(max_sdk_step_per_command=1.0, command_interval_s=0.0)
    assert service.connect() is True
    assert service.execute_preset("open_hand") is True
    assert service.execute_preset("close_hand") is True

    assert created[0].angle.commands == [
        [100, 100, 100, 100, 100, 100],
        [12, 42, 12, 12, 12, 12],
    ]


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

from app.services.macro_service import MacroService, MacroStep


def test_macro_queue_order_and_repeat():
    macro = MacroService()
    macro.add_step(MacroStep("open_hand", "preset", "张开", repeat=2))
    macro.add_step(MacroStep("dataset_a", "trajectory", "动作A", repeat=1))

    calls = []

    def preset(step):
        calls.append(("preset", step.action_id))
        return True, "ok"

    def trajectory(step):
        calls.append(("trajectory", step.action_id))
        return True, "ok"

    ok, message = macro.execute(preset, trajectory)

    assert ok
    assert message == "宏执行完成"
    assert calls == [("preset", "open_hand"), ("preset", "open_hand"), ("trajectory", "dataset_a")]

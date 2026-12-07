import json
from types import SimpleNamespace

from pancakebot.llm import intent


def test_offline_professor_example():
    s = intent.interpret_offline("I want a birthday cake for Bob")
    assert s.text_lines == ["HAPPY", "BIRTHDAY", "BOB"] and s.icons[0].name == "cake"


def test_offline_misc():
    assert intent.interpret_offline("heart-shaped pancake for my valentine Sarah").pancake_shape == "heart"
    assert intent.interpret_offline("write 'GO TEAM' on a big one").diameter_mm == 160     # the biggest allowed
    assert intent.interpret_offline("a big one", d_range=(80, 140)).diameter_mm == 140
    assert intent.interpret_offline("my logo please", has_image=True).image_id == "__uploaded__"
    assert intent.interpret_offline("Congratulations on graduating, Priya!").text_lines == ["CONGRATS", "PRIYA"]


def test_no_key_means_offline_without_touching_claude(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)

    def boom():
        raise AssertionError("the Claude client must not be created without a key")

    monkeypatch.setattr(intent, "_client", boom)
    spec, src = intent.interpret("I want a birthday cake for Bob")
    assert src == "offline" and spec.text_lines == ["HAPPY", "BIRTHDAY", "BOB"]
    assert not intent.llm_configured()


def test_claude_path_parses_structured_output(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    payload = {"category": "mixed", "title": "Bob's birthday", "text_lines": ["HAPPY", "BIRTHDAY,", "BOB"],
               "icons": [{"name": "cake", "position": "top", "size": "small", "filled": True}],
               "use_uploaded_image": False, "pancake_shape": "circle", "diameter_mm": 150,
               "explanation": "Happy birthday, Bob - with a little cake on top."}
    seen = {}

    class FakeMessages:
        def create(self, **kw):
            seen.update(kw)
            return SimpleNamespace(stop_reason="end_turn",
                                   content=[SimpleNamespace(type="text", text=json.dumps(payload))])

    monkeypatch.setattr(intent, "_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages())))
    spec, src = intent.interpret("I want a birthday cake for Bob", d_range=(80, 160))
    assert src == "claude" and spec.text_lines[2] == "BOB" and spec.icons[0].name == "cake"
    assert seen["model"] == "claude-opus-5-5"
    assert "Allowed pancake sizes: 80-160 mm." in seen["messages"][0]["content"] and "200" not in seen["system"]
    assert seen["output_config"]["format"]["schema"]["additionalProperties"] is False


def test_falls_back_offline_on_refusal(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")

    class FakeMessages:
        def create(self, **kw):
            return SimpleNamespace(stop_reason="refusal", content=[])

    monkeypatch.setattr(intent, "_client", lambda: SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages())))
    spec, src = intent.interpret("a cat")
    assert src == "offline" and spec.icons[0].name == "cat"

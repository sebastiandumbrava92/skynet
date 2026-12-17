"""Domain codecs must preserve both typed fields and forward-compatible extras."""

from skynet.domain import Message, ToolEvent
from skynet.domain.codec import known_field_names, record_to_dict, split_known


def test_split_known_copies_extras_and_keeps_known_values():
    known, extra = split_known(
        {"role": "user", "content": "hello", "future": {"nested": [1]}},
        {"role", "content"},
    )

    assert known == {"role": "user", "content": "hello"}
    assert extra == {"future": {"nested": [1]}}
    extra["future"]["nested"].append(2)
    assert extra == {"future": {"nested": [1, 2]}}


def test_known_field_names_excludes_codec_bookkeeping():
    names = known_field_names(Message)

    assert "role" in names
    assert "content" in names
    assert "extra" not in names
    assert "_present" not in names


def test_record_to_dict_emits_only_fields_present_in_the_source():
    message = Message.from_dict({"role": "user", "content": "hello"})

    assert message.to_dict() == {"role": "user", "content": "hello"}


def test_message_round_trip_preserves_unknown_keys_and_tool_events():
    source = {
        "role": "assistant",
        "content": "checking",
        "future_key": {"kept": True},
        "tool_events": [{"id": "t1", "name": "read_file", "state": "completed"}],
    }

    message = Message.from_dict(source)
    restored = message.to_dict()

    assert message.extra == {"future_key": {"kept": True}}
    assert restored["future_key"] == {"kept": True}
    assert restored["tool_events"] == source["tool_events"]


def test_message_serializes_typed_tool_events_back_to_dicts():
    message = Message.from_dict({
        "role": "assistant",
        "tool_events": [ToolEvent(id="t1", name="read_file").to_dict()],
    })

    out = message.to_dict()

    assert out["tool_events"][0]["id"] == "t1"
    assert out["tool_events"][0]["name"] == "read_file"


def test_record_to_dict_accepts_a_custom_converter():
    from dataclasses import dataclass, field

    @dataclass
    class Item:
        value: int = 0
        extra: dict = field(default_factory=dict, init=False)
        _present: set | None = None

    @dataclass
    class Holder:
        values: list = field(default_factory=list)
        extra: dict = field(default_factory=dict, init=False)
        _present: set | None = None

    holder = Holder(values=[Item(1), Item(2)])
    holder._present = {"values"}
    out = record_to_dict(holder, {"values": lambda item: item.value})

    assert out == {"values": [1, 2]}

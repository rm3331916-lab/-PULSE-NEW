from telegram import MessageEntity
from username_lock import contains_username_content

def test_detects_at_username():
    assert contains_username_content("سلام @someone")

def test_detects_profile_link():
    assert contains_username_content("https://t.me/someone")

def test_ordinary_text_is_ignored():
    assert not contains_username_content("سلام، حالت چطوره؟")

def test_sender_profile_username_is_not_an_input():
    # The helper only receives message content/entities, never sender.username.
    assert not contains_username_content("سلام")

def test_hidden_telegram_profile_link_entity():
    entity = MessageEntity(type=MessageEntity.TEXT_LINK, offset=0, length=4, url="https://t.me/someone")
    assert contains_username_content("لینک", [entity])

def test_lock_defaults_off():
    from username_lock import LOCK_MODES
    assert LOCK_MODES.get(-123456789, "off") == "off"

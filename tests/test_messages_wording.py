"""Message wording: plurals and sentence case in what households read."""
from fg.platform.messages import receipt, reminder


def test_receipt_counts_trips_in_words():
    assert "limit once last evening" in receipt(0.0, 0.0, "en", trips=1)
    assert "limit 2 times last evening" in receipt(0.0, 0.0, "en", trips=2)
    assert "(s)" not in receipt(0.0, 0.0, "en", trips=3)
    assert "2 बार" in receipt(0.0, 0.0, "hi", trips=2)


def test_reminder_words_start_a_sentence():
    text = reminder(1, "19:00", "21:00", "en")
    after = text.split("21:00. ", 1)[1]
    assert after[0].isupper()

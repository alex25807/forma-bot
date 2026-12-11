import unittest

from app.handlers.challenge import _step_kb
from app.handlers.start import WELCOME_TEXT
from app.keyboards import kb_story_catalog, kb_story_frame, kb_story_teaser, kb_start
from app.texts import MORNING_PROMPT, MORNING_REPLY
from app.stories import (
    DISCLAIMER,
    STORY_IDS,
    STORIES,
    format_frame,
    frame_count,
    get_story,
)


class StoryDataTests(unittest.TestCase):
    def test_four_named_stories_with_four_frames(self):
        self.assertEqual(STORY_IDS, ("olga", "dmitry", "marina", "sergey"))
        self.assertEqual(len(STORIES), 4)
        for story in STORIES:
            self.assertEqual(frame_count(story), 4, story["id"])
            self.assertTrue(story["title"])
            self.assertTrue(story["button"])

    def test_unknown_id(self):
        self.assertIsNone(get_story("nope"))
        self.assertEqual(get_story("marina")["id"], "marina")

    def test_frame_includes_disclaimer_and_progress(self):
        story = get_story("olga")
        text = format_frame(story, 0)
        self.assertIn("1/4", text)
        self.assertIn("не заменяет врача", text)
        self.assertIn(DISCLAIMER[:20], text)
        last = format_frame(story, 3)
        self.assertIn("4/4", last)
        self.assertIn("челлендж", last.lower())

    def test_frame_index_is_clamped(self):
        story = get_story("dmitry")
        self.assertEqual(format_frame(story, -1), format_frame(story, 0))
        self.assertEqual(format_frame(story, 99), format_frame(story, 3))

    def test_no_treatment_claims(self):
        banned = ("вылеч", "снимет давление", "избавит от гипертон")
        blob = " ".join(
            frame for story in STORIES for frame in story["frames"]
        ).lower()
        for needle in banned:
            self.assertNotIn(needle, blob)


class StoryKeyboardTests(unittest.TestCase):
    def test_teaser_offers_stories_or_calc(self):
        payloads = [
            btn.callback_data
            for row in kb_story_teaser().inline_keyboard
            for btn in row
        ]
        self.assertIn("story:list", payloads)
        self.assertIn("main:calc", payloads)

    def test_catalog_opens_each_story_at_frame_zero(self):
        payloads = [
            btn.callback_data
            for row in kb_story_catalog().inline_keyboard
            for btn in row
        ]
        for story_id in STORY_IDS:
            self.assertIn(f"story:{story_id}:0", payloads)

    def test_carousel_reaches_challenge_cta(self):
        for story in STORIES:
            sid = story["id"]
            total = frame_count(story)
            for index in range(total):
                kb = kb_story_frame(sid, index, total)
                payloads = [
                    btn.callback_data for row in kb.inline_keyboard for btn in row
                ]
                if index < total - 1:
                    self.assertIn(f"story:{sid}:{index + 1}", payloads)
                    self.assertNotIn("main:challenge", payloads)
                else:
                    self.assertIn("main:challenge", payloads)

    def test_challenge_day1_links_olga_story(self):
        kb = _step_kb("d1_morning", 1)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("story:olga:0", payloads)
        self.assertIn("ch:d1:go", payloads)

    def test_last_frame_offers_challenge(self):
        kb = kb_story_frame("olga", 3, 4)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("main:challenge", payloads)
        self.assertIn("story:list", payloads)

    def test_middle_frame_has_next_and_back(self):
        kb = kb_story_frame("olga", 1, 4)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("story:olga:0", payloads)
        self.assertIn("story:olga:2", payloads)
        self.assertNotIn("main:challenge", payloads)

    def test_main_menu_shows_stories_in_newbie_mode(self):
        kb = kb_start(newbie_mode=True)
        payloads = [btn.callback_data for row in kb.inline_keyboard for btn in row]
        self.assertIn("main:stories", payloads)
        self.assertIn("main:challenge", payloads)

    def test_welcome_and_morning_are_benefit_copy(self):
        low = WELCOME_TEXT.lower()
        self.assertIn("энерг", low)
        self.assertIn("как это работает", low)
        self.assertNotIn("безлимитные меню", low)
        self.assertIn("энерг", MORNING_PROMPT.lower())
        self.assertNotIn("режим", MORNING_PROMPT.lower())
        self.assertIn("вечера", MORNING_REPLY["calm"].lower())
        self.assertNotIn("ориентир — стабильность", MORNING_REPLY["calm"].lower())


if __name__ == "__main__":
    unittest.main()

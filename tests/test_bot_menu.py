import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from aiogram.types import MenuButtonCommands

from app.commands import USER_BOT_COMMANDS, setup_bot_menu
from app.handlers import calc as calc_handlers
from app.handlers import start as start_handlers
from app.middleware import ALLOWED_COMMANDS
from app.states import CalcForm

ROOT = Path(__file__).resolve().parent.parent


ADMIN_COMMANDS = (
    "stats",
    "growth",
    "reactivate_d1",
    "addvip",
    "viplist",
    "removevip",
    "reviews",
)


class UserBotCommandsTests(unittest.TestCase):
    def test_registers_working_user_commands(self):
        names = [cmd.command for cmd in USER_BOT_COMMANDS]
        self.assertEqual(
            names,
            ["start", "calc", "help", "myid", "deletedata"],
        )

    def test_hides_admin_commands(self):
        names = {cmd.command for cmd in USER_BOT_COMMANDS}
        for forbidden in ADMIN_COMMANDS:
            self.assertNotIn(forbidden, names)

    def test_descriptions_are_concise_russian(self):
        for cmd in USER_BOT_COMMANDS:
            self.assertTrue(cmd.description, cmd.command)
            self.assertLessEqual(len(cmd.description), 32)
            self.assertTrue(
                any("а" <= ch.lower() <= "я" or ch.lower() == "ё" for ch in cmd.description),
                cmd.description,
            )

    def test_start_and_deletedata_bypass_consent(self):
        self.assertIn("/start", ALLOWED_COMMANDS)
        self.assertIn("/deletedata", ALLOWED_COMMANDS)
        self.assertIn("/myid", ALLOWED_COMMANDS)

    def test_calc_and_help_require_consent(self):
        self.assertNotIn("/calc", ALLOWED_COMMANDS)
        self.assertNotIn("/help", ALLOWED_COMMANDS)

    def test_startup_calls_menu_setup(self):
        src = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
        self.assertIn("from app.commands import setup_bot_menu", src)
        self.assertIn("await setup_bot_menu(bot)", src)


class SetupBotMenuTests(unittest.IsolatedAsyncioTestCase):
    async def test_sets_commands_and_menu_button(self):
        bot = AsyncMock()
        await setup_bot_menu(bot)

        bot.set_my_commands.assert_awaited_once_with(USER_BOT_COMMANDS)
        bot.set_chat_menu_button.assert_awaited_once()
        kwargs = bot.set_chat_menu_button.await_args.kwargs
        menu_button = kwargs["menu_button"]
        self.assertIsInstance(menu_button, MenuButtonCommands)
        self.assertEqual(menu_button.type, "commands")

    async def test_telegram_error_logs_warning_and_does_not_raise(self):
        bot = AsyncMock()
        bot.set_my_commands.side_effect = RuntimeError("telegram down")
        with self.assertLogs("app.commands", level="WARNING") as captured:
            await setup_bot_menu(bot)
        self.assertTrue(
            any("Не удалось настроить меню команд" in line for line in captured.output)
        )
        bot.set_chat_menu_button.assert_not_awaited()


class HelpCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_help_sends_how_it_works(self):
        message = MagicMock()
        message.from_user.id = 42
        message.answer = AsyncMock()
        fake_kb = object()

        with (
            patch.object(start_handlers, "log_growth_event", new=AsyncMock()) as log_event,
            patch.object(start_handlers, "_kb", new=AsyncMock(return_value=fake_kb)),
        ):
            await start_handlers.help_command(message)

        log_event.assert_awaited_once_with(42, "info_open")
        message.answer.assert_awaited_once()
        args, kwargs = message.answer.await_args
        self.assertEqual(args[0], start_handlers.HOW_IT_WORKS_TEXT)
        self.assertEqual(kwargs["parse_mode"], "HTML")
        self.assertIs(kwargs["reply_markup"], fake_kb)


class CalcCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_calc_starts_questionnaire(self):
        message = MagicMock()
        message.answer = AsyncMock()
        state = AsyncMock()

        await calc_handlers.calc_command(message, state)

        state.set_state.assert_awaited_once_with(CalcForm.gender)
        message.answer.assert_awaited_once()
        args, kwargs = message.answer.await_args
        self.assertEqual(args[0], calc_handlers.CALC_START_TEXT)
        self.assertEqual(kwargs["parse_mode"], "HTML")
        payloads = [
            btn.callback_data
            for row in kwargs["reply_markup"].inline_keyboard
            for btn in row
        ]
        self.assertIn("gender:male", payloads)
        self.assertIn("gender:female", payloads)


if __name__ == "__main__":
    unittest.main()

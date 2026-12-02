import unittest

from telegram import User

from pulse.games.panel import player_label, player_list


class GamePanelTests(unittest.TestCase):
    def test_player_label_links_profile_and_shows_username(self):
        user = User(id=42, first_name="Nova", is_bot=False, username="nova_user")
        label = player_label(user)
        self.assertIn('tg://user?id=42', label)
        self.assertIn("Nova", label)
        self.assertIn("@nova_user", label)

    def test_player_label_works_without_username(self):
        user = User(id=7, first_name="Player", is_bot=False)
        label = player_label(user)
        self.assertIn('tg://user?id=7', label)
        self.assertNotIn("@", label)

    def test_player_list_numbers_members(self):
        users = [
            User(id=1, first_name="One", is_bot=False, username="one"),
            User(id=2, first_name="Two", is_bot=False),
        ]
        result = player_list(users)
        self.assertIn("1.", result)
        self.assertIn("2.", result)
        self.assertIn("@one", result)


if __name__ == "__main__":
    unittest.main()

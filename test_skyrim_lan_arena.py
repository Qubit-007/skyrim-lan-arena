import unittest
from unittest.mock import patch

import skyrim_lan_arena as arena


class GameModeTests(unittest.TestCase):
    def make_game(self, player_count):
        engine = arena.GameEngine()
        for index in range(player_count):
            ok, _ = engine.register_player("p{}".format(index), "Player{}".format(index))
            self.assertTrue(ok)
        return engine

    def start_game(self, player_count=2, mode="ffa"):
        engine = self.make_game(player_count)
        ok, message = engine.start_game(mode)
        self.assertTrue(ok, message)
        return engine

    def test_free_for_all_requires_two_players_and_has_no_monsters(self):
        engine = self.make_game(1)
        self.assertFalse(engine.start_game("ffa")[0])

        engine = self.start_game(player_count=3)
        self.assertEqual(engine.state["game_mode"], "ffa")
        self.assertEqual(len(engine.state["combatants"]), 3)
        self.assertTrue(all(c["is_player"] for c in engine.state["combatants"]))

    def test_free_for_all_attack_targets_player_and_block_halves_damage(self):
        engine = self.start_game()
        actor = engine.current_actor()
        target = next(c for c in engine.state["combatants"] if c["id"] != actor["id"])
        target["blocking"] = True
        initial_hp = target["hp"]
        initial_stamina = actor["stamina"]

        with patch.object(arena.random, "randint", return_value=20):
            ok, _ = engine.perform_action(actor["id"], "attack", target_id=target["id"])

        self.assertTrue(ok)
        self.assertEqual(actor["stamina"], initial_stamina - 20)
        self.assertEqual(target["hp"], initial_hp - 10)
        self.assertEqual(engine.state["phase"], "combat")

    def test_block_restores_resources_and_halves_spell_damage(self):
        engine = self.start_game()
        actor = engine.current_actor()
        actor["stamina"] = 5
        actor["magicka"] = 2
        engine._apply_action(actor, "block")
        self.assertEqual(actor["stamina"], 35)
        self.assertEqual(actor["magicka"], 22)

        target = next(c for c in engine.state["combatants"] if c["id"] != actor["id"])
        target["blocking"] = True
        with patch.object(arena.random, "randint", return_value=24):
            ok, _ = engine._apply_action(actor, "spell", "flame", target["id"])
        self.assertTrue(ok)
        self.assertEqual(target["hp"], target["max_hp"] - 12)

    def test_heavy_attack_costs_40_and_ffa_heal_is_self_only(self):
        engine = self.start_game()
        actor = engine.current_actor()
        actor["stamina"] = 39
        self.assertFalse(engine._apply_action(actor, "heavy")[0])

        actor["stamina"] = 40
        target = next(c for c in engine.state["combatants"] if c["id"] != actor["id"])
        with patch.object(arena.random, "randint", return_value=30):
            self.assertTrue(engine._apply_action(actor, "heavy", target_id=target["id"])[0])
        self.assertEqual(actor["stamina"], 0)

        actor["magicka"] = 70
        actor["hp"] = 40
        target["hp"] = 40
        with patch.object(arena.random, "randint", return_value=25):
            self.assertTrue(engine._apply_action(actor, "spell", "heal", target["id"])[0])
        self.assertEqual(actor["hp"], 65)
        self.assertEqual(target["hp"], 40)

    def test_coop_still_starts_with_monsters(self):
        engine = self.start_game(player_count=1, mode="pve")
        self.assertEqual(engine.state["game_mode"], "pve")
        self.assertTrue(any(not c["is_player"] for c in engine.state["combatants"]))


if __name__ == "__main__":
    unittest.main()

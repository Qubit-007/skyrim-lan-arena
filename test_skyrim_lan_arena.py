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

    def test_selected_class_sets_combat_stats(self):
        engine = arena.GameEngine()
        ok, message = engine.register_player("mage", "Mage", "Arcanist")
        self.assertTrue(ok, message)
        combatant = engine.state["combatants"][0]
        self.assertEqual(combatant["class"], "Arcanist")
        self.assertEqual(combatant["max_hp"], 90)
        self.assertEqual(combatant["max_magicka"], 100)

    def test_class_skills_apply_their_costs_and_effects(self):
        cases = (
            ("Warden", "Shield Slam", "stamina", 30, 30),
            ("Arcanist", "Frost Lance", "magicka", 24, 30),
            ("Duelist", "Poison Strike", "stamina", 24, 30),
        )
        for class_name, skill, resource, cost, damage in cases:
            with self.subTest(class_name=class_name):
                engine = self.make_game(2)
                engine.player_slots["p0"]["class"] = class_name
                engine._rebuild_lobby_combatants()
                ok, message = engine.start_game("ffa")
                self.assertTrue(ok, message)

                actor = next(
                    c for c in engine.state["combatants"] if c["id"] == "p0"
                )
                target = next(
                    c for c in engine.state["combatants"] if c["id"] != "p0"
                )
                engine.state["turn_index"] = engine.state["combatants"].index(actor)
                target["blocking"] = class_name == "Warden"
                initial_hp = target["hp"]
                initial_resource = actor[resource]

                with patch.object(arena.random, "randint", return_value=damage):
                    ok, message = engine.perform_action(
                        actor["id"], "skill", target_id=target["id"],
                        skill_name=skill,
                    )

                self.assertTrue(ok, message)
                regen = 6 if resource == "magicka" and engine.state["round"] > 1 else 0
                self.assertEqual(actor[resource], initial_resource - cost + regen)
                expected_damage = damage + 6 if class_name == "Duelist" else damage
                self.assertEqual(target["hp"], initial_hp - expected_damage)
                if class_name == "Warden":
                    self.assertFalse(target["blocking"])

    def test_ranger_volley_hits_every_living_opponent(self):
        engine = self.make_game(3)
        engine.player_slots["p0"]["class"] = "Ranger"
        engine._rebuild_lobby_combatants()
        ok, message = engine.start_game("ffa")
        self.assertTrue(ok, message)
        actor = next(c for c in engine.state["combatants"] if c["id"] == "p0")
        targets = [c for c in engine.state["combatants"] if c["id"] != "p0"]
        engine.state["turn_index"] = engine.state["combatants"].index(actor)
        initial_hp = [c["hp"] for c in targets]

        with patch.object(arena.random, "randint", return_value=15):
            ok, message = engine.perform_action(
                actor["id"], "skill", skill_name="Volley",
                target_id=targets[0]["id"],
            )

        self.assertTrue(ok, message)
        self.assertEqual([c["hp"] for c in targets], [hp - 15 for hp in initial_hp])
        self.assertEqual(actor["stamina"], 80 - 28)

    def test_attacks_reject_an_explicit_ally_target(self):
        engine = self.start_game()
        actor = engine.current_actor()
        initial_stamina = actor["stamina"]

        ok, message = engine._apply_action(
            actor, "attack", target_id=actor["id"]
        )

        self.assertFalse(ok)
        self.assertIn("valid opponent", message)
        self.assertEqual(actor["stamina"], initial_stamina)


if __name__ == "__main__":
    unittest.main()

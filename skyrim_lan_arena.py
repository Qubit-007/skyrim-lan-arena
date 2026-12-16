import json
import random
import socket
import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext

DEFAULT_PORT = 50555
MAX_PLAYERS = 4
TICK_SECONDS = 1.0

CLASSES = {
    "Warden": {
        "hp": 125,
        "stamina": 80,
        "magicka": 45,
        "skill": "Shield Slam",
    },
    "Ranger": {
        "hp": 100,
        "stamina": 80,
        "magicka": 55,
        "skill": "Volley",
    },
    "Arcanist": {
        "hp": 90,
        "stamina": 55,
        "magicka": 100,
        "skill": "Frost Lance",
    },
    "Duelist": {
        "hp": 105,
        "stamina": 90,
        "magicka": 50,
        "skill": "Poison Strike",
    },
}


def new_combatant(cid, name, is_player=True, class_name="Warden"):
    class_info = CLASSES.get(class_name, CLASSES["Warden"])
    max_hp = class_info["hp"] if is_player else 100
    max_stamina = class_info["stamina"] if is_player else 60
    max_magicka = class_info["magicka"] if is_player else 70
    return {
        "id": cid,
        "name": name,
        "is_player": is_player,
        "class": class_name if is_player else "Monster",
        "hp": max_hp,
        "max_hp": max_hp,
        "stamina": max_stamina,
        "max_stamina": max_stamina,
        "magicka": max_magicka,
        "max_magicka": max_magicka,
        "blocking": False,
        "alive": True,
    }


def create_initial_state():
    return {
        "round": 1,
        "turn_index": 0,
        "phase": "lobby",  # "lobby", "combat", "gameover"
        "game_mode": "pve",
        "winner": None,
        "combatants": [],
        "log": ["Welcome to the Dungeon LAN Arena! Host can start once 1-4 players join."],
    }


class GameEngine:
    """Authoritative turn-based combat engine running on the host."""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = create_initial_state()
        self.player_slots = {}  # client_id -> player name and class

    def add_log(self, text):
        self.state["log"].append(text)
        if len(self.state["log"]) > 120:
            self.state["log"] = self.state["log"][-120:]

    def register_player(self, client_id, name, class_name="Warden"):
        with self.lock:
            if self.state["phase"] != "lobby":
                return False, "Game already in progress."
            if len(self.player_slots) >= MAX_PLAYERS:
                return False, "Server is full (max 4 players)."
            if class_name not in CLASSES:
                return False, "Unknown class."
            clean_name = (name or "Adventurer").strip()[:18]
            if not clean_name:
                clean_name = "Adventurer"
            self.player_slots[client_id] = {"name": clean_name, "class": class_name}
            self._rebuild_lobby_combatants()
            self.add_log("{} joined the party ({}/{}).".format(
                clean_name, len(self.player_slots), MAX_PLAYERS
            ))
            return True, "Joined."

    def remove_player(self, client_id):
        with self.lock:
            if client_id not in self.player_slots:
                return
            player = self.player_slots.pop(client_id)
            if self.state["phase"] == "lobby":
                self._rebuild_lobby_combatants()
                self.add_log("{} left the lobby.".format(player["name"]))
            else:
                for c in self.state["combatants"]:
                    if c["id"] == client_id and c["alive"]:
                        c["alive"] = False
                        c["hp"] = 0
                        self.add_log("{} vanished into the dungeon mists!".format(
                            player["name"]
                        ))
                self._advance_or_check_end()

    def _rebuild_lobby_combatants(self):
        items = []
        for idx, (cid, player) in enumerate(self.player_slots.items(), start=1):
            items.append(new_combatant(
                cid, "{} (P{})".format(player["name"], idx), is_player=True,
                class_name=player["class"],
            ))
        self.state["combatants"] = items

    def start_game(self, mode="pve"):
        with self.lock:
            if not self.player_slots:
                return False, "At least 1 player must join first."
            if mode not in ("pve", "ffa"):
                return False, "Unknown game mode."
            if mode == "ffa" and len(self.player_slots) < 2:
                return False, "Free-for-All needs at least 2 players."

            combatants = []
            for idx, (cid, player) in enumerate(self.player_slots.items(), start=1):
                combatants.append(new_combatant(
                    cid, "{} (P{})".format(player["name"], idx), is_player=True,
                    class_name=player["class"],
                ))

            if mode == "pve":
                num_players = len(combatants)
                num_enemies = max(2, min(4, num_players + 1))
                enemy_names = ["Draugr Thrall", "Cave Troll", "Cultist Acolyte", "Stone Gargoyle"]
                for i in range(num_enemies):
                    ename = enemy_names[i % len(enemy_names)]
                    if i >= len(enemy_names):
                        ename = "{} {}".format(ename, i + 1)
                    enemy = new_combatant("enemy_{}".format(i + 1), ename, is_player=False)
                    enemy["hp"] = 85 + (num_players - 1) * 15
                    enemy["max_hp"] = enemy["hp"]
                    enemy["stamina"] = 50
                    enemy["max_stamina"] = 50
                    enemy["magicka"] = 50
                    enemy["max_magicka"] = 50
                    combatants.append(enemy)

            random.shuffle(combatants)
            self.state = {
                "round": 1,
                "turn_index": 0,
                "phase": "combat",
                "game_mode": mode,
                "winner": None,
                "combatants": combatants,
                "log": [
                    "=== Round 1 Begins! {} ===".format(
                        "Free-for-All! Last player standing wins." if mode == "ffa"
                        else "Defeat the dungeon monsters!"
                    )
                ],
            }
            if mode == "pve":
                self._run_enemy_turns_if_needed()
            return True, "Combat started."

    def current_actor(self):
        combatants = self.state["combatants"]
        if not combatants or self.state["phase"] != "combat":
            return None
        idx = self.state["turn_index"] % len(combatants)
        return combatants[idx]

    def perform_action(self, actor_id, action_type, spell_name=None, target_id=None,
                       skill_name=None):
        with self.lock:
            if self.state["phase"] != "combat":
                return False, "Combat is not active."
            actor = self.current_actor()
            if not actor or not actor["alive"]:
                return False, "No active turn."
            if actor["id"] != actor_id:
                return False, "It is not your turn."

            ok, msg = self._apply_action(
                actor, action_type, spell_name, target_id, skill_name
            )
            if not ok:
                return False, msg

            self._advance_or_check_end()
            if self.state["phase"] == "combat" and self.state["game_mode"] == "pve":
                self._run_enemy_turns_if_needed()
            return True, msg

    def _find_combatant(self, cid):
        for c in self.state["combatants"]:
            if c["id"] == cid:
                return c
        return None

    def _pick_default_target(self, actor, want_ally=False):
        alive = [c for c in self.state["combatants"] if c["alive"]]
        if want_ally:
            allies = [
                c for c in alive
                if c["is_player"] == actor["is_player"]
                and (self.state["game_mode"] != "ffa" or c["id"] == actor["id"])
            ]
            return allies[0] if allies else actor
        if self.state["game_mode"] == "ffa":
            enemies = [c for c in alive if c["is_player"] and c["id"] != actor["id"]]
        else:
            enemies = [c for c in alive if c["is_player"] != actor["is_player"]]
        return random.choice(enemies) if enemies else None

    def _is_valid_opponent(self, actor, target):
        if not target or not target["alive"] or target["id"] == actor["id"]:
            return False
        if self.state["game_mode"] == "ffa":
            return actor["is_player"] and target["is_player"]
        return target["is_player"] != actor["is_player"]

    def _apply_damage(self, attacker, defender, raw_damage, label):
        if defender["blocking"]:
            reduced = max(1, int(round(raw_damage * 0.50)))
            defender["hp"] = max(0, defender["hp"] - reduced)
            self.add_log(
                "{} uses {} on {} — BLOCKED! {} takes {} damage (halved).".format(
                    attacker["name"], label, defender["name"], defender["name"], reduced
                )
            )
        else:
            defender["hp"] = max(0, defender["hp"] - raw_damage)
            self.add_log(
                "{} uses {} on {} for {} damage!".format(
                    attacker["name"], label, defender["name"], raw_damage
                )
            )

        if defender["hp"] <= 0 and defender["alive"]:
            defender["alive"] = False
            defender["blocking"] = False
            self.add_log("*** {} has fallen! ***".format(defender["name"]))

    def _apply_action(self, actor, action_type, spell_name=None, target_id=None,
                      skill_name=None):
        # Starting an active move lowers a raised block unless choosing Block/Pass
        if action_type not in ("block", "pass"):
            actor["blocking"] = False

        if action_type == "pass":
            gain = 22
            actor["stamina"] = min(actor["max_stamina"], actor["stamina"] + gain)
            self.add_log(
                "{} passes the attack and catches their breath (+{} Stamina).".format(
                    actor["name"], gain
                )
            )
            return True, "Passed turn."

        if action_type == "block":
            stamina_gain = 30
            magicka_gain = 20
            actor["blocking"] = True
            actor["stamina"] = min(actor["max_stamina"], actor["stamina"] + stamina_gain)
            actor["magicka"] = min(actor["max_magicka"], actor["magicka"] + magicka_gain)
            self.add_log(
                "{} raises a guard (+{} Stamina, +{} Magicka; incoming damage is halved).".format(
                    actor["name"], stamina_gain, magicka_gain
                )
            )
            return True, "Blocking."

        if action_type == "attack":
            stam_cost = 20
            if actor["stamina"] < stam_cost:
                return False, "Not enough Stamina for Attack (need {}). Block or Pass to recover.".format(stam_cost)
            target = self._find_combatant(target_id) if target_id else None
            if target_id and not self._is_valid_opponent(actor, target):
                return False, "Selected target is no longer a valid opponent."
            if not self._is_valid_opponent(actor, target):
                target = self._pick_default_target(actor, want_ally=False)
            if not target:
                return False, "No valid target."
            actor["stamina"] -= stam_cost
            dmg = random.randint(14, 22)
            self._apply_damage(actor, target, dmg, "Attack")
            return True, "Attacked."

        if action_type == "heavy":
            stam_cost = 40
            if actor["stamina"] < stam_cost:
                return False, "Not enough Stamina for Heavy Attack (need {}). Block or Pass to recover.".format(stam_cost)
            target = self._find_combatant(target_id) if target_id else None
            if target_id and not self._is_valid_opponent(actor, target):
                return False, "Selected target is no longer a valid opponent."
            if not self._is_valid_opponent(actor, target):
                target = self._pick_default_target(actor, want_ally=False)
            if not target:
                return False, "No valid target."
            actor["stamina"] -= stam_cost
            dmg = random.randint(26, 38)
            self._apply_damage(actor, target, dmg, "Heavy Attack")
            return True, "Heavy attacked."

        if action_type == "spell":
            sp = spell_name or "flame"
            if sp == "flame":
                mana_cost = 18
                if actor["magicka"] < mana_cost:
                    return False, "Not enough Magicka for Flame Bolt (need {}).".format(mana_cost)
                target = self._find_combatant(target_id) if target_id else None
                if target_id and not self._is_valid_opponent(actor, target):
                    return False, "Selected target is no longer a valid opponent."
                if not self._is_valid_opponent(actor, target):
                    target = self._pick_default_target(actor, want_ally=False)
                if not target:
                    return False, "No valid target."
                actor["magicka"] -= mana_cost
                dmg = random.randint(20, 30)
                self._apply_damage(actor, target, dmg, "Flame Bolt")
                return True, "Cast Flame Bolt."

            if sp == "heal":
                mana_cost = 20
                if actor["magicka"] < mana_cost:
                    return False, "Not enough Magicka for Ward Heal (need {}).".format(mana_cost)
                target = self._find_combatant(target_id) if target_id else None
                valid_heal_target = (
                    target and target["alive"]
                    and target["is_player"] == actor["is_player"]
                    and (self.state["game_mode"] != "ffa" or target["id"] == actor["id"])
                )
                if not valid_heal_target:
                    target = actor
                actor["magicka"] -= mana_cost
                heal_amt = random.randint(22, 32)
                target["hp"] = min(target["max_hp"], target["hp"] + heal_amt)
                self.add_log(
                    "{} casts Ward Heal on {} (+{} HP).".format(
                        actor["name"], target["name"], heal_amt
                    )
                )
                return True, "Cast Ward Heal."

            if sp == "surge":
                mana_cost = 10
                if actor["magicka"] < mana_cost:
                    return False, "Not enough Magicka for Arcane Surge (need {}).".format(mana_cost)
                actor["magicka"] = min(actor["max_magicka"], actor["magicka"] - mana_cost + 28)
                self.add_log(
                    "{} channels Arcane Surge and restores Magicka to {}.".format(
                        actor["name"], actor["magicka"]
                    )
                )
                return True, "Cast Arcane Surge."

            return False, "Unknown spell."

        if action_type == "skill":
            class_name = actor.get("class", "Warden")
            skill = CLASSES.get(class_name, CLASSES["Warden"])["skill"]
            if skill_name != skill:
                return False, "Unknown class skill."

            target = self._find_combatant(target_id) if target_id else None
            if target_id and not self._is_valid_opponent(actor, target):
                return False, "Selected target is no longer a valid opponent."
            if not self._is_valid_opponent(actor, target):
                target = self._pick_default_target(actor, want_ally=False)
            if not target:
                return False, "No valid target."

            if class_name == "Warden":
                cost = 30
                if actor["stamina"] < cost:
                    return False, "Not enough Stamina for Shield Slam (need 30)."
                actor["stamina"] -= cost
                target["blocking"] = False
                self._apply_damage(actor, target, random.randint(28, 36), skill)
            elif class_name == "Ranger":
                cost = 28
                if actor["stamina"] < cost:
                    return False, "Not enough Stamina for Volley (need 28)."
                actor["stamina"] -= cost
                opponents = [
                    c for c in self.state["combatants"]
                    if self._is_valid_opponent(actor, c)
                ]
                for opponent in opponents:
                    self._apply_damage(actor, opponent, random.randint(14, 20), skill)
            elif class_name == "Arcanist":
                cost = 24
                if actor["magicka"] < cost:
                    return False, "Not enough Magicka for Frost Lance (need 24)."
                actor["magicka"] -= cost
                self._apply_damage(actor, target, random.randint(28, 38), skill)
            else:
                cost = 24
                if actor["stamina"] < cost:
                    return False, "Not enough Stamina for Poison Strike (need 24)."
                actor["stamina"] -= cost
                self._apply_damage(actor, target, random.randint(18, 25) + 6, skill)
            return True, "Used {}.".format(skill)

        return False, "Unknown action."

    def _advance_or_check_end(self):
        players_alive = any(c["alive"] and c["is_player"] for c in self.state["combatants"])
        enemies_alive = any(c["alive"] and not c["is_player"] for c in self.state["combatants"])

        if self.state["game_mode"] == "ffa":
            living_players = [c for c in self.state["combatants"] if c["alive"] and c["is_player"]]
            if len(living_players) <= 1:
                self.state["phase"] = "gameover"
                self.state["winner"] = (
                    "{} wins!".format(living_players[0]["name"]) if living_players
                    else "No winner."
                )
                self.add_log("=== {} ===".format(self.state["winner"]))
                return
        else:
            if not enemies_alive:
                self.state["phase"] = "gameover"
                self.state["winner"] = "Party Victory!"
                self.add_log("=== VICTORY! All dungeon monsters have been defeated! ===")
                return

            if not players_alive:
                self.state["phase"] = "gameover"
                self.state["winner"] = "Dungeon Monsters Win!"
                self.add_log("=== DEFEAT! The entire party has fallen. ===")
                return

        total = len(self.state["combatants"])
        for _ in range(total):
            self.state["turn_index"] = (self.state["turn_index"] + 1) % total
            if self.state["turn_index"] == 0:
                self.state["round"] += 1
                # Slight passive magicka trickle each round; stamina still requires Block or Pass
                for c in self.state["combatants"]:
                    if c["alive"]:
                        c["magicka"] = min(c["max_magicka"], c["magicka"] + 6)
                self.add_log("--- Round {} ---".format(self.state["round"]))
            if self.state["combatants"][self.state["turn_index"]]["alive"]:
                break

    def _run_enemy_turns_if_needed(self):
        guard = 0
        while self.state["phase"] == "combat" and guard < 20:
            guard += 1
            actor = self.current_actor()
            if not actor or not actor["alive"] or actor["is_player"]:
                break

            actor["blocking"] = False
            if actor["stamina"] < 20:
                choice = random.choice(["pass", "block"])
                self._apply_action(actor, choice)
            elif actor["stamina"] >= 40 and random.random() < 0.35:
                self._apply_action(actor, "heavy")
            elif actor["magicka"] >= 18 and random.random() < 0.25:
                self._apply_action(actor, "spell", spell_name="flame")
            else:
                self._apply_action(actor, "attack")

            self._advance_or_check_end()

    def snapshot(self):
        with self.lock:
            actor = self.current_actor()
            return {
                "round": self.state["round"],
                "phase": self.state["phase"],
                "game_mode": self.state["game_mode"],
                "winner": self.state["winner"],
                "current_turn_id": actor["id"] if actor else None,
                "combatants": list(self.state["combatants"]),
                "log": list(self.state["log"]),
            }


def send_json(conn, obj):
    raw = (json.dumps(obj) + "\n").encode("utf-8")
    conn.sendall(raw)


class LanHostServer:
    def __init__(self, host_ip, port, engine, on_status):
        self.host_ip = host_ip
        self.port = port
        self.engine = engine
        self.on_status = on_status
        self.running = False
        self.server_sock = None
        self.clients = {}  # client_id -> socket
        self.clients_lock = threading.Lock()
        self.next_id = 1

    def start(self):
        self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.server_sock.bind((self.host_ip, self.port))
        self.server_sock.listen(MAX_PLAYERS + 2)
        self.server_sock.settimeout(0.5)
        self.running = True

        threading.Thread(target=self._accept_loop, daemon=True).start()
        threading.Thread(target=self._broadcast_loop, daemon=True).start()
        self.on_status("Hosting on {}:{}".format(self.host_ip, self.port))

    def stop(self):
        self.running = False
        with self.clients_lock:
            for c in list(self.clients.values()):
                try:
                    c.close()
                except Exception:
                    pass
            self.clients.clear()
        if self.server_sock:
            try:
                self.server_sock.close()
            except Exception:
                pass

    def _accept_loop(self):
        while self.running:
            try:
                conn, addr = self.server_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            with self.clients_lock:
                cid = "p_{}".format(self.next_id)
                self.next_id += 1
                self.clients[cid] = conn

            threading.Thread(target=self._client_loop, args=(cid, conn), daemon=True).start()

    def _client_loop(self, cid, conn):
        buf = ""
        try:
            send_json(conn, {"type": "welcome", "client_id": cid})
            while self.running:
                data = conn.recv(4096)
                if not data:
                    break
                buf += data.decode("utf-8", errors="replace")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    mtype = msg.get("type")
                    if mtype == "join":
                        ok, reason = self.engine.register_player(
                            cid, msg.get("name", ""), msg.get("class", "Warden")
                        )
                        send_json(conn, {"type": "join_result", "ok": ok, "message": reason})
                        self.broadcast_now()
                    elif mtype == "action":
                        ok, reason = self.engine.perform_action(
                            cid,
                            msg.get("action"),
                            spell_name=msg.get("spell"),
                            target_id=msg.get("target_id"),
                            skill_name=msg.get("skill"),
                        )
                        send_json(conn, {"type": "action_result", "ok": ok, "message": reason})
                        self.broadcast_now()
        except Exception:
            pass
        finally:
            with self.clients_lock:
                self.clients.pop(cid, None)
            try:
                conn.close()
            except Exception:
                pass
            self.engine.remove_player(cid)
            self.broadcast_now()

    def broadcast_now(self):
        snap = self.engine.snapshot()
        payload = {"type": "state", "state": snap}
        with self.clients_lock:
            dead = []
            for cid, conn in self.clients.items():
                try:
                    send_json(conn, payload)
                except Exception:
                    dead.append(cid)
            for cid in dead:
                self.clients.pop(cid, None)

    def _broadcast_loop(self):
        while self.running:
            time.sleep(TICK_SECONDS)
            self.broadcast_now()


class LanClient:
    def __init__(self, on_message, on_disconnect):
        self.on_message = on_message
        self.on_disconnect = on_disconnect
        self.sock = None
        self.running = False

    def connect(self, ip, port, name, class_name="Warden"):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.settimeout(5.0)
        self.sock.connect((ip, int(port)))
        self.sock.settimeout(None)
        self.running = True
        threading.Thread(
            target=self._recv_loop, args=(name, class_name), daemon=True
        ).start()

    def send(self, obj):
        if self.sock and self.running:
            send_json(self.sock, obj)

    def close(self):
        self.running = False
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass

    def _recv_loop(self, name, class_name):
        buf = ""
        sent_join = False
        try:
            while self.running:
                data = self.sock.recv(4096)
                if not data:
                    break
                buf += data.decode("utf-8", errors="replace")
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    if not line.strip():
                        continue
                    msg = json.loads(line)
                    if msg.get("type") == "welcome" and not sent_join:
                        sent_join = True
                        self.send({
                            "type": "join", "name": name, "class": class_name,
                        })
                    self.on_message(msg)
        except Exception:
            pass
        finally:
            self.running = False
            self.on_disconnect()


def guess_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


class DnDLanApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Dungeon Arena")
        width = max(640, min(1180, root.winfo_screenwidth() - 80))
        height = max(480, min(800, root.winfo_screenheight() - 100))
        self.root.geometry("{}x{}".format(width, height))
        self.root.minsize(640, 480)
        self.root.tk_setPalette(
            background="#191a1d",
            foreground="#e7e1d3",
            activeBackground="#3a3021",
            activeForeground="#fff4d6",
            selectBackground="#846329",
            selectForeground="#fff4d6",
            highlightColor="#b18a42",
        )

        self.mode = None  # "host" or "client"
        self.client_id = None
        self.engine = None
        self.host_server = None
        self.lan_client = None
        self.latest_state = None
        self.selected_target_id = None

        self._build_connect_bar()
        self._build_main_area()
        self._build_action_bar()
        self._set_actions_enabled(False)

    def _build_connect_bar(self):
        top = tk.LabelFrame(
            self.root, text="Dungeon Arena  |  LAN Party: 1–4 Players",
            padx=8, pady=6,
        )
        top.pack(fill=tk.X, padx=10, pady=(10, 4))

        tk.Label(top, text="Name:").grid(row=0, column=0, padx=(0, 4))
        self.name_var = tk.StringVar(value="Adventurer")
        tk.Entry(top, textvariable=self.name_var, width=14).grid(
            row=0, column=1, padx=(0, 8), sticky="ew"
        )

        tk.Label(top, text="Class:").grid(row=0, column=2, padx=(4, 4))
        self.class_var = tk.StringVar(value="Warden")
        self.class_menu = tk.OptionMenu(top, self.class_var, *CLASSES.keys())
        self.class_menu.grid(row=0, column=3, padx=(0, 8), sticky="ew")

        tk.Label(top, text="IP:").grid(row=0, column=4, padx=(4, 4))
        self.ip_var = tk.StringVar(value=guess_local_ip())
        tk.Entry(top, textvariable=self.ip_var, width=15).grid(
            row=0, column=5, padx=(0, 8), sticky="ew"
        )

        tk.Label(top, text="Port:").grid(row=0, column=6, padx=(4, 4))
        self.port_var = tk.StringVar(value=str(DEFAULT_PORT))
        tk.Entry(top, textvariable=self.port_var, width=7).grid(
            row=0, column=7, padx=(0, 8), sticky="ew"
        )

        self.host_btn = tk.Button(top, text="Host Game", command=self.on_host)
        self.host_btn.grid(
            row=1, column=0, columnspan=2, padx=4, pady=(6, 0), sticky="ew"
        )

        self.join_btn = tk.Button(top, text="Join Game", command=self.on_join)
        self.join_btn.grid(
            row=1, column=2, columnspan=2, padx=4, pady=(6, 0), sticky="ew"
        )

        tk.Label(top, text="Mode:").grid(row=1, column=4, padx=(4, 2), pady=(6, 0))
        self.game_mode_var = tk.StringVar(value="Dungeon Co-op")
        self.game_mode_menu = tk.OptionMenu(
            top, self.game_mode_var, "Dungeon Co-op", "Free-for-All"
        )
        self.game_mode_menu.grid(row=1, column=5, padx=4, pady=(6, 0), sticky="ew")
        self.start_btn = tk.Button(
            top, text="Start Combat", state=tk.DISABLED, command=self.on_start_game
        )
        self.start_btn.grid(
            row=1, column=6, columnspan=2, padx=4, pady=(6, 0), sticky="ew"
        )

        self.status_var = tk.StringVar(value="Not connected.")
        tk.Label(top, textvariable=self.status_var).grid(
            row=2, column=0, columnspan=8, sticky="w", pady=(6, 0)
        )
        for column in range(8):
            top.grid_columnconfigure(column, weight=1 if column in (1, 3, 5, 7) else 0)

    def _build_main_area(self):
        mid = tk.Frame(self.root)
        mid.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)

        left = tk.LabelFrame(mid, text="Combatants (select a living enemy)", padx=8, pady=6)
        left.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))

        self.combatants_box = tk.Listbox(
            left, font=("Consolas", 9), height=14, activestyle="none",
            selectmode=tk.SINGLE,
        )
        self.combatants_box.pack(fill=tk.BOTH, expand=True)
        self.combatants_box.bind("<<ListboxSelect>>", self.on_select_target)

        self.target_var = tk.StringVar(value="Target: Auto-select")
        tk.Label(left, textvariable=self.target_var).pack(anchor="w", pady=(4, 0))

        right = tk.LabelFrame(mid, text="Battle Log", padx=8, pady=6)
        right.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        self.log_box = scrolledtext.ScrolledText(right, state=tk.DISABLED, font=("Consolas", 9), wrap=tk.WORD)
        self.log_box.pack(fill=tk.BOTH, expand=True)

    def _build_action_bar(self):
        bot = tk.LabelFrame(self.root, text="Actions", padx=8, pady=6)
        bot.pack(fill=tk.X, padx=10, pady=(4, 10))

        self.btn_attack = tk.Button(
            bot, text="Strike · 20 STA",
            command=lambda: self.send_action("attack"),
        )
        self.btn_attack.grid(row=0, column=0, padx=4, pady=2, sticky="ew")

        self.btn_heavy = tk.Button(
            bot, text="Heavy · 40 STA",
            command=lambda: self.send_action("heavy"),
        )
        self.btn_heavy.grid(row=0, column=1, padx=4, pady=2, sticky="ew")

        self.btn_block = tk.Button(
            bot, text="Guard · Restore",
            command=lambda: self.send_action("block"),
        )
        self.btn_block.grid(row=0, column=2, padx=4, pady=2, sticky="ew")

        self.btn_pass = tk.Button(
            bot, text="Rest · +22 STA",
            command=lambda: self.send_action("pass"),
        )
        self.btn_pass.grid(row=0, column=3, padx=4, pady=2, sticky="ew")

        self.btn_flame = tk.Button(
            bot, text="Flame Bolt · 18 MP",
            command=lambda: self.send_action("spell", "flame"),
        )
        self.btn_flame.grid(row=1, column=0, padx=4, pady=2, sticky="ew")

        self.btn_heal = tk.Button(
            bot, text="Ward Heal · 20 MP",
            command=lambda: self.send_action("spell", "heal"),
        )
        self.btn_heal.grid(row=1, column=1, padx=4, pady=2, sticky="ew")

        self.btn_surge = tk.Button(
            bot, text="Arcane Surge · Mana",
            command=lambda: self.send_action("spell", "surge"),
        )
        self.btn_surge.grid(row=1, column=2, padx=4, pady=2, sticky="ew")
        self.btn_skill = tk.Button(bot, command=lambda: self.send_action("skill"))
        self.btn_skill.grid(row=1, column=3, padx=4, pady=2, sticky="ew")
        for column in range(4):
            bot.grid_columnconfigure(column, weight=1, uniform="action")
        self.class_var.trace("w", self._update_class_skill)
        self._update_class_skill()

    def _set_actions_enabled(self, enabled):
        state = tk.NORMAL if enabled else tk.DISABLED
        for b in (
            self.btn_attack,
            self.btn_heavy,
            self.btn_block,
            self.btn_pass,
            self.btn_flame,
            self.btn_heal,
            self.btn_surge,
            self.btn_skill,
        ):
            b.config(state=state)

    def _set_connect_inputs_enabled(self, enabled):
        state = tk.NORMAL if enabled else tk.DISABLED
        self.host_btn.config(state=state)
        self.join_btn.config(state=state)
        self.game_mode_menu.config(state=state)
        self.class_menu.config(state=state)

    def on_host(self):
        ip = self.ip_var.get().strip() or "0.0.0.0"
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("Invalid Port", "Please enter a valid port number.")
            return

        self.engine = GameEngine()
        self.host_server = LanHostServer(
            ip,
            port,
            self.engine,
            lambda s: self.root.after(0, self.status_var.set, s),
        )
        try:
            self.host_server.start()
        except OSError as exc:
            messagebox.showerror("Host Error", "Could not bind to {}:{} ({})".format(ip, port, exc))
            return

        self.mode = "host"
        self._set_connect_inputs_enabled(False)
        self.start_btn.config(state=tk.NORMAL)

        connect_ip = "127.0.0.1" if ip == "0.0.0.0" else ip
        self._connect_client(
            connect_ip, port, self.name_var.get(), self.class_var.get()
        )

    def on_join(self):
        ip = self.ip_var.get().strip()
        try:
            port = int(self.port_var.get().strip())
        except ValueError:
            messagebox.showerror("Invalid Port", "Please enter a valid port number.")
            return

        self.mode = "client"
        self._set_connect_inputs_enabled(False)
        self._connect_client(ip, port, self.name_var.get(), self.class_var.get())

    def _connect_client(self, ip, port, name, class_name):
        self.lan_client = LanClient(
            lambda msg: self.root.after(0, self._handle_network_msg, msg),
            lambda: self.root.after(0, self._handle_disconnect),
        )
        try:
            self.lan_client.connect(ip, port, name, class_name)
            self.status_var.set("Connected to {}:{} as {}".format(ip, port, name))
        except Exception as exc:
            messagebox.showerror("Connection Failed", "Could not connect to {}:{} ({})".format(ip, port, exc))
            self._handle_disconnect()

    def _handle_disconnect(self):
        self._set_actions_enabled(False)
        self._set_connect_inputs_enabled(True)
        self.start_btn.config(state=tk.DISABLED)
        self.status_var.set("Disconnected.")

    def on_start_game(self):
        if self.mode == "host" and self.engine and self.host_server:
            game_mode = "ffa" if self.game_mode_var.get() == "Free-for-All" else "pve"
            ok, msg = self.engine.start_game(game_mode)
            if not ok:
                messagebox.showwarning("Cannot Start", msg)
                return
            self.start_btn.config(state=tk.DISABLED)
            self.host_server.broadcast_now()

    def send_action(self, action, spell=None):
        if not self.lan_client:
            return
        self.lan_client.send({
            "type": "action",
            "action": action,
            "spell": spell,
            "skill": CLASSES[self.class_var.get()]["skill"] if action == "skill" else None,
            "target_id": self.selected_target_id,
        })

    def _update_class_skill(self, *_args):
        if not hasattr(self, "btn_skill"):
            return
        class_name = self.class_var.get()
        class_info = CLASSES.get(class_name, CLASSES["Warden"])
        skill_costs = {
            "Warden": "30 STA",
            "Ranger": "28 STA",
            "Arcanist": "24 MP",
            "Duelist": "24 STA",
        }
        self.btn_skill.config(
            text="{} · {}".format(class_info["skill"], skill_costs[class_name])
        )

    def _is_selectable_target(self, combatant):
        if not combatant["alive"] or self.client_id is None:
            return False
        if self.latest_state.get("game_mode") == "ffa":
            return combatant["is_player"] and combatant["id"] != self.client_id
        return not combatant["is_player"]

    def on_select_target(self, _event):
        sel = self.combatants_box.curselection()
        if not sel or not self.latest_state:
            return
        idx = sel[0]
        combatants = self.latest_state.get("combatants", [])
        if 0 <= idx < len(combatants):
            c = combatants[idx]
            if not self._is_selectable_target(c):
                self.combatants_box.selection_clear(0, tk.END)
                return
            self.selected_target_id = c["id"]
            self.target_var.set("Target: {}".format(c["name"]))

    def _handle_network_msg(self, msg):
        mtype = msg.get("type")
        if mtype == "welcome":
            self.client_id = msg.get("client_id")
        elif mtype == "join_result":
            if not msg.get("ok"):
                messagebox.showwarning("Join Rejected", msg.get("message", "Could not join."))
                self._handle_disconnect()
        elif mtype == "action_result":
            if not msg.get("ok") and msg.get("message"):
                self.status_var.set(msg.get("message"))
        elif mtype == "state":
            self._render_state(msg.get("state", {}))

    def _render_state(self, state):
        self.latest_state = state
        phase = state.get("phase", "lobby")
        rnd = state.get("round", 1)
        cur_id = state.get("current_turn_id")
        combatants = state.get("combatants", [])

        self.combatants_box.delete(0, tk.END)
        selectable_ids = set()
        selected_index = None
        for c in combatants:
            marker = (
                ">>" if c["id"] == cur_id and phase == "combat"
                else " *" if c["id"] == self.selected_target_id
                else "  "
            )
            status = "DEAD" if not c["alive"] else ("GUARD" if c["blocking"] else "OK")
            line = "{} {:<9} {:<12} HP {:>3}/{:<3} ST {:>2} MP {:>2} {}".format(
                marker, c.get("class", "Monster"), c["name"][:12],
                c["hp"], c["max_hp"], c["stamina"], c["magicka"], status,
            )
            self.combatants_box.insert(tk.END, line)
            if self._is_selectable_target(c):
                selectable_ids.add(c["id"])
            if c["id"] == self.selected_target_id:
                selected_index = self.combatants_box.size() - 1

        if self.selected_target_id not in selectable_ids:
            self.selected_target_id = None
            selected_index = None
        if selected_index is not None:
            self.combatants_box.selection_set(selected_index)
            target = next(c for c in combatants if c["id"] == self.selected_target_id)
            self.target_var.set("Target: {}".format(target["name"]))
        else:
            self.target_var.set("Target: Auto-select (click a living enemy to focus)")

        is_my_turn = (phase == "combat" and cur_id is not None and cur_id == self.client_id)
        self._set_actions_enabled(is_my_turn)

        if phase == "lobby":
            mode_label = "Free-for-All" if state.get("game_mode") == "ffa" else "Dungeon Co-op"
            self.status_var.set("Lobby: {}/{} players | {} | Host clicks 'Start Combat'.".format(
                len(combatants), MAX_PLAYERS, mode_label
            ))
        elif phase == "combat":
            actor_name = next((c["name"] for c in combatants if c["id"] == cur_id), "Unknown")
            turn_hint = "YOUR TURN!" if is_my_turn else "Waiting for {}".format(actor_name)
            mode_label = "FFA" if state.get("game_mode") == "ffa" else "Dungeon Co-op"
            target_name = next(
                (c["name"] for c in combatants if c["id"] == self.selected_target_id),
                "Auto",
            )
            self.status_var.set("Round {} | {} | {} | Target: {}".format(
                rnd, turn_hint, mode_label, target_name
            ))
        elif phase == "gameover":
            self._set_actions_enabled(False)
            self.status_var.set("Game Over: {}".format(state.get("winner", "")))

        logs = state.get("log", [])
        self.log_box.config(state=tk.NORMAL)
        self.log_box.delete("1.0", tk.END)
        self.log_box.insert(tk.END, "\n".join(logs) + "\n")
        self.log_box.see(tk.END)
        self.log_box.config(state=tk.DISABLED)

    def on_close(self):
        if self.lan_client:
            self.lan_client.close()
        if self.host_server:
            self.host_server.stop()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = DnDLanApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()


if __name__ == "__main__":
    main()

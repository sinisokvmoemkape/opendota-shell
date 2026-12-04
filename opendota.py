# #!/usr/bin/env python3

from __future__ import annotations

import argparse
import html
import io
import getpass
import json
import os
import re
import ssl
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from contextlib import redirect_stdout
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import certifi
    SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    SSL_CONTEXT = None

API_BASE = "https://api.opendota.com/api"
STRATZ_API = "https://api.stratz.com/graphql"
D2PT_HOME_URL = "https://dota2protracker.com/"
HERO_NAMES: dict[int, str] | None = None
HERO_ASSETS: dict[int, str] | None = None
RANK_NAMES = {0: "Unranked", 1: "Herald", 2: "Guardian", 3: "Crusader",
              4: "Archon", 5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal"}
D2PT_POSITIONS = {1: "pos 1", 2: "pos 2", 3: "pos 3", 4: "pos 4", 5: "pos 5"}
STRATZ_MODE_LABELS = {
    "ALL_PICK_RANKED": "Ranked All Pick",
    "ALL_PICK": "All Pick",
    "CAPTAINS_MODE": "Captains Mode",
    "CAPTAINS_DRAFT": "Captains Draft",
    "RANDOM_DRAFT": "Random Draft",
    "SINGLE_DRAFT": "Single Draft",
    "ALL_RANDOM": "All Random",
    "ABILITY_DRAFT": "Ability Draft",
    "TURBO": "Turbo",
    "RANKED_TURBO": "Ranked Turbo",
    "AR_DMG": "All Random Deathmatch",
    "1V1_MID": "1v1 Mid",
    "CUSTOM_GAME": "Custom Game",
}
OPENDOTA_MODE_LABELS = {
    1: "All Pick", 2: "Captains Mode", 3: "Random Draft", 4: "Single Draft",
    5: "All Random", 7: "Diretide", 12: "Least Played", 13: "Limited Heroes",
    16: "Captains Draft", 17: "Balanced Draft", 18: "Ability Draft",
    20: "All Random Deathmatch", 21: "1v1 Mid", 22: "Ranked All Pick",
    23: "Turbo", 24: "Mutation",
}


def load_local_env() -> None:
    """Load simple KEY=VALUE entries from the ignored local .env file."""
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(env_path, encoding="utf-8") as env_file:
            for line in env_file:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                value = value.strip().strip("\"'")
                os.environ.setdefault(key.strip(), value)
    except FileNotFoundError:
        pass


load_local_env()


def save_local_env_value(key: str, value: str | None) -> None:
    """Safely update one secret in the ignored local .env file."""
    if key not in {"STRATZ_API_TOKEN", "OPENDOTA_API_KEY"}:
        raise ValueError("unsupported environment key")
    env_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    lines = []
    try:
        with open(env_path, encoding="utf-8") as env_file:
            lines = env_file.readlines()
    except FileNotFoundError:
        pass
    updated = []
    found = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith(f"{key}=") or stripped.startswith(f"export {key}="):
            if value is not None:
                updated.append(f"{key}={value}\n")
            found = True
        else:
            updated.append(line)
    if not found and value is not None:
        updated.append(f"{key}={value}\n")

    fd, temporary_path = tempfile.mkstemp(prefix=".env.", dir=os.path.dirname(env_path), text=True)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as temporary_file:
            temporary_file.writelines(updated)
        os.replace(temporary_path, env_path)
        os.chmod(env_path, 0o600)
    finally:
        if os.path.exists(temporary_path):
            os.unlink(temporary_path)

    if value is None:
        os.environ.pop(key, None)
    else:
        os.environ[key] = value


class OpenDotaError(Exception):
    pass


def get_json(path: str, params: dict[str, str] | None = None):
    query = urllib.parse.urlencode(params or {})
    url = f"{API_BASE}/{path.lstrip('/')}" + (f"?{query}" if query else "")
    headers = {"User-Agent": "opendota-shell/0.1"}
    api_key = os.getenv("OPENDOTA_API_KEY")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=20, context=SSL_CONTEXT) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise OpenDotaError("Запись не найдена. Проверьте ID и публичность профиля.") from error
        if error.code == 429:
            raise OpenDotaError("OpenDota ограничил частоту запросов. Попробуйте позже.") from error
        if error.code == 403:
            raise OpenDotaError("OpenDota вернул HTTP 403: запрос заблокирован. Проверьте сеть или ограничения доступа по IP.") from error
        raise OpenDotaError(f"OpenDota вернул HTTP {error.code}.") from error
    except urllib.error.URLError as error:
        raise OpenDotaError(f"Не удалось подключиться к OpenDota: {error.reason}") from error
    except (TimeoutError, json.JSONDecodeError) as error:
        raise OpenDotaError("Сервер не ответил вовремя или вернул некорректный JSON.") from error


def color(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def print_table(headers: list[str], rows: list[list[str]], use_color: bool,
                emphasis_columns: set[int] | None = None) -> None:
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    line = "─┼─".join("─" * width for width in widths)
    print("  " + " │ ".join(color(headers[i].ljust(widths[i]), "1;36", use_color) for i in range(len(headers))))
    print("  " + line)
    for row in rows:
        cells = []
        for i in range(len(headers)):
            value = row[i].ljust(widths[i])
            if emphasis_columns and i in emphasis_columns:
                value = color(value, "1;37", use_color)
            cells.append(value)
        print("  " + " │ ".join(cells))


def format_date(timestamp: int | None) -> str:
    if not timestamp:
        return "—"
    return datetime.fromtimestamp(timestamp).astimezone().strftime("%d.%m.%Y %H:%M")


def get_hero_names() -> dict[int, str]:
    """Load localized hero names; gracefully fall back to numeric IDs."""
    global HERO_NAMES
    if HERO_NAMES is None:
        try:
            heroes = get_json("heroes")
            HERO_NAMES = {int(hero["id"]): hero["localized_name"]
                          for hero in heroes if hero.get("id") and hero.get("localized_name")}
        except OpenDotaError:
            HERO_NAMES = {}
    return HERO_NAMES


def hero_name(hero_id: int | None, names: dict[int, str]) -> str:
    return names.get(hero_id, f"ID {hero_id}" if hero_id is not None else "—")


def hero_icon_path(hero_id: int) -> str:
    global HERO_ASSETS
    try:
        if HERO_ASSETS is None:
            root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
            HERO_ASSETS = {}
            for hero in get_json("heroes"):
                path = os.path.join(root, f"{hero.get('name', '')}_png.png")
                if hero.get("id") and os.path.isfile(path):
                    HERO_ASSETS[int(hero["id"])] = path
        return HERO_ASSETS.get(hero_id, "")
    except (OpenDotaError, TypeError, ValueError):
        pass
    return ""


def build_frequent_heroes(performance: list[dict], names: dict[int, str],
                      hero_key: str, games_key: str, wins_key: str) -> list[dict]:
    candidates = []
    for hero in performance:
        hero_id = int(hero.get(hero_key) or 0)
        games = int(hero.get(games_key) or 0)
        wins = int(hero.get(wins_key) or 0)
        if hero_id and games > 0:
            candidates.append((games, wins, hero_id))
    candidates.sort(key=lambda item: (-item[0], -(item[1] / item[0]), item[2]))
    result = [{"name": hero_name(hero_id, names), "heroId": hero_id,
               "icon": hero_icon_path(hero_id), "games": games, "wins": wins,
               "winrate": round(wins * 100 / games, 1)}
              for games, wins, hero_id in candidates[:5]]
    result.extend({"name": "Недостаточно данных", "heroId": None, "icon": "",
                   "games": 0, "wins": 0, "winrate": 0} for _ in range(5 - len(result)))
    return result


def print_profile_heroes(heroes: list[dict], use_color: bool) -> None:
    print(color("\n  Частые герои · топ-5 по числу матчей", "1;36", use_color))
    rows = []
    for index, hero in enumerate(heroes, 1):
        rate = float(hero.get("winrate") or 0)
        marker = color(" ⚠ ОПАСЕН", "1;31", use_color) if rate > 52 else ""
        rows.append([str(index), hero["name"], f"{hero.get('games', 0):,}".replace(",", " "),
                     f"{rate:.1f}%{marker}"])
    print_table(["#", "Герой", "Матчи", "Винрейт"], rows, use_color)


def rank_info(rank_tier: int | str | None) -> tuple[str, str]:
    try:
        value = int(rank_tier or 0)
    except (TypeError, ValueError):
        value = 0
    medal = value // 10 if value >= 10 else value
    label = RANK_NAMES.get(medal, "Ранг не определён")
    stars = value % 10 if value >= 10 else 0
    if stars and medal not in (0, 8):
        label += f" · {stars} звёзд"
    asset = "rank8inactive_psd.png" if medal == 8 else f"rank{medal}_psd.png"
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "ranks", asset)
    return label, icon if os.path.isfile(icon) else ""


def game_mode_name(mode: str | int | None, stratz: bool = True) -> str:
    if mode is None:
        return "—"
    if stratz:
        value = str(mode)
        return STRATZ_MODE_LABELS.get(value, value.replace("_", " ").title())
    try:
        value = int(mode)
    except (TypeError, ValueError):
        return str(mode)
    return OPENDOTA_MODE_LABELS.get(value, f"Режим {value}")


def show_player_opendota(account_id: int, limit: int, use_color: bool) -> dict:
    player = get_json(f"players/{account_id}")
    profile = player.get("profile") or {}
    name = profile.get("personaname") or f"Игрок {account_id}"
    mmr = player.get("mmr_estimate") or {}
    rank = player.get("rank_tier")
    rank_display, rank_icon = rank_info(rank)
    print()
    print("  ╭─ " + color(name, "1;35", use_color))
    print(f"  │ Steam account ID: {account_id}")
    if rank:
        print(f"  │ Ранг: {rank_display}")
    if mmr.get("estimate"):
        print(f"  │ Примерный MMR: {mmr['estimate']:,}".replace(",", " "))
    if profile.get("country_code"):
        print(f"  │ Страна: {profile['country_code']}")
    if profile.get("last_login"):
        try:
            last_login = datetime.fromisoformat(profile["last_login"].replace("Z", "+00:00"))
            print(f"  │ Последний вход: {last_login.astimezone().strftime('%d.%m.%Y %H:%M')}")
        except (TypeError, ValueError):
            pass
    if profile.get("profileurl"):
        print(f"  │ Профиль: {profile['profileurl']}")

    wl = get_json(f"players/{account_id}/wl")
    wins, losses = int(wl.get("win", 0)), int(wl.get("lose", 0))
    total = wins + losses
    if total:
        rate = wins * 100 / total
        print(f"  │ Матчи: {total:,}".replace(",", " ") +
              f" · Победы: {wins:,}".replace(",", " ") +
              f" · Поражения: {losses:,}".replace(",", " ") + f" · Винрейт: {rate:.1f}%")
    names = get_hero_names()
    performance = get_json(f"players/{account_id}/heroes")
    frequent_heroes = build_frequent_heroes(performance, names, "hero_id", "games", "win")
    print_profile_heroes(frequent_heroes, use_color)
    print("  ╰" + "─" * 58)

    matches = get_json(f"players/{account_id}/recentMatches", {"limit": str(limit)})
    if not matches:
        print(color("\n  ⚠ История матчей недоступна", "1;33", use_color))
        print("  У OpenDota нет публичных недавних матчей этого игрока.")
        print("  Возможно, в Dota 2 отключена общедоступная история матчей.")
        print("  Проверьте: Настройки → Социальные → Общедоступная история матчей.")
        return {"type": "player", "name": name, "profile": {"account_id": account_id,
                "rank": rank_display, "rank_icon": rank_icon, "mmr": mmr.get("estimate"), "country": profile.get("country_code")},
                "stats": {"matches": total, "wins": wins, "losses": losses,
                          "winrate": round(wins * 100 / total, 1) if total else 0},
                "frequent_heroes": frequent_heroes, "matches": [], "private": True}
    rows = []
    for match in matches:
        won = bool(match.get("radiant_win")) == (match.get("player_slot", 0) < 128)
        result = color("ПОБЕДА", "32", use_color) if won else color("ПОРАЖЕНИЕ", "31", use_color)
        duration = int(match.get("duration") or 0)
        rows.append([
            str(match.get("match_id", "—")),
            hero_name(match.get("hero_id"), names),
            game_mode_name(match.get("game_mode"), stratz=False),
            f"{match.get('kills', 0)}/{match.get('deaths', 0)}/{match.get('assists', 0)}",
            f"{duration // 60}:{duration % 60:02d}",
            result,
            format_date(match.get("start_time")),
        ])
    print("\n  Последние матчи · история доступна")
    print_table(["Match ID", "Герой", "Режим", "K/D/A", "Время", "Результат", "Дата"], rows, use_color)
    print("\n  Подсказка: python opendota.py match <match_id> — подробности матча")
    return {"type": "player", "name": name,
        "profile": {"account_id": account_id, "rank": rank_display, "rank_icon": rank_icon, "mmr": mmr.get("estimate"),
                    "country": profile.get("country_code"), "url": profile.get("profileurl")},
        "stats": {"matches": total, "wins": wins, "losses": losses,
                  "winrate": round(wins * 100 / total, 1) if total else 0},
        "frequent_heroes": frequent_heroes, "matches": [{
        "id": m.get("match_id"), "hero": hero_name(m.get("hero_id"), names),
        "heroId": m.get("hero_id"), "icon": hero_icon_path(int(m.get("hero_id") or 0)),
        "mode": game_mode_name(m.get("game_mode"), stratz=False),
        "kda": f"{m.get('kills', 0)}/{m.get('deaths', 0)}/{m.get('assists', 0)}",
        "duration": f"{int(m.get('duration') or 0) // 60}:{int(m.get('duration') or 0) % 60:02d}",
        "won": bool(m.get("radiant_win")) == (m.get("player_slot", 0) < 128),
        "date": format_date(m.get("start_time"))} for m in matches]}


def print_match_overview(match: dict, use_color: bool) -> None:
    winner = match["winner"]
    radiant_won = winner == "Radiant"
    print("\n  ╭" + "─" * 76 + "╮")
    print(f"  │  МАТЧ #{match['id']}".ljust(79) + "│")
    print(f"  │  {match.get('mode', 'Режим не определён')} · {match.get('date', '—')} · {match.get('duration', '—')}".ljust(79) + "│")
    print("  ├" + "─" * 76 + "┤")
    radiant_label = color("RADIANT", "1;32" if radiant_won else "90", use_color)
    dire_label = color("DIRE", "1;31" if not radiant_won else "90", use_color)
    print(f"  │  {radiant_label}  {match.get('score', '—')}  {dire_label}   ·   Победа: {winner}".ljust(79) + "│")
    print("  ╰" + "─" * 76 + "╯")
    players = match.get("players", [])
    for team in ("Radiant", "Dire"):
        won = team == winner
        team_title = color(f"\n  {'ПОБЕДА' if won else 'ПОРАЖЕНИЕ'} · {team}",
                           "1;32" if won else "1;31", use_color)
        print(team_title)
        rows = [[p.get("name", "Аноним"), p.get("rank", "—"), p.get("hero", "—"),
                 p.get("position", "—"), p.get("kda", "—"), str(p.get("gpm", "—")), str(p.get("xpm", "—"))]
                for p in players if p.get("team") == team]
        if rows:
            print_table(["Игрок", "Ранг", "Герой", "Позиция", "K/D/A", "GPM", "XPM"], rows,
                        use_color, emphasis_columns={4, 5, 6})


def show_match_opendota(match_id: int, use_color: bool) -> dict:
    match = get_json(f"matches/{match_id}")
    duration = int(match.get("duration") or 0)
    radiant_won = match.get("radiant_win")
    winner = "Radiant" if radiant_won else "Dire"
    names = get_hero_names()
    players = match.get("players") or []
    result = {"type": "match", "id": match_id, "winner": winner,
            "date": format_date(match.get("start_time")), "duration": f"{duration // 60}:{duration % 60:02d}",
            "mode": game_mode_name(match.get("game_mode"), stratz=False),
            "score": f"{match.get('radiant_score', '—')} : {match.get('dire_score', '—')}",
            "players": [{"team": "Radiant" if p.get("player_slot", 0) < 128 else "Dire",
                "name": p.get("personaname") or (f"Игрок {p['account_id']}" if p.get("account_id") else "Аноним"),
                "account_id": p.get("account_id"),
                "rank": rank_info(p.get("rank_tier"))[0], "rank_icon": rank_info(p.get("rank_tier"))[1],
                "position": "—", "hero": hero_name(p.get("hero_id"), names), "heroId": p.get("hero_id"),
                "icon": hero_icon_path(int(p.get("hero_id") or 0)),
                "kda": f"{p.get('kills',0)}/{p.get('deaths',0)}/{p.get('assists',0)}",
                "gpm": p.get("gold_per_min", "—"), "xpm": p.get("xp_per_min", "—")}
                for p in players]}
    print_match_overview(result, use_color)
    return result


def get_current_patch() -> tuple[str, str]:
    query = urllib.parse.urlencode({
        "appid": "570",
        "count": "100",
        "maxlength": "0",
        "feeds": "steam_community_announcements",
    })
    request = urllib.request.Request(
        f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?{query}",
        headers={"User-Agent": "opendota/shell"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15, context=SSL_CONTEXT) as response:
            data = json.load(response)
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as error:
        raise OpenDotaError("Не удалось получить актуальный патч из объявлений Steam.") from error

    announcements = (data.get("appnews") or {}).get("newsitems") or []
    patch_pattern = re.compile(r"^(\d+\.\d+[a-z]?)\s+Gameplay\s+(?:Patch|Update)$", re.IGNORECASE)
    patches = []
    for item in announcements:
        if item.get("feedname") != "steam_community_announcements":
            continue
        match = patch_pattern.match(item.get("title", "").strip())
        if match:
            patches.append((int(item.get("date") or 0), match.group(1), item.get("url")))
    if not patches:
        raise OpenDotaError("В объявлениях Steam не найдено объявление о патче Dota 2.")
    timestamp, name, _url = max(patches)
    return name, format_date(timestamp)


def stratz_graphql(query: str, variables: dict | None = None) -> dict:
    token = os.getenv("STRATZ_API_TOKEN")
    if not token:
        raise OpenDotaError(
            "Для меты нужен бесплатный STRATZ API token. Получите его на https://stratz.com/api "
            "и задайте переменную STRATZ_API_TOKEN."
        )
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    request = urllib.request.Request(
        STRATZ_API,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "STRATZ_API",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30, context=SSL_CONTEXT) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code == 401:
            raise OpenDotaError("STRATZ отклонил токен (HTTP 401). Проверьте или замените его через setup.") from error
        if error.code == 403:
            raise OpenDotaError("STRATZ вернул HTTP 403. Возможна блокировка токена или IP/сети.") from error
        if error.code == 429:
            raise OpenDotaError("STRATZ ограничил частоту запросов. Попробуйте позже.") from error
        raise OpenDotaError(f"STRATZ вернул HTTP {error.code}.") from error
    except urllib.error.URLError as error:
        raise OpenDotaError(f"Не удалось подключиться к STRATZ: {error.reason}") from error
    except (TimeoutError, json.JSONDecodeError) as error:
        raise OpenDotaError("STRATZ не ответил вовремя или вернул некорректный JSON.") from error
    if result.get("errors"):
        detail = "; ".join(item.get("message", "ошибка GraphQL") for item in result["errors"])
        raise OpenDotaError(f"Ошибка запроса STRATZ GraphQL: {detail}")
    return result.get("data") or {}


def get_stratz_heroes() -> dict[int, str]:
    data = stratz_graphql("query { constants { heroes { id displayName } } }")
    heroes = (data.get("constants") or {}).get("heroes") or []
    if not heroes:
        raise OpenDotaError("STRATZ не вернул список героев.")
    return {int(hero["id"]): hero["displayName"] for hero in heroes}


def show_player_stratz(account_id: int, limit: int, use_color: bool) -> dict:
    query = """
    query($accountId:Long!, $take:Int!) {
      player(steamAccountId:$accountId) {
        matchCount
        winCount
        lastMatchDate
        steamAccount {
          id name seasonRank seasonLeaderboardRank countryCode profileUri isStratzPublic
        }
        heroesPerformance(request:{take:10000},take:200) { heroId matchCount winCount }
        matches(request:{take:$take}) {
          id didRadiantWin durationSeconds startDateTime gameMode
          players(steamAccountId:$accountId) {
            heroId kills deaths assists isVictory
          }
        }
      }
    }
    """
    data = stratz_graphql(query, {"accountId": account_id, "take": limit})
    player = data.get("player")
    if not player:
        raise OpenDotaError("STRATZ не нашёл профиль игрока.")
    profile = player.get("steamAccount") or {}
    name = profile.get("name") or f"Игрок {account_id}"
    rank = profile.get("seasonRank")
    rank_label, rank_icon = rank_info(rank)
    print(color(f"\n  {name}", "1;35", use_color))
    print(f"  Steam account ID: {account_id}")
    if rank:
        print(f"  Ранг: {rank_label}")
    if profile.get("seasonLeaderboardRank"):
        print(f"  Место в таблице лидеров: #{profile['seasonLeaderboardRank']}")
    if profile.get("countryCode"):
        print(f"  Страна: {profile['countryCode']}")
    if profile.get("profileUri"):
        print(f"  Профиль: {profile['profileUri']}")
    total, wins = int(player.get("matchCount") or 0), int(player.get("winCount") or 0)
    if total:
        losses = max(0, total - wins)
        summary = (f"  Матчи: {total:,} · Победы: {wins:,} · Поражения: {losses:,} · "
                   f"Винрейт: {wins * 100 / total:.1f}%").replace(",", " ")
        print(summary)

    names = get_stratz_heroes()
    frequent_heroes = build_frequent_heroes(player.get("heroesPerformance") or [], names,
                                            "heroId", "matchCount", "winCount")
    print_profile_heroes(frequent_heroes, use_color)
    losses = max(0, total - wins)
    matches = player.get("matches") or []
    rows = []
    for match in matches:
        match_players = match.get("players") or []
        stats = match_players[0] if match_players else {}
        if not stats:
            continue
        duration = int(match.get("durationSeconds") or 0)
        won = bool(stats.get("isVictory"))
        result = color("ПОБЕДА", "32", use_color) if won else color("ПОРАЖЕНИЕ", "31", use_color)
        rows.append([str(match.get("id", "—")), hero_name(stats.get("heroId"), names),
                     game_mode_name(match.get("gameMode")),
                     f"{stats.get('kills', 0)}/{stats.get('deaths', 0)}/{stats.get('assists', 0)}",
                     f"{duration // 60}:{duration % 60:02d}", result,
                     format_date(match.get("startDateTime"))])
    if rows:
        print("\n  Последние матчи")
        print_table(["Match ID", "Герой", "Режим", "K/D/A", "Время", "Результат", "Дата"], rows, use_color)
    elif not profile.get("isStratzPublic") or not total:
        print(color("\n  ⚠ История матчей недоступна", "1;33", use_color))
        print("  STRATZ не получил публичные матчи этого игрока. Возможно, история закрыта в Dota 2.")
        print("  Проверьте: Настройки → Социальные → Общедоступная история матчей.")
    else:
        print("\n  STRATZ пока не вернул недавние матчи.")
    return {"type": "player", "name": name,
        "profile": {"account_id": account_id, "rank": rank_label, "rank_icon": rank_icon,
                    "leaderboard": profile.get("seasonLeaderboardRank"),
                    "country": profile.get("countryCode"), "url": profile.get("profileUri")},
        "stats": {"matches": total, "wins": wins, "losses": losses,
                  "winrate": round(wins * 100 / total, 1) if total else 0},
        "frequent_heroes": frequent_heroes,
        "private": not bool(matches) and (not profile.get("isStratzPublic") or not total), "matches": [{
        "id": m.get("id"), "hero": hero_name(s.get("heroId"), names),
        "heroId": s.get("heroId"), "icon": hero_icon_path(int(s.get("heroId") or 0)),
        "mode": game_mode_name(m.get("gameMode")),
        "kda": f"{s.get('kills', 0)}/{s.get('deaths', 0)}/{s.get('assists', 0)}",
        "duration": f"{int(m.get('durationSeconds') or 0) // 60}:{int(m.get('durationSeconds') or 0) % 60:02d}",
        "won": bool(s.get("isVictory")), "date": format_date(m.get("startDateTime"))}
        for m in matches if (s := ((m.get("players") or [{}])[0]))]}


def show_player(account_id: int, limit: int, use_color: bool) -> dict:
    try:
        return show_player_stratz(account_id, limit, use_color)
    except OpenDotaError as stratz_error:
        print(f"STRATZ недоступен ({stratz_error}); переключаюсь на OpenDota.", file=sys.stderr)
        try:
            return show_player_opendota(account_id, limit, use_color)
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {stratz_error} OpenDota: {opendota_error}") from opendota_error


def show_match_stratz(match_id: int, use_color: bool) -> dict:
    query = """
    query($id:Long!) {
      match(id:$id) {
      id didRadiantWin durationSeconds startDateTime radiantKills direKills gameMode
        players {
          playerSlot steamAccount { id name seasonRank } heroId position kills deaths assists
          goldPerMinute experiencePerMinute isVictory
        }
      }
    }
    """
    data = stratz_graphql(query, {"id": match_id})
    match = data.get("match")
    if not match:
        raise OpenDotaError("STRATZ не нашёл этот матч.")
    duration = int(match.get("durationSeconds") or 0)
    radiant_won = bool(match.get("didRadiantWin"))
    winner = "Radiant" if radiant_won else "Dire"
    def score(value):
        return sum(value) if isinstance(value, list) else value if value is not None else "—"
    names = get_stratz_heroes()
    result = {"type": "match", "id": match_id, "winner": winner,
        "date": format_date(match.get("startDateTime")), "duration": f"{duration // 60}:{duration % 60:02d}",
        "mode": game_mode_name(match.get("gameMode")),
        "score": f"{score(match.get('radiantKills'))} : {score(match.get('direKills'))}",
        "players": [{"team": "Radiant" if int(p.get("playerSlot") or 0) < 128 else "Dire",
            "name": (p.get("steamAccount") or {}).get("name") or "Аноним",
            "account_id": (p.get("steamAccount") or {}).get("id"),
            "rank": rank_info((p.get("steamAccount") or {}).get("seasonRank"))[0],
            "rank_icon": rank_info((p.get("steamAccount") or {}).get("seasonRank"))[1],
            "position": str(p.get("position") or "").replace("POSITION_", "Pos ") or "—",
            "hero": hero_name(p.get("heroId"), names), "heroId": p.get("heroId"),
            "icon": hero_icon_path(int(p.get("heroId") or 0)),
            "kda": f"{p.get('kills',0)}/{p.get('deaths',0)}/{p.get('assists',0)}",
            "gpm": p.get("goldPerMinute", "—"), "xpm": p.get("experiencePerMinute", "—")}
            for p in match.get("players") or []]}
    print_match_overview(result, use_color)
    return result


def show_match(match_id: int, use_color: bool) -> dict:
    try:
        return show_match_stratz(match_id, use_color)
    except OpenDotaError as stratz_error:
        print(f"STRATZ недоступен ({stratz_error}); переключаюсь на OpenDota.", file=sys.stderr)
        try:
            return show_match_opendota(match_id, use_color)
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {stratz_error} OpenDota: {opendota_error}") from opendota_error


def get_d2pt_home_meta() -> dict:
    """Parse the five role cards shown in Dota2ProTracker's homepage meta panel."""
    request = urllib.request.Request(
        D2PT_HOME_URL,
        headers={"User-Agent": "Mozilla/5.0 (compatible; opendota-shell/1.0)",
                 "Accept": "text/html", "Cache-Control": "no-cache"},
    )
    try:
        with urllib.request.urlopen(request, timeout=25, context=SSL_CONTEXT) as response:
            page = response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raise OpenDotaError(f"Dota2ProTracker вернул HTTP {error.code}.") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise OpenDotaError("Не удалось открыть главную страницу Dota2ProTracker.") from error

    title_match = re.search(r"<title>(.*?)</title>", page, re.I | re.S)
    patch_match = re.search(r"\b(\d+\.\d+[a-z]?)\b", html.unescape(title_match.group(1)) if title_match else "", re.I)
    if not patch_match:
        patch_match = re.search(r"Current Patch.{0,300}?\b(\d+\.\d+[a-z]?)\b", page, re.I | re.S)
    if not patch_match:
        raise OpenDotaError("Не удалось определить текущий патч на главной Dota2ProTracker.")

    role_starts = list(re.finditer(r'<(?:div|section)\b[^>]*data-meta-simple-role="([^"]+)"[^>]*>', page, re.I))
    positions = {}
    for index, role_match in enumerate(role_starts):
        role = html.unescape(role_match.group(1)).strip().lower()
        position = next((number for number, role_name in D2PT_POSITIONS.items() if role_name == role), None)
        if position is None:
            continue
        end = role_starts[index + 1].start() if index + 1 < len(role_starts) else len(page)
        role_html = page[role_match.start():end]
        heroes = []
        rows = re.finditer(r'<a\b[^>]*data-meta-hero-row="(\d+)"[^>]*>.*?</a>', role_html, re.I | re.S)
        for row_match in rows:
            row = row_match.group(0)
            hero_id = int(row_match.group(1))
            image_match = re.search(r'<img\b[^>]*alt="([^"]+)"[^>]*>', row, re.I | re.S)
            if not image_match:
                continue
            name = html.unescape(image_match.group(1))
            stats_match = re.search(r'<div\b[^>]*data-meta-overall-stats[^>]*>(.*?)</div>', row, re.I | re.S)
            stats_text = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", stats_match.group(1))).split()) if stats_match else ""
            compact = re.search(r"([\d.]+K?)\s+·\s+([\d.]+)%", stats_text, re.I)
            if not compact:
                continue
            game_label, winrate = compact.groups()
            games = int(float(game_label[:-1]) * 1000) if game_label.upper().endswith("K") else int(game_label)
            tier_score_match = re.search(r'aria-label="([SABCDF]) tier, D2PT Rating (\d+) out of 100"', row, re.I)
            tier = tier_score_match.group(1).upper() if tier_score_match else "—"
            rating = int(tier_score_match.group(2)) if tier_score_match else None
            rank_match = re.search(r'text-amber-300">(\d+)</span>', row, re.I)
            rank = int(rank_match.group(1)) if rank_match else len(heroes) + 1
            heroes.append({
                "position": position, "rank": rank, "name": name, "heroId": hero_id,
                "icon": hero_icon_path(hero_id), "games": games, "games_display": game_label,
                "winrate": float(winrate), "tier": tier, "rating": rating,
            })
            if len(heroes) == 5:
                break
        if len(heroes) == 5:
            positions[position] = heroes
    missing = [position for position in range(1, 6) if position not in positions]
    if missing:
        raise OpenDotaError("Главная Dota2ProTracker не вернула мету для позиций: " + ", ".join(map(str, missing)))
    return {"patch": patch_match.group(1), "positions": positions}


def show_meta(use_color: bool, selection: int | None = None) -> dict:
    print(color("\n  Мета Dota2ProTracker · IMMORTAL · 7000+ MMR · последние 8 дней", "1;35", use_color))
    if selection is None:
        print("\n  Выберите позицию:")
        print("    1 — керри   2 — мид   3 — оффлейн   4 — семи-саппорт   5 — полный саппорт")
        print("    0 — все позиции")
        while True:
            try:
                selection = int(input("\n  Введите номер (0–5): ").strip())
            except ValueError:
                print("  Введите цифру от 0 до 5.")
                continue
            if 0 <= selection <= 5:
                break
            print("  Номер должен быть от 0 до 5.")
    elif not 0 <= selection <= 5:
        raise OpenDotaError("Позиция должна быть от 0 до 5.")

    positions = list(range(1, 6)) if selection == 0 else [selection]
    print("\n  Загружаю главную страницу Dota2ProTracker…")
    meta = get_d2pt_home_meta()
    position_data = []
    for position in positions:
        heroes = meta["positions"][position]
        print(color(f"\n  Топ-5 Dota2ProTracker · позиция {position}", "1;35", use_color))
        rows = [[str(hero["rank"]), hero["name"], hero["tier"],
                 f"{hero['rating']}/100" if hero["rating"] is not None else "—",
                 f"{hero['winrate']:.1f}%", hero["games_display"]] for hero in heroes]
        print_table(["#", "Герой", "Тир", "D2PT", "Винрейт", "Матчи"], rows, use_color,
                    emphasis_columns={2, 3, 5})
        position_data.append(heroes)
    print(f"\n  Патч Dota 2: {meta['patch']} · первые 5 героев главной страницы D2PT")
    rank_label, rank_icon = rank_info(8)
    return {"type": "meta", "patch": meta["patch"], "positions": position_data,
            "source": "Dota2ProTracker", "mmr": 7000, "rank": rank_label,
            "rank_icon": rank_icon, "period_days": 8}


def diagnose_apis(use_color: bool) -> bool:
    checks = [
        ("STRATZ", lambda: stratz_graphql("query { constants { heroes { id } } }")),
        ("Dota2ProTracker · мета", get_d2pt_home_meta),
        ("OpenDota", lambda: get_json("health")),
        ("OpenDota · данные", lambda: get_json("heroes")),
        ("Steam · текущий патч", get_current_patch),
    ]
    print(color("\n  Проверка API", "1;36", use_color))
    all_ok = True
    for label, check in checks:
        try:
            result = check()
            if label == "STRATZ" and not (result.get("constants") or {}).get("heroes"):
                raise OpenDotaError("API ответил, но список героев пустой.")
            if label == "OpenDota · данные" and not result:
                raise OpenDotaError("API ответил, но данные пустые.")
            detail = f" · {result[0]}" if label == "Steam · текущий патч" else ""
            print(f"  {color('✓', '32', use_color)} {label}: доступен{detail}")
        except OpenDotaError as error:
            all_ok = False
            print(f"  {color('✗', '31', use_color)} {label}: {error}")
    return all_ok


def input_number(prompt: str, minimum: int, maximum: int, default: int | None = None) -> int:
    while True:
        value = input(prompt).strip()
        if not value and default is not None:
            return default
        try:
            number = int(value)
        except ValueError:
            print(f"Введите число от {minimum} до {maximum}.")
            continue
        if minimum <= number <= maximum:
            return number
        print(f"Введите число от {minimum} до {maximum}.")


def configure_tokens(use_color: bool) -> None:
    while True:
        stratz_ready = bool(os.getenv("STRATZ_API_TOKEN"))
        opendota_ready = bool(os.getenv("OPENDOTA_API_KEY"))
        print("\n  ╭─ Настройка API")
        print(f"  │ STRATZ:   {color('настроен' if stratz_ready else 'не задан', '32' if stratz_ready else '33', use_color)}")
        print(f"  │ OpenDota: {color('настроен' if opendota_ready else 'не задан (необязательно)', '32' if opendota_ready else '90', use_color)}")
        print("  ├─ 1 — задать/заменить STRATZ токен")
        print("  ├─ 2 — задать/заменить ключ OpenDota")
        print("  └─ 0 — назад")
        choice = input_number("\n  Выберите пункт: ", 0, 2)
        if choice == 0:
            return
        key = "STRATZ_API_TOKEN" if choice == 1 else "OPENDOTA_API_KEY"
        label = "STRATZ API token" if choice == 1 else "OpenDota API key"
        secret = getpass.getpass(f"  Введите {label} (ввод скрыт, пусто — оставить как есть, '-' — удалить): ").strip()
        if not secret:
            continue
        if secret == "-":
            save_local_env_value(key, None)
            print(f"  {label} удалён из локального .env.")
            continue

        if key == "STRATZ_API_TOKEN":
            previous = os.environ.get(key)
            os.environ[key] = secret
            try:
                data = stratz_graphql("query { constants { heroes { id } } }")
                if not (data.get("constants") or {}).get("heroes"):
                    raise OpenDotaError("STRATZ не подтвердил токен.")
            except OpenDotaError as error:
                if previous is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = previous
                print(f"  Не сохранил токен: {error}")
                continue
        save_local_env_value(key, secret)
        print(f"  {label} проверен и сохранён локально.") if key == "STRATZ_API_TOKEN" else print(
            f"  {label} сохранён локально."
        )


def print_shell_menu(use_color: bool) -> None:
    width = 42

    def line(text: str, emphasis: bool = False, featured: bool = False) -> None:
        padded = text.ljust(width)
        style = "1;33" if featured else "1;35"
        print("  │" + (color(padded, style, use_color) if emphasis or featured else padded) + "│")

    stratz_status = color("● STRATZ подключён", "32", use_color) if os.getenv("STRATZ_API_TOKEN") else color(
        "● STRATZ токен не задан", "33", use_color
    )
    print("\n  ╭" + "─" * width + "╮")
    line("  opendota/shell", emphasis=True)
    line("  Dota 2 статистика в терминале")
    print("  ├" + "─" * width + "┤")
    line("  1  Профиль игрока и последние матчи")
    line("  2  Подробности матча")
    line("  3  Мета по позициям")
    line("  4  Настройка API токенов")
    line("  5  Проверка подключения к API")
    line("  6  Desktop приложение")
    line("  7  GUI в браузере")
    line("  0  Выход")
    print("  ╰" + "─" * width + "╯")
    print(f"  {stratz_status}")


def clear_terminal() -> None:
    """Clear the interactive terminal before showing the menu again."""
    if not sys.stdout.isatty():
        return
    result = os.system("cls" if os.name == "nt" else "clear")
    if result != 0:
        print("\033[2J\033[H", end="", flush=True)


def interactive_shell(use_color: bool) -> int:
    while True:
        print_shell_menu(use_color)
        try:
            try:
                choice = int(input("\n  Ваш выбор: ").strip())
            except ValueError:
                print("  Выберите пункт от 0 до 7.")
                continue
            if not 0 <= choice <= 7:
                print("  Выберите пункт от 0 до 7.")
                continue
            if choice == 0:
                print("\n  До встречи!\n")
                return 0
            if choice == 1:
                account_id = input_number("  Steam account ID: ", 1, 4_294_967_295)
                show_player(account_id, 20, use_color)
            elif choice == 2:
                match_id = input_number("  Match ID: ", 1, 9_999_999_999)
                show_match(match_id, use_color)
            elif choice == 3:
                show_meta(use_color)
            elif choice == 4:
                configure_tokens(use_color)
            elif choice == 5:
                diagnose_apis(use_color)
            elif choice == 6:
                launch_gui()
            elif choice == 7:
                launch_gui(browser=True)
        except (KeyboardInterrupt, EOFError):
            print("\n\n  Выход из opendota/shell.\n")
            return 0
        except OpenDotaError as error:
            print(f"\n  Ошибка: {error}", file=sys.stderr)
        input("\n  Enter — вернуться в меню...")
        clear_terminal()


def launch_browser_gui(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    gui_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gui.html")

    class GUIHandler(BaseHTTPRequestHandler):
        def send_bytes(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_bytes(status, "application/json; charset=utf-8", body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path.startswith("/assets/"):
                assets_root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
                relative_path = os.path.normpath(urllib.parse.unquote(parsed.path.removeprefix("/assets/")))
                asset_path = os.path.abspath(os.path.join(assets_root, relative_path))
                try:
                    if os.path.commonpath((assets_root, asset_path)) != os.path.abspath(assets_root):
                        raise OSError("Недопустимый путь")
                    with open(asset_path, "rb") as asset:
                        self.send_bytes(200, "image/png", asset.read())
                except OSError:
                    self.send_json(404, {"error": "Иконка не найдена"})
                return
            if parsed.path == "/":
                try:
                    with open(gui_path, "rb") as gui_file:
                        self.send_bytes(200, "text/html; charset=utf-8", gui_file.read())
                except OSError:
                    self.send_json(500, {"error": "Не удалось прочитать gui.html"})
                return
            if parsed.path == "/api/status":
                self.send_json(200, {"stratz": bool(os.getenv("STRATZ_API_TOKEN"))})
                return
            if parsed.path != "/api/run":
                self.send_json(404, {"error": "Неизвестный адрес"})
                return

            params = urllib.parse.parse_qs(parsed.query)
            tool_name = params.get("tool", [""])[0]
            try:
                output = io.StringIO()
                details = None
                with redirect_stdout(output):
                    if tool_name == "player":
                        account_id = int(params.get("account_id", [""])[0])
                        if not 1 <= account_id <= 4_294_967_295:
                            raise ValueError("account_id должен быть числом от 1 до 4294967295")
                        limit = int(params.get("limit", ["10"])[0])
                        if not 1 <= limit <= 20:
                            raise ValueError("Количество матчей должно быть от 1 до 20")
                        details = show_player(account_id, limit, False)
                    elif tool_name == "match":
                        match_id = int(params.get("match_id", [""])[0])
                        if match_id <= 0:
                            raise ValueError("Введите корректный Match ID")
                        details = show_match(match_id, False)
                    elif tool_name == "meta":
                        position = int(params.get("position", ["0"])[0])
                        details = show_meta(False, selection=position)
                    elif tool_name == "doctor":
                        ok = diagnose_apis(False)
                        self.send_json(200, {"ok": ok, "output": output.getvalue()})
                        return
                    else:
                        raise ValueError("Неизвестная команда")
                self.send_json(200, {"ok": True, "output": output.getvalue(), "details": details})
            except ValueError as error:
                self.send_json(400, {"ok": False, "error": str(error)})
            except OpenDotaError as error:
                self.send_json(502, {"ok": False, "error": str(error)})
            except (BrokenPipeError, ConnectionResetError):
                return

        def log_message(self, _format: str, *_args) -> None:
            pass

    try:
        server = ThreadingHTTPServer((host, port), GUIHandler)
    except OSError as error:
        raise OpenDotaError(f"Не удалось запустить GUI на {host}:{port}: {error}") from error

    browser_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{browser_host}:{port}/"
    print(f"\n  GUI запущен: {url}")
    print("  Чтобы остановить сервер, нажмите Ctrl+C в терминале.")
    if host not in ("127.0.0.1", "localhost", "::1"):
        print(f"  Для другого устройства в этой сети откройте http://IP_ЭТОГО_КОМПЬЮТЕРА:{port}/")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  GUI остановлен.")
    finally:
        server.server_close()


def launch_gui(browser: bool = False, host: str = "127.0.0.1", port: int = 8765,
               open_browser: bool = True) -> None:
    if browser:
        launch_browser_gui(host=host, port=port, open_browser=open_browser)
        return
    try:
        import desktop_gui
    except ImportError as error:
        raise OpenDotaError("Для desktop GUI нужен Tkinter. Запустите python3 opendota.py gui --browser.") from error
    desktop_gui.run()


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="opendota/shell",
        description="Интерактивная консоль статистики Dota 2 на STRATZ и OpenDota",
    )
    subparsers = parser.add_subparsers(dest="command")
    player_parser = subparsers.add_parser("player", help="профиль и последние матчи игрока")
    player_parser.add_argument("account_id", type=int, help="Steam account_id (32-битный, не SteamID64)")
    player_parser.add_argument("--limit", type=int, default=20, help="количество матчей (1–20, по умолчанию 20)")
    match_parser = subparsers.add_parser("match", help="таблица игроков и счёт матча")
    match_parser.add_argument("match_id", type=int)
    subparsers.add_parser("meta", help="мета с главной Dota2ProTracker по позициям")
    subparsers.add_parser("setup", help="настроить API токены")
    subparsers.add_parser("doctor", help="проверить STRATZ, OpenDota и Steam")
    gui_parser = subparsers.add_parser("gui", help="запустить desktop приложение")
    gui_parser.add_argument("--browser", action="store_true", help="открыть GUI в браузере вместо desktop окна")
    gui_parser.add_argument("--host", default="127.0.0.1", help="адрес сервера; для локальной сети используйте 0.0.0.0")
    gui_parser.add_argument("--port", type=int, default=8765, help="порт локального GUI")
    gui_parser.add_argument("--no-browser", action="store_true", help="не открывать браузер автоматически")
    parser.add_argument("--no-color", action="store_true", help="отключить цвета")
    args = parser.parse_args()
    if args.command == "player" and not 1 <= args.limit <= 20:
        parser.error("--limit должен быть от 1 до 20")
    use_color = sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ
    try:
        if args.command is None:
            return interactive_shell(use_color)
        if args.command == "setup":
            configure_tokens(use_color)
        elif args.command == "doctor":
            return 0 if diagnose_apis(use_color) else 1
        elif args.command == "gui":
            if not 1 <= args.port <= 65535:
                parser.error("--port должен быть от 1 до 65535")
            launch_gui(browser=args.browser, host=args.host, port=args.port, open_browser=not args.no_browser)
        elif args.command == "player":
            show_player(args.account_id, args.limit, use_color)
        elif args.command == "meta":
            show_meta(use_color)
        else:
            show_match(args.match_id, use_color)
    except OpenDotaError as error:
        print(f"Ошибка: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""opendota/shell: a dependency-free Dota 2 statistics terminal client."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

API_BASE = "https://api.opendota.com/api"
STRATZ_API = "https://api.stratz.com/graphql"
HERO_NAMES: dict[int, str] | None = None
META_MIN_MATCHES = 100
STRATZ_POSITIONS = {
    1: "POSITION_1",
    2: "POSITION_2",
    3: "POSITION_3",
    4: "POSITION_4",
    5: "POSITION_5",
}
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
        with urllib.request.urlopen(request, timeout=20) as response:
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


def print_table(headers: list[str], rows: list[list[str]], use_color: bool) -> None:
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    line = "─┼─".join("─" * width for width in widths)
    print("  " + " │ ".join(color(headers[i].ljust(widths[i]), "1;36", use_color) for i in range(len(headers))))
    print("  " + line)
    for row in rows:
        print("  " + " │ ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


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


def show_player_opendota(account_id: int, limit: int, use_color: bool) -> None:
    player = get_json(f"players/{account_id}")
    profile = player.get("profile") or {}
    name = profile.get("personaname") or f"Игрок {account_id}"
    mmr = player.get("mmr_estimate") or {}
    rank = player.get("rank_tier")
    rank_names = {
        1: "Herald", 2: "Guardian", 3: "Crusader", 4: "Archon",
        5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal",
    }
    print()
    print("  ╭─ " + color(name, "1;35", use_color))
    print(f"  │ Steam account ID: {account_id}")
    if rank:
        medal = rank_names.get(rank // 10, "Неизвестный ранг")
        stars = rank % 10
        print(f"  │ Ранг: {medal}" + (f" · {stars} звёзд" if stars else ""))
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
    print("  ╰" + "─" * 58)

    matches = get_json(f"players/{account_id}/recentMatches", {"limit": str(limit)})
    if not matches:
        print(color("\n  ⚠ История матчей недоступна", "1;33", use_color))
        print("  У OpenDota нет публичных недавних матчей этого игрока.")
        print("  Возможно, в Dota 2 отключена общедоступная история матчей.")
        print("  Проверьте: Настройки → Социальные → Общедоступная история матчей.")
        return
    names = get_hero_names()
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


def show_match_opendota(match_id: int, use_color: bool) -> None:
    match = get_json(f"matches/{match_id}")
    duration = int(match.get("duration") or 0)
    radiant_won = match.get("radiant_win")
    winner = "Radiant" if radiant_won else "Dire"
    print(color(f"\n  Матч {match_id}", "1;35", use_color))
    print(f"  Победитель: {color(winner, '32' if radiant_won else '31', use_color)}")
    print(f"  Длительность: {duration // 60}:{duration % 60:02d} · {format_date(match.get('start_time'))}")
    print(f"  Счёт: Radiant {match.get('radiant_score', '—')} : {match.get('dire_score', '—')} Dire")
    players = match.get("players") or []
    names = get_hero_names()
    rows = []
    for p in players:
        slot = p.get("player_slot", 0)
        team = "Radiant" if slot < 128 else "Dire"
        name = p.get("personaname") or (f"Игрок {p['account_id']}" if p.get("account_id") else "Аноним")
        rows.append([team, name[:24], hero_name(p.get("hero_id"), names),
                     f"{p.get('kills', 0)}/{p.get('deaths', 0)}/{p.get('assists', 0)}",
                     str(p.get("gold_per_min", "—")), str(p.get("xp_per_min", "—"))])
    if rows:
        print_table(["Команда", "Игрок", "Герой", "K/D/A", "GPM", "XPM"], rows, use_color)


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
        with urllib.request.urlopen(request, timeout=15) as response:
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
        with urllib.request.urlopen(request, timeout=30) as response:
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


def show_player_stratz(account_id: int, limit: int, use_color: bool) -> None:
    query = """
    query($accountId:Long!, $take:Int!) {
      player(steamAccountId:$accountId) {
        matchCount
        winCount
        lastMatchDate
        steamAccount {
          id name seasonRank seasonLeaderboardRank countryCode profileUri isStratzPublic
        }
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
    print(color(f"\n  {name}", "1;35", use_color))
    print(f"  Steam account ID: {account_id}")
    rank_names = {1: "Herald", 2: "Guardian", 3: "Crusader", 4: "Archon",
                  5: "Legend", 6: "Ancient", 7: "Divine", 8: "Immortal"}
    if rank:
        medal = rank_names.get(int(rank) // 10, "Ранг не определён")
        stars = int(rank) % 10
        print(f"  Ранг: {medal}" + (f" · {stars} звёзд" if stars else ""))
    if profile.get("seasonLeaderboardRank"):
        print(f"  Место в таблице лидеров: #{profile['seasonLeaderboardRank']}")
    if profile.get("countryCode"):
        print(f"  Страна: {profile['countryCode']}")
    if profile.get("profileUri"):
        print(f"  Профиль: {profile['profileUri']}")
    total, wins = int(player.get("matchCount") or 0), int(player.get("winCount") or 0)
    if total:
        print(f"  Матчи: {total:,} · Победы: {wins:,} · Винрейт: {wins * 100 / total:.1f}%".replace(",", " "))

    names = get_stratz_heroes()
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


def show_player(account_id: int, limit: int, use_color: bool) -> None:
    try:
        show_player_stratz(account_id, limit, use_color)
    except OpenDotaError as stratz_error:
        print(f"STRATZ недоступен ({stratz_error}); переключаюсь на OpenDota.", file=sys.stderr)
        try:
            show_player_opendota(account_id, limit, use_color)
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {stratz_error} OpenDota: {opendota_error}") from opendota_error


def show_main_detector_opendota(account_id: int, use_color: bool) -> None:
    performance = get_json(f"players/{account_id}/heroes")
    names = get_hero_names()
    candidates = []
    seen = set()
    for hero in performance:
        hero_id = int(hero.get("hero_id") or 0)
        games = int(hero.get("games") or 0)
        wins = int(hero.get("win") or 0)
        if hero_id and games > 0:
            candidates.append((games, wins, hero_id))
            seen.add(hero_id)
    candidates.sort(key=lambda item: (-item[0], -(item[1] / item[0]), item[2]))
    rows = [[str(i), hero_name(hero_id, names), f"{games:,}".replace(",", " "),
             f"{wins * 100 / games:.1f}%"]
            for i, (games, wins, hero_id) in enumerate(candidates[:5], 1)]
    if len(rows) < 5:
        missing = sorted(((name, hero_id) for hero_id, name in names.items() if hero_id not in seen))
        for name, _hero_id in missing[:5 - len(rows)]:
            rows.append([str(len(rows) + 1), name, "0", "—"])
    while len(rows) < 5:
        rows.append([str(len(rows) + 1), "Недостаточно данных", "0", "—"])
    print(color(f"\n  ★ Мейн детектор · OpenDota · {account_id}", "1;33", use_color))
    print("  Топ-5 героев по матчам; резервные строки отмечены нулём.\n")
    print_table(["#", "Герой", "Матчи", "Винрейт"], rows[:5], use_color)


def show_main_detector(account_id: int, use_color: bool) -> None:
    query = """
    query($accountId:Long!) {
      constants { heroes { id displayName } }
      player(steamAccountId:$accountId) {
        steamAccount { name }
        heroesPerformance(request:{take:10000},take:200) {
          heroId matchCount winCount
        }
      }
    }
    """
    try:
        data = stratz_graphql(query, {"accountId": account_id})
        player = data.get("player")
        constants = data.get("constants") or {}
        if not player:
            raise OpenDotaError("STRATZ не нашёл профиль игрока.")
        names = {int(hero["id"]): hero["displayName"] for hero in constants.get("heroes", [])}
        performance = player.get("heroesPerformance") or []
        candidates = []
        seen = set()
        for hero in performance:
            hero_id = int(hero.get("heroId") or 0)
            games = int(hero.get("matchCount") or 0)
            wins = int(hero.get("winCount") or 0)
            if hero_id and games > 0:
                candidates.append((games, wins, hero_id))
                seen.add(hero_id)
        candidates.sort(key=lambda item: (-item[0], -(item[1] / item[0]), item[2]))
        rows = [[str(i), names.get(hero_id, f"ID {hero_id}"), f"{games:,}".replace(",", " "),
                 f"{wins * 100 / games:.1f}%"]
                for i, (games, wins, hero_id) in enumerate(candidates[:5], 1)]
        if len(rows) < 5:
            missing = sorted((name, hero_id) for hero_id, name in names.items() if hero_id not in seen)
            for name, _hero_id in missing[:5 - len(rows)]:
                rows.append([str(len(rows) + 1), name, "0", "—"])
        while len(rows) < 5:
            rows.append([str(len(rows) + 1), "Недостаточно данных", "0", "—"])

        player_name = (player.get("steamAccount") or {}).get("name") or f"Игрок {account_id}"
        print(color(f"\n  ★ Мейн детектор · {player_name}", "1;33", use_color))
        print("  Топ-5 героев по числу игр · винрейт рассчитан по победам STRATZ.\n")
        print_table(["#", "Герой", "Матчи", "Винрейт"], rows[:5], use_color)
        if not candidates:
            print("\n  По этому профилю пока нет статистики героев.")
    except OpenDotaError as stratz_error:
        print(f"STRATZ недоступен ({stratz_error}); переключаюсь на OpenDota.", file=sys.stderr)
        try:
            show_main_detector_opendota(account_id, use_color)
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {stratz_error} OpenDota: {opendota_error}") from opendota_error


def show_match_stratz(match_id: int, use_color: bool) -> None:
    query = """
    query($id:Long!) {
      match(id:$id) {
        id didRadiantWin durationSeconds startDateTime radiantKills direKills
        players {
          playerSlot steamAccount { id name } heroId position kills deaths assists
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
    print(color(f"\n  Матч {match_id}", "1;35", use_color))
    print(f"  Победитель: {color(winner, '32' if radiant_won else '31', use_color)}")
    print(f"  Длительность: {duration // 60}:{duration % 60:02d} · {format_date(match.get('startDateTime'))}")
    def score(value):
        return sum(value) if isinstance(value, list) else value if value is not None else "—"
    print(f"  Счёт: Radiant {score(match.get('radiantKills'))} : {score(match.get('direKills'))} Dire")
    names = get_stratz_heroes()
    rows = []
    for player in match.get("players") or []:
        slot = int(player.get("playerSlot") or 0)
        team = "Radiant" if slot < 128 else "Dire"
        account = player.get("steamAccount") or {}
        player_name = account.get("name") or (f"Игрок {account['id']}" if account.get("id") else "Аноним")
        position = str(player.get("position") or "").replace("POSITION_", "Pos ") or "—"
        rows.append([team, player_name[:24], position, hero_name(player.get("heroId"), names),
                     f"{player.get('kills', 0)}/{player.get('deaths', 0)}/{player.get('assists', 0)}",
                     str(player.get("goldPerMinute", "—")), str(player.get("experiencePerMinute", "—"))])
    if rows:
        print_table(["Команда", "Игрок", "Позиция", "Герой", "K/D/A", "GPM", "XPM"], rows, use_color)


def show_match(match_id: int, use_color: bool) -> None:
    try:
        show_match_stratz(match_id, use_color)
    except OpenDotaError as stratz_error:
        print(f"STRATZ недоступен ({stratz_error}); переключаюсь на OpenDota.", file=sys.stderr)
        try:
            show_match_opendota(match_id, use_color)
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {stratz_error} OpenDota: {opendota_error}") from opendota_error


def get_stratz_position_stats(position: int, hero_ids: list[int]) -> dict[int, list[int]]:
    query = """
    query($heroes:[Short!], $pos:[MatchPlayerPositionType!], $br:[RankBracket!]) {
      heroStats {
        winWeek(heroIds:$heroes, positionIds:$pos, bracketIds:$br, take:200) {
          heroId
          matchCount
          winCount
        }
      }
    }
    """
    data = stratz_graphql(query, {
        "heroes": hero_ids,
        "pos": [STRATZ_POSITIONS[position]],
        "br": ["IMMORTAL"],
    })
    rows = (data.get("heroStats") or {}).get("winWeek") or []
    return {
        int(row["heroId"]): [int(row.get("matchCount") or 0), int(row.get("winCount") or 0)]
        for row in rows
    }


def display_position(position: int, stats: dict[int, list[int]], names: dict[int, str], use_color: bool) -> None:
    ranked = [(wins / games, games, hero_id) for hero_id, (games, wins) in stats.items()
              if games >= META_MIN_MATCHES]
    ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
    title = "Все позиции" if position == 0 else f"Позиция {position}"
    print(color(f"\n  Топ-10 по винрейту · {title} · Immortal", "1;35", use_color))
    rows = []
    for number, (win_rate, games, hero_id) in enumerate(ranked[:10], 1):
        rows.append([str(number), hero_name(hero_id, names), f"{win_rate * 100:.1f}%", str(games)])
    if rows:
        print(f"  Минимум {META_MIN_MATCHES} игр на героя в выборке.\n")
        print_table(["#", "Герой", "Винрейт", "Матчи"], rows, use_color)
    else:
        print(f"  Недостаточно данных. В выборке нужно минимум {META_MIN_MATCHES} игр на героя.")


def show_meta(use_color: bool) -> None:
    try:
        patch_name, date_label = get_current_patch()
        patch_label = f"{patch_name} · {date_label}"
    except OpenDotaError:
        patch_label = "патч временно недоступен"
    print(color(f"\n  Мета STRATZ · {patch_label}", "1;35", use_color))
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

    positions = list(range(1, 6)) if selection == 0 else [selection]
    try:
        print("\n  Загружаю недельную статистику Immortal из STRATZ…")
        names = get_stratz_heroes()
        hero_ids = list(names)
        for position in positions:
            stats = get_stratz_position_stats(position, hero_ids)
            display_position(position, stats, names, use_color)
        print("\n  Ранг Immortal — приближение к 7000+ MMR, не строгий фильтр по точному рейтингу.")
    except OpenDotaError as error:
        print(f"\n  STRATZ недоступен ({error}); показываю общую мету OpenDota.", file=sys.stderr)
        print("  Запасной источник не фильтрует героев по позиции или MMR.")
        try:
            stats = get_json("heroStats")
        except OpenDotaError as opendota_error:
            raise OpenDotaError(f"STRATZ: {error} OpenDota: {opendota_error}") from opendota_error
        names = get_hero_names()
        ranked = []
        for hero in stats:
            games = int(hero.get("pub_pick") or 0)
            wins = int(hero.get("pub_win") or 0)
            if games >= 1000:
                ranked.append((wins / games, games, int(hero["id"])))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        rows = [[str(i), hero_name(hero_id, names), f"{rate * 100:.1f}%", f"{games:,}".replace(",", " ")]
                for i, (rate, games, hero_id) in enumerate(ranked[:10], 1)]
        print_table(["#", "Герой", "Винрейт", "Матчи"], rows, use_color)


def diagnose_apis(use_color: bool) -> bool:
    checks = [
        ("STRATZ", lambda: stratz_graphql("query { constants { heroes { id } } }")),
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
    line("  m  ★ Мейн детектор · 5 героев", featured=True)
    line("  1  Профиль игрока и последние матчи")
    line("  2  Подробности матча")
    line("  3  Мета по позициям")
    line("  4  Настройка API токенов")
    line("  5  Проверка подключения к API")
    line("  0  Выход")
    print("  ╰" + "─" * width + "╯")
    print(f"  {stratz_status}")


def interactive_shell(use_color: bool) -> int:
    while True:
        print_shell_menu(use_color)
        try:
            raw_choice = input("\n  Ваш выбор [m — мейн детектор]: ").strip()
            if raw_choice.lower() == "m":
                choice = -1
            else:
                try:
                    choice = int(raw_choice)
                except ValueError:
                    print("  Выберите пункт 0–5 или нажмите m.")
                    continue
                if not 0 <= choice <= 5:
                    print("  Выберите пункт 0–5 или нажмите m.")
                    continue
            if choice == 0:
                print("\n  До встречи!\n")
                return 0
            if choice == -1:
                account_id = input_number("  Steam account ID для мейн детектора: ", 1, 4_294_967_295)
                show_main_detector(account_id, use_color)
            elif choice == 1:
                account_id = input_number("  Steam account ID: ", 1, 4_294_967_295)
                limit = input_number("  Последних матчей [10]: ", 1, 20, default=10)
                show_player(account_id, limit, use_color)
            elif choice == 2:
                match_id = input_number("  Match ID: ", 1, 9_999_999_999)
                show_match(match_id, use_color)
            elif choice == 3:
                show_meta(use_color)
            elif choice == 4:
                configure_tokens(use_color)
            elif choice == 5:
                diagnose_apis(use_color)
        except (KeyboardInterrupt, EOFError):
            print("\n\n  Выход из opendota/shell.\n")
            return 0
        except OpenDotaError as error:
            print(f"\n  Ошибка: {error}", file=sys.stderr)
        input("\n  Enter — вернуться в меню...")


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="opendota/shell",
        description="Интерактивная консоль статистики Dota 2 на STRATZ и OpenDota",
    )
    subparsers = parser.add_subparsers(dest="command")
    player_parser = subparsers.add_parser("player", help="профиль и последние матчи игрока")
    player_parser.add_argument("account_id", type=int, help="Steam account_id (32-битный, не SteamID64)")
    player_parser.add_argument("--limit", type=int, default=10, help="количество матчей (1–20, по умолчанию 10)")
    main_parser = subparsers.add_parser("mains", aliases=["m"], help="мейн детектор: пять главных героев игрока")
    main_parser.add_argument("account_id", type=int, help="Steam account_id игрока")
    match_parser = subparsers.add_parser("match", help="таблица игроков и счёт матча")
    match_parser.add_argument("match_id", type=int)
    subparsers.add_parser("meta", help="выбор позиции и топ героев по винрейту")
    subparsers.add_parser("setup", help="настроить API токены")
    subparsers.add_parser("doctor", help="проверить STRATZ, OpenDota и Steam")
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
        elif args.command == "player":
            show_player(args.account_id, args.limit, use_color)
        elif args.command in ("mains", "m"):
            show_main_detector(args.account_id, use_color)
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

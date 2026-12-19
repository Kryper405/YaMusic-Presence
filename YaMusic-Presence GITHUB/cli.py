"""Яндекс Музыка → Discord. Запуск: python main.py"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from settings import DEFAULT_CLIENT_ID

ROOT = Path(__file__).resolve().parent
BROWSERS = ('Google Chrome', 'Safari')


def read_track(browser):
    # Передаём JS аргументом, без интерполяции в AppleScript.
    command = 'do JavaScript js in t' if browser == 'Safari' else 'execute t javascript js'
    script = f'''on run argv
set js to item 1 of argv
tell application "{browser}"
if not running then return "null"
repeat with w in windows
repeat with t in tabs of w
set u to URL of t
if u starts with "https://music.yandex.ru/" or u starts with "https://music.yandex.com/" or u starts with "https://music.yandex.kz/" or u starts with "https://music.yandex.by/" then
return {command}
end if
end repeat
end repeat
end tell
return "null"
end run'''
    result = subprocess.run(
        ['osascript', '-e', script, (ROOT / 'player.js').read_text()],
        capture_output=True, text=True, timeout=30,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip())
    return json.loads(result.stdout.strip() or 'null')


def presence_data(track):
    if not track or not track.get('playing') or not track.get('title'):
        return None
    # Discord требует минимум два символа в некоторых текстовых полях.
    def label(value):
        value = str(value).strip()[:128]
        return value if len(value) >= 2 else value + ' ♪'
    data = dict(details=label(track['title']), state=label(track.get('artist') or 'Яндекс Музыка'))
    cover = track.get('cover', '')
    if cover.startswith('https://'):
        data.update(large_image=cover, large_text='Яндекс Музыка')
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--browser', choices=BROWSERS, default='Google Chrome')
    parser.add_argument('--client-id', help='Application ID из Discord Developer Portal')
    args = parser.parse_args()
    if sys.platform != 'darwin':
        parser.error('Эта версия предназначена для macOS.')
    try:
        from pypresence import Presence
        from pypresence.types import ActivityType
    except ImportError:
        print('Установи зависимость: python -m pip install -r requirements.txt')
        return 1
    config_file = ROOT / 'config.json'
    try:
        config = json.loads(config_file.read_text()) if config_file.exists() else {}
        if not isinstance(config, dict):
            config = {}
    except (OSError, ValueError):
        print('Файл настроек повреждён. Введи Application ID заново.')
        config = {}
    client_id = str(args.client_id or DEFAULT_CLIENT_ID).strip()
    if not client_id:
        try:
            client_id = input('Вставь Discord Application ID: ').strip()
        except EOFError:
            print('В этой консоли недоступен ввод. Запусти Start.command или укажи --client-id APPLICATION_ID.')
            return 1
    if not client_id.isdecimal() or not 17 <= len(client_id) <= 22:
        print('Нужен числовой Application ID, не токен.')
        return 1
    config_file.write_text(json.dumps({'client_id': client_id}, indent=2))
    rpc = None
    previous = object()
    print(f'Браузер: {args.browser}. Остановка: Ctrl+C. Проверка каждые 15 секунд.')
    try:
        while True:
            try:
                track = read_track(args.browser)
                data = presence_data(track)
                if rpc is None:
                    rpc = Presence(client_id)
                    rpc.connect()
                    previous = object()
                if data != previous:
                    if data:
                        rpc.update(activity_type=ActivityType.LISTENING, **data)
                        print(f"Слушаешь: {track['artist']} — {track['title']}")
                    else:
                        rpc.clear()
                        print('Пауза, вкладка закрыта или песня пока не распознана.')
                    previous = data
            except Exception as exc:
                print(f'Не удалось обновить статус: {exc}')
                if rpc:
                    try:
                        rpc.clear()
                    except Exception:
                        pass
                    try:
                        rpc.close()
                    except Exception:
                        pass
                rpc = None
                print('Проверь Discord, разрешения браузера и macOS. Повтор через 15 секунд.')
            time.sleep(15)
    except KeyboardInterrupt:
        print('\nОстановлено.')
    finally:
        if rpc:
            try:
                rpc.clear()
            except Exception:
                pass
            try:
                rpc.close()
            except Exception:
                pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

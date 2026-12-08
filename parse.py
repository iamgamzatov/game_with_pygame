import html
import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests
from bs4 import BeautifulSoup as BS

BOT_TOKEN = 'tg token'
CHAT_ID = 'tg acc'

URL = 'https://lalafo.kg/bishkek/kompyutery/zapchasti-dlya-kompyutera/video-i-zvukovye-karty'
SEEN_FILE = 'seen_ads.json'
MAX_AGE_HOURS = 3
STOP_WORDS = ('скупк', 'скупа', 'куплю', 'купим', 'покупаем')
BISHKEK_TZ = timezone(timedelta(hours=6))

HEADERS = {
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:161.0) Gecko/20100101 Firefox/161.0'
}

def now_str():
    return datetime.now(BISHKEK_TZ).strftime('%H:%M:%S')

def today_str():
    return datetime.now(BISHKEK_TZ).strftime('%d.%m.%Y')

def parse_date(date_str):
    try:
        return datetime.strptime(date_str, '%d.%m.%Y / %H:%M').replace(tzinfo=BISHKEK_TZ)
    except ValueError:
        return datetime.min.replace(tzinfo=BISHKEK_TZ)

def is_fresh(date_str, max_hours=MAX_AGE_HOURS):
    ad_dt = parse_date(date_str)
    if ad_dt.year == 1:
        return True
    return (datetime.now(BISHKEK_TZ) - ad_dt) <= timedelta(hours=max_hours)

def load_seen():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return {url: {'status': 'старая база'} for url in data}
            return data
    return {}

def save_seen(seen_ads):
    with open(SEEN_FILE, 'w', encoding='utf-8') as f:
        json.dump(seen_ads, f, ensure_ascii=False, indent=2)

def send_telegram(session, text):
    api_url = f'https://api.telegram.org/bot{BOT_TOKEN}/sendMessage'
    payload = {
        'chat_id': CHAT_ID,
        'text': text,
        'parse_mode': 'HTML',
        'disable_web_page_preview': False
    }
    resp = session.post(api_url, json=payload, timeout=10)
    resp.raise_for_status()

def format_msg(ad, prefix=''):
    header = f"{prefix}\n" if prefix else ""
    return (
        f"{header}"
        f"<b>{html.escape(ad['title'])}</b>\n"
        f"Цена: <b>{html.escape(ad['price'])}</b>\n"
        f"Дата: {html.escape(ad['date'])}\n"
        f"{ad['url']}"
    )

def get_data(html_text):
    bs = BS(html_text, features='html.parser')
    items = bs.find_all('article')
    lalafo_list = []

    for item in items:
        link_tag = item.select_one('a[class*="adTileHorizontalHeaderLinkTitle"]')
        if not link_tag:
            continue

        title = link_tag.get_text(strip=True)
        href = link_tag.get('href', '')

        if any(word in title.lower() for word in STOP_WORDS):
            continue

        subheadings = item.find_all('p', attrs={'data-component': 'lf-subheading'})
        price = subheadings[1].get_text(strip=True) if len(subheadings) > 1 else 'Не указана'

        date_tag = item.find('span', class_='ad-meta-info-default__time')
        date = date_tag.get_text(strip=True) if date_tag else 'Без даты'

        lalafo_list.append({
            'title': title,
            'price': price,
            'date': date,
            'url': f'https://lalafo.kg{href}'
        })

    # Выстраиваем все карточки строго от новых к старым поверх разметки сайта
    lalafo_list.sort(key=lambda ad: parse_date(ad['date']), reverse=True)
    return lalafo_list

def parsing_lalafo(session):
    response = session.get(URL, params={'sort_by': 'newest'}, timeout=10)
    if response.status_code == 200:
        return get_data(response.text)
    raise Exception(f'Ошибка парсинга! Код: {response.status_code}')

def watch_new_ads(interval=25):
    session = requests.Session()
    session.headers.update(HEADERS)
    seen_ads = load_seen()
    is_first_run = len(seen_ads) == 0

    today = today_str()
    today_sent = 0

    for ad in parsing_lalafo(session):
        if ad['url'] not in seen_ads:
            if ad['date'].startswith(today):
                seen_ads[ad['url']] = {
                    'title': ad['title'],
                    'price': ad['price'],
                    'date': ad['date'],
                    'status': 'отправлено в ТГ'
                }
                send_telegram(session, format_msg(ad, prefix=f"За сегодня ({today}):"))
                print(f"[Сегодня -> ТГ] {ad['date']} | {ad['price']} | {ad['title']}")
                today_sent += 1
                time.sleep(0.3)
            else:
                seen_ads[ad['url']] = {
                    'title': ad['title'],
                    'price': ad['price'],
                    'date': ad['date'],
                    'status': 'база'
                }
                print(f"[База] {ad['date']} | {ad['price']} | {ad['title']}")

    save_seen(seen_ads)

    if is_first_run:
        send_telegram(
            session,
            f"Бот запущен (Бишкек). В базу записано: {len(seen_ads)}, отправлено за {today}: {today_sent}"
        )

    print(f"\n[{now_str()}] Отслеживание запущено (проверка каждые {interval} сек)...\n")

    while True:
        time.sleep(interval)
        try:
            new_found = False
            for ad in parsing_lalafo(session):
                if ad['url'] not in seen_ads:
                    new_found = True

                    if not is_fresh(ad['date']) and not ad['date'].startswith(today_str()):
                        seen_ads[ad['url']] = {
                            'title': ad['title'],
                            'price': ad['price'],
                            'date': ad['date'],
                            'status': 'пропущено (старое VIP)'
                        }
                        print(f"[{now_str()}] Пропущено старое VIP: {ad['date']} | {ad['price']} | {ad['title']}")
                        continue

                    seen_ads[ad['url']] = {
                        'title': ad['title'],
                        'price': ad['price'],
                        'date': ad['date'],
                        'status': 'отправлено в ТГ'
                    }
                    send_telegram(session, format_msg(ad))
                    print(f"[{now_str()}] Отправлено в ТГ: {ad['date']} | {ad['price']} | {ad['title']}")

            if new_found:
                save_seen(seen_ads)

        except requests.exceptions.RequestException as e:
            print(f"[{now_str()}] Сетевая ошибка: {e}")
        except Exception as e:
            print(f"[{now_str()}] Ошибка при проверке: {e}")

if __name__ == '__main__':
    watch_new_ads(interval=25)
#!/usr/bin/env python3
"""
Tailscale Node Key и API Token Expiration Monitor
Проверяет истечение срока действия node key для всех устройств и API токена через API.
"""

import os
import requests
import logging
from logging.handlers import RotatingFileHandler
from datetime import datetime, timezone
from dotenv import load_dotenv
load_dotenv()

TAILSCALE_API_TOKEN = os.getenv('TAILSCALE_API_TOKEN')
TELEGRAM_BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN')
TELEGRAM_CHAT_ID = os.getenv('TELEGRAM_CHAT_ID')
LOG_LEVEL = os.getenv('LOG_LEVEL', 'INFO').upper()
LOG_PATH = os.getenv('LOG_PATH', 'log')
API_TOKEN_WARNING_DAYS = os.getenv('API_TOKEN_WARNING_DAYS', 5)
API_TOKEN_WARNING_DAYS = int(API_TOKEN_WARNING_DAYS)
NODE_KEY_WARNING_DAYS = os.getenv('NODE_KEY_WARNING_DAYS', 5)
NODE_KEY_WARNING_DAYS = int(NODE_KEY_WARNING_DAYS)
TAILNET = os.getenv('TAILNET', '-')
TAILSCALE_TZ = os.getenv('TAILSCALE_TZ', 'UTC')
# Константы
TAILSCALE_API_BASE = "https://api.tailscale.com/api/v2"

def get_timezone():
    """Возвращает timezone объект на основе переменной окружения TAILSCALE_TZ"""
    try:
        if TAILSCALE_TZ.upper() == 'UTC':
            return timezone.utc
        else:
            import pytz
            return pytz.timezone(TAILSCALE_TZ)
    except (ImportError, AttributeError):
        print(f"Предупреждение: не удалось загрузить timezone '{TAILSCALE_TZ}', используется UTC")
        return timezone.utc
    except Exception as e:
        print(f"Предупреждение: ошибка при загрузке timezone '{TAILSCALE_TZ}': {e}, используется UTC")
        return timezone.utc


class TelegramLogHandler(logging.Handler):
    """Кастомный обработчик для отправки ошибок в Telegram"""
    
    def __init__(self, bot_token, chat_id):
        super().__init__()
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.setLevel(logging.ERROR)  # Отправляем только ERROR и CRITICAL
        
    def emit(self, record):
        """Отправляет сообщение об ошибке в Telegram"""
        try:
            log_entry = self.format(record)
            self.send_telegram_message(f"🚨 <b>Ошибка в скрипте Tailscale Monitor</b>\n\n{log_entry}")
        except Exception as e:
            # Если не удалось отправить в Telegram, пишем в консоль
            print(f"Не удалось отправить ошибку в Telegram: {e}")
    
    def send_telegram_message(self, message):
        """Отправляет сообщение в Telegram"""
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload = {
            'chat_id': self.chat_id,
            'text': message,
            'parse_mode': 'HTML'
        }
        response = requests.post(url, data=payload, timeout=10)
        response.raise_for_status()

def setup_logging():
    """Настройка системы логирования с ротацией файлов"""

    logger = logging.getLogger()
    
    log_level = getattr(logging, LOG_LEVEL, logging.INFO)
    logger.setLevel(log_level)
    
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s | %(filename)s@%(name)s:%(lineno)d | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # Создаем каталог для логов если не существует
    log_dir = LOG_PATH
    os.makedirs(log_dir, exist_ok=True)
    log_file = os.path.join(log_dir, 'ts-runmon.log')
    
    # FileHandler с ротацией (макс. 5MB, макс. 3 файла)
    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=5*1024*1024,  # 5 MB
        backupCount=3,
        encoding='utf-8'
    )
    file_handler.setLevel(log_level)
    file_handler.setFormatter(formatter)
    
    # Добавляем файловый обработчик
    logger.addHandler(file_handler)
    
    # Добавляем Telegram handler для ошибок
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        telegram_handler = TelegramLogHandler(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)
        telegram_handler.setFormatter(formatter)
        logger.addHandler(telegram_handler)
        logger.debug("Telegram handler для ошибок добавлен")
    else:
        logger.warning("Telegram token или chat id не указаны, ошибки не будут отправляться в Telegram")
    
    # В режиме DEBUG добавляем также вывод в консоль
    if LOG_LEVEL == 'DEBUG':
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.DEBUG)
        console_formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
        console_handler.setFormatter(console_formatter)
        logger.addHandler(console_handler)
        logger.debug("Режим DEBUG: логирование в консоль и файл")
    else:
        logger.info("Режим INFO: логирование только в файл")
    
    return logger

# Инициализируем логирование
logger = setup_logging()

def send_telegram_message(message):
    """Отправляет сообщение в Telegram."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        'chat_id': TELEGRAM_CHAT_ID,
        'text': message,
        'parse_mode': 'HTML'
    }
    try:
        response = requests.post(url, data=payload, timeout=10)
        response.raise_for_status()
        logger.info("Уведомление в Telegram отправлено успешно")
        return True
    except requests.exceptions.RequestException as e:
        logger.error(f"Ошибка отправки в Telegram: {e}")
        return False


def get_api_token_expiry():
    """
    получение информации о сроке действия токена через список ключей 
    Возвращает самую раннюю дату истечения среди всех активных API ключей
    """
    url = f"{TAILSCALE_API_BASE}/tailnet/{TAILNET}/keys"
    headers = {'Authorization': f'Bearer {TAILSCALE_API_TOKEN}'}
    # print('=>>>',headers)
    try:
        logger.debug("Запрос информации о API токене через список ключей...")
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        keys_data = response.json()
        
        logger.debug(f"Получено ключей: {len(keys_data.get('keys', []))}")
        
        # Находим все активные API ключи и выбираем тот, что истечет раньше
        keys = keys_data.get('keys', [])
        active_api_keys = []
        
        for key in keys:
            key_type = key.get('keyType')
            if not key.get('revoked') and not key.get('expired') and key_type == 'api':
                expiry_str = key.get('expires')
                if expiry_str:
                    expiry_date = datetime.fromisoformat(expiry_str.replace('Z', '+00:00'))
                    key_name = key.get('description', 'Без имени')
                    active_api_keys.append({
                        'name': key_name,
                        'expiry': expiry_date
                    })
                    logger.debug(f"Найден активный API ключ '{key_name}' с истечением: {expiry_date}")
        
        if not active_api_keys:
            logger.warning("Не найдено активных API токенов в списке ключей")
            return None
        
        # Сортируем по дате истечения и берем самую раннюю
        active_api_keys.sort(key=lambda x: x['expiry'])
        earliest_expiry = active_api_keys[0]['expiry']
        earliest_key_name = active_api_keys[0]['name']
        
        logger.info(f"Найдено {len(active_api_keys)} активных API ключей. Ближайший срок истечения у '{earliest_key_name}': {earliest_expiry}")
        
        # Если есть ключи с истечением позже warning периода, не считаем это проблемой
        for key_info in active_api_keys:
            days_until_expiry = (key_info['expiry'] - datetime.now(get_timezone())).days
            if days_until_expiry > API_TOKEN_WARNING_DAYS:
                logger.info(f"Найден API ключ '{key_info['name']}' со сроком действия {days_until_expiry} дней, уведомление не требуется")
                return None
        
        return {'expiry': earliest_expiry, 'name': earliest_key_name}
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Ошибка при альтернативном запросе информации о API токене: {e}")
        return None

def check_api_token_expiry():
    """
    Проверяет срок действия API токена через Tailscale API
    """
    logger.info("🔐 Проверка срока действия API токена...")
    
    api_token_info = get_api_token_expiry()
    
    # Если None - значит есть API ключи с хорошим сроком действия, уведомление не требуется
    if not api_token_info:
        logger.info("Все API ключи в порядке или найдены ключи с длительным сроком действия")
        return True

    try:
        api_token_exp_date = api_token_info['expiry']
        api_token_name = api_token_info['name']
        
        today = datetime.now(get_timezone())
        days_until_api_expiry = (api_token_exp_date - today).days
        
        logger.debug(f"API токен '{api_token_name}' истечет через {days_until_api_expiry} дней (дата: {api_token_exp_date.strftime('%d.%m.%Y')})")
        
        if days_until_api_expiry <= API_TOKEN_WARNING_DAYS:
            message = (
                f"🔐 <b>Срок действия API токена сети TAILSCALE истекает</b>\n\n"
                f"Ключ: <code>{api_token_name}</code>\n"
                f"Срок действия истечет через: <b>{days_until_api_expiry} дней</b>\n"
                f"Дата истечения: <b>{api_token_exp_date.strftime('%d.%m.%Y')}</b>\n\n"
                f"⚠️ <a href='https://login.tailscale.com/admin/settings/keys'>Обновите API токен чтобы скрипт продолжал работать</a>\n"
                f"<tg-spoiler>Новый токен надо вставить в <code>~/bin/.env</code> файл</tg-spoiler>\n\n"
               
            )
            if send_telegram_message(message):
                logger.info(f"Уведомление об истечении API токена '{api_token_name}' отправлено ({days_until_api_expiry} дней)")
                return True
            else:
                return False
        else:
            logger.info(f"API токен '{api_token_name}' истечет через {days_until_api_expiry} дней, уведомление не требуется")
            return True
            
    except Exception as e:
        logger.error(f"Ошибка при проверке срока действия API токена: {e}")
        return False

def check_devices_key_expiry():
    """
    Получает список устройств и проверяет срок действия node key для каждого.
    """
    url = f"{TAILSCALE_API_BASE}/tailnet/{TAILNET}/devices"
    headers = {'Authorization': f'Bearer {TAILSCALE_API_TOKEN}'}

    try:
        logger.debug("Запрос списка устройств...")
        response = requests.get(url, headers=headers, timeout=10)
        response.raise_for_status()
        devices_data = response.json()
        devices = devices_data.get('devices', [])
        
        logger.info(f"Успешно получено устройств: {len(devices)}")
        logger.debug(f"Детали устройств: {devices}")

        notifications_sent = 0
        today = datetime.now(get_timezone()).replace(hour=0, minute=0, second=0, microsecond=0)

        for device in devices:
            ts_user = device.get('user', 'NoName')
            ts_user = ts_user.split('@')[0]
            device_name = device.get('name', 'Без имени')
            device_name = f"{device_name.split('.')[0]}/{ts_user}"
            
            key_expiry_disabled = device.get('keyExpiryDisabled', False)
            
            logger.debug(f"Проверка устройства: {device_name}")
            logger.debug(f"Параметры устройства {device_name}: keyExpiryDisabled={key_expiry_disabled}")

            # Пропускаем устройства с отключенным сроком действия ключа
            if key_expiry_disabled:
                logger.info(f"Устройство '{device_name}': срок действия ключа отключен, проверка пропущена.")
                continue

            expiry_timestamp = device.get('expires')
            if not expiry_timestamp:
                logger.warning(f"Устройство '{device_name}': не удалось получить дату истечения срока ключа.")
                continue

            # Преобразуем строку в дату
            try:
                expiry_date = datetime.fromisoformat(expiry_timestamp.replace('Z', '+00:00'))
                logger.debug(f"Устройство '{device_name}': дата истечения ключа - {expiry_date}")
            except ValueError as e:
                logger.error(f"Устройство '{device_name}': ошибка формата даты '{expiry_timestamp}': {e}")
                continue

            # Рассчитываем разницу в днях
            days_until_expiry = (expiry_date - today).days
            logger.debug(f"Устройство '{device_name}': до истечения срока {days_until_expiry} дней")

            # Проверяем, истекает ли срок действия менее чем через NODE_KEY_WARNING_DAYS дней
            if 0 <= days_until_expiry <= NODE_KEY_WARNING_DAYS:
                message = (
                    f"⚠️ <b>Предупреждение об истечении срока ключа устройства</b>\n"
                    f"Устройство: <code>{device_name}</code>\n"
                    f"Срок действия ключа истечет через: <b>{days_until_expiry} дней</b>\n"
                    f"Дата истечения срока: <b>{expiry_date.strftime('%d.%m.%Y')}</b>\n"
                    "----------------------------------------------------------------------------\n"
                    f"<blockquote>Нужно переподключить устройство к <a href='https://login.tailscale.com/admin/machines'>tailnet</a> или отключить <b>Enable key expiry</b></blockquote>"
                )
                if send_telegram_message(message):
                    logger.info(f"Уведомление для устройства '{device_name}' отправлено.")
                    notifications_sent += 1
            else:
                logger.info(f"Устройство '{device_name}': до истечения срока {days_until_expiry} дней, уведомление не требуется.")

        logger.info(f"Проверка устройств завершена. Отправлено уведомлений: {notifications_sent}")
        return True

    except requests.exceptions.RequestException as e:
        logger.error(f"Ошибка при запросе к Tailscale API: {e}")
        return False

def main():
    """
    Основная функция - выполняет все проверки
    """
    try:
        logger.info("=" * 50)
        logger.info("Запуск проверки ключей Tailscale")
        
        # Проверяем срок действия API токена
        api_check_result = check_api_token_expiry()
        
        # Проверяем сроки действия node key устройств
        devices_check_result = check_devices_key_expiry()
        
        logger.info("Все проверки завершены")
        logger.info("=" * 50)
        return api_check_result and devices_check_result
        
    except Exception as e:
        logger.error(f"Критическая ошибка в главной функции: {e}")
        return False

if __name__ == "__main__":
    main()
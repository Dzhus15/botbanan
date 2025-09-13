import os
import logging
import threading
import asyncio
import signal
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from typing import cast
from concurrent.futures import ThreadPoolExecutor

from telegram.ext import (
    Application, CommandHandler, MessageHandler, 
    CallbackQueryHandler, filters
)
# Удален импорт неиспользуемого WebhookServer

# Импорты локальных модулей
from config import TELEGRAM_TOKEN, validate_config, ADMIN_ID, logger, USE_TELEGRAM_WEBHOOK, DEPLOYED_URL

# 🛡️ КРИТИЧЕСКАЯ ЗАЩИТА: Переопределяем Bot.set_webhook для блокировки когда USE_TELEGRAM_WEBHOOK=false
from telegram import Bot
original_set_webhook = Bot.set_webhook

async def protected_set_webhook(self, *args, **kwargs):
    """Защищенная версия set_webhook которая блокирует вызовы когда USE_TELEGRAM_WEBHOOK=false"""
    if not USE_TELEGRAM_WEBHOOK:
        logger.error(f"🚫 КРИТИЧНО: Заблокирован вызов Bot.set_webhook при USE_TELEGRAM_WEBHOOK=false! args={args[:1]} kwargs={list(kwargs.keys())}")
        raise Exception("Bot.set_webhook ЗАБЛОКИРОВАН - USE_TELEGRAM_WEBHOOK=false")
    logger.info(f"🔧 Разрешен вызов Bot.set_webhook (USE_TELEGRAM_WEBHOOK=true)")
    return await original_set_webhook(self, *args, **kwargs)

# Заменяем метод на нашу защищенную версию
Bot.set_webhook = protected_set_webhook
logger.info(f"🛡️ ЗАЩИТА АКТИВИРОВАНА: Bot.set_webhook переопределен (USE_TELEGRAM_WEBHOOK={USE_TELEGRAM_WEBHOOK})")
from database import init_database
from handlers.basic_commands import start_command, help_command, balance_command, admin_command
from handlers.generation_commands import video_command, image_command, start_figure_command, handle_prompt_input, user_states, handle_figure_image_upload
from handlers.payment_commands import buy_command, handle_buy_callback
from handlers.admin_commands import (
    handle_admin_callback, handle_broadcast_message, 
    handle_add_tokens_message, cancel_admin_action, broadcast_state
)
from handlers.webhook_handler import manual_check_payments
from handlers.menu_handlers import handle_menu_callback

def run_async_safe(coro):
    """
    Безопасный запуск асинхронного кода в production и development среде.
    Проверяет наличие запущенного event loop и использует подходящий метод.
    """
    try:
        # Проверяем, есть ли уже запущенный event loop
        loop = asyncio.get_running_loop()
        logger.info("Обнаружен запущенный event loop, создаем task")
        
        # Event loop уже запущен - создаем task в текущем loop
        return loop.create_task(coro)
            
    except RuntimeError:
        # Event loop не запущен - можем использовать asyncio.run
        logger.info("Event loop не запущен, используем asyncio.run")
        return asyncio.run(coro)

# Whitelist безопасных расширений файлов
ALLOWED_IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

def validate_yookassa_webhook(webhook_data):
    """Базовая валидация webhook от ЮKassa"""
    try:
        # Проверяем основную структуру
        if not isinstance(webhook_data, dict):
            logger.warning("YooKassa webhook: некорректная структура данных")
            return False
        
        # Проверяем обязательные поля
        event = webhook_data.get('event')
        if not event:
            logger.warning("YooKassa webhook: отсутствует поле 'event'")
            return False
        
        # Проверяем допустимые события
        allowed_events = ['payment.succeeded', 'payment.canceled', 'payment.waiting_for_capture']
        if event not in allowed_events:
            logger.warning(f"YooKassa webhook: неизвестное событие '{event}'")
            return False
        
        # Проверяем объект платежа
        payment_object = webhook_data.get('object')
        if not payment_object or not isinstance(payment_object, dict):
            logger.warning("YooKassa webhook: отсутствует или некорректен объект платежа")
            return False
        
        # Проверяем ID платежа
        payment_id = payment_object.get('id')
        if not payment_id or not isinstance(payment_id, str):
            logger.warning("YooKassa webhook: отсутствует или некорректен ID платежа")
            return False
        
        # Дополнительная проверка статуса для успешного платежа
        if event == 'payment.succeeded':
            status = payment_object.get('status')
            if status != 'succeeded':
                logger.warning(f"YooKassa webhook: несоответствие события и статуса: {event} / {status}")
                return False
        
        logger.info(f"YooKassa webhook валидация пройдена: {event} для платежа {payment_id}")
        return True
        
    except Exception as e:
        logger.error(f"Ошибка валидации YooKassa webhook: {e}")
        return False

def safe_path_join(base_dir, user_path):
    """
    Безопасное объединение путей с защитой от path traversal атак
    """
    try:
        # Удаляем начальные слэши и нормализуем путь
        user_path = user_path.lstrip('/')
        
        # Проверяем на опасные символы и паттерны
        if '..' in user_path or user_path.startswith('/') or '\\' in user_path:
            logger.warning(f"Подозрительный путь отклонен: {user_path}")
            return None
        
        # Создаем абсолютные пути
        base = Path(base_dir).resolve()
        target = (base / user_path).resolve()
        
        # Проверяем что целевой путь остается внутри базовой директории
        if not str(target).startswith(str(base) + os.sep):
            logger.warning(f"Path traversal попытка отклонена: {user_path} -> {target}")
            return None
        
        # Проверяем расширение файла
        if target.suffix.lower() not in ALLOWED_IMAGE_EXTENSIONS:
            logger.warning(f"Недопустимое расширение файла: {target.suffix}")
            return None
        
        # Проверяем что файл существует и это действительно файл
        if not target.exists() or not target.is_file():
            return None
            
        return target
        
    except Exception as e:
        logger.error(f"Ошибка в safe_path_join: {e}")
        return None

class ImageHandler(SimpleHTTPRequestHandler):
    """Безопасный обработчик для раздачи изображений и webhook ЮKassa"""
    
    # Глобальная переменная для хранения telegram_app
    telegram_app = None
    # Глобальная переменная для хранения event loop
    app_loop = None
    # Глобальная переменная для хранения HTTP сервера
    http_server = None
    
    def do_GET(self):
        if self.path.startswith('/images/'):
            # Безопасно извлекаем имя файла из URL
            requested_path = self.path[8:]  # Убираем /images/
            
            # Используем безопасную функцию для получения файла
            safe_file_path = safe_path_join('temp_images', requested_path)
            
            if safe_file_path is not None:
                try:
                    self.send_response(200)
                    
                    # Определяем MIME тип на основе расширения
                    suffix = safe_file_path.suffix.lower()
                    if suffix == '.png':
                        self.send_header('Content-Type', 'image/png')
                    elif suffix in ['.jpg', '.jpeg']:
                        self.send_header('Content-Type', 'image/jpeg')
                    elif suffix == '.webp':
                        self.send_header('Content-Type', 'image/webp')
                    elif suffix == '.gif':
                        self.send_header('Content-Type', 'image/gif')
                    else:
                        # Fallback для других изображений
                        self.send_header('Content-Type', 'image/png')
                    
                    # Добавляем безопасные CORS заголовки
                    self.send_header('Access-Control-Allow-Origin', '*')
                    self.send_header('Access-Control-Allow-Methods', 'GET')
                    # Добавляем заголовки безопасности
                    self.send_header('X-Content-Type-Options', 'nosniff')
                    self.send_header('X-Frame-Options', 'DENY')
                    
                    self.end_headers()
                    
                    # Безопасно отправляем файл
                    with open(safe_file_path, 'rb') as f:
                        self.wfile.write(f.read())
                        
                except Exception as e:
                    logger.error(f"Ошибка при отправке файла {safe_file_path}: {e}")
                    self.send_response(500)
                    self.end_headers()
                    self.wfile.write(b'Internal server error')
            else:
                # Логируем подозрительные запросы
                logger.warning(f"Отклонен подозрительный запрос изображения: {requested_path}")
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b'Image not found')
        elif self.path == '/health':
            # Health check endpoint
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"status": "healthy", "message": "Server is running"}')
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'Not found')
            
    def do_POST(self):
        # Логируем все POST запросы для отладки
        logger.info(f"📨 Получен POST запрос на {self.path} от {self.client_address[0]}")
        
        if self.path == '/webhook/yookassa':
            try:
                # Читаем данные запроса
                content_length = int(self.headers.get('Content-Length', 0))
                post_data = self.rfile.read(content_length)
                
                # Парсим JSON
                import json
                webhook_data = json.loads(post_data.decode('utf-8'))
                
                logger.info(f"✅ Получен webhook от ЮKassa: {webhook_data.get('event', 'неизвестный')}")
                logger.info(f"📦 Webhook данные: payment_id={webhook_data.get('object', {}).get('id', 'unknown')}")
                
                # Валидируем webhook данные
                if not validate_yookassa_webhook(webhook_data):
                    logger.warning("YooKassa webhook не прошел валидацию")
                    self.send_response(400)
                    self.send_header('Content-Type', 'application/json')
                    self.end_headers()
                    self.wfile.write(b'{"error": "invalid webhook data"}')
                    return
                
                # Обрабатываем webhook в отдельном потоке
                from handlers.webhook_handler import handle_yookassa_webhook
                import threading
                
                def process_webhook():
                    try:
                        import asyncio
                        # Получаем Telegram application из класса  
                        if ImageHandler.telegram_app:
                            app = ImageHandler.telegram_app
                            # Создаем новый event loop для обработки
                            loop = asyncio.new_event_loop()
                            asyncio.set_event_loop(loop)
                            try:
                                # Передаем None в качестве контекста, т.к. обработчик webhook должен сам создавать бот
                                loop.run_until_complete(handle_yookassa_webhook(webhook_data, None))
                            finally:
                                loop.close()
                        else:
                            logger.error("Telegram application не найден")
                    except Exception as e:
                        logger.error(f"Ошибка обработки webhook: {e}")
                
                webhook_thread = threading.Thread(target=process_webhook, daemon=False)
                webhook_thread.start()
                
                # Отправляем быстрый ответ ЮKassa
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"status": "ok"}')
                
            except Exception as e:
                logger.error(f"Ошибка webhook: {e}")
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b'{"error": "webhook processing failed"}')
        elif self.path == '/webhook/telegram':
            # КРИТИЧЕСКИ ВАЖНО: Проверяем флаг USE_TELEGRAM_WEBHOOK перед обработкой
            # Это предотвращает подделку Telegram обновлений злоумышленниками
            if not USE_TELEGRAM_WEBHOOK:
                logger.warning(f"Попытка доступа к /webhook/telegram, но USE_TELEGRAM_WEBHOOK=false. Возвращаем 404.")
                self.send_response(404)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"error": "telegram webhook disabled"}')
                return
                
            try:
                # Читаем данные запроса
                content_length = int(self.headers.get('Content-Length', 0))
                post_data = self.rfile.read(content_length)
                
                # Парсим JSON
                import json
                update_data = json.loads(post_data.decode('utf-8'))
                
                logger.info(f"Получен update от Telegram (webhook включен)")
                
                # Обрабатываем update в отдельном потоке
                import threading
                
                def process_telegram_update():
                    try:
                        import asyncio
                        from telegram import Update
                        
                        if ImageHandler.telegram_app:
                            app = ImageHandler.telegram_app
                            # Создаем объект Update из данных
                            update = Update.de_json(update_data, app.bot)
                            if update:
                                # Используем сохраненный event loop или пытаемся получить текущий
                                loop = ImageHandler.app_loop
                                if not loop:
                                    # Пытаемся получить loop из приложения
                                    try:
                                        loop = app.loop
                                    except AttributeError:
                                        # Если нет app.loop, пытаемся получить текущий
                                        try:
                                            loop = asyncio.get_running_loop()
                                        except RuntimeError:
                                            logger.error("Не удалось получить event loop для Telegram update")
                                            return
                                
                                if loop and not loop.is_closed():
                                    future = asyncio.run_coroutine_threadsafe(
                                        app.process_update(update),
                                        loop
                                    )
                                    # Ждем завершения с таймаутом
                                    future.result(timeout=30)
                                else:
                                    logger.error("Event loop недоступен или закрыт")
                            else:
                                logger.warning("Не удалось создать объект Update")
                        else:
                            logger.error("Telegram application не найден")
                    except Exception as e:
                        logger.error(f"Ошибка обработки Telegram update: {e}")
                
                telegram_thread = threading.Thread(target=process_telegram_update, daemon=False)
                telegram_thread.start()
                
                # Отправляем быстрый ответ Telegram
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.end_headers()
                self.wfile.write(b'{"ok": true}')
                
            except Exception as e:
                logger.error(f"Ошибка обработки Telegram webhook: {e}")
                self.send_response(500)
                self.end_headers()
                self.wfile.write(b'{"error": "telegram webhook processing failed"}')
        else:
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'Not found')
    
    def log_message(self, format, *args):
        # Отключаем логи от HTTP сервера
        pass

async def setup_telegram_webhook(application):
    """Настройка webhook для Telegram в продакшен режиме"""
    try:
        # КРИТИЧЕСКАЯ ЗАЩИТНАЯ ПРОВЕРКА: НЕ устанавливать webhook если USE_TELEGRAM_WEBHOOK=false
        if not USE_TELEGRAM_WEBHOOK:
            logger.error("🚫 КРИТИЧНО: setup_telegram_webhook вызван при USE_TELEGRAM_WEBHOOK=false! Блокируем установку webhook.")
            return False
            
        import os
        
        # ПРИОРИТЕТ 1: Используем DEPLOYED_URL если он установлен (для продакшн деплоя)
        if DEPLOYED_URL:
            webhook_url = f"{DEPLOYED_URL}/webhook/telegram"
            logger.info(f"🚀 Используем DEPLOYED_URL для webhook: {webhook_url}")
        else:
            # ПРИОРИТЕТ 2: Определяем URL для разработки
            repl_slug = os.environ.get('REPL_SLUG')
            repl_owner = os.environ.get('REPL_OWNER')
            port = os.environ.get('PORT')
            
            if repl_slug and repl_owner and port:
                # Если REPL_SLUG просто "workspace", используем домен из REPLIT_DOMAINS
                if repl_slug == "workspace":
                    replit_domain = os.environ.get('REPLIT_DOMAINS')
                    if replit_domain:
                        webhook_url = f"https://{replit_domain}/webhook/telegram"
                    else:
                        webhook_url = f"https://{repl_slug}.{repl_owner}.repl.co/webhook/telegram"
                else:
                    webhook_url = f"https://{repl_slug}.{repl_owner}.repl.co/webhook/telegram"
            else:
                # Fallback - пытаемся использовать переменную WEBHOOK_URL если есть
                webhook_url = os.environ.get('WEBHOOK_URL')
                if webhook_url:
                    webhook_url = f"{webhook_url}/webhook/telegram"
                else:
                    # Попробуем использовать REPLIT_DOMAINS как fallback
                    replit_domain = os.environ.get('REPLIT_DOMAINS')
                    if replit_domain:
                        webhook_url = f"https://{replit_domain}/webhook/telegram"
                        logger.info(f"Используется REPLIT_DOMAINS для webhook: {webhook_url}")
                    else:
                        logger.error("Не удалось определить webhook URL. Установите DEPLOYED_URL или WEBHOOK_URL")
                        return False
        
        # ПОВТОРНАЯ ПРОВЕРКА ПЕРЕД set_webhook
        if not USE_TELEGRAM_WEBHOOK:
            logger.error("🚫 КРИТИЧНО: Попытка вызова bot.set_webhook при USE_TELEGRAM_WEBHOOK=false! АБОРТ.")
            return False
        
        # Устанавливаем webhook
        bot = application.bot
        current_webhook = await bot.get_webhook_info()
        
        if current_webhook.url != webhook_url:
            logger.info(f"🔧 Производим вызов bot.set_webhook (разрешено т.к. USE_TELEGRAM_WEBHOOK=true)")
            await bot.set_webhook(
                url=webhook_url,
                drop_pending_updates=True,
                allowed_updates=['message', 'callback_query', 'inline_query']
            )
            logger.info(f"Webhook установлен: {webhook_url}")
        else:
            logger.info(f"Webhook уже установлен: {webhook_url}")
        
        return True
        
    except Exception as e:
        logger.error(f"Ошибка установки webhook: {e}")
        return False

def start_image_server(telegram_app=None, app_loop=None):
    """Запустить сервер для раздачи изображений и webhook в отдельном потоке"""
    import os
    port = int(os.environ.get('PORT', 5000))
    # Устанавливаем Telegram application как атрибут класса для webhook
    if telegram_app:
        ImageHandler.telegram_app = telegram_app
    # Сохраняем event loop для последующего использования
    if app_loop:
        ImageHandler.app_loop = app_loop
    server = HTTPServer(('0.0.0.0', port), ImageHandler)
    logger.info(f"🔥 Сервер изображений и webhook запущен на порту {port} (USE_TELEGRAM_WEBHOOK={USE_TELEGRAM_WEBHOOK})")
    
    # Сохраняем ссылку на сервер для graceful shutdown
    ImageHandler.http_server = server
    
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("HTTP сервер получил сигнал остановки")
    finally:
        server.shutdown()
        logger.info("HTTP сервер остановлен")

async def handle_text_message(update, context):
    """Обработка текстовых сообщений для админ функций"""
    user = update.effective_user
    if not user:
        return
    
    # Проверяем админские команды
    if user.id == ADMIN_ID and user.id in broadcast_state:
        state = broadcast_state[user.id]
        
        if state.get('waiting_for_message'):
            await handle_broadcast_message(update, context)
            return
        elif state.get('waiting_for_token_command'):
            await handle_add_tokens_message(update, context)
            return
    
    # Проверяем состояние ожидания промпта
    if await handle_prompt_input(update, context):
        return
    
    # Обычное сообщение - показываем помощь
    await update.message.reply_text(
        "🤔 Не понимаю команду. Используйте /help для списка доступных команд."
    )

async def handle_photo_message(update, context):
    """Обработка сообщений с фото для админ рассылки и создания фигурок"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Проверяем админскую рассылку
    if user_id == ADMIN_ID and user_id in broadcast_state:
        state = broadcast_state[user_id]
        if state.get('waiting_for_message'):
            await handle_broadcast_message(update, context)
            return
    
    # Проверяем создание фигурки
    if user_id in user_states and user_states[user_id] == 'waiting_for_figure_images':
        await handle_figure_image_upload(update, context)
        return
    
    # Обычное фото - показываем помощь
    await update.message.reply_text(
        "📸 Для создания фигурок используйте команду:\n"
        "/image для начала процесса создания фигурки"
    )

async def error_handler(update, context):
    """Обработчик ошибок для бота"""
    logger.error(f"Exception while handling an update: {context.error}")
    if update:
        logger.error(f"Update that caused error: {update}")

# Глобальные переменные для graceful shutdown
shutdown_event = asyncio.Event()
periodic_check_task = None
image_server_thread = None

async def periodic_payment_check():
    """Периодическая проверка неоплаченных платежей"""
    while not shutdown_event.is_set():
        try:
            logger.info("Запуск периодической проверки платежей...")
            # Вызываем функцию проверки платежей
            manual_check_payments()
            logger.info("Периодическая проверка платежей завершена")
            
            # Ждем 5 минут или сигнал остановки
            await asyncio.wait_for(shutdown_event.wait(), timeout=300)  # 5 минут
        except asyncio.TimeoutError:
            # Таймаут означает, что прошло 5 минут, продолжаем цикл
            continue
        except Exception as e:
            logger.error(f"Ошибка в периодической проверке платежей: {e}")
            # Ждем 1 минуту перед следующей попыткой при ошибке
            try:
                await asyncio.wait_for(shutdown_event.wait(), timeout=60)
            except asyncio.TimeoutError:
                continue

def signal_handler(signum, frame):
    """Обработчик сигналов для graceful shutdown"""
    logger.info(f"Получен сигнал {signum}, начинаем graceful shutdown...")
    # Устанавливаем флаг остановки
    asyncio.create_task(shutdown_handler())

async def shutdown_handler():
    """Асинхронный обработчик shutdown"""
    logger.info("Начинаем graceful shutdown...")
    shutdown_event.set()
    
    # Останавливаем HTTP сервер если он работает
    if hasattr(ImageHandler, 'http_server') and ImageHandler.http_server:
        try:
            ImageHandler.http_server.shutdown()
            logger.info("HTTP сервер остановлен")
        except Exception as e:
            logger.error(f"Ошибка остановки HTTP сервера: {e}")
    
    # Ждем завершения периодической проверки
    global periodic_check_task
    if periodic_check_task and not periodic_check_task.done():
        periodic_check_task.cancel()
        try:
            await periodic_check_task
        except asyncio.CancelledError:
            pass
        logger.info("Периодическая проверка платежей остановлена")

async def safe_run_polling(application):
    """Безопасный запуск polling режима с тщательной очисткой webhook"""
    global image_server_thread
    try:
        # Инициализируем приложение
        await application.initialize()
        await application.start()
        
        # МАКСИМАЛЬНО АГРЕССИВНАЯ очистка webhook с множественными проверками
        logger.info("🔧 Начинаем АГРЕССИВНУЮ очистку webhook для polling режима...")
        
        # Принудительно очищаем webhook несколько раз подряд
        logger.info("🔄 Выполняем принудительную очистку webhook (3 раза подряд)...")
        for i in range(3):
            try:
                await application.bot.delete_webhook(drop_pending_updates=True)
                logger.info(f"✅ Принудительная очистка #{i + 1} выполнена")
                import asyncio
                await asyncio.sleep(2)  # Пауза между принудительными очистками
            except Exception as e:
                logger.warning(f"⚠️ Принудительная очистка #{i + 1} вызвала исключение (норма): {e}")
        
        # Теперь обычный процесс проверки и очистки
        max_retries = 5  # Увеличиваем количество попыток
        for attempt in range(max_retries):
            try:
                logger.info(f"🔍 Проверка webhook #{attempt + 1}/{max_retries}")
                
                # Проверяем текущий статус webhook
                webhook_info = await application.bot.get_webhook_info()
                logger.info(f"📋 Webhook URL: {webhook_info.url or '❌ не установлен'}")
                logger.info(f"📊 Pending updates: {webhook_info.pending_update_count}")
                logger.info(f"🔗 Last error date: {webhook_info.last_error_date or 'нет'}")
                logger.info(f"❗ Last error message: {webhook_info.last_error_message or 'нет'}")
                
                # Независимо от статуса, всегда пытаемся очистить  
                logger.info("🧹 Выполняем очистку webhook...")
                await application.bot.delete_webhook(drop_pending_updates=True)
                logger.info("📤 Команда удаления webhook отправлена")
                
                # Увеличиваем задержку для надежности
                logger.info("⏰ Ожидаем 8 секунд для обработки изменений на серверах Telegram...")
                import asyncio
                await asyncio.sleep(8)
                
                # Тщательная проверка удаления
                verification_info = await application.bot.get_webhook_info()
                if verification_info.url:
                    logger.error(f"❌ Webhook все еще присутствует: {verification_info.url}")
                    if attempt < max_retries - 1:
                        logger.info(f"🔄 Повторяем попытку через 3 секунды...")
                        await asyncio.sleep(3)
                        continue
                    else:
                        logger.error("💥 КРИТИЧНО: Не удалось очистить webhook после всех попыток!")
                        # Принудительно продолжаем с предупреждением
                        break
                else:
                    logger.info("✅ Webhook ПОЛНОСТЬЮ очищен и проверен")
                    break
                    
            except Exception as webhook_error:
                logger.error(f"💥 Ошибка при очистке webhook (попытка {attempt + 1}): {webhook_error}")
                if attempt < max_retries - 1:
                    logger.info("🔄 Повторяем попытку через 3 секунды...")
                    import asyncio
                    await asyncio.sleep(3)
                else:
                    logger.error("💥 КРИТИЧНО: Все попытки очистки webhook провалились!")
        
        # Максимальная безопасная пауза перед запуском polling
        logger.info("⏳ МАКСИМАЛЬНАЯ безопасная пауза 10 секунд перед запуском polling...")
        import asyncio
        await asyncio.sleep(10)
        
        # Финальная проверка перед polling
        try:
            final_check = await application.bot.get_webhook_info()
            if final_check.url:
                logger.error(f"🚨 ВНИМАНИЕ: Webhook все еще активен перед polling: {final_check.url}")
            else:
                logger.info("🎯 Финальная проверка: webhook отсутствует")
        except Exception as e:
            logger.warning(f"⚠️ Не удалось выполнить финальную проверку: {e}")
        
        # Запускаем polling с максимальными параметрами безопасности
        logger.info("🚀 Запускаем polling с очисткой pending updates...")
        await application.updater.start_polling(
            drop_pending_updates=True,
            timeout=20  # Увеличиваем timeout для стабильности
        )
        logger.info("✅ Polling успешно запущен")
        
        # Основной цикл
        try:
            # Ожидаем сигнал остановки
            await shutdown_event.wait()
        except KeyboardInterrupt:
            logger.info("Получен сигнал остановки")
            await shutdown_handler()
        finally:
            logger.info("Останавливаем polling...")
            await application.updater.stop()
            logger.info("Останавливаем приложение...")
            await application.stop()
            logger.info("Завершаем shutdown...")
            await application.shutdown()
            logger.info("Приложение полностью остановлено")
            
            # Останавливаем HTTP сервер если он запущен
            if image_server_thread and image_server_thread.is_alive():
                logger.info("Останавливаем HTTP сервер...")
                if hasattr(ImageHandler, 'http_server') and ImageHandler.http_server:
                    ImageHandler.http_server.shutdown()
                image_server_thread.join(timeout=10)
                if image_server_thread.is_alive():
                    logger.warning("HTTP сервер не завершился в течение 10 секунд")
                else:
                    logger.info("HTTP сервер успешно остановлен")
            
    except Exception as e:
        logger.error(f"Ошибка в polling режиме: {e}")
        raise

async def main():
    """Основная функция запуска бота (async)"""
    global periodic_check_task, image_server_thread
    
    # Устанавливаем обработчики сигналов для graceful shutdown
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    try:
        # Проверяем конфигурацию
        validate_config()
        
        # Cast токена для исправления типов
        bot_token: str = cast(str, TELEGRAM_TOKEN)
        
        # Инициализируем базу данных
        init_database()
        
        # Создаем приложение бота
        application = Application.builder().token(bot_token).build()
        
        # Запускаем периодическую проверку платежей
        periodic_check_task = asyncio.create_task(periodic_payment_check())
        logger.info("Периодическая проверка платежей запущена (каждые 5 минут)")
        
        # Запускаем HTTP сервер ВСЕГДА для обработки YooKassa webhook'ов
        # (но Telegram webhook будет отклонен если USE_TELEGRAM_WEBHOOK=False)
        # Получаем текущий event loop для передачи в HTTP сервер
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None
        
        image_server_thread = threading.Thread(
            target=lambda: start_image_server(application, current_loop), 
            daemon=False
        )
        image_server_thread.start()
        port = int(os.environ.get('PORT', 5000))
        
        if USE_TELEGRAM_WEBHOOK:
            logger.info(f"📨 HTTP сервер запущен на порту {port} для Telegram и YooKassa webhook'ов")
        else:
            logger.info(f"💳 HTTP сервер запущен на порту {port} для YooKassa webhook'ов (Telegram webhook отключен)")
        
        # Регистрируем обработчики команд
        application.add_handler(CommandHandler("start", start_command))
        application.add_handler(CommandHandler("help", help_command))
        application.add_handler(CommandHandler("balance", balance_command))
        application.add_handler(CommandHandler("admin", admin_command))
        application.add_handler(CommandHandler("video", video_command))
        application.add_handler(CommandHandler("image", image_command))
        application.add_handler(CommandHandler("start_figure", start_figure_command))
        application.add_handler(CommandHandler("buy", buy_command))
        application.add_handler(CommandHandler("cancel", cancel_admin_action))
        
        # Регистрируем обработчики callback
        application.add_handler(CallbackQueryHandler(handle_buy_callback, pattern="^buy_[0-9]+$"))
        application.add_handler(CallbackQueryHandler(handle_admin_callback, pattern="^admin_"))
        application.add_handler(CallbackQueryHandler(handle_menu_callback, pattern="^(main_menu|create_video|create_image|buy_tokens|help_info|check_balance)$"))
        
        # Регистрируем обработчики сообщений
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
        application.add_handler(MessageHandler(filters.PHOTO, handle_photo_message))
        
        # Регистрируем обработчик ошибок
        application.add_error_handler(error_handler)
        
        logger.info("Бот успешно запущен!")
        logger.info(f"Admin ID: {ADMIN_ID}")
        
        # Определяем режим работы по USE_TELEGRAM_WEBHOOK из конфигурации
        if USE_TELEGRAM_WEBHOOK:
            # Продакшен режим с webhook
            logger.info("Запуск в режиме webhook (production)")
            
            try:
                # Инициализируем приложение для webhook режима
                await application.initialize()
                await application.start()
                
                # Настраиваем webhook для Telegram
                logger.info(f"🔧 Попытка установки webhook (USE_TELEGRAM_WEBHOOK={USE_TELEGRAM_WEBHOOK})")
                webhook_success = await setup_telegram_webhook(application)
                if not webhook_success:
                    logger.error("Не удалось настроить Telegram webhook, переключаемся на polling")
                    await application.stop()
                    await application.shutdown()
                    # Fallback на polling
                    await safe_run_polling(application)
                    return
                
                # Основной цикл для webhook режима
                logger.info("Webhook режим активен, ожидаем входящие запросы...")
                try:
                    # Ожидаем сигнал остановки
                    await shutdown_event.wait()
                except KeyboardInterrupt:
                    logger.info("Получен сигнал остановки")
                    await shutdown_handler()
                finally:
                    await application.stop()
                    await application.shutdown()
                    
                    # Ожидаем завершения HTTP сервера
                    if image_server_thread and image_server_thread.is_alive():
                        logger.info("Ожидаем завершения HTTP сервера...")
                        image_server_thread.join(timeout=10)
                        if image_server_thread.is_alive():
                            logger.warning("HTTP сервер не завершился в течение 10 секунд")
                    
            except Exception as e:
                logger.error(f"Ошибка в webhook режиме: {e}")
                logger.info("Переключаемся на polling режим как fallback")
                await safe_run_polling(application)
        else:
            # Разработка - используем polling
            logger.info(f"🔄 Запуск в режиме polling (development) - USE_TELEGRAM_WEBHOOK={USE_TELEGRAM_WEBHOOK}")
            await safe_run_polling(application)
        
    except Exception as e:
        logger.error(f"Критическая ошибка при запуске бота: {e}")
        raise

if __name__ == '__main__':
    asyncio.run(main())
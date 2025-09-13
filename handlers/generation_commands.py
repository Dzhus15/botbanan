import asyncio
import time
import os
import uuid
import httpx
from typing import Optional
from telegram import Update
from telegram.ext import ContextTypes
from config import VIDEO_TOKENS_COST, IMAGE_TOKENS_COST, FIGURE_TOKENS_COST, logger
from database import create_or_update_user, get_user_tokens, update_user_tokens, log_generation_request, update_generation_log
from api_clients.kie_ai_client import KieAIClient

kie_client = KieAIClient()

# Состояния пользователей для ожидания промптов
user_states = {}

# Данные для создания фигурок (промпт + изображения)
user_figure_data = {}

# Создаем директорию для временных изображений
TEMP_IMAGES_DIR = 'temp_images'
os.makedirs(TEMP_IMAGES_DIR, exist_ok=True)

# Получаем доменное имя для создания публичных URL
REPLIT_DOMAIN = os.getenv('REPLIT_DEV_DOMAIN', 'localhost:5000')

def convert_local_paths_to_public_urls(local_paths: list) -> list:
    """Конвертирует локальные пути в публичные URL без токена"""
    public_urls = []
    for local_path in local_paths:
        if os.path.exists(local_path):
            filename = os.path.basename(local_path)
            public_url = f"https://{REPLIT_DOMAIN}/images/{filename}"
            public_urls.append(public_url)
        else:
            logger.error(f"Локальный файл не найден: {local_path}")
    return public_urls

async def download_image_safely(bot, file_id: str) -> str:
    """Безопасное скачивание изображения с Telegram на локальный сервер"""
    try:
        # Получаем файл от Telegram
        file = await bot.get_file(file_id)
        
        if not file.file_path:
            raise ValueError("Не удалось получить путь к файлу")
        
        # Создаем уникальное имя файла
        file_extension = os.path.splitext(file.file_path)[1] or '.jpg'
        local_filename = f"{uuid.uuid4()}{file_extension}"
        local_path = os.path.join(TEMP_IMAGES_DIR, local_filename)
        
        # Скачиваем файл локально БЕЗ передачи токена
        await file.download_to_drive(local_path)
        
        logger.info(f"Изображение безопасно сохранено: {local_path}")
        return local_path
        
    except Exception as e:
        logger.error(f"Ошибка скачивания изображения: {e}")
        raise

async def video_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /video"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Если промпт не указан, переводим в режим ожидания промпта
    if not context.args:
        user_states[user_id] = 'waiting_for_video_prompt'
        
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                "🎬 <b>Создание видео</b>\n\n"
                "📝 Отправьте описание для видео:\n\n"
                "<i>Пример: Кот играет в парке на солнце</i>\n\n"
                f"💎 <b>Стоимость:</b> {VIDEO_TOKENS_COST} токенов",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="🎬 <b>Создание видео</b>\n\n"
                     "📝 Отправьте описание для видео:\n\n"
                     "<i>Пример: Кот играет в парке на солнце</i>\n\n"
                     f"💎 <b>Стоимость:</b> {VIDEO_TOKENS_COST} токенов",
                parse_mode='HTML'
            )
        return
    
    prompt = ' '.join(context.args)
    await process_video_generation(update, context, prompt)

async def wait_for_video_with_progress(kie_client, task_id, processing_msg, prompt):
    """Ожидание завершения генерации видео с периодическими обновлениями прогресса"""
    
    start_time = time.time()
    max_wait_time = 300  # 5 минут максимум
    check_interval = 10  # Проверяем каждые 10 секунд
    
    # Эмодзи для анимации загрузки
    loading_emojis = ["⏳", "⌛", "🔄", "⏳", "⌛", "🔄"]
    loading_index = 0
    
    while time.time() - start_time < max_wait_time:
        try:
            # Проверяем статус
            status = kie_client.check_video_status(task_id)
            
            # Используем правильные поля из API Kie.ai  
            data = status.get('data', {})
            success_flag = data.get('successFlag', 0)
            error_code = data.get('errorCode')
            error_message = data.get('errorMessage')
            
            if success_flag == 1:
                # Видео готово
                return status
            elif error_code is not None:
                # Произошла ошибка
                raise Exception(f"Генерация видео провалилась: {error_message or 'Неизвестная ошибка'}")
            
            # Подсчитываем прогресс
            elapsed_time = int(time.time() - start_time)
            progress_emoji = loading_emojis[loading_index % len(loading_emojis)]
            loading_index += 1
            
            # Определяем этап генерации по времени
            if elapsed_time < 30:
                stage = "Инициализация"
            elif elapsed_time < 60:
                stage = "Анализ промпта"
            elif elapsed_time < 120:
                stage = "Генерация кадров"
            elif elapsed_time < 180:
                stage = "Сборка видео"
            else:
                stage = "Финальная обработка"
            
            # Прогресс в процентах (примерный)
            progress_percent = min(int((elapsed_time / 180) * 100), 95)  # Максимум 95% до завершения
            progress_bar = "█" * (progress_percent // 10) + "░" * (10 - progress_percent // 10)
            
            # Обновляем сообщение с прогрессом
            progress_text = (
                f"{progress_emoji} <b>Генерирую видео...</b>\n\n"
                f"📝 Промпт: {prompt}\n"
                f"🔄 ID задачи: {task_id}\n\n"
                f"📊 Прогресс: {progress_percent}%\n"
                f"[{progress_bar}]\n\n"
                f"⚙️ Этап: {stage}\n"
                f"⏱️ Прошло времени: {elapsed_time} сек\n"
                f"⏳ Осталось примерно: {max(180 - elapsed_time, 10)} сек"
            )
            
            await processing_msg.edit_text(progress_text, parse_mode='HTML')
            
            # Ждем 10 секунд перед следующей проверкой
            await asyncio.sleep(check_interval)
            
        except Exception as e:
            logger.error(f"Ошибка при ожидании видео: {e}")
            raise
    
    raise TimeoutError("Превышено время ожидания генерации видео")

async def process_video_generation(update: Update, context: ContextTypes.DEFAULT_TYPE, prompt: str):
    """Процесс генерации видео"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Обновляем пользователя в базе
    create_or_update_user(user_id, user.username, user.first_name, user.last_name)
    
    # Проверяем баланс токенов
    user_tokens = get_user_tokens(user_id)
    if user_tokens < VIDEO_TOKENS_COST:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                f"❌ <b>Недостаточно токенов!</b>\n\n"
                f"У вас: {user_tokens} токенов\n"
                f"Нужно: {VIDEO_TOKENS_COST} токенов\n\n"
                f"💰 Купить токены: /buy",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text=f"❌ <b>Недостаточно токенов!</b>\n\n"
                     f"У вас: {user_tokens} токенов\n"
                     f"Нужно: {VIDEO_TOKENS_COST} токенов\n\n"
                     f"💰 Купить токены: /buy",
                parse_mode='HTML'
            )
        return
    
    # Отправляем уведомление о начале генерации
    msg = update.effective_message
    chat = update.effective_chat
    if msg:
        processing_msg = await msg.reply_text(
            "🎬 <b>Создаю видео...</b>\n\n"
            f"📝 Промпт: {prompt}\n"
            f"💎 Списано токенов: {VIDEO_TOKENS_COST}\n\n"
            "⏳ Это может занять 30-120 секунд...",
            parse_mode='HTML'
        )
    elif chat:
        processing_msg = await context.bot.send_message(
            chat_id=chat.id,
            text="🎬 <b>Создаю видео...</b>\n\n"
                 f"📝 Промпт: {prompt}\n"
                 f"💎 Списано токенов: {VIDEO_TOKENS_COST}\n\n"
                 "⏳ Это может занять 30-120 секунд...",
            parse_mode='HTML'
        )
    else:
        return
    
    log_id: Optional[int] = None
    try:
        # Списываем токены
        update_user_tokens(user_id, -VIDEO_TOKENS_COST, 'spend', f'Генерация видео: {prompt[:50]}')
        
        # Записываем лог генерации
        log_id = log_generation_request(user_id, 'video', prompt, VIDEO_TOKENS_COST)
        
        # Отправляем запрос в Kie.ai
        task_result = kie_client.generate_video(prompt)
        task_id = task_result['task_id']
        
        # Обновляем лог с task_id
        update_generation_log(log_id, 'processing', task_id)
        
        # Обновляем сообщение
        await processing_msg.edit_text(
            "🎬 <b>Генерирую видео...</b>\n\n"
            f"📝 Промпт: {prompt}\n"
            f"🔄 ID задачи: {task_id}\n\n"
            "⏳ Ожидайте, это может занять несколько минут...",
            parse_mode='HTML'
        )
        
        # Ждем завершения генерации с периодическими обновлениями
        final_result = await wait_for_video_with_progress(kie_client, task_id, processing_msg, prompt)
        
        # Проверяем правильные поля из API Kie.ai
        data = final_result.get('data', {})
        success_flag = data.get('successFlag')
        response = data.get('response')
        
        # Извлекаем URL видео из массива resultUrls
        video_url = None
        if success_flag == 1 and response and isinstance(response, dict):
            result_urls = response.get('resultUrls', [])
            if result_urls and len(result_urls) > 0:
                video_url = result_urls[0]
        
        if success_flag == 1 and video_url:
            
            # Обновляем лог
            update_generation_log(log_id, 'completed', result_url=video_url)
            
            # Отправляем видео пользователю
            if chat:
                await context.bot.send_video(
                    chat_id=chat.id,
                    video=video_url,
                    caption=f"🎬 Ваше видео готово!\n📝 Промпт: {prompt}"
                )
            
            # Удаляем сообщение о процессе
            await processing_msg.delete()
            
        else:
            raise Exception("Не удалось получить URL видео")
            
    except Exception as e:
        logger.error(f"Ошибка генерации видео для пользователя {user_id}: {e}")
        
        # Возвращаем токены
        update_user_tokens(user_id, VIDEO_TOKENS_COST, 'refund', f'Возврат за неудачную генерацию видео')
        
        # Обновляем лог
        if log_id is not None:
            update_generation_log(log_id, 'failed')
        
        error_message = (
            "❌ <b>Ошибка создания видео</b>\n\n"
            f"💎 Токены возвращены: {VIDEO_TOKENS_COST}\n"
            "🔄 Попробуйте еще раз или измените промпт\n\n"
            f"📝 Ошибка: {str(e)[:100]}..."
        )
        
        await processing_msg.edit_text(error_message, parse_mode='HTML')

async def image_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработчик команды /image (теперь создание фигурок)"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Всегда переводим в интерактивный режим для запроса названия фигурки
    user_states[user_id] = 'waiting_for_figure_name'
    
    msg = update.effective_message
    chat = update.effective_chat
    if msg:
        await msg.reply_text(
            "🎭 <b>Создание фигурки</b>\n\n"
            "📝 Напишите название для фигурки <b>на английском языке</b>:\n\n"
            "<i>Пример: Anime Girl, Superhero Character, Cute Cat</i>\n\n"
            f"💎 <b>Стоимость:</b> {FIGURE_TOKENS_COST} токенов",
            parse_mode='HTML'
        )
    elif chat:
        await context.bot.send_message(
            chat_id=chat.id,
            text="🎭 <b>Создание фигурки</b>\n\n"
                 "📝 Напишите название для фигурки <b>на английском языке</b>:\n\n"
                 "<i>Пример: Anime Girl, Superhero Character, Cute Cat</i>\n\n"
                 f"💎 <b>Стоимость:</b> {FIGURE_TOKENS_COST} токенов",
            parse_mode='HTML'
        )

async def process_figure_generation(update: Update, context: ContextTypes.DEFAULT_TYPE, figure_name: str, image_urls: list):
    """Процесс генерации фигурки"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Обновляем пользователя в базе
    create_or_update_user(user_id, user.username, user.first_name, user.last_name)
    
    # Проверяем баланс токенов
    user_tokens = get_user_tokens(user_id)
    if user_tokens < FIGURE_TOKENS_COST:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                f"❌ <b>Недостаточно токенов!</b>\n\n"
                f"У вас: {user_tokens} токенов\n"
                f"Нужно: {FIGURE_TOKENS_COST} токенов\n\n"
                f"💰 Купить токены: /buy",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text=f"❌ <b>Недостаточно токенов!</b>\n\n"
                     f"У вас: {user_tokens} токенов\n"
                     f"Нужно: {FIGURE_TOKENS_COST} токенов\n\n"
                     f"💰 Купить токены: /buy",
                parse_mode='HTML'
            )
        return
    
    # Создаем укороченный системный промпт с названием фигурки
    system_prompt = "Create a 1/7 scale figurine of the characters in the picture. The figurine has a transparent acrylic base with [Demo Wutyi] text. Realistic style with computer desk environment."
    final_prompt = system_prompt.replace("[Demo Wutyi]", figure_name)
    
    # Отправляем уведомление о начале генерации
    msg = update.effective_message
    chat = update.effective_chat
    if msg:
        processing_msg = await msg.reply_text(
            "🎭 <b>Создаю фигурку...</b>\n\n"
            f"📝 Название: {figure_name}\n"
            f"🖼️ Изображений: {len(image_urls)}\n"
            f"💎 Списано токенов: {FIGURE_TOKENS_COST}\n\n"
            "⏳ Это может занять 30-180 секунд...",
            parse_mode='HTML'
        )
    elif chat:
        processing_msg = await context.bot.send_message(
            chat_id=chat.id,
            text="🎭 <b>Создаю фигурку...</b>\n\n"
                 f"📝 Название: {figure_name}\n"
                 f"🖼️ Изображений: {len(image_urls)}\n"
                 f"💎 Списано токенов: {FIGURE_TOKENS_COST}\n\n"
                 "⏳ Это может занять 30-180 секунд...",
            parse_mode='HTML'
        )
    else:
        return
    
    log_id: Optional[int] = None
    try:
        # Списываем токены
        update_user_tokens(user_id, -FIGURE_TOKENS_COST, 'spend', f'Генерация фигурки: {figure_name}')
        
        # Записываем лог генерации
        log_id = log_generation_request(user_id, 'figure', final_prompt, FIGURE_TOKENS_COST)
        
        # Отправляем запрос в Kie.ai используя nano-banana-edit
        task_result = kie_client.generate_figure(final_prompt, image_urls)
        task_id = task_result['task_id']
        
        # Обновляем лог с task_id
        update_generation_log(log_id, 'processing', task_id)
        
        # Ждем завершения генерации фигурки
        final_result = await kie_client.wait_for_figure(task_id)
        
        if final_result['status'] == 'completed' and final_result.get('image_url'):
            image_url = final_result['image_url']
            
            # Обновляем лог
            update_generation_log(log_id, 'completed', result_url=image_url)
            
            # Отправляем фигурку пользователю
            if chat:
                await context.bot.send_photo(
                    chat_id=chat.id,
                    photo=image_url,
                    caption=f"🎭 Ваша фигурка готова!\n📝 Название: {figure_name}"
                )
            
            # Удаляем сообщение о процессе
            await processing_msg.delete()
        else:
            raise Exception("Не удалось получить URL фигурки или генерация не завершена")
            
    except Exception as e:
        logger.error(f"Ошибка генерации фигурки для пользователя {user_id}: {e}")
        
        # Возвращаем токены
        update_user_tokens(user_id, FIGURE_TOKENS_COST, 'refund', f'Возврат за неудачную генерацию фигурки')
        
        # Обновляем лог
        if log_id is not None:
            update_generation_log(log_id, 'failed')
        
        error_message = (
            "❌ <b>Ошибка создания фигурки</b>\n\n"
            f"💎 Токены возвращены: {FIGURE_TOKENS_COST}\n"
            "🔄 Попробуйте еще раз или измените изображения\n\n"
            f"📝 Ошибка: {str(e)[:100]}..."
        )
        
        await processing_msg.edit_text(error_message, parse_mode='HTML')

async def start_figure_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда для начала генерации фигурки"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Проверяем, есть ли данные фигурки
    if user_id not in user_figure_data:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                "❌ <b>Нет данных для создания фигурки!</b>\n\n"
                "Сначала используйте команду /image для начала процесса создания фигурки",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="❌ <b>Нет данных для создания фигурки!</b>\n\n"
                     "Сначала используйте команду /image для начала процесса создания фигурки",
                parse_mode='HTML'
            )
        return
    
    figure_data = user_figure_data[user_id]
    if not figure_data.get('images'):
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                "❌ <b>Нет изображений для создания фигурки!</b>\n\n"
                "Отправьте хотя бы одно изображение перед запуском генерации",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="❌ <b>Нет изображений для создания фигурки!</b>\n\n"
                     "Отправьте хотя бы одно изображение перед запуском генерации",
                parse_mode='HTML'
            )
        return
    
    # Получаем данные перед очисткой
    figure_name = figure_data['figure_name']
    image_urls = figure_data['images']
    
    # Очищаем состояние пользователя и данные
    if user_id in user_states:
        del user_states[user_id]
    
    # Очищаем данные фигурки
    del user_figure_data[user_id]
    
    # Конвертируем локальные пути в публичные URL БЕЗ токена
    public_image_urls = convert_local_paths_to_public_urls(image_urls)
    
    if not public_image_urls:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                "❌ <b>Ошибка конвертации изображений!</b>\n\n"
                "Попробуйте загрузить изображения заново",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="❌ <b>Ошибка конвертации изображений!</b>\n\n"
                     "Попробуйте загрузить изображения заново",
                parse_mode='HTML'
            )
        return
    
    # Запускаем генерацию с публичными URL
    await process_figure_generation(update, context, figure_name, public_image_urls)

async def handle_figure_name(update: Update, context: ContextTypes.DEFAULT_TYPE, figure_name: str):
    """Обработка названия фигурки"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Сохраняем название фигурки
    user_figure_data[user_id] = {
        'figure_name': figure_name,
        'images': []
    }
    
    # Переводим в состояние ожидания изображений
    user_states[user_id] = 'waiting_for_figure_images'
    
    msg = update.effective_message
    chat = update.effective_chat
    if msg:
        await msg.reply_text(
            "🎭 <b>Создание фигурки</b>\n\n"
            f"📝 <b>Название принято:</b> <code>{figure_name}</code>\n\n"
            "📷 <b>Теперь отправьте изображения</b> (до 5 штук):\n\n"
            "⚠️ <b>ВАЖНО:</b> Отправляйте изображения <b>по одному</b>, не альбомом!\n"
            "✅ После каждого фото вы увидите подтверждение\n"
            "🚀 После загрузки всех изображений используйте /start_figure\n\n"
            f"💎 <b>Стоимость:</b> {FIGURE_TOKENS_COST} токенов",
            parse_mode='HTML'
        )
    elif chat:
        await context.bot.send_message(
            chat_id=chat.id,
            text="🎭 <b>Создание фигурки</b>\n\n"
                 f"📝 <b>Название принято:</b> <code>{figure_name}</code>\n\n"
                 "📷 <b>Теперь отправьте изображения</b> (до 5 штук):\n\n"
                 "⚠️ <b>ВАЖНО:</b> Отправляйте изображения <b>по одному</b>, не альбомом!\n"
                 "✅ После каждого фото вы увидите подтверждение\n"
                 "🚀 После загрузки всех изображений используйте /start_figure\n\n"
                 f"💎 <b>Стоимость:</b> {FIGURE_TOKENS_COST} токенов",
            parse_mode='HTML'
        )

async def handle_figure_image_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка загрузки изображений для фигурки"""
    user = update.effective_user
    if not user:
        return
    
    user_id = user.id
    
    # Проверяем, что пользователь в правильном состоянии
    if user_id not in user_states or user_states[user_id] != 'waiting_for_figure_images':
        return
    
    # Проверяем, есть ли данные фигурки
    if user_id not in user_figure_data:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text(
                "❌ <b>Ошибка!</b> Данные фигурки не найдены. Начните заново с /image",
                parse_mode='HTML'
            )
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="❌ <b>Ошибка!</b> Данные фигурки не найдены. Начните заново с /image",
                parse_mode='HTML'
            )
        # Очищаем состояние безопасно
        if user_id in user_states:
            del user_states[user_id]
        return
    
    # Получаем URL изображения из Telegram
    if update.message and update.message.photo:
        # Проверяем лимит ПЕРЕД добавлением изображения
        current_image_count = len(user_figure_data[user_id]['images'])
        if current_image_count >= 5:
            msg = update.effective_message
            chat = update.effective_chat
            if msg:
                await msg.reply_text(
                    "⚠️ <b>Достигнут максимум изображений!</b>\n\n"
                    "Максимум 5 изображений для создания фигурки.\n"
                    "Используйте команду /start_figure для начала генерации",
                    parse_mode='HTML'
                )
            elif chat:
                await context.bot.send_message(
                    chat_id=chat.id,
                    text="⚠️ <b>Достигнут максимум изображений!</b>\n\n"
                         "Максимум 5 изображений для создания фигурки.\n"
                         "Используйте команду /start_figure для начала генерации",
                    parse_mode='HTML'
                )
            return
        
        # Берем изображение наилучшего качества
        photo = update.message.photo[-1]
        
        try:
            # БЕЗОПАСНОЕ скачивание изображения БЕЗ передачи токена
            local_image_path = await download_image_safely(context.bot, photo.file_id)
            
            # Добавляем ЛОКАЛЬНЫЙ путь в данные фигурки (БЕЗ токена!)
            user_figure_data[user_id]['images'].append(local_image_path)
            
        except Exception as e:
            logger.error(f"Ошибка при скачивании изображения: {e}")
            msg = update.effective_message
            chat = update.effective_chat
            if msg:
                await msg.reply_text(
                    "❌ <b>Ошибка загрузки изображения!</b>\n\n"
                    "Попробуйте отправить изображение еще раз",
                    parse_mode='HTML'
                )
            elif chat:
                await context.bot.send_message(
                    chat_id=chat.id,
                    text="❌ <b>Ошибка загрузки изображения!</b>\n\n"
                         "Попробуйте отправить изображение еще раз",
                    parse_mode='HTML'
                )
            return
        
        image_count = len(user_figure_data[user_id]['images'])
        figure_name = user_figure_data[user_id]['figure_name']
        
        # Логируем для отладки
        logger.info(f"Добавлено изображение для пользователя {user_id}: {image_count}/5 изображений")
        
        msg = update.effective_message
        chat = update.effective_chat
        
        if image_count >= 5:
            # Достигнут лимит изображений
            if msg:
                await msg.reply_text(
                    f"✅ <b>Изображение {image_count}/5 добавлено!</b>\n\n"
                    f"📝 Фигурка: {figure_name}\n"
                    f"🖼️ Изображений: {image_count}\n\n"
                    "⚠️ Достигнут максимум изображений (5)\n"
                    "Используйте команду /start_figure для начала генерации",
                    parse_mode='HTML'
                )
            elif chat:
                await context.bot.send_message(
                    chat_id=chat.id,
                    text=f"✅ <b>Изображение {image_count}/5 добавлено!</b>\n\n"
                         f"📝 Фигурка: {figure_name}\n"
                         f"🖼️ Изображений: {image_count}\n\n"
                         "⚠️ Достигнут максимум изображений (5)\n"
                         "Используйте команду /start_figure для начала генерации",
                    parse_mode='HTML'
                )
        else:
            # Можно добавить еще изображения
            if msg:
                # Реакции в Telegram Bot API пока не поддерживаются для обычных ботов
                # Поэтому убираем эту функциональность
                pass
                
                await msg.reply_text(
                    f"✅ <b>Изображение {image_count}/5 принято!</b>\n\n"
                    f"📝 Фигурка: <code>{figure_name}</code>\n"
                    f"🖼️ Загружено изображений: <b>{image_count}</b>\n"
                    f"📊 Осталось слотов: <b>{5 - image_count}</b>\n\n"
                    f"{'📷 Отправьте еще изображения (по одному)' if image_count < 5 else ''}\n"
                    "🚀 Используйте /start_figure для начала генерации",
                    parse_mode='HTML'
                )
            elif chat:
                await context.bot.send_message(
                    chat_id=chat.id,
                    text=f"✅ <b>Изображение {image_count}/5 принято!</b>\n\n"
                         f"📝 Фигурка: <code>{figure_name}</code>\n"
                         f"🖼️ Загружено изображений: <b>{image_count}</b>\n"
                         f"📊 Осталось слотов: <b>{5 - image_count}</b>\n\n"
                         f"{'📷 Отправьте еще изображения (по одному)' if image_count < 5 else ''}\n"
                         "🚀 Используйте /start_figure для начала генерации",
                    parse_mode='HTML'
                )

async def handle_prompt_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Обработка ввода промпта для генерации"""
    user = update.effective_user
    if not user:
        return False
    
    user_id = user.id
    if user_id not in user_states:
        return False
    
    state = user_states[user_id]
    prompt = update.effective_message.text if update.effective_message else None
    
    # Проверяем, что промпт не пустой
    if not prompt:
        msg = update.effective_message
        chat = update.effective_chat
        if msg:
            await msg.reply_text("❌ Пожалуйста, отправьте текстовое описание")
        elif chat:
            await context.bot.send_message(
                chat_id=chat.id,
                text="❌ Пожалуйста, отправьте текстовое описание"
            )
        del user_states[user_id]
        return True
    
    # Сбрасываем состояние
    del user_states[user_id]
    
    if state == 'waiting_for_video_prompt':
        await process_video_generation(update, context, prompt)
        return True
    elif state == 'waiting_for_figure_name':
        await handle_figure_name(update, context, prompt)
        return True
    
    return False
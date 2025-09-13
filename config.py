import os
import logging
import re

# Логирование
class SensitiveFilter(logging.Filter):
    """Фильтр для сокрытия чувствительных данных в логах"""
    
    def __init__(self):
        super().__init__()
        # Компилируем регулярные выражения для лучшей производительности
        self.token_patterns = [
            # Telegram bot токены (bot123456789:ABC-DEF1234ghIkl-zyx57W2v1u123ew11)
            re.compile(r'bot\d+:[A-Za-z0-9_-]{35}', re.IGNORECASE),
            # Общие токены с двоеточием (длинные строки)
            re.compile(r'[A-Za-z0-9_-]{20,}:[A-Za-z0-9_-]{20,}'),
            # API ключи (длинные алфавитно-цифровые строки)
            re.compile(r'\b[A-Za-z0-9_-]{32,}\b'),
            # Bearer токены
            re.compile(r'Bearer\s+[A-Za-z0-9_-]+', re.IGNORECASE),
            # Authorization headers
            re.compile(r'Authorization:\s*[A-Za-z0-9_\s\-\.]+', re.IGNORECASE),
            # URL с токенами в параметрах
            re.compile(r'[?&](token|key|api_key|secret)=[A-Za-z0-9_-]+', re.IGNORECASE),
        ]
        
        # Ключевые слова для обнаружения чувствительной информации
        self.sensitive_keywords = [
            'bot', 'key', 'token', 'secret', 'password', 'auth', 'bearer',
            'api.telegram.org', 'authorization', 'credential'
        ]

    def filter(self, record):
        try:
            # Всегда получаем сообщение через getMessage()
            message = record.getMessage()
            
            # Проверяем наличие чувствительных ключевых слов
            message_lower = message.lower()
            has_sensitive_content = any(keyword in message_lower for keyword in self.sensitive_keywords)
            
            if has_sensitive_content:
                # Применяем все паттерны маскирования
                masked_message = message
                for pattern in self.token_patterns:
                    masked_message = pattern.sub('***MASKED***', masked_message)
                
                # Дополнительное маскирование URL целиком если содержат api.telegram.org
                if 'api.telegram.org' in message_lower:
                    masked_message = re.sub(
                        r'https://api\.telegram\.org/bot[A-Za-z0-9_:-]+/[A-Za-z0-9_/]*', 
                        'https://api.telegram.org/bot***MASKED***/***', 
                        masked_message, 
                        flags=re.IGNORECASE
                    )
                
                # Правильно обновляем LogRecord
                record.msg = masked_message
                record.args = ()
                
        except Exception as e:
            # В случае ошибки фильтрации, не блокируем лог, но маскируем сообщение
            record.msg = "***MASKED_DUE_TO_FILTER_ERROR***"
            record.args = ()
            
        return True

# Настройка базового логирования
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)

# Создаем глобальный фильтр
sensitive_filter = SensitiveFilter()

# Применяем фильтр к корневому логгеру для полного покрытия
root_logger = logging.getLogger()
root_logger.addFilter(sensitive_filter)

logger = logging.getLogger(__name__)

# Дополнительно настраиваем специфичные логгеры
httpx_logger = logging.getLogger('httpx')
httpx_logger.setLevel(logging.WARNING)  # Уменьшаем verbose логирование

# Применяем фильтр к популярным HTTP-библиотекам
for lib_name in ['httpx', 'requests', 'urllib3', 'telegram']:
    lib_logger = logging.getLogger(lib_name)
    lib_logger.addFilter(sensitive_filter)

# Основные настройки
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')
DATABASE_URL = os.getenv('DATABASE_URL')

# API ключи
KIE_API_KEY = os.getenv('KIE_API_KEY')
YOOKASSA_SHOP_ID = os.getenv('YOOKASSA_SHOP_ID')
YOOKASSA_SECRET_KEY = os.getenv('YOOKASSA_SECRET_KEY')

# Настройки webhook
USE_TELEGRAM_WEBHOOK = os.getenv('USE_TELEGRAM_WEBHOOK', 'false').lower() == 'true'

# Production домен для деплоя (должен быть установлен в secrets при деплое)
DEPLOYED_URL = os.getenv('DEPLOYED_URL')  # Например: https://banana-video-bot.replit.app

# ID администратора
ADMIN_ID = 1864913930

# Настройки токенов
TOKEN_PRICE_RUB = 5  # 1 токен = 5 рублей
VIDEO_TOKENS_COST = 15  # 15 токенов за видео  
IMAGE_TOKENS_COST = 1   # 1 токен за изображение
FIGURE_TOKENS_COST = 1  # 1 токен за создание фигурки

# API URLs
KIE_BASE_URL = 'https://api.kie.ai'
VEO_ENDPOINT = f'{KIE_BASE_URL}/api/v1/veo'
NANO_BANANA_ENDPOINT = f'{KIE_BASE_URL}/v1/tasks'
NANO_BANANA_EDIT_ENDPOINT = f'{KIE_BASE_URL}/api/v1/jobs/createTask'
NANO_BANANA_EDIT_STATUS_ENDPOINT = f'{KIE_BASE_URL}/api/v1/jobs/recordInfo'

# Валидация обязательных переменных
def validate_config():
    required_vars = [
        ('TELEGRAM_TOKEN', TELEGRAM_TOKEN),
        ('DATABASE_URL', DATABASE_URL)
    ]
    
    missing_vars = []
    for var_name, var_value in required_vars:
        if not var_value:
            missing_vars.append(var_name)
    
    if missing_vars:
        raise ValueError(f"Отсутствуют обязательные переменные окружения: {', '.join(missing_vars)}")
    
    logger.info("Конфигурация успешно проверена")


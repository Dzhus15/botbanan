import psycopg2
from psycopg2.extras import RealDictCursor, RealDictRow
from urllib.parse import urlparse
from config import DATABASE_URL, logger
import threading
from contextlib import contextmanager
from typing import Optional, List, Dict, Any, Union, cast

# Блокировка для thread-safety
db_lock = threading.Lock()

def get_db_connection():
    """Создает подключение к базе данных"""
    if not DATABASE_URL:
        raise ValueError("DATABASE_URL не настроена")
    
    parsed = urlparse(DATABASE_URL)
    conn = psycopg2.connect(
        database=parsed.path[1:],
        user=parsed.username,
        password=parsed.password,
        host=parsed.hostname,
        port=parsed.port
    )
    return conn

@contextmanager
def get_db_cursor(dict_cursor: bool = True):
    """Context manager для безопасной работы с базой данных"""
    conn = None
    cursor = None
    try:
        conn = get_db_connection()
        cursor = conn.cursor(cursor_factory=RealDictCursor if dict_cursor else None)
        yield cursor
        conn.commit()
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Ошибка базы данных: {e}")
        raise
    finally:
        if cursor:
            cursor.close()
        if conn:
            conn.close()

def init_database():
    """Инициализация структуры базы данных"""
    with get_db_cursor(dict_cursor=False) as cursor:
        # Таблица пользователей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id BIGINT PRIMARY KEY,
                username VARCHAR(255),
                first_name VARCHAR(255),
                last_name VARCHAR(255),
                tokens INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_activity TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица транзакций токенов
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS token_transactions (
                id SERIAL PRIMARY KEY,
                user_id BIGINT REFERENCES users(user_id),
                amount INTEGER NOT NULL,
                transaction_type VARCHAR(50) NOT NULL, -- 'purchase', 'spend', 'admin_add'
                description TEXT,
                yookassa_payment_id VARCHAR(255),
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        
        # Таблица логов генерации контента
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS generation_logs (
                id SERIAL PRIMARY KEY,
                user_id BIGINT REFERENCES users(user_id),
                content_type VARCHAR(20) NOT NULL, -- 'video', 'image'
                prompt TEXT NOT NULL,
                tokens_spent INTEGER NOT NULL,
                status VARCHAR(20) DEFAULT 'pending', -- 'pending', 'processing', 'completed', 'failed'
                kie_task_id VARCHAR(255),
                result_url TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP
            )
        ''')
        
        # Таблица платежей
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS payments (
                id SERIAL PRIMARY KEY,
                user_id BIGINT REFERENCES users(user_id),
                amount_rub INTEGER NOT NULL,
                tokens_amount INTEGER NOT NULL,
                payment_id VARCHAR(255) UNIQUE NOT NULL,
                status VARCHAR(20) DEFAULT 'pending', -- 'pending', 'succeeded', 'canceled'
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                paid_at TIMESTAMP
            )
        ''')
        
        # Индексы для оптимизации
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_user_id ON users(user_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_generation_logs_user_id ON generation_logs(user_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_generation_logs_status ON generation_logs(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_payments_payment_id ON payments(payment_id)')
        
    logger.info("База данных успешно инициализирована")

def get_user(user_id: int) -> Optional[RealDictRow]:
    """Получить данные пользователя"""
    with get_db_cursor() as cursor:
        cursor.execute(
            'SELECT * FROM users WHERE user_id = %s',
            (user_id,)
        )
        result = cursor.fetchone()
        return cast(Optional[RealDictRow], result)

def create_or_update_user(user_id, username=None, first_name=None, last_name=None):
    """Создать или обновить пользователя"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            INSERT INTO users (user_id, username, first_name, last_name)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (user_id)
            DO UPDATE SET
                username = EXCLUDED.username,
                first_name = EXCLUDED.first_name,
                last_name = EXCLUDED.last_name,
                last_activity = CURRENT_TIMESTAMP
        ''', (user_id, username, first_name, last_name))

def get_user_tokens(user_id: int) -> int:
    """Получить количество токенов пользователя"""
    with get_db_cursor() as cursor:
        cursor.execute('SELECT tokens FROM users WHERE user_id = %s', (user_id,))
        result = cursor.fetchone()
        result = cast(Optional[RealDictRow], result)
        return int(result['tokens']) if result else 0

def update_user_tokens(user_id, tokens_change, transaction_type, description="", yookassa_payment_id=None):
    """Обновить токены пользователя и записать транзакцию"""
    with get_db_cursor() as cursor:
        # Обновляем токены
        cursor.execute('''
            UPDATE users 
            SET tokens = tokens + %s, last_activity = CURRENT_TIMESTAMP 
            WHERE user_id = %s
        ''', (tokens_change, user_id))
        
        # Записываем транзакцию
        cursor.execute('''
            INSERT INTO token_transactions (user_id, amount, transaction_type, description, yookassa_payment_id)
            VALUES (%s, %s, %s, %s, %s)
        ''', (user_id, tokens_change, transaction_type, description, yookassa_payment_id))

def log_generation_request(user_id, content_type, prompt, tokens_spent) -> Optional[int]:
    """Записать лог запроса на генерацию"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            INSERT INTO generation_logs (user_id, content_type, prompt, tokens_spent)
            VALUES (%s, %s, %s, %s)
            RETURNING id
        ''', (user_id, content_type, prompt, tokens_spent))
        result = cursor.fetchone()
        result = cast(Optional[RealDictRow], result)
        return int(result['id']) if result else None

def update_generation_log(log_id, status, kie_task_id=None, result_url=None):
    """Обновить статус лога генерации"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            UPDATE generation_logs 
            SET status = %s, kie_task_id = %s, result_url = %s,
                completed_at = CASE WHEN %s IN ('completed', 'failed') THEN CURRENT_TIMESTAMP ELSE completed_at END
            WHERE id = %s
        ''', (status, kie_task_id, result_url, status, log_id))

def create_payment_record(user_id, amount_rub, tokens_amount, payment_id):
    """Создать запись о платеже"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            INSERT INTO payments (user_id, amount_rub, tokens_amount, payment_id)
            VALUES (%s, %s, %s, %s)
        ''', (user_id, amount_rub, tokens_amount, payment_id))

def update_payment_status(payment_id, status):
    """Обновить статус платежа"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            UPDATE payments 
            SET status = %s, paid_at = CASE WHEN %s = 'succeeded' THEN CURRENT_TIMESTAMP ELSE paid_at END
            WHERE payment_id = %s
        ''', (status, status, payment_id))

def get_all_users_for_broadcast() -> List[int]:
    """Получить всех пользователей для рассылки"""
    with get_db_cursor() as cursor:
        cursor.execute('SELECT user_id FROM users ORDER BY last_activity DESC')
        results = cursor.fetchall()
        return [int(cast(RealDictRow, row)['user_id']) for row in results]

def get_user_stats() -> Optional[RealDictRow]:
    """Получить статистику пользователей"""
    with get_db_cursor() as cursor:
        cursor.execute('''
            SELECT 
                COUNT(*) as total_users,
                COUNT(CASE WHEN last_activity >= CURRENT_DATE - INTERVAL '7 days' THEN 1 END) as active_week,
                COUNT(CASE WHEN last_activity >= CURRENT_DATE - INTERVAL '1 day' THEN 1 END) as active_day,
                SUM(tokens) as total_tokens
            FROM users
        ''')
        result = cursor.fetchone()
        return cast(Optional[RealDictRow], result)

# Инициализация при импорте модуля
if __name__ != '__main__':
    try:
        init_database()
    except Exception as e:
        logger.error(f"Ошибка инициализации базы данных: {e}")
        raise
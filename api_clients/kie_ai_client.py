import requests
import time
import asyncio
import json
from config import KIE_API_KEY, VEO_ENDPOINT, NANO_BANANA_ENDPOINT, NANO_BANANA_EDIT_ENDPOINT, NANO_BANANA_EDIT_STATUS_ENDPOINT, logger


class KieAIClient:

    def __init__(self):
        self.api_key = KIE_API_KEY
        self.headers = {
            'Authorization': f'Bearer {self.api_key}',
            'Content-Type': 'application/json'
        }

    def generate_video(self, prompt, aspect_ratio="16:9"):
        """Генерация видео через Veo 3 Fast"""
        if not self.api_key:
            raise ValueError("KIE_API_KEY не настроен")

        data = {
            'prompt': prompt,
            'model': 'veo3_fast',
            'aspectRatio': aspect_ratio,
            'enableFallback': False
        }

        try:
            response = requests.post(f'{VEO_ENDPOINT}/generate',
                                     headers=self.headers,
                                     json=data,
                                     timeout=30)
            response.raise_for_status()
            result = response.json()
            logger.info(f"Полный ответ API: {result}")
            
            # Правильная обработка ответа
            data = result.get('data')
            if data and isinstance(data, dict) and 'taskId' in data:
                task_id = data['taskId']
            else:
                # Ошибка API - data отсутствует или None
                error_msg = result.get('msg', 'Неизвестная ошибка')
                raise ValueError(f"Ошибка API: {error_msg}. Полный ответ: {result}")
            
            logger.info(f"Извлеченный task_id: {task_id}")
            return {'task_id': task_id, **result}
        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка создания видео задачи: {e}")
            raise

    def check_video_status(self, task_id):
        """Проверка статуса генерации видео"""
        try:
            response = requests.get(f'{VEO_ENDPOINT}/record-info?taskId={task_id}',
                                    headers=self.headers,
                                    timeout=30)
            response.raise_for_status()
            result = response.json()
            # Логируем полный ответ для отладки
            logger.info(f"Полный ответ статуса для {task_id}: {result}")
            # Правильное поле для статуса в Kie.ai API
            task_status = result.get('data', {}).get('taskStatus', 'unknown')
            logger.info(f"Статус видео задачи {task_id}: {task_status}")
            return result
        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка проверки статуса видео: {e}")
            raise

    async def wait_for_video(self, task_id, max_wait_time=300):
        """Ожидание завершения генерации видео с проверкой каждые 10 секунд"""
        start_time = time.time()

        while time.time() - start_time < max_wait_time:
            try:
                status = self.check_video_status(task_id)
                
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

                # Ждем 10 секунд перед следующей проверкой
                await asyncio.sleep(10)

            except Exception as e:
                logger.error(f"Ошибка при ожидании видео: {e}")
                raise

        raise TimeoutError("Превышено время ожидания генерации видео")

    def generate_image(self, prompt, num_images=1):
        """Генерация изображения через Nano Banana"""
        if not self.api_key:
            raise ValueError("KIE_API_KEY не настроен")

        data = {
            'model': 'google/nano-banana',
            'input': {
                'prompt': prompt,
                'aspect_ratio': 'auto'
            }
        }

        try:
            response = requests.post(NANO_BANANA_ENDPOINT,
                                     headers=self.headers,
                                     json=data,
                                     timeout=30)
            response.raise_for_status()
            result = response.json()
            task_id = result.get('taskId')
            logger.info(f"Изображение задача создана: {task_id}")
            return {'task_id': task_id}
        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка создания изображения задачи: {e}")
            raise

    def check_image_status(self, task_id):
        """Проверка статуса генерации изображения"""
        try:
            response = requests.get(f'{NANO_BANANA_ENDPOINT}/{task_id}',
                                    headers=self.headers,
                                    timeout=30)
            response.raise_for_status()
            result = response.json()
            status = result.get('status', 'unknown')
            logger.info(f"Статус изображения задачи {task_id}: {status}")

            # Конвертируем ответ в ожидаемый формат
            if status == 'successful':
                return {
                    'status':
                    'completed',
                    'image_url':
                    result.get('output', {}).get('images', [{}])[0].get('url')
                }
            elif status == 'failed':
                return {
                    'status': 'failed',
                    'error': result.get('error', 'Неизвестная ошибка')
                }
            else:
                return {'status': 'processing'}

        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка проверки статуса изображения: {e}")
            raise

    async def wait_for_image(self, task_id, max_wait_time=120):
        """Ожидание завершения генерации изображения с проверкой каждые 5 секунд"""
        start_time = time.time()

        while time.time() - start_time < max_wait_time:
            try:
                status = self.check_image_status(task_id)

                if status['status'] == 'completed':
                    return status
                elif status['status'] == 'failed':
                    raise Exception(
                        f"Генерация изображения провалилась: {status.get('error', 'Неизвестная ошибка')}"
                    )

                # Ждем 5 секунд перед следующей проверкой
                await asyncio.sleep(5)

            except Exception as e:
                logger.error(f"Ошибка при ожидании изображения: {e}")
                raise

        raise TimeoutError("Превышено время ожидания генерации изображения")

    async def wait_for_figure(self, task_id, max_wait_time=300):
        """Ожидание завершения генерации фигурки с проверкой каждые 15 секунд"""
        start_time = time.time()

        while time.time() - start_time < max_wait_time:
            try:
                status = self.check_figure_status(task_id)
                
                # Проверяем статус фигурки
                if status.get('status') == 'completed' and status.get('image_url'):
                    return status
                elif status.get('status') == 'failed':
                    raise Exception(f"Генерация фигурки провалилась: {status.get('error', 'Неизвестная ошибка')}")

                # Ждем 15 секунд перед следующей проверкой
                await asyncio.sleep(15)

            except Exception as e:
                logger.error(f"Ошибка при ожидании фигурки: {e}")
                raise

        raise TimeoutError("Превышено время ожидания генерации фигурки")

    def generate_figure(self, prompt, image_urls, output_format="png", image_size="auto"):
        """Генерация фигурки через Nano Banana Edit"""
        if not self.api_key:
            raise ValueError("KIE_API_KEY не настроен")

        # Логируем данные для отладки
        logger.info(f"Отправляем запрос с промптом: {prompt}")
        logger.info(f"Количество изображений: {len(image_urls)}")
        # URL не логируются из соображений безопасности (содержат токены)

        data = {
            'model': 'google/nano-banana-edit',
            'input': {
                'prompt': prompt,
                'image_urls': image_urls,
                'output_format': output_format,
                'image_size': image_size
            }
        }

        try:
            response = requests.post(NANO_BANANA_EDIT_ENDPOINT,
                                     headers=self.headers,
                                     json=data,
                                     timeout=30)
            response.raise_for_status()
            result = response.json()
            
            if result.get('code') == 200:
                task_id = result.get('data', {}).get('taskId')
                logger.info(f"Фигурка задача создана: {task_id}")
                return {'task_id': task_id}
            else:
                error_msg = result.get('msg', 'Неизвестная ошибка')
                raise ValueError(f"Ошибка API: {error_msg}")
                
        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка создания фигурки задачи: {e}")
            raise

    def check_figure_status(self, task_id):
        """Проверка статуса генерации фигурки"""
        try:
            response = requests.get(f'{NANO_BANANA_EDIT_STATUS_ENDPOINT}?taskId={task_id}',
                                    headers=self.headers,
                                    timeout=30)
            response.raise_for_status()
            result = response.json()
            
            if result.get('code') == 200:
                data = result.get('data', {})
                state = data.get('state', 'unknown')
                logger.info(f"Статус фигурки задачи {task_id}: {state}")
                
                # Конвертируем ответ в ожидаемый формат
                if state == 'success':
                    result_json = data.get('resultJson', '{}')
                    try:
                        result_data = json.loads(result_json)
                        result_urls = result_data.get('resultUrls', [])
                        if result_urls:
                            return {
                                'status': 'completed',
                                'image_url': result_urls[0]
                            }
                    except (json.JSONDecodeError, IndexError):
                        pass
                    
                    return {
                        'status': 'completed',
                        'image_url': None
                    }
                elif state == 'fail':
                    fail_msg = data.get('failMsg', 'Неизвестная ошибка')
                    return {
                        'status': 'failed',
                        'error': fail_msg
                    }
                else:  # waiting
                    return {'status': 'processing'}
            else:
                error_msg = result.get('msg', 'Неизвестная ошибка')
                raise ValueError(f"Ошибка API: {error_msg}")

        except requests.exceptions.RequestException as e:
            logger.error(f"Ошибка проверки статуса фигурки: {e}")
            raise

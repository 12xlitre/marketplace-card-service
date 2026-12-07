export const workflowGenerationErrors = {
  llm_key_missing: 'Проверьте подключение OpenAI.',
  missing_semantic_keywords: 'В сохранённом итоговом СЯ нет запросов для этой карточки.',
  workflow_semantic_required: 'Для этой карточки требуется сохранённое итоговое СЯ.',
  workflow_generation_failed: 'Черновик подготовить не удалось.',
  workflow_model_unavailable: 'Модель не ответила или временно недоступна.',
  workflow_model_request_rejected: 'Сервис модели отклонил запрос.',
  workflow_model_refused: 'Модель отказалась подготовить текст.',
  workflow_generation_response_invalid: 'Модель вернула ответ без готового текста.',
  workflow_description_rejected: 'Текст модели не прошёл проверки описания.',
  workflow_description_unchanged: 'Модель вернула исходный текст. Уточните пожелание и повторите.',
  workflow_description_rewrite_input_invalid: 'Введите описание до 6000 знаков и пожелание до 2000 знаков.',
  semantic_card_changed: 'Данные товара изменились. Создайте подбор по актуальной карточке.',
};

export function canRetryWorkflowDescription(error) {
  return ['workflow_model_unavailable', 'workflow_generation_response_invalid', 'workflow_generation_failed'].includes(error);
}

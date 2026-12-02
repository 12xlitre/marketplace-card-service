import unittest
from unittest.mock import patch

import server


class OzonContentTaskPromptsTest(unittest.TestCase):
  def test_description_uses_original_facts_and_is_not_truncated_to_wb_limit(self):
    original = ("Подставка для книг из стали. " * 100).strip()
    generated = ("Стальная подставка удерживает книги. " * 74).strip()
    removed = {"query": "пластиковая подставка", "ozonCount": 90}
    captured = {}

    def generate(marketplace, sections, evidence, *, clean_description):
      captured.update(marketplace=marketplace, sections=sections, evidence=evidence)
      clean = clean_description(generated + " УФ-защита сохраняется при нагрузке.")
      return {"description": {"value": clean, "reason": "Сохранены свойства товара."}}

    with patch.object(server, "generate_content_task_sections", side_effect=generate):
      result = server.build_ozon_content_task_result(
        {"rawFields": {"description": original}, "title": "Подставка для книг"},
        [{"query": "стальная подставка", "ozonCount": 200}, removed],
        [{"query": "подставка для книг", "ozonCount": 150}, removed],
        [removed],
        ["description"],
      )

    self.assertEqual((captured["marketplace"], captured["sections"]), ("Ozon", ["description"]))
    self.assertEqual(captured["evidence"]["card"]["description"], original)
    semantic = captured["evidence"]["semanticCore"]
    self.assertEqual([row["query"] for row in semantic["finalKeywords"]], ["стальная подставка", "подставка для книг"])
    self.assertEqual([row["query"] for row in semantic["removeKeywords"]], [removed["query"]])
    self.assertEqual(set(result["draftContent"]), {"description"})
    self.assertEqual(result["draftContent"]["description"]["value"], generated)
    self.assertGreater(len(result["draftContent"]["description"]["value"]), 2000)

  def test_characteristic_draft_only_contains_source_names_and_values(self):
    generated = {"characteristics": [
      {"name": "цвет", "value": "белый", "reason": "Значение подтверждено."},
      {"name": "Материал", "value": "Сталь", "reason": "Новый ключ."},
      {"name": "Размер", "value": "100 см", "reason": "Нет в источнике."},
      {"name": "Высота", "value": "Высота", "reason": "Пустое поле."},
    ]}
    with patch.object(server, "generate_content_task_sections", return_value=generated):
      result = server.build_ozon_content_task_result(
        {"title": "Подставка", "characteristics": {"Цвет": "Белый", "Материал": "Стекло", "Высота": None}},
        [{"query": "стальная подставка", "ozonCount": 200}], [], [], ["characteristics"],
      )

    self.assertEqual(result["draftContent"], {"characteristics": [
      {"name": "Цвет", "value": "Белый", "reason": "Значение подтверждено."},
    ]})

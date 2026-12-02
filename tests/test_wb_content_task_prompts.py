import unittest
from unittest.mock import patch

import server


class WbContentTaskPromptsTest(unittest.TestCase):
  card = {
    "title": "Чехол для хранения одежды",
    "description": "Чехол с застёжкой защищает одежду при хранении. Плотная ткань сохраняет форму чехла.",
    "subjectName": "Чехлы для одежды",
    "characteristics": [
      {"name": "Цвет", "value": ["белый", "синий"]},
      {"name": "Материал", "value": "полиэстер"},
    ],
  }

  def test_description_uses_original_and_current_approved_keywords(self):
    def generate(marketplace, sections, evidence, *, clean_description):
      self.assertEqual((marketplace, sections), ("Wildberries", ["description"]))
      original = self.card["description"]
      self.assertEqual(evidence["card"]["description"], original)
      self.assertEqual(evidence["constraints"], {
        "titleMaxChars": 60,
        **server.content_task_description_constraints(original, 2000, 1700, 1950),
      })
      semantic = evidence["semanticCore"]
      self.assertEqual([row["query"] for row in semantic["currentKeywords"]], ["чехол с застёжкой"])
      self.assertEqual([row["query"] for row in semantic["finalKeywords"]], ["чехол для хранения", "чехол с застёжкой"])
      self.assertEqual([row["query"] for row in semantic["removeKeywords"]], ["чехол из кожи"])
      self.assertEqual(clean_description(f"{original} Категория не указана."), original)
      return {"description": {"value": original, "reason": "Использованы факты исходного описания"}}

    with patch.object(server, "generate_content_task_sections", side_effect=generate):
      result = server.build_wb_content_task_result(
        "demo-wb", "123", self.card, [{"query": "чехол для хранения"}],
        [{"query": "чехол из кожи"}, {"query": "чехол с застёжкой"}], [{"query": "чехол из кожи"}], ["description"],
      )
    self.assertEqual(set(result["draftContent"]), {"description"})

  def test_title_is_trimmed_to_wb_limit_without_expanding_description(self):
    draft = {"title": {"value": "Чехол для хранения одежды " * 4, "reason": "Учтён основной запрос"}}
    with patch.object(server, "generate_content_task_sections", return_value=draft), \
      patch.object(server, "content_reoptimization_expand_description") as expand:
      result = server.build_wb_content_task_result("demo-wb", "123", self.card, ["чехол"], [], [], ["title"])
    self.assertEqual(set(result["draftContent"]), {"title"})
    self.assertLessEqual(len(result["draftContent"]["title"]["value"]), 60)
    expand.assert_not_called()

  def test_characteristics_require_confirmed_names_and_values(self):
    draft = {"characteristics": [
      {"name": "Цвет", "value": "белый", "reason": "Подтверждён в карточке"},
      {"name": "Материал", "value": "кожа", "reason": "Есть в поисковых запросах"},
      {"name": "Размер", "value": "белый", "reason": "Поле отсутствует в карточке"},
    ]}
    with patch.object(server, "generate_content_task_sections", return_value=draft):
      result = server.build_wb_content_task_result(
        "demo-wb", "123", self.card, ["чехол из кожи"], [], [], ["characteristics"],
      )
    self.assertEqual(result["draftContent"]["characteristics"], [
      {"name": "Цвет", "value": "белый, синий", "reason": "Подтверждён в карточке"},
    ])

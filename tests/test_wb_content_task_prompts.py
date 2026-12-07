import json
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

  def test_short_description_expands_within_wb_limit_after_compression(self):
    sentence = 'Для хранения одежды подходит чехол из плотной ткани с застёжкой. '
    overlong = (sentence * 40).strip()
    preferred = (sentence * 29).strip()
    self.assertGreater(len(overlong), 2000)
    self.assertTrue(1800 <= len(preferred) <= 2000)
    replies = [({'choices': [{'message': {'content': json.dumps({'description': {'value': value}})}}]}, 'test-model', 'test-provider')
               for value in (overlong, preferred)]
    with patch.object(server, 'content_reoptimization_completion', side_effect=replies) as model:
      result = server.build_wb_content_task_result(
        'demo-wb', '123', self.card, [{'query': 'чехол для хранения', 'wbCount': 90}], [], [], ['description'],
      )['draftContent']

    first, repair = [json.loads(call.args[0][1]['content']) for call in model.call_args_list]
    constraints = first['evidenceBundle']['constraints']
    self.assertEqual((constraints['descriptionTargetMinChars'], constraints['descriptionTargetMaxChars']), (1800, 2000))
    self.assertEqual(repair['draftToShorten'], overlong)
    self.assertEqual(repair['targetChars'], [1800, 2000])
    self.assertEqual(result['description']['value'], preferred)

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

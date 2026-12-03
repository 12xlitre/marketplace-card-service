import json
import unittest
from unittest.mock import patch

import server


def description_completion(text):
  return {"choices": [{"message": {"content": text}}]}, "test-model", "test-provider"


class OzonContentTaskPromptsTest(unittest.TestCase):
  original = ("Стальная подставка помогает расставить книги на полке. " * 20).strip()
  rewrite_sentence = "На стальной подставке удобно разместить книги. "

  def generate_description(self):
    result = server.build_ozon_content_task_result(
      {"title": "Стальная подставка для книг", "description": self.original},
      [{"query": "стальная подставка", "ozonCount": 90}], [], [], ["description"],
    )
    return result["draftContent"]["description"]

  def test_description_keeps_closest_usable_reply_after_late_failure(self):
    shorter = (self.rewrite_sentence * 19).strip()
    closest = (self.rewrite_sentence * 20).strip()
    replies = [description_completion(json.dumps({"description": {"value": text}}))
               for text in (shorter, closest)]
    self.assertGreater(len(closest), len(self.original) * .8)
    self.assertLess(len(closest), len(self.original) * .9)
    for late_failure in (description_completion('Неполный JSON: {'), TimeoutError()):
      with self.subTest(late_failure=type(late_failure).__name__):
        with patch.object(server, "content_reoptimization_completion", side_effect=[*replies, late_failure]) as model:
          result = self.generate_description()
        self.assertEqual(model.call_count, 3)
        self.assertEqual(result["value"], closest)
        self.assertIn(str(len(self.original)), result["reason"])
        self.assertIn(str(len(closest)), result["reason"])

  def test_description_rejects_far_shorter_and_unchanged_replies(self):
    far_shorter = (self.rewrite_sentence * 13).strip()
    self.assertLess(len(far_shorter), len(self.original) * .8)
    for candidate in (far_shorter, self.original):
      with self.subTest(candidate_chars=len(candidate)):
        reply = description_completion(json.dumps({"description": {"value": candidate}}))
        with patch.object(server, "content_reoptimization_completion", return_value=reply) as model:
          with self.assertRaises(server.ContentTaskDescriptionError) as error:
            self.generate_description()
        self.assertEqual(model.call_count, 3)
        self.assertEqual(error.exception.details["sourceChars"], len(self.original))
        self.assertEqual(error.exception.details["attempts"], [{
          "rawChars": len(candidate), "cleanChars": len(candidate), "sameAsSource": candidate == self.original,
        }] * 3)

  def test_description_retries_malformed_reply_and_prefers_later_in_range_text(self):
    near_miss = (self.rewrite_sentence * 20).strip()
    preferred = (self.rewrite_sentence * 23).strip()
    replies = [description_completion('Неполный JSON: {')]
    replies.extend(description_completion(json.dumps({"description": {"value": text}}))
                   for text in (near_miss, preferred))

    with patch.object(server, "content_reoptimization_completion", side_effect=replies) as model:
      result = self.generate_description()

    self.assertEqual(model.call_count, 3)
    self.assertEqual(result["value"], preferred)

  def test_in_range_description_with_keyword_footer_is_rewritten_as_prose(self):
    footer = " Ключевые запросы: стальная подставка, подставка для книг, держатель для книг."
    contaminated = (self.rewrite_sentence * 22).strip() + footer
    preferred = (self.rewrite_sentence * 23).strip()
    self.assertLessEqual(abs(len(contaminated) - len(self.original)), len(self.original) * .1)
    replies = [
      description_completion(json.dumps({"description":{"value":contaminated}})),
      description_completion(json.dumps({"description":{
        "value":preferred,"reason":"Учтены ключи: стальная подставка и подставка для книг.",
      }})),
    ]
    with patch.object(server, "content_reoptimization_completion", side_effect=replies) as model:
      result = self.generate_description()

    self.assertEqual(model.call_count,2)
    repair = json.loads(model.call_args_list[1].args[0][1]["content"])
    self.assertEqual(repair["draftToEdit"],contaminated)
    self.assertEqual(repair["cardFacts"]["description"],self.original)
    self.assertEqual(result["value"],preferred)
    self.assertIn("Учтены ключи",result["reason"])

  def test_only_keyword_list_replies_never_become_a_generated_description(self):
    contaminated = (self.rewrite_sentence * 19).strip() + " SEO-ключи: стальная подставка, подставка для книг."
    reply = description_completion(json.dumps({"description":{"value":contaminated}}))
    with patch.object(server, "content_reoptimization_completion", return_value=reply) as model:
      with self.assertRaises(server.ContentTaskDescriptionError) as error:
        self.generate_description()
    self.assertEqual(model.call_count,3)
    self.assertEqual([attempt["keywordList"] for attempt in error.exception.details["attempts"]], ["labelled"] * 3)

  def test_overlong_description_is_edited_with_word_limit_instead_of_regenerating_other_fields(self):
    overlong = (self.rewrite_sentence * 32).strip()
    preferred = (self.rewrite_sentence * 23).strip()
    self.assertGreater(len(overlong), len(self.original) * 1.2)
    title = {"value": "Стальная подставка для книг", "reason": "Уточнён главный признак."}
    replies = [
      description_completion(json.dumps({"title":title,"description":{"value":overlong}})),
      description_completion(json.dumps({"description":{"value":"Стальная подставка."}})),
      description_completion(json.dumps({"title":{"value":"Другое название"},"description":{"value":preferred}})),
    ]
    with patch.object(server, "content_reoptimization_completion", side_effect=replies) as model:
      result = server.build_ozon_content_task_result(
        {"title":"Подставка для книг","description":self.original},
        [{"query":"на стальной подставке","ozonCount":90}], [], [], ["title","description"],
      )["draftContent"]
    self.assertEqual(model.call_count, 3)
    messages = model.call_args_list[1].args[0]
    request = json.loads(messages[1]["content"])
    self.assertEqual(request["draftToShorten"], overlong)
    self.assertEqual(request["cardFacts"]["description"], self.original)
    self.assertEqual(request["draftChars"], len(overlong))
    self.assertLess(request["maxWords"], request["draftWords"])
    self.assertEqual(request["keepPhrases"], ["на стальной подставке"])
    self.assertNotIn('"title"', messages[0]["content"])
    self.assertEqual(model.call_args_list[2].args[0][:2], messages)
    self.assertEqual(result["description"]["value"], preferred)
    self.assertEqual(result["title"], title)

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

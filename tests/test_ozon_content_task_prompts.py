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

  def test_ozon_description_keeps_useful_numbers_and_paragraphs_across_categories(self):
    examples = [
      {
        "title": "Форма для выпечки",
        "source": "Форма подходит для приготовления домашнего пирога.",
        "facts": {"Диаметр": "24 см"},
        "paragraphs": [
          "В форме диаметром 24 см можно испечь пирог для семейного чаепития. "
          "Такая форма подойдёт для рецептов, в которых указан этот диаметр.",
          "Выложите тесто в форму и распределите его по дну. "
          "Для выпечки следуйте времени и температуре из выбранного рецепта.",
        ],
      },
      {
        "title": "Набор кистей для рисования",
        "source": "Кисти подходят для рисования на бумаге.",
        "facts": {"Количество в наборе": "6 шт"},
        "paragraphs": [
          "В наборе шесть кистей для работы на бумаге. "
          "Кисти можно использовать, когда нужно чередовать цвета в одном рисунке.",
          "Держите нужные кисти под рукой во время занятия. "
          "Выберите отдельную кисть для нового цвета, если хотите сохранить его чистым.",
        ],
      },
      {
        "title": "Набор сменных кассет для фильтра",
        "source": "Сменные кассеты для фильтра-кувшина подходят для ежедневного использования.",
        "facts": {
          "Габариты кассеты": "7 × 13 см",
          "Объём совместимого кувшина": "2,5 л",
          "Совместимые модели": "Чайка А-12",
          "Количество в упаковке": "20 шт",
        },
        "paragraphs": [
          "Кассеты размером 7 × 13 см подходят для кувшина «Чайка А-12» объёмом 2,5 л. "
          "Перед заменой сверьте название модели на своём кувшине.",
          "В упаковке 20 кассет. Держите запас дома и заменяйте кассеты в соответствии с инструкцией к кувшину.",
        ],
      },
    ]
    for example in examples:
      with self.subTest(product=example["title"]):
        source = example["source"]
        card = {"title": example["title"], "description": source, "characteristics": [
          {"name": name, "value": [value]} for name, value in example["facts"].items()
        ]}
        preferred = "\n\n".join(example["paragraphs"])
        wrapped = preferred.replace(" ", "\n", 1)
        reply = description_completion(json.dumps({"description": {"value": wrapped}}))
        with patch.object(server, "content_reoptimization_completion", side_effect=[reply, TimeoutError()]) as model:
          result = server.build_ozon_content_task_result(card, [], [], [], ["description"])

        self.assertEqual(result["draftContent"]["description"]["value"], preferred)
        first = model.call_args_list[0].args[0]
        evidence = json.loads(first[1]["content"])["evidenceBundle"]
        self.assertEqual(evidence["card"]["description"], source)
        self.assertEqual({row["name"]: row["values"] for row in evidence["card"]["characteristics"]},
                         {key: [item] for key, item in example["facts"].items()})

  def test_ozon_description_drops_standalone_metadata_in_source_and_output(self):
    metadata = (
      "Вес с упаковкой — 650 г. Габариты упаковки: 32 × 21 × 4 см. "
      "Рост модели на фото — 172 см. Страна производства — Китай. "
      "Производитель: Китай. Изготовитель: Китай. Артикул продавца: CL-100."
    )
    facts = {
      "Материал": "Хлопок",
      "Вес с упаковкой": "650 г",
      "Габариты упаковки": "32 × 21 × 4 см",
      "Параметры модели на фото": "172 см",
      "Страна производства": "Китай",
      "Производитель": "Китай",
      "Изготовитель": "Китай",
      "Артикул продавца": "CL-100",
    }
    source = "Хлопковая рубашка свободного кроя с длинными рукавами."
    card = {"title": "Рубашка Чайка", "brand": "Чайка", "description": source + " " + metadata,
            "characteristics": facts.copy()}
    paragraphs = (
      "Рубашка «Чайка» сшита из хлопка. Свободный крой оставляет место для дополнительного слоя одежды. "
      "Носите её застёгнутой или нараспашку поверх однотонной футболки.",
      "Длинные рукава легко подвернуть. Для повседневных прогулок сочетайте рубашку с брюками. "
      "Если нужен более свободный образ, оставьте рубашку расстёгнутой и добавьте прямые джинсы.",
    )
    contaminated = paragraphs[0] + " " + metadata + "\n\n" + paragraphs[1]
    reply = description_completion(json.dumps({"description": {"value": contaminated}}))
    with patch.object(server, "content_reoptimization_completion", side_effect=[reply, TimeoutError()]) as model:
      result = server.build_ozon_content_task_result(card, [], [], [], ["description"])

    evidence = json.loads(model.call_args_list[0].args[0][1]["content"])["evidenceBundle"]
    self.assertEqual(evidence["card"]["description"], source)
    self.assertEqual(evidence["card"]["brand"], "Чайка")
    self.assertEqual({row["name"]: row["values"] for row in evidence["card"]["characteristics"]},
                     {"Материал": ["Хлопок"]})
    self.assertEqual(result["draftContent"]["description"]["value"], "\n\n".join(paragraphs))
    self.assertEqual(card["characteristics"], facts)

  def test_ozon_description_rewrites_mixed_metadata_within_the_target_range(self):
    original = ("Хлопковая рубашка свободного кроя с длинными рукавами. " * 20).strip()
    card = {"title": "Хлопковая рубашка", "description": original}
    sentence = "Хлопковая рубашка сохраняет свободу движения. "
    mixed = ("Размер на модели на фото — M (параметры модели: 82–66–90, рост 173 см), "
             "а свободный крой рубашки удобен для дополнительного слоя.")
    ideal = (sentence * 21).strip() + " " + mixed
    preferred = (sentence * 24).strip()
    bounds = server.content_task_description_constraints(original, 4000, 1200, 2500)
    self.assertTrue(bounds["descriptionTargetMinChars"] <= len(ideal) <= bounds["descriptionTargetMaxChars"])
    replies = [description_completion(json.dumps({"description": {"value": value}})) for value in (ideal, preferred)]
    with patch.object(server, "content_reoptimization_completion", side_effect=replies) as model:
      result = server.build_ozon_content_task_result(card, [], [], [], ["description"])

    self.assertEqual(model.call_count, 2)
    repair = json.loads(model.call_args_list[1].args[0][1]["content"])
    self.assertTrue(repair["technicalMetadataToRemove"])
    self.assertEqual(result["draftContent"]["description"]["value"], preferred)

  def test_ozon_description_saves_safe_paragraphs_after_repeated_metadata_replies(self):
    long_original = ("Стальная подставка рассчитана на книги, которые хранятся вертикально на полке. " * 24).strip()
    long_first = ("На стальной подставке удобно разместить книги. " * 18).strip()
    long_second = ("На полке подставка удерживает книги вертикально. " * 16).strip()
    examples = [
      {
        "title": "Хлопковая рубашка",
        "source": "Хлопковая рубашка свободного кроя. Длинные рукава можно подвернуть.",
        "metadata": "Рубашка изготовлена в Китае, но её можно носить как дополнительный слой.",
        "paragraphs": (
          "Рубашка из хлопка подойдёт для повседневных прогулок. "
          "Свободный крой позволяет носить её поверх футболки.",
          "Длинные рукава можно подвернуть. Сочетайте рубашку с прямыми джинсами "
          "или брюками свободного кроя.",
        ),
      },
      {
        "title": "Стальная подставка для книг",
        "source": long_original,
        "metadata": "Стальная подставка изготовлена в Китае, а гладкие края помогают переставлять книги.",
        "paragraphs": (long_first, long_second),
      },
    ]
    for example in examples:
      with self.subTest(product=example["title"]):
        source = example["source"]
        metadata = example["metadata"]
        first, second = example["paragraphs"]
        source_with_metadata = source + " " + metadata
        original_length = len(source_with_metadata)
        preferred = first + "\n\n" + second
        candidate = first + " " + metadata + "\n\n" + second
        bounds = server.content_task_description_constraints(source_with_metadata, 4000, 1200, 2500)
        fallback_min = bounds.get("descriptionExpansionMinChars", (4 * original_length + 4) // 5)
        self.assertGreaterEqual(len(preferred), fallback_min)
        self.assertLess(len(preferred), bounds["descriptionTargetMinChars"])
        card = {"title": example["title"], "description": source_with_metadata}
        reply = description_completion(json.dumps({"description": {"value": candidate}}))
        with patch.object(server, "content_reoptimization_completion", return_value=reply) as model:
          result = server.build_ozon_content_task_result(card, [], [], [], ["description"])

        self.assertEqual(model.call_count, 3)
        requests = [json.loads(call.args[0][1]["content"]) for call in model.call_args_list]
        initial = requests[0]["evidenceBundle"]
        self.assertEqual(initial["card"]["description"], source)
        self.assertEqual(initial["constraints"]["originalDescriptionChars"], original_length)
        self.assertEqual(requests[1]["draftToEdit"], preferred)
        self.assertEqual(requests[2]["draftToEdit"], preferred)
        self.assertEqual(result["draftContent"]["description"]["value"], preferred)
        self.assertEqual(card["description"], source_with_metadata)

  def test_ozon_description_rejects_metadata_fallback_without_useful_sentences(self):
    mixed = "Стальная подставка изготовлена в Китае, а гладкие края позволяют легко переставлять книги. "
    near = (mixed * 10).strip()
    bounds = server.content_task_description_constraints(self.original, 4000, 1200, 2500)
    self.assertLess(len(near), bounds["descriptionTargetMinChars"])
    self.assertGreaterEqual(len(near), len(self.original) * .8)
    reply = description_completion(json.dumps({"description": {"value": near}}))
    with patch.object(server, "content_reoptimization_completion", return_value=reply) as model:
      with self.assertRaises(server.ContentTaskDescriptionError) as error:
        self.generate_description()
    self.assertEqual(model.call_count, 3)
    self.assertTrue(all(attempt.get("technicalMetadata") for attempt in error.exception.details["attempts"]))

  def test_ozon_description_style_is_scoped_to_focused_description_generation(self):
    style = server.OZON_CONTENT_TASK_DESCRIPTION_STYLE.strip()
    for concept in ("естественн", "синоним", "идентификатор", "упаковк", "эмодзи", "хештег"):
      with self.subTest(concept=concept):
        self.assertIn(concept, style.casefold())

    card = {"title": "Стальная подставка для книг", "characteristics": [
      {"name": "Производитель", "value": ["Китай"]},
    ]}
    keyword = {"query": "стальная подставка", "wbCount": 90, "ozonCount": 90}
    semantic = {"cardKey": "1001", "final": [keyword]}
    reply = description_completion(json.dumps({
      "title": {"value": card["title"]},
      "description": {"value": (self.rewrite_sentence * 40).strip() + " Производитель: Китай."},
      "characteristics": [{"name": "Производитель", "value": "Китай"}],
    }))
    generators = {
      "Ozon title only": lambda: server.build_ozon_content_task_result(card, [], [], [], ["title"]),
      "Ozon characteristics only": lambda: server.build_ozon_content_task_result(card, [], [], [], ["characteristics"]),
      "Ozon standard card": lambda: server.build_ozon_card_content_reoptimization_result(card, semantic),
      "Wildberries description": lambda: server.build_wb_content_task_result("demo-wb", "123", card, [keyword], [], [], ["description"]),
    }
    for path, generate in generators.items():
      with self.subTest(path=path):
        with patch.object(server, "content_reoptimization_configured", return_value=True), \
            patch.object(server, "content_reoptimization_completion", return_value=reply) as model:
          result = generate()
        model.assert_called_once()
        messages = model.call_args.args[0]
        self.assertNotIn(style, messages[0]["content"])
        evidence = json.loads(messages[1]["content"])["evidenceBundle"]
        self.assertIn("Производитель", [row["name"] for row in evidence["card"]["characteristics"]])
        if path == "Ozon characteristics only":
          self.assertEqual(result["draftContent"]["characteristics"][0]["value"], "Китай")
        if path == "Wildberries description":
          self.assertIn("Производитель: Китай.", result["draftContent"]["description"]["value"])

  def test_expansion_policy_uses_visible_source_length_and_preserves_empty_policy(self):
    for limit, minimum, empty_maximum in ((4000, 1200, 2500), (2000, 1700, 1950)):
      with self.subTest(limit=limit):
        short = server.content_task_description_constraints('<p>' + 'а' * 1000 + '</p>', limit, minimum, empty_maximum)
        self.assertEqual(short['originalDescriptionChars'], 1000)
        self.assertEqual(short['descriptionTargetMinChars'], 2250 if limit == 4000 else 1800)
        self.assertEqual(short['descriptionTargetMaxChars'], min(2500, limit))
        self.assertEqual(short['descriptionMaxChars'], min(2500, limit))
        self.assertEqual(short['descriptionExpansionMinChars'], 1150)
        self.assertNotIn('descriptionTargetWords', short)

        detailed = server.content_task_description_constraints('а' * 1001, limit, minimum, empty_maximum)
        self.assertEqual((detailed['descriptionTargetMinChars'], detailed['descriptionTargetMaxChars']), (901, 1101))
        self.assertNotIn('descriptionExpansionMinChars', detailed)

        empty = server.content_task_description_constraints('<p> </p>', limit, minimum, empty_maximum)
        self.assertEqual((empty['descriptionTargetMinChars'], empty['descriptionTargetMaxChars']), (minimum, empty_maximum))
        self.assertNotIn('descriptionExpansionMinChars', empty)

  def test_short_description_rewrites_keyword_footer_into_expanded_prose(self):
    self.original = 'Стальная подставка для книг.'
    preferred = (self.rewrite_sentence * 49).strip()
    self.assertTrue(2250 <= len(preferred) <= 2500)
    contaminated = preferred + ' Ключевые запросы: стальная подставка, подставка для книг.'
    replies = [description_completion(json.dumps({'description': {'value': value}})) for value in (contaminated, preferred)]
    with patch.object(server, 'content_reoptimization_completion', side_effect=replies) as model:
      result = self.generate_description()

    first, repair = [call.args[0] for call in model.call_args_list]
    constraints = json.loads(first[1]['content'])['evidenceBundle']['constraints']
    self.assertEqual((constraints['descriptionTargetMinChars'], constraints['descriptionTargetMaxChars']), (2250, 2500))
    self.assertIn('Разверни короткое исходное описание', first[0]['content'])
    self.assertIn('Разверни короткое исходное описание', repair[0]['content'])
    for messages in (first, repair):
      self.assertEqual(messages[0]['role'], 'system')
      self.assertIn(server.OZON_CONTENT_TASK_DESCRIPTION_STYLE.strip(), messages[0]['content'])
    self.assertEqual(json.loads(repair[1]['content'])['targetChars'], [2250, 2500])
    self.assertEqual(result['value'], preferred)

  def test_short_description_keeps_annotated_growth_but_rejects_source_size_rewrite(self):
    self.original = 'Стальная подставка для книг.'
    tiny_rewrite = 'Подставка для книг из стали.'
    tiny_reply = description_completion(json.dumps({'description': {'value': tiny_rewrite}}))
    expanded = ('На стальной подставке удобно разместить книги. '
                'Она помогает выделить отдельное место для подборки книг на столе или полке.')
    expanded_reply = description_completion(json.dumps({'description': {'value': expanded}}))
    with patch.object(server, 'content_reoptimization_completion', side_effect=[tiny_reply, expanded_reply, TimeoutError()]) as model:
      result = self.generate_description()

    feedback = model.call_args_list[1].args[0][-1]['content']
    self.assertIn('от 2250 до 2500', feedback)
    self.assertIn('факты из карточки', feedback)
    self.assertEqual(result['value'], expanded)
    self.assertIn(f'новое {len(expanded)}', result['reason'])
    self.assertIn('2250–2500', result['reason'])

    with patch.object(server, 'content_reoptimization_completion', return_value=tiny_reply) as model:
      with self.assertRaises(server.ContentTaskDescriptionError):
        self.generate_description()
    self.assertEqual(model.call_count, 3)

  def test_short_description_prefers_full_draft_over_usable_shorter_rewrite(self):
    self.original = 'Стальная подставка для книг.'
    shorter = (self.rewrite_sentence * 31).strip()
    preferred = (self.rewrite_sentence * 51).strip()
    self.assertTrue(1200 < len(shorter) < 2250)
    replies = [description_completion(json.dumps({'description': {'value': value}})) for value in (shorter, preferred)]
    with patch.object(server, 'content_reoptimization_completion', side_effect=replies) as model:
      result = self.generate_description()
    self.assertEqual(model.call_count, 2)
    self.assertEqual(result['value'], preferred)

  def test_short_description_cap_counts_saved_paragraph_separators(self):
    self.original = 'Стальная подставка для книг.'
    raw_paragraphs = f"<p>{self.rewrite_sentence.strip().rstrip('.')}</p>" * 54
    long_paragraphs = server.workflow_crm_plain_text(raw_paragraphs, 3)
    self.assertLessEqual(len(' '.join(long_paragraphs.split())), 2500)
    self.assertGreater(len(long_paragraphs), 2500)
    preferred = (self.rewrite_sentence * 51).strip()
    replies = [description_completion(json.dumps({'description': {'value': value}})) for value in (raw_paragraphs, preferred)]
    with patch.object(server, 'content_reoptimization_completion', side_effect=replies) as model:
      result = self.generate_description()

    repair = json.loads(model.call_args_list[1].args[0][1]['content'])
    self.assertEqual(repair['draftChars'], len(long_paragraphs))
    self.assertEqual(repair['targetChars'], [2250, 2500])
    self.assertEqual(result['value'], preferred)

  def test_description_keeps_closest_usable_reply_after_late_failure(self):
    shorter = (self.rewrite_sentence * 19).strip()
    closest = (self.rewrite_sentence * 20).strip()
    replies = [description_completion(json.dumps({"description": {"value": text}}))
               for text in (shorter, closest)]
    self.assertGreater(len(closest), len(self.original) * .8)
    self.assertLess(len(closest), len(self.original) * .9)
    refused = ({"choices":[{"message":{"refusal":"fixture"}}]},"fixture","openai")
    for late_failure in (description_completion('Неполный JSON: {'), TimeoutError(), refused):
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
    self.assertIn(server.OZON_CONTENT_TASK_DESCRIPTION_STYLE.strip(), messages[0]["content"])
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

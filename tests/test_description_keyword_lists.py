import unittest

import server


class DescriptionKeywordListsTest(unittest.TestCase):
  def test_labelled_keyword_list_after_prose_and_in_markdown_or_html(self):
    for text in (
      "Плед можно стирать. Ключевые запросы: плед на кровать, покрывало, плед хлопковый.",
      "Плед можно стирать.\n\n**Ключевые запросы:**\n- плед на кровать\n- плед хлопковый",
      "Плед можно стирать.\n\n### Поисковые фразы\n- плед на кровать",
      "Плед можно стирать. Использованные ключевые фразы — плед на кровать, плед для кровати.",
      "Плед можно стирать. Учтены ключи: плед на кровать, плед для кровати.",
      "<p>Плед можно стирать.</p><h4>SEO‑ключи</h4><ul><li>хлопковый плед</li></ul>",
      "Плед можно стирать. Ключевые запросы&nbsp;: плед на кровать.",
    ):
      with self.subTest(text=text):
        self.assertEqual(server.content_description_keyword_list_kind(text), "labelled")

  def test_unlabelled_lists_need_three_complete_approved_multiword_phrases(self):
    keywords = [{"query": "плед на кровать"}, {"query": "хлопковый плед"}, "плед для кровати", "одеяло"]
    for text in (
      "Плед можно стирать. Плед на кровать, хлопковый плед, плед для кровати.",
      "Плед можно стирать.\n\n- плед на кровать\n- хлопковый плед\n- плед для кровати",
      "<p>Плед можно стирать.</p><ul><li>плед на кровать</li><li>хлопковый плед</li><li>плед для кровати</li></ul>",
    ):
      with self.subTest(text=text):
        self.assertEqual(server.content_description_keyword_list_kind(text, keywords), "unlabelled")
    for text in (
      "Плед на кровать, хлопковый плед.",
      "Плед на кровать, хлопковый плед, одеяло.",
      "Плед на кровать, хлопковый плед, непроницаемый тент.",
      "Хлопковый плед на кровать можно стирать. Такой плед для кровати подойдёт для дачи.",
    ):
      with self.subTest(text=text):
        self.assertEqual(server.content_description_keyword_list_kind(text, keywords), "")

  def test_buyer_facing_lists_are_preserved_even_if_terms_match_semantics(self):
    keywords = ["белая наволочка", "хлопковая простыня", "пододеяльник на молнии"]
    for text in (
      "Комплектация: белая наволочка, хлопковая простыня, пододеяльник на молнии.",
      "Комплектация:\n\n- белая наволочка\n- хлопковая простыня\n- пододеяльник на молнии",
      "<p>В комплекте:</p><ul><li>Белая наволочка</li><li>Хлопковая простыня</li><li>Пододеяльник на молнии</li></ul>",
      "Ключи: гаечный, торцевой и шестигранный.",
      "Книга помогает находить поисковые запросы: это упражнение включено во вторую главу.",
    ):
      with self.subTest(text=text):
        self.assertEqual(server.content_description_keyword_list_kind(text, keywords), "")

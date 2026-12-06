import re
import unittest
from collections import defaultdict
from pathlib import Path

from core import LETTERS, load_bank


ARTICLE_ID = re.compile(r"^(\d{4}-\d{2})-(\d+)-careful([12])$")


class BankIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bank_path = Path(__file__).resolve().parent.parent / "bank.json"
        bank = load_bank(cls.bank_path)
        cls.articles = bank["articles"]
        cls.dictionary = bank["dictionary"]

    def test_articles_have_unique_ids_and_complete_two_passage_sets(self):
        self.assertEqual(len(self.articles), 30)
        seen_ids = set()
        papers = defaultdict(list)

        for article in self.articles:
            article_id = article["id"]
            self.assertNotIn(article_id, seen_ids, f"重复篇目 ID: {article_id}")
            seen_ids.add(article_id)

            match = ARTICLE_ID.match(article_id)
            self.assertIsNotNone(match, f"篇目 ID 格式异常: {article_id}")
            session_prefix, set_str, part_str = match.groups()
            self.assertEqual(article["set"], int(set_str), f"套次字段不匹配: {article_id}")
            self.assertEqual(article["part"], int(part_str), f"篇次字段不匹配: {article_id}")
            papers[f"{session_prefix}-{set_str}"].append(article["part"])

        for paper_id, parts in papers.items():
            self.assertEqual(parts, [1, 2], f"试卷 {paper_id} 篇次结构异常: {parts}")

    def test_passages_questions_translations_and_evidence_are_valid(self):
        for article in self.articles:
            article_id = article["id"]
            self.assertTrue(article["title"].strip(), f"{article_id} 缺少英文标题")
            self.assertTrue(article["title_zh"].strip(), f"{article_id} 缺少中文标题")

            paragraphs = article["paragraphs"]
            self.assertGreaterEqual(len(paragraphs), 2, f"{article_id} 段落数过少: {len(paragraphs)}")
            sentences = []
            for para_idx, paragraph in enumerate(paragraphs, start=1):
                self.assertTrue(paragraph, f"{article_id} 第 {para_idx} 段为空")
                for sent in paragraph:
                    self.assertTrue(sent["en"].strip(), f"{article_id} 存在空英文句")
                    self.assertTrue(sent["zh"].strip(), f"{article_id} 存在空中文译句")
                    sentences.append(sent)

            questions = article["questions"]
            self.assertEqual(len(questions), 5, f"{article_id} 题目数量非 5: {len(questions)}")
            seen_nos = set()
            for question in questions:
                q_no = question["no"]
                self.assertNotIn(q_no, seen_nos, f"{article_id} 题号重复: {q_no}")
                seen_nos.add(q_no)
                self.assertIn(question["answer"], LETTERS, f"{article_id} 第 {q_no} 题答案无效")
                self.assertTrue(question["stem"].strip(), f"{article_id} 第 {q_no} 题缺少英文题干")
                self.assertTrue(question["stem_zh"].strip(), f"{article_id} 第 {q_no} 题缺少中文题干")
                self.assertEqual(set(question["options"]), set(LETTERS), f"{article_id} 第 {q_no} 题选项键异常")
                self.assertEqual(set(question["options_zh"]), set(LETTERS), f"{article_id} 第 {q_no} 题中文选项键异常")
                for letter in LETTERS:
                    self.assertTrue(question["options"][letter].strip(), f"{article_id} 第 {q_no} 题选项 {letter} 为空")
                    self.assertTrue(question["options_zh"][letter].strip(), f"{article_id} 第 {q_no} 题中文选项 {letter} 为空")

                evidence = question["evidence"]
                self.assertTrue(evidence, f"{article_id} 第 {q_no} 题缺少依据句")
                self.assertEqual(len(evidence), len(set(evidence)), f"{article_id} 第 {q_no} 题依据句重复: {evidence}")
                for idx in evidence:
                    self.assertIsInstance(idx, int, f"{article_id} 第 {q_no} 题依据句非整数: {idx}")
                    self.assertTrue(1 <= idx <= len(sentences),
                                    f"{article_id} 第 {q_no} 题依据句 {idx} 越界 (总句数 {len(sentences)})")
                self.assertTrue(question["explanation"].strip(), f"{article_id} 第 {q_no} 题缺少解析")

    def test_dictionary_entries_are_normalized_and_non_empty(self):
        self.assertGreaterEqual(len(self.dictionary), 3000)
        for word, meaning in self.dictionary.items():
            self.assertTrue(word and word == word.lower(), f"词库键未规范为小写: {word!r}")
            self.assertTrue(meaning.strip(), f"词库词条释义为空: {word!r}")


if __name__ == "__main__":
    unittest.main()

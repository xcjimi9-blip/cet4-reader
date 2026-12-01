import json
import sys
from pathlib import Path
from zipfile import ZipFile


# Sentence numbers are one-based and follow the order in each source passage.
NOTES = {
    (1, "careful1"): [
        ([3, 4], "原文将餐桌上想要的品质与钱包所能负担的价格放在一起，形成选择上的两难。"),
        ([6, 7], "研究无法就有机食品是否更好给出明确结论，实际判断取决于产品，也涉及权衡。"),
        ([11, 12, 13], "原文直接指出两类食品在安全性上没有明显差别，并说明有机种植也使用农药。"),
        ([18, 19], "原文说有机农业整体的环境足迹可能更小，地下水受污染的风险较低是主要原因。"),
        ([24], "支持者认为，只要投入更多科研和资金，有机农业的产量和效率就可能显著提高。"),
    ],
    (1, "careful2"): [
        ([5, 6, 7], "这项研究发现，自私行为比合作更有利，但优势可能很短暂。后文谈长期合作的是另一项研究。"),
        ([10, 11], "研究通过比较同卵与异卵双胞胎，发现遗传因素会显著影响行为。结尾同时说明环境也会发挥作用。"),
        ([14, 15], "作者团队首先识别了与利他行为相关的特定基因，并进一步发现它的一种变体与儿童较自私的行为相关。"),
        ([16, 17], "进化科学家提出，合作可能先在亲属之间形成，后来才扩展到没有血缘关系的人。"),
        ([21, 22, 23], "文化、学校教育与养育方式都会影响合作，说明合作行为可以通过后天环境培养。"),
    ],
    (2, "careful1"): [
        ([1, 2, 7], "这类人低估自身表现，把成功归因于外部环境、运气或偶然机会。"),
        ([4, 5], "适度反思与自我怀疑有保护作用，可以防止人在冲动之下行动。"),
        ([12, 13], "研究发现，他们往往贬低客观测得的自身表现，并将积极结果归功于运气等外因。"),
        ([15], "长期低估自身能力的人，往往担心所谓的智力欺骗迟早会被揭穿，并担心随之承担后果。"),
        ([16, 18, 19], "文章指出这类人更容易出现抑郁，也说明这一现象本身并未被定义为精神疾病。"),
    ],
    (2, "careful2"): [
        ([2, 3], "音乐在世界各地都很重要，原文强调它能够把人们聚在一起。"),
        ([4, 5, 6], "不同文化的特点结合后会创造出全新的声音，产生令人惊艳的演出效果。"),
        ([8, 11, 12], "五声音阶是不同文化之间共同的音乐元素，广泛见于各地和多个音乐类型。"),
        ([17, 18], "原文直接概括，音乐在本质上可以表达或改变情绪，并列出多种情绪例子。"),
        ([16, 19, 20, 21], "各文化各有音乐风格，但使用音乐的目的和方式很相似，例如仪式、庆祝和娱乐。"),
    ],
}

EXTRA_WORDS = {
    "altruistic": "adj. 利他的；为他人着想的",
    "altruism": "n. 利他主义",
    "conventionally": "adv. 按传统或常规方式",
    "definitive": "adj. 明确的；确定的",
    "disgust": "n. 厌恶；反感",
    "footprint": "n. 足迹；（活动造成的）环境影响",
    "impostor": "n. 冒名顶替者",
    "identical": "adj. 完全相同的；同卵的（指双胞胎）",
    "neonics": "n. 新烟碱类杀虫剂",
    "pentatonic": "adj. 五声音阶的",
    "perceptual": "adj. 感知的",
    "preschooler": "n. 学龄前儿童",
    "salmonella": "n. 沙门氏菌",
    "trade-off": "n. 权衡；取舍",
    "vulnerability": "n. 脆弱性；易受影响的程度",
}


def build(translated_path, original_path):
    articles = []
    with ZipFile(translated_path) as source:
        for set_no in (1, 2):
            filename = f"fulltext/session-2026-06-{set_no}.json"
            paper = json.loads(source.read(filename))
            for section in paper["sections"]:
                kind = section["type"]
                if kind not in {"careful1", "careful2"}:
                    continue
                paragraphs = [p["sentences"] for p in section["paragraphs"]]
                sentences = [sentence for paragraph in paragraphs for sentence in paragraph]
                for sentence in sentences:
                    assert sentence["en"].strip() and sentence["zh"].strip()
                questions = section["questions"]
                notes = NOTES[set_no, kind]
                assert len(questions) == len(notes) == 5
                for question, (evidence, explanation) in zip(questions, notes, strict=True):
                    assert question["answer"] in "ABCD"
                    assert question["stem_zh"].strip()
                    assert set(question["options_zh"]) == set("ABCD")
                    assert all(0 < i <= len(sentences) for i in evidence)
                    question.update(evidence=evidence, explanation=explanation)
                articles.append({
                    "id": f"{paper['session']}-{kind}", "set": set_no,
                    "part": int(kind[-1]), "title": section["title"],
                    "title_zh": section["title_zh"], "paragraphs": paragraphs,
                    "questions": questions,
                })
    with ZipFile(original_path) as source:
        raw_words = json.loads(source.read("cet4-reading-export/vocab.json"))
    dictionary = {item["word"].lower(): f"{item['pos']} {item['meaning']}".strip() for item in raw_words}
    dictionary.update(EXTRA_WORDS)
    assert len(articles) == 4
    return {"articles": articles, "dictionary": dictionary}


if __name__ == "__main__":
    bank = build(Path(sys.argv[1]), Path(sys.argv[2]))
    path = Path(__file__).with_name("bank.json")
    path.write_text(json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(bank['articles'])} articles, {sum(len(a['questions']) for a in bank['articles'])} questions")

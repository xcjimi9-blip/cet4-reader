import json
import sys
from itertools import pairwise
from pathlib import Path
from zipfile import ZipFile


PAPERS = ("2026-06-1", "2026-06-2", "2026-06-3", "2025-12-1", "2025-12-2")

# The 2025 export lists sentences without paragraph boundaries. These are the
# one-based starts of the reading paragraphs used in the app.
PARAGRAPH_STARTS = {
    ("2025-12-1", "careful1"): (1, 5, 8, 13, 15, 18),
    ("2025-12-1", "careful2"): (1, 5, 6, 9, 12),
    ("2025-12-2", "careful1"): (1, 5, 8, 11, 15, 17),
    ("2025-12-2", "careful2"): (1, 5, 7, 9, 11, 13, 17, 20, 24),
}

# Sentence numbers are one-based and follow the order in each source passage.
NOTES = {
    ("2026-06-1", "careful1"): [
        ([3, 4], "原文将餐桌上想要的品质与钱包所能负担的价格放在一起，形成选择上的两难。"),
        ([6, 7], "研究无法就有机食品是否更好给出明确结论，实际判断取决于产品，也涉及权衡。"),
        ([11, 12, 13], "原文直接指出两类食品在安全性上没有明显差别，并说明有机种植也使用农药。"),
        ([18, 19], "原文说有机农业整体的环境足迹可能更小，地下水受污染的风险较低是主要原因。"),
        ([24], "支持者认为，只要投入更多科研和资金，有机农业的产量和效率就可能显著提高。"),
    ],
    ("2026-06-1", "careful2"): [
        ([5, 6, 7], "这项研究发现，自私行为比合作更有利，但优势可能很短暂。后文谈长期合作的是另一项研究。"),
        ([10, 11], "研究通过比较同卵与异卵双胞胎，发现遗传因素会显著影响行为。结尾同时说明环境也会发挥作用。"),
        ([14, 15], "作者团队首先识别了与利他行为相关的特定基因，并进一步发现它的一种变体与儿童较自私的行为相关。"),
        ([16, 17], "进化科学家提出，合作可能先在亲属之间形成，后来才扩展到没有血缘关系的人。"),
        ([21, 22, 23], "文化、学校教育与养育方式都会影响合作，说明合作行为可以通过后天环境培养。"),
    ],
    ("2026-06-2", "careful1"): [
        ([1, 2, 7], "这类人低估自身表现，把成功归因于外部环境、运气或偶然机会。"),
        ([4, 5], "适度反思与自我怀疑有保护作用，可以防止人在冲动之下行动。"),
        ([12, 13], "研究发现，他们往往贬低客观测得的自身表现，并将积极结果归功于运气等外因。"),
        ([15], "长期低估自身能力的人，往往担心所谓的智力欺骗迟早会被揭穿，并担心随之承担后果。"),
        ([16, 18, 19], "文章指出这类人更容易出现抑郁，也说明这一现象本身并未被定义为精神疾病。"),
    ],
    ("2026-06-2", "careful2"): [
        ([2, 3], "音乐在世界各地都很重要，原文强调它能够把人们聚在一起。"),
        ([4, 5, 6], "不同文化的特点结合后会创造出全新的声音，产生令人惊艳的演出效果。"),
        ([8, 11, 12], "五声音阶是不同文化之间共同的音乐元素，广泛见于各地和多个音乐类型。"),
        ([17, 18], "原文直接概括，音乐在本质上可以表达或改变情绪，并列出多种情绪例子。"),
        ([16, 19, 20, 21], "各文化各有音乐风格，但使用音乐的目的和方式很相似，例如仪式、庆祝和娱乐。"),
    ],
    ("2026-06-3", "careful1"): [
        ([2], "生理厌恶会阻止人吃下或碰触生肉、昆虫等可能带来危险的东西，起到保护作用。"),
        ([4], "部分研究者认为，道德厌恶能阻止人做出可能被视为道德上错误的行为。"),
        ([8, 9, 10, 11], "作者提出道德厌恶可能含有社会因素，并以亲子间讨论情绪为例，说明儿童会在互动中学习理解情绪。"),
        ([12, 13, 14], "研究针对以往尚未考察的问题，让母亲和孩子讨论两类厌恶的故事，观察他们如何谈论厌恶。"),
        ([15, 16, 19], "孩子主要谈论生理厌恶，并把道德过错与愤怒相联系。作者推测，即使到了八岁，孩子也可能仍难以理解道德厌恶。"),
    ],
    ("2026-06-3", "careful2"): [
        ([1, 2], "研究发现，人们知道某个陌生人的一些情况后，会误以为对方也了解自己。"),
        ([3, 4, 5], "人们常假定社会关系是相互的，但有时了解是单向的，因此这个假定并非总成立。"),
        ([5, 6], "研究者想知道，人们倾向于相信关系是相互的，是否会因此误以为素不相识的人也了解自己。"),
        ([7, 8, 9], "实验室研究先发现了人们的错误判断，随后研究者走出实验室，在现场实验中发现了更有意思的结果。"),
        ([16, 17], "原文以刑事投诉和逮捕记录衡量变化。发过传单的住宅区周边，这两项记录都少于对照区，对应选项 A。"),
    ],
    ("2025-12-1", "careful1"): [
        ([3, 4], "人体功能遵循昼夜节律，运动或进食的时间会显著影响健康。原文以夜间进食可能导致体重增加为例。"),
        ([5, 6], "作为药物作用靶点的一些蛋白质也有昼夜节律，它们在一天中的不同时间对同一药物反应不同。"),
        ([7, 8, 9, 10, 11], "用药时间可能影响疗效，但医生开药时很少考虑最佳服药时间。作者接着解释了这一现象的两个原因。"),
        ([11, 12], "多数药物尚未研究不同时段的效果。安排早上或晚上服用，主要是为了让患者能按照医嘱用药。"),
        ([17, 18, 19], "结尾明确提出，需要进一步研究不同疾病的最佳给药时间。选项 C 同时涵盖了进一步研究、给药时间和不同疾病。"),
    ],
    ("2025-12-1", "careful2"): [
        ([1, 2, 3, 4], "两人都打算继续工作，经济学教授出于个人意愿，理发师则是因为需要收入。"),
        ([6], "原文把实际工资多年增长缓慢列为延迟退休的经济原因之一。选项中的购买力对应扣除物价影响后的实际工资。"),
        ([9, 10, 11], "有学士学位的人到了七十多岁仍工作的比例近 20%，上过大学的人约 15%，高中或以下学历的人约 10%。数据体现了教育程度与继续工作的关系。"),
        ([12, 13, 14], "经济学家指出，退出职场可能带来孤独感，受过大学教育的人继续工作更多是为了保持社交联系。"),
        ([15], "原文说从事体力工作的人更可能盼望退休，其中选择继续工作的人更可能是出于经济考虑。"),
    ],
    ("2025-12-2", "careful1"): [
        ([2], "零食广告传递的意思是，只要增加运动，就能抵消吃这些产品带来的负面影响。"),
        ([5, 6, 7], "健康教育在年幼儿童中有一定成效，但更难影响青少年，因此过去很难让青少年少吃垃圾食品。"),
        ([9], "过去的干预把重点放在将来会更健康，并假定未来收益足以激励青少年改变现在的饮食。"),
        ([10, 12, 13, 14], "新做法借助青少年反抗操控、重视自主和社会公正的倾向，把少买加工食品变成一种主动选择。"),
        ([15, 16, 19, 20], "青少年将健康饮食与自身价值观联系起来后，更常选择健康零食和饮料。作者据此认为，这种联系有望帮助预防肥胖。"),
    ],
    ("2025-12-2", "careful2"): [
        ([1, 3, 4], "成年人会在快速眼动睡眠阶段做梦。科学家认为，这一阶段对婴儿另有作用，例如帮助大脑建立连接。"),
        ([5, 6], "文中把日常生活中的压力与创伤等因素列为噩梦的来源，因此可以推知，承受情绪压力的人可能会做噩梦。"),
        ([11, 12], "研究的目标是了解儿童梦境的秘密。研究者把睡着的孩子叫醒，请他们描述记得的梦境。"),
        ([14, 15, 16, 17, 20, 21], "孩子的梦随年龄发展。年龄较小时多见静态画面，大一些后会看到动作和连续发生的事件。"),
        ([3, 5, 24], "文中认为婴儿在这一阶段还不会做梦，因此睡醒时显得不安可能另有原因。"),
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

# Short definitions written for common words and inflections missing from the export.
COMMON_WORDS = {
    "a": "art. 一个；某个；每一",
    "able": "adj. 能够的；有能力的",
    "about": "prep./adv. 关于；大约",
    "after": "prep./conj./adv. 在……之后；后来",
    "age": "n. 年龄；时代；v. 变老",
    "all": "det./pron./adv. 全部；所有；完全",
    "also": "adv. 也；此外",
    "among": "prep. 在……之中；在……之间",
    "an": "art. 一个；某个，用在元音音素前",
    "and": "conj. 和；而且；然后",
    "any": "det./pron. 任何；一些",
    "are": "v. 是；处于……状态；构成进行时或被动语态（be 的现在时形式）",
    "around": "prep./adv. 在……周围；大约；到处",
    "as": "prep./conj./adv. 作为；当……时；因为；如同",
    "at": "prep. 在某处或某时；以某种速度或水平",
    "babies": "n. 婴儿（baby 的复数）",
    "be": "v. 是；存在；处于某种状态",
    "because": "conj. 因为",
    "been": "v. 曾经是；曾经去过（be 的过去分词）",
    "best": "adj./adv./n. 最好的；最出色地；最好的人或事物",
    "better": "adj./adv. 更好的；更好地（good 或 well 的比较级）",
    "between": "prep. 在两者之间；从……到……之间",
    "both": "det./pron./adv. 两者都；既……又……",
    "but": "conj./prep. 但是；除……之外",
    "by": "prep. 在……旁边；由；通过；不迟于；相差",
    "can": "modal v. 能；可以；可能；n. 罐头",
    "children": "n. 儿童；子女（child 的复数）",
    "could": "modal v. 能够；可能；可用于委婉请求（can 的过去式）",
    "day": "n. 一天；白天",
    "did": "v. 做过（do 的过去式，也用作助动词）",
    "different": "adj. 不同的；各不相同的",
    "do": "v. 做；执行；也用作助动词",
    "does": "v. 做（do 的第三人称单数，也用作助动词）",
    "doing": "v. 正在做；做这件事（do 的 -ing 形式）",
    "during": "prep. 在……期间",
    "each": "det./pron. 每个；各自",
    "even": "adv. 甚至；adj. 平坦的；偶数的",
    "exercise": "n./v. 锻炼；练习；v. 行使",
    "find": "v. 找到；发现；认为",
    "first": "adj./adv./n. 第一；最初；首先",
    "food": "n. 食物；食品",
    "for": "prep./conj. 为了；对……而言；持续；因为",
    "from": "prep. 从；来自；由……引起",
    "good": "adj. 好的；有益的；擅长的；n. 益处",
    "had": "v. 有；已经……（have 的过去式或过去分词）",
    "happier": "adj. 更开心的；更幸福的（happy 的比较级）",
    "has": "v. 有；已经……（have 的第三人称单数）",
    "have": "v. 有；吃或喝；经历；构成完成时",
    "health": "n. 健康；健康状况",
    "healthier": "adj. 更健康的；更有益于健康的（healthy 的比较级）",
    "healthy": "adj. 健康的；有益于健康的",
    "help": "v./n. 帮助；协助",
    "higher": "adj./adv. 更高的；更高地（high 的比较级）",
    "how": "adv. 怎样；以何种方式；到何种程度",
    "if": "conj. 如果；是否",
    "in": "prep./adv. 在……中；处于某种状态；在……之后",
    "into": "prep. 进入；变成；对……感兴趣",
    "is": "v. 是；处于……状态；构成进行时或被动语态（be 的第三人称单数）",
    "it": "pron. 它；也用作形式主语或宾语",
    "its": "det. 它的",
    "know": "v. 知道；了解；认识",
    "learn": "v. 学习；得知；学会",
    "like": "v. 喜欢；prep. 像；例如",
    "little": "adj./det./adv. 小的；很少；几乎没有",
    "many": "det./pron. 许多；许多人或事物",
    "may": "modal v. 可能；可以",
    "medicine": "n. 药；医学",
    "more": "det./adv./pron. 更多；更；另外",
    "most": "det./adv./pron. 大多数；最多；最",
    "much": "det./adv./pron. 许多；很；多得",
    "music": "n. 音乐；乐曲",
    "new": "adj. 新的；刚出现的",
    "night": "n. 夜晚",
    "no": "det./adv. 没有；不",
    "not": "adv. 不；不是",
    "number": "n. 数量；数字；号码；v. 给……编号",
    "of": "prep. ……的；属于；由……组成",
    "often": "adv. 经常；常常",
    "on": "prep./adv. 在……上；关于；在某天；继续",
    "one": "num./pron. 一；一个人或事物",
    "only": "adv./adj. 只；仅仅；唯一的",
    "or": "conj. 或者；否则",
    "other": "adj./pron. 其他的；另外的人或事物",
    "our": "det. 我们的",
    "out": "adv./prep. 在外面；向外；离开",
    "over": "prep./adv. 在……上方；超过；在……期间；结束",
    "own": "adj. 自己的；v. 拥有",
    "parents": "n. 父母；家长（parent 的复数）",
    "passage": "n. 短文；段落；通道；经过",
    "people": "n. 人们；人民；民族",
    "retirement": "n. 退休；退休生活",
    "say": "v. 说；表示；比方说",
    "so": "adv./conj. 如此；因此；所以",
    "some": "det./pron. 一些；某个；有些",
    "studies": "n. 研究（study 的复数）；v. 学习、研究（study 的第三人称单数）",
    "study": "n./v. 学习；研究；n. 书房",
    "such": "det./pron. 这样的；此类的；例如",
    "take": "v. 拿；带走；花费（时间）；服用",
    "teens": "n. 青少年；十几岁的年龄段",
    "than": "conj./prep. 比；用于比较",
    "that": "det./pron./conj. 那个；那；引导从句",
    "the": "art. 这；那；用于特指已知的人或事物",
    "their": "det. 他们的；她们的；它们的",
    "them": "pron. 他们；她们；它们（宾格）",
    "there": "adv. 在那里；也用于 there be 结构表示存在",
    "these": "det./pron. 这些（this 的复数）",
    "they": "pron. 他们；她们；它们",
    "think": "v. 想；思考；认为",
    "this": "det./pron. 这；这个",
    "those": "det./pron. 那些（that 的复数）",
    "time": "n. 时间；时刻；次数；v. 为……计时",
    "to": "prep. 到；向；对于；不定式标记",
    "together": "adv. 一起；共同；合在一起",
    "two": "num. 二；两个",
    "us": "pron. 我们（宾格）",
    "use": "v./n. 使用；利用；用途",
    "very": "adv. 很；非常；adj. 正是的；恰好的",
    "was": "v. 曾是；当时处于（be 的过去时单数形式）",
    "we": "pron. 我们（主格）",
    "were": "v. 曾是；当时处于（be 的过去时形式）",
    "what": "pron./det. 什么；所……的事物",
    "when": "adv./conj. 何时；当……时",
    "whether": "conj. 是否；不论",
    "which": "pron./det. 哪个；哪些；引导定语从句",
    "while": "conj./n. 当……时；而；虽然；一段时间",
    "who": "pron. 谁；引导指人的定语从句",
    "why": "adv. 为什么；……的原因",
    "will": "modal v. 将；愿意；n. 意志；遗嘱",
    "with": "prep. 和……一起；用；带有；随着",
    "work": "v./n. 工作；起作用；作品",
    "would": "modal v. 将会；愿意；过去常常",
    "way": "n. 方法；道路；方向",
    "you": "pron. 你；你们",
    "your": "det. 你的；你们的",
}


def build(translated_path, original_path):
    articles = []
    with ZipFile(translated_path) as source:
        for session in PAPERS:
            filename = f"fulltext/session-{session}.json"
            paper = json.loads(source.read(filename))
            assert paper["session"] == session and paper["set"] == int(session.split("-")[-1])
            parts = []
            for section in paper["sections"]:
                kind = section["type"]
                if kind not in {"careful1", "careful2"}:
                    continue
                if "paragraphs" in section:
                    paragraphs = [p["sentences"] for p in section["paragraphs"]]
                else:
                    passage = section["passage"]
                    starts = [i - 1 for i in PARAGRAPH_STARTS[session, kind]] + [len(passage)]
                    paragraphs = [passage[start:end] for start, end in pairwise(starts)]
                sentences = [sentence for paragraph in paragraphs for sentence in paragraph]
                assert section["title_zh"].strip() and all(paragraphs)
                for sentence in sentences:
                    assert sentence["en"].strip() and sentence["zh"].strip()
                questions = section["questions"]
                notes = NOTES[session, kind]
                assert len(questions) == len(notes) == 5
                for question, (evidence, explanation) in zip(questions, notes, strict=True):
                    assert question["answer"] in ("A", "B", "C", "D")
                    assert question["stem_zh"].strip()
                    assert set(question["options_zh"]) == set("ABCD")
                    assert all(value.strip() for value in question["options_zh"].values())
                    assert all(0 < i <= len(sentences) for i in evidence)
                    question.update(evidence=evidence, explanation=explanation)
                parts.append({
                    "id": f"{session}-{kind}", "set": paper["set"],
                    "part": int(kind[-1]), "title": section["title"],
                    "title_zh": section["title_zh"], "paragraphs": paragraphs,
                    "questions": questions,
                })
            assert [article["part"] for article in parts] == [1, 2]
            articles.extend(parts)
    with ZipFile(original_path) as source:
        raw_words = json.loads(source.read("cet4-reading-export/vocab.json"))
    dictionary = {item["word"].lower(): f"{item['pos']} {item['meaning']}".strip() for item in raw_words}
    dictionary.update(EXTRA_WORDS)
    for word, meaning in COMMON_WORDS.items():
        dictionary.setdefault(word, meaning)
    return {"articles": articles, "dictionary": dictionary}


if __name__ == "__main__":
    bank = build(Path(sys.argv[1]), Path(sys.argv[2]))
    path = Path(__file__).with_name("bank.json")
    path.write_text(json.dumps(bank, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(bank['articles'])} articles, {sum(len(a['questions']) for a in bank['articles'])} questions")

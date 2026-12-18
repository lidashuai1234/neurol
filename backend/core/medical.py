"""医疗场景的规则信号与固定急症提醒。"""

import re
import unicodedata
from enum import Enum


class EmergencySignal(Enum):
    RED_FLAG = "red_flag"
    HIGH_FEVER = "high_fever"


_RED_FLAGS = re.compile(
    r"胸痛|胸疼|胸口(?:疼|痛|压榨感)|胸部(?:剧痛|疼痛)|"
    r"呼吸(?:很|十分|突然|有点|越来越|极度|明显)?(?:困难|费力)|喘不(?:过|上(?:来)?)气|上不来气|"
    r"无法呼吸|不能呼吸|没在呼吸|没有呼吸(?=$|[，。；！？、,;!?\s]|了|也|和|怎么)|呼吸停止|"
    r"意识丧失|失去意识|意识不清|意识模糊|没有意识(?!丧失|不清|模糊|异常|障碍)|"
    r"昏迷|晕倒|叫不醒|唤不醒|抽搐|(?:突发|突然)?剧烈头痛|头痛(?:非常|很)?剧烈|颈部僵硬|脖子僵硬|"
    r"\b(?:chest pain|shortness of breath|difficulty breathing|can(?:not|'t) breathe|"
    r"not breathing|unconscious|passed out|won't wake up)\b",
    re.I,
)
_NEGATED = re.compile(
    r"(?:没有(?:出现)?|没(?:有)?|并无|无|未(?:见|出现)?|并不|不|不伴(?:有)?|否认)"
    r"(?:明显|任何|出现)*\s*$|\b(?:no|without|denies)\s*$"
)
_LIST_LINK = re.compile(r"\s*(?:、|或|和|及|以及|/|or|and)\s*")
_CLAUSE_BREAK = re.compile(r"[，。；！？、,;!?\n]|但是|但现在|但突然|\bbut\b")
_EXPLICIT_EXPLANATION = re.compile(r"^(?:请(?:问|解释|科普)?\s*)?(?:什么是|如何定义|怎么定义|科普[：:]?|what is\b|define\b)")
_CURRENT_EVENT = re.compile(r"突然|刚刚|现在|正在|一直|right now|suddenly")
_TEMPERATURE = re.compile(r"(?<![\d.])(39(?:\.\d+)?|4[0-5](?:\.\d+)?)(?![\d.])\s*(?:°\s*c|摄氏度|度)?")
_TEMPERATURE_CUE = re.compile(r"体温|高烧|高热|发烧|发热|烧到|temperature|fever|(?:℃|°\s*c)")


def normalize(text: str) -> str:
    """归一化全角数字、摄氏度符号和英文大小写。"""
    return unicodedata.normalize("NFKC", text or "").lower().strip()


def detect_emergency(message: str) -> EmergencySignal | None:
    """升级明显急症描述，对明确的否定和术语释义做有限消歧。"""
    text = normalize(message)
    previous_end = 0
    previous_negated = False
    for match in _RED_FLAGS.finditer(text):
        gap = text[previous_end:match.start()]
        prefix = _CLAUSE_BREAK.split(text[:match.start()])[-1]
        explanation = _EXPLICIT_EXPLANATION.match(prefix.strip()) and not _CURRENT_EVENT.search(prefix)
        # “没有呼吸”“没有意识”本身就是警示语，不当作症状否定。
        negated = bool(explanation or _NEGATED.search(prefix) or (previous_negated and _LIST_LINK.fullmatch(gap)))
        if not negated:
            return EmergencySignal.RED_FLAG
        previous_end, previous_negated = match.end(), negated

    for match in _TEMPERATURE.finditer(text):
        clause = _CLAUSE_BREAK.split(text[:match.start()])[-1]
        suffix = text[match.end():match.end() + 3]
        cue = clause + match.group(0)
        if (
            float(match.group(1)) > 39.5
            and _TEMPERATURE_CUE.search(cue)
            and not re.search(r"气温|水温|室温|室外温度", clause)
            and not re.search(r"(?:没到|不到|不超过|没(?:有)?超过|未超过|低于|未达)\s*$", clause)
            and not suffix.startswith(("以下", "以内"))
        ):
            return EmergencySignal.HIGH_FEVER
    return None


def emergency_message(signal: EmergencySignal | None) -> str:
    if signal is EmergencySignal.HIGH_FEVER:
        return (
            "你提到体温超过 39.5℃，请立即安排线下就医评估。"
            "如果同时出现呼吸困难、意识异常或抽搐，请立即拨打当地急救电话（中国大陆 120）。"
            "请勿等待在线回复。"
        )
    return (
        "请立即拨打当地急救电话（中国大陆 120），不要等待在线回复。\n\n"
        "如果患者在你身边，请向接线员说明所在位置和当前症状，按调度员指引行动。"
        "这个页面无法代你呼叫急救。"
    )


# 通用名与已核对的科普资料一一对应。相近成分和复方制剂不能套用单方资料。
DRUG_REFERENCES = {
    "奥司他韦": "drug-oseltamivir",
    "阿莫西林": "drug-amoxicillin",
    "布洛芬": "drug-ibuprofen",
    "对乙酰氨基酚": "drug-acetaminophen",
    "氯雷他定": "drug-loratadine",
    "西替利嗪": "drug-cetirizine",
}
_MEDICATION_FOLLOWUP = re.compile(
    r"(?:那|那么|还有|请问)?(?:它|这个药|这种药|这药|该药|刚才的药)?的?(?:有|有哪些|有什么|能|可以|是|能不能)?(?:常见的?|主要的?)?"
    r"(?:不良反应|副作用|作用|用途|作用机制|适应症|适应证|治什么|治疗什么|预防流感|注意事项|"
    r"治普通感冒|对普通感冒有效|怎么吃|吃多少|详细介绍一下|再介绍一下|它呢)(?:有哪些|是什么|吗|呢|的)?"
)


def medication_question(message: str, history: list[dict[str, str]] | None = None) -> str:
    """只有明确指代上文的短追问才复用最近的问题，话题切换即停止。"""
    question = normalize(message).rstrip("。！？.!? ")
    if not _MEDICATION_FOLLOWUP.fullmatch(question):
        return question
    for turn in reversed(history or []):
        if turn.get("role") == "user":
            previous = normalize(turn.get("content", "")).rstrip("。！？.!? ")
            if not _MEDICATION_FOLLOWUP.fullmatch(previous):
                return previous
    return ""


def medication_subject(message: str, history: list[dict[str, str]] | None = None) -> str:
    text = medication_question(message, history)
    if re.search(r"复方|地氯雷他定|左西替利嗪|右布洛芬|阿莫西林克拉维酸|两种药|区别|对比|分别", text):
        return ""
    names = [name for name in DRUG_REFERENCES if name in text]
    if len(names) != 1:
        return ""
    # 另一种药可能没有被收录，不能仅按命中的名称数量判断单药。
    left, _, right = text.partition(names[0])
    if re.search(r"(?:和|与|及|、|或|\+|以及)\s*$", left) or re.match(
        r"\s*(?:和|与|及|、|或|\+|以及)", right,
    ):
        return ""
    return names[0]


# 明确动作优先。科室选择属于分诊，预约操作属于挂号。
# 同一主题有不同的任务。健康科普只在没有个人症状、用药等专业诉求时接管。
_HEALTH_TOPICS = (
    ("wellness-sleep-log", r"睡眠(?:日记|日志|记录)|记录.{0,6}睡眠|睡眠.{0,6}怎么记"),
    ("wellness-sleep", r"睡眠卫生|睡眠质量|睡眠习惯|睡前习惯|睡个好觉|改善睡眠|规律作息|睡眠健康|sleep hygiene"),
    ("wellness-visit", r"陪诊|陪同就诊|带家属|就医沟通|看病.{0,6}怎么说|(?:就诊|看病|去医院|就医|问诊)前.{0,10}(?:整理|问题|沟通)|(?:和|向|跟)医生.{0,5}(?:沟通|描述|表达|说清)"),
    ("wellness-habits", r"健康(?:的)?(?:习惯|生活|饮食)|饮食记录|运动记录|记录.{0,12}(?:运动|饮食|锻炼)|(?:饮食|运动|锻炼).{0,8}(?:记录|习惯|坚持)|健康日志"),
)


def health_reference(message: str, history: list[dict[str, str]] | None = None) -> str:
    """只在简短的同主题追问时复用上一条明确的用户主题。"""
    text = normalize(message)
    for key, pattern in _HEALTH_TOPICS:
        if re.search(pattern, text):
            return key
    if history and re.fullmatch(r"(?:那|这个|具体|能不能|请|再|我)?(?:怎么(?:做|记|记录|开始|坚持)|还有呢|详细点|展开说说|举个例子|如何记录|说详细点)(?:呢|吗)?[?？。!！]*", text):
        previous = next((t["content"] for t in reversed(history) if t.get("role") == "user"), "")
        if medical_intent(previous) == "health_education":
            key = health_reference(previous)
            if key == "wellness-sleep" and "记" in text:
                return "wellness-sleep-log"
            return key
    return ""


_INTENT_RULES = (
    ("symptom_query", r"挂(?:什么|哪个|哪一?)科|看(?:什么|哪个|哪一?)科|该去哪个科室|症状分诊"),
    ("appointment", r"挂号|号源|预约流程|到院签到|预约.{0,12}?(?:就诊|门诊|复诊|医生|看病|医院)|退号|改签(?:门诊|挂号)|\b(?:book|schedule|cancel)\b.{0,30}\b(?:doctor|clinic|hospital)\b"),
    ("report_query", r"检查报告|化验报告|检验报告|体检报告|影像报告|化验单|检验单|血常规|检查结果|检验结果|查报告|报告解读|报告单|参考区间|危急值|\b(?:lab results?|lab report|test report)\b"),
    ("medication_query", r"处方药|非处方药|两种药|药能|药可以|药怎么|一起用药|联合用药|同服|停药|换药|补服|药吃多|药物过量|吃几片|吃几粒|开处方|能吃.{1,12}吗|可以吃.{1,12}吗|胶囊|用药|服药|吃药|药物|药品|说明书|漏服|误服|合用|相互作用|禁忌|用法用量|[药剂]量|什么药|副作用|不良反应|适应[症证]|是治疗什么的|\b(?:medication|dosage|drug interactions?|loratadine|acetaminophen)\b|" + "|".join(DRUG_REFERENCES)),
    ("symptom_query", r"睡不着|失眠|入睡困难|入睡很慢|夜里总醒|睡不好|不适感|症状|不舒服|咳嗽|流鼻涕|鼻塞|发热|发烧|高烧|喉咙痛|嗓子疼|皮疹|起疹|皮肤.{0,3}痒|牙痛|牙疼|腹痛|腹泻|肚子疼|胃痛|头[痛疼晕]|胸痛|呼吸困难|意识丧失|\b(?:symptoms?|cough|rash|fever|headache)\b"),
)


def medical_intents(message: str) -> list[str]:
    """保留同一条消息里的多个问题，按原规则优先级确定主意图。"""
    text = normalize(message)
    if not detect_emergency(text):
        text = re.sub(r"(?:没有|并无|无|未出现|否认)(?:胸痛|呼吸困难|意识丧失)(?:(?:或|和|、)(?:胸痛|呼吸困难|意识丧失))*", "", text)
    labels = list(dict.fromkeys(label for label, pattern in _INTENT_RULES if re.search(pattern, text)))
    if not labels and health_reference(text):
        return ["health_education"]
    return labels


def medical_intent(message: str) -> str | None:
    return next(iter(medical_intents(message)), None)


def redact_medical(text: str) -> str:
    """移除常见身份字段及长号码，保留症状、药名和用户的问题。"""
    text = re.sub(r"(?:姓名|患者姓名|身份证号?|证件号|手机号|电话|地址|病历号|就诊卡号|住址|联系人)\s*[:：]?\s*[^，。；,;\n!?？!]*", "", text)
    text = re.sub(r"\d{7,}[xX]?|[\w.+-]+@[\w.-]+\.\w+|https?://\S+", "", text)
    # 结构化报告字段保留给本地 report_notes，不交给分类、检索、记忆或模型。
    text = re.sub(r"(?:检查日期|采样日期|报告日期|检查结果|检验结果|结果|参考区间|参考范围|参考值)\s*[:：][^，。；,;\n!?？!]*",
                  "报告单字段", text)
    return text.strip()


def medical_followup(message: str, history: list[dict[str, str]] | None, *, prior_emergency: bool = False) -> str | None:
    """简短追问沿用最近一条用户意图，并保留仍在发生的急症提醒。"""
    text = normalize(message).rstrip("。！？.!?")
    if _MEDICATION_FOLLOWUP.fullmatch(text):
        prior = medication_question(text, history)
        if medical_intent(prior) == "medication_query":
            return "medication_query"
    if health_reference(text, history) and not medical_intents(message):
        return "health_education"
    if not re.match(r"^(?:那|还是|仍然|还在|依然|接下来|然后|已经|刚才说的|没(?:有)?缓解|一直这样)", text):
        return None
    previous = next((turn.get("content", "") for turn in reversed(history or []) if turn.get("role") == "user"), "")
    continued = re.fullmatch(
        r"(?:那)?(?:(?:还是|仍然|还在|依然).{0,12}(?:这样|一样|没(?:有)?缓解|很难受|疼|痛|喘|不舒服)|没(?:有)?缓解|一直这样)",
        text,
    )
    if continued and (prior_emergency or detect_emergency(previous)):
        return "emergency"
    if re.search(r"换个人|换个问题|另外一个|别的事|我朋友|我妈妈|我爸爸|谢谢|再见", text):
        return None
    return medical_intent(previous)


MEDICAL_LIMIT = "本助手提供健康信息和就医引导，不替代医生诊断或处方。"

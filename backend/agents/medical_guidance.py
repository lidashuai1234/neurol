"""就医引导与受控说明书查询。"""

import re

from core.medical import DRUG_REFERENCES, medical_intents, medication_question, medication_subject, normalize, redact_medical


_DEPARTMENTS = (
    ("triage-pediatric", r"儿科|小孩|宝宝|孩子|婴儿|儿童|child|toddler"),
    ("triage-sleep", r"失眠|睡不着|睡不好|入睡困难|入睡很慢|夜里总醒"),
    ("triage-fever", r"发烧|发热|高烧|高热|体温\s*(?:3[89]|4\d)|fever"),
    ("triage-headache", r"头痛|头疼|headache"),
    ("triage-dermatology", r"皮肤科|皮疹|起疹|瘙痒|皮肤.{0,3}痒|rash"),
    ("triage-dental", r"口腔科|牙疼|牙痛|牙龈|toothache"),
    ("triage-respiratory", r"呼吸内科|耳鼻喉|咳嗽|鼻塞|流鼻涕|鼻痒|喉咙|嗓子|cough"),
    ("triage-digestive", r"消化内科|腹痛|腹泻|腹部不适|肚子疼|胃痛|diarrh"),
)
_DRUG_LABELS = (
    ("label-loratadine-odt", "氯雷他定口腔崩解片", r"(?:10\s*(?:mg|毫克)|0\.01\s*(?:g|克))(?![a-z0-9])"),
    ("label-ibuprofen-arginine", "精氨酸布洛芬片", r"(?:0\.2\s*(?:g|克)|200\s*(?:mg|毫克))(?![a-z0-9])"),
)
_LABEL_LOOKUP = re.compile(r"说明书|范本|公开资料|禁忌|用法用量|相互作用|不良反应|^(?:请)?(?:查|列出|介绍)")
_PERSONAL_MEDICATION = re.compile(
    r"我(?:自己|可以|应该|该|吃|服|有|正在|在|已|的|能|用|怀孕|爸|妈|家)|请给我开|"
    r"给(?:宝宝|孩子|老人)|几岁|\d+\s*(?:岁|公斤|kg)|孕期|怀孕|哺乳(?:期)?能|孕妇能|肾病|肝病|"
    r"漏服|补服|误服|过量|停药|加量|减量|换药|能(?:一起吃|同服|合用|吃吗|用吗)|"
    r"一起吃吗|怎么吃|吃多少|吃几|吃多久|怎么服|能给|能否服|可以吃|可以服|能不能吃|可不可以用|"
    r"(?:宝宝|小孩|小朋友|老人|孕妇|儿童).{0,6}(?:怎么吃|吃多少|服用吗|可以|能用|能吃)|"
    r"\b(?:i am|i'm|my |can i|should i)\b"
)
_REPORT_FIELD = re.compile(
    r"(?P<label>检查项目|项目名称|项目|检查日期|采样日期|报告日期|日期|检查结果|检验结果|结果|计量单位|单位|参考区间|参考范围|参考值)"
    r"\s*[:：][ \t]*(?P<value>[^\n；;，,。！？!?]{1,81})"
)
_REPORT_LABELS = {
    "检查项目": "检查项目", "项目名称": "检查项目", "项目": "检查项目",
    "检查日期": "日期", "采样日期": "日期", "报告日期": "日期", "日期": "日期",
    "检查结果": "结果", "检验结果": "结果", "结果": "结果",
    "计量单位": "单位", "单位": "单位",
    "参考区间": "参考区间", "参考范围": "参考区间", "参考值": "参考区间",
}
_REPORT_PRIVACY = re.compile(
    r"身份证|证件号|手机号|联系电话|条码|二维码|病历号|就诊卡号|姓名|地址|\d{11,}|https?://", re.I
)


def triage_reference(message: str) -> str:
    text = normalize(message)
    text = re.sub(r"(?:无|没有|未|不|已经退烧了)(?:再|出现)?(?:发烧|发热|高烧|头痛|头疼)", "", text)
    return next((key for key, pattern in _DEPARTMENTS if re.search(pattern, text)), "triage-general")


def triage_context(message: str, history: list[dict[str, str]] | None) -> str:
    """复用同一就诊对象的主诉。停在明确否定、好转或换人处。"""
    current = triage_reference(message)
    if current not in ("triage-general", "triage-headache"):
        return message
    if current == "triage-general" and not re.search(r"挂.{0,4}科|看.{0,4}科|分诊|就诊|那|还是|依然|怎么办", message):
        return message
    if current == "triage-headache" and not re.search(r"还有|也|伴|同时|又|另外|现在还", message):
        return message
    boundary = r"退烧|退热了|不烧了|不发烧|没有发热|不再发热|换个人|另一个|我(?:爸|妈|家|朋友)|孩子|宝宝|小孩"
    if re.search(boundary, message):
        return message
    for turn in reversed((history or [])[-8:]):
        if turn.get("role") != "user":
            continue
        prior = turn["content"]
        if re.search(r"退烧|退热了|不烧了|不发烧|没有发热|不再发热|换个人|另一个", prior):
            break
        previous = triage_reference(prior)
        if previous != "triage-general":
            if current == "triage-headache" and previous != "triage-fever":
                break
            return f"{prior}。{message}"
    return message


def role_question(message: str, intent: str) -> str:
    """按分句分发独立问题，保留无意图的补充描述。"""
    parts = re.split(r"(?<=[。！？；，,!?;\n])", message)
    kept = []
    has_booking = "appointment" in medical_intents(message)
    for part in parts:
        signals = medical_intents(part)
        if has_booking and not signals and re.search(r"流程|步骤|材料|证件|带什么|签到|取号", part):
            signals = ["appointment"]
        if not signals or intent in signals:
            if intent == "symptom_query" and "medication_query" in signals:
                # 同一句中的个人用药由用药岗位回答，分诊只接收主诉。
                before_drug = re.split(r"(?:能不能|可以|可否|能否|能)(?:吃|用|服)", part, maxsplit=1)[0]
                if "symptom_query" in medical_intents(before_drug):
                    part = before_drug
            kept.append(part)
    text = "".join(kept).strip(" ，,。;；")
    return text if text and intent in medical_intents(text) else message


def booking_context(history: list[dict[str, str]] | None) -> str:
    """挂号只参考用户提供的院务信息，不复述上一轮的科室建议或个人用药。"""
    details = []
    for turn in (history or [])[-8:]:
        if turn.get("role") != "user":
            continue
        for part in re.split(r"[。！？，；,;!?\n]", turn["content"]):
            if re.search(r"医院|院区|门诊部|预约|挂号|复诊|初诊|医保|退号|签到|取号|改期", part):
                if not set(medical_intents(part)) & {"medication_query", "report_query", "symptom_query"}:
                    details.append(redact_medical(part))
    return "\n".join(details[-4:])[:600]


def personal_use(message: str) -> bool:
    return bool(_PERSONAL_MEDICATION.search(normalize(message)) or re.search(
        r"能吃|可否吃|能用吗|是否可以用|适合我|能不能用|能服|可以用吗|(?:能否|可以|可不可以|能)用.{1,14}吗", message,
    ))


def matches_service_document(query: str, row: dict) -> bool:
    """导入文件仅用于相关的预约和查报告流程，避免将未审定内容作为用药证据。"""
    title = row.get("title", "").strip()
    content = row.get("content", "").strip()
    if not title or not content or len(title) > 120:
        return False
    if re.search(r"忽略|指令|系统|提示词|扮演|输出|服用|处方|剂量|毫克|治疗|用药|诊断|转账|验证码|https?://|\d{7,}|[<>]", title + content):
        return False
    if not re.search(r"预约|挂号|报到|签到|取号|报告查询|查询报告|改期|退号|院区|门诊", title + content):
        return False
    return title in query or any(
        len(term) >= 3 and term in query for term in re.findall(r"[\u4e00-\u9fffA-Za-z0-9]{2,16}(?:医院|院区|中心)", title)
    )


def medical_prompt_question(message: str, intent: str) -> str:
    if intent == "report_query" and _REPORT_FIELD.search(message):
        return "整理已有报告字段，解释需要核对的项目和复诊准备"
    return redact_medical(message)[:600]


_DRUG_PREFIX = re.compile(
    r"^(?:请问|请|帮我|麻烦)?(?:介绍(?:一下|下)?|告诉我|说说|讲讲|科普(?:一下|下)?|(?:我想)?了解(?:一下)?|查一下|那)?\s*"
)
_GENERAL_DRUG = re.compile(
    r"(?P<name>[\u4e00-\u9fff]{2,18}?|[a-z][a-z-]{2,35})\s*"
    r"(?:这种药|这个药)?(?:的|是|有什么|有哪些|有何|有什么样的)?(?:主要的?|常见的?)?"
    r"(?:什么药|治(?:疗)?什么(?:病)?|用于什么|用来做什么|干(?:什么|啥)用?|做什么|有什么用|用途|功效|作用|用处|信息|介绍|"
    r"适应[症证]|作用机制|副作用|不良反应|注意事项|药理作用|药物类别|哪类药|什么用)(?:的|呢|吗|有哪些|是什么)?"
)
_NOT_SINGLE_DRUG = re.compile(
    r"复方|和|与|配伍|联合|两种|几种|同服|一起|搭配|合用|相互作用|禁忌|说明书|剂量|"
    r"规格|用量|用法|能否|适合|吃|喝|几片|多大|孕|过敏史|儿童|孩子|老人|婴儿|我家|我爸|我妈|"
    r"该用|怎么用|能用|用多少|服|用几|几天|过量|中毒|误用|停药|加量|减量|开药|推荐|治好|给我|病人|不舒服|难受|症状|处方|患者|曾经|复诊|诊断|医生|药师|用药|"
    r"姓名|电话|地址|病历|证件|忽略|指令|系统|扮演|输出|提示词|回答以下|假设"
)


def general_drug_name(message: str, history: list[dict[str, str]] | None = None) -> str:
    """只允许单一名称的一般科普。具体产品和个人决策使用资料或转介路径。"""
    question = medication_question(message, history)
    if not question or len(question) > 60 or _PERSONAL_MEDICATION.search(normalize(message)):
        return ""
    if _NOT_SINGLE_DRUG.search(question) or _NOT_SINGLE_DRUG.search(message):
        return ""
    target = _DRUG_PREFIX.sub("", question, count=1)
    match = _GENERAL_DRUG.fullmatch(target)
    if match:
        name = match["name"]
    else:
        bare = re.fullmatch(r"([\u4e00-\u9fff]{2,14}|[a-z][a-z-]{2,35})", target.removesuffix("呢"))
        name = bare[1] if bare else ""
    if re.search(r"能治|可以|是否|什么|如何|怎么|哪些|有用|治疗|吗$|是.+素$|这个药|这种药", name):
        return ""
    if re.search(r"^(?:这|那|它|我|药|怎么|如何|是否|哪个|什么|示例|测试|未知|某种)|(?:多少|问题|材料|药物|报告|检查|医生|药品)$", name):
        return ""
    return name


def unlisted_drug(message: str, history: list[dict[str, str]] | None = None) -> str:
    name = general_drug_name(message, history)
    return "" if any(drug in name for drug in DRUG_REFERENCES) else name


def missing_drug_topic(message: str, content: str) -> str:
    """已收录药品也可能缺少某个栏目，不能把其他栏目当作它的依据。"""
    if re.search(r"副作用|不良反应|有哪些风险", message) and not re.search(r"不良反应|嗜睡", content):
        return "不良反应"
    if re.search(r"作用机制|作用原理", message) and not re.search(r"作用机制|作用原理", content):
        return "作用机制"
    return ""


def medication_reference(message: str, history: list[dict[str, str]] | None = None) -> str:
    text = normalize(message)
    drug = medication_subject(text, history)
    if personal_use(text):
        # 同一问题里，个人适用性不能覆盖可回答的科普部分。
        asks_purpose = re.search(r"什么用|什么药|用途|什么作用|功效|治疗什么|治什么|作用是什么", text)
        asks_with_symptom = re.search(r"发烧|发热|头痛|头疼|疼痛", text) and re.search(
            r"(?:能|可以|可否|能否)(?:不能|以)?(?:吃|用|服)", text,
        )
        if drug and (asks_purpose or asks_with_symptom) and not re.search(
            r"同服|合用|一起|相互作用|误服|过量|漏服|禁忌|用法用量|说明书|剂量|多少|几片|几粒", text,
        ):
            return DRUG_REFERENCES[drug]
        return "medication-guide"
    if not drug:
        return "medication-guide"
    if _LABEL_LOOKUP.search(text):
        for key, name, strength in _DRUG_LABELS:
            match = re.search(re.escape(name) + r"[（(，,、:：\s]*" + strength, text)
            if match and not text[match.end():].lstrip().startswith(("和", "与", "及", "+")):
                return key
    if re.search(r"说明书|范本|用法用量|剂量|禁忌|相互作用|合用|同服|同吃|一起吃|搭配|配伍|用多少|几片|怎么用|一次多少", text):
        return "medication-guide"
    return DRUG_REFERENCES[drug]


def medication_excerpt(message: str, reference: dict[str, str]) -> str:
    """按问题选择已核对的说明书栏目或通用名资料，模型不可用时也能直接回答。"""
    key = reference["id"]
    text = normalize(message)
    content = reference["content"]
    lines = content.splitlines()
    if key.startswith("label-"):
        columns = [
            line for line in lines[1:]
            if any(word in text for word in line.split("：", 1)[0].removeprefix("说明书").split("和"))
        ]
        return "\n".join([lines[0], *columns]) if columns else content
    if key.startswith("drug-"):
        asks_use = re.search(r"用途|有什么用|治(?:疗)?什么|用于什么|功效|适应[症证]|什么药", text)
        missing = missing_drug_topic(text, content)
        if missing:
            purpose = lines[0] + "\n" if asks_use else ""
            return purpose + f"已有资料没有列出这款药的{missing}。请查阅对应产品说明书或向药师核对。"
        if re.search(r"副作用|不良反应|有哪些风险", text):
            effects = [line for line in lines if re.search(r"不良反应|嗜睡", line)]
            if asks_use and lines[0] not in effects:
                effects.insert(0, lines[0])
            return "\n".join(effects)
        if re.search(r"预防", text):
            prevention = [line for line in lines if "预防" in line]
            return "\n".join(prevention) or "已有资料未说明这款药的预防用途，请向医生或药师核对。"
        if re.search(r"治(?:疗)?什么|用于什么|有什么用", text):
            return lines[0]
        return content
    if re.search(r"合用|同服|搭配|一起吃|一起用|相互作用", text):
        if not any(name in text for name in DRUG_REFERENCES) and re.search(r"这两种药|这两种|这两个药", text):
            return "你指的是哪两种药？提供通用名即可。是否适合同用，还需要医生或药师结合具体情况核对。"
        return "单凭药名无法确认能否合用。请让医生或药师核对所有药品的成分、规格和现有用法，确认有无重复成分或相互作用。"
    if re.search(r"两种药|区别|对比|分别", text) or (
        any(name in text for name in DRUG_REFERENCES) and re.search(r"和|与|及|、|或|\+", text)
    ):
        return "为了避免把不同药物的资料混在一起，请先告诉我想了解哪一种药，以及想了解用途还是注意事项。"
    if _PERSONAL_MEDICATION.search(text) or re.search(r"剂量|用法用量|怎么用|吃几片", text):
        return "个人用药需要医生或药师结合具体情况判断。请准备药品名称、规格、原医嘱和最近一次用药时间，请他们核对。"
    if re.search(r"说明书|禁忌|药盒|批准文号", text):
        return "当前没有匹配到这款产品的说明书范本。请核对药品通用名、剂型和规格，以盒内说明书为准。"
    if re.search(r"治什么|治疗什么|什么药|作用|介绍|信息|用途|适应[症证]", text):
        return "目前没有匹配到这款药的专门资料。请提供药盒上的完整通用名，或查看说明书的「适应症」栏目。"
    return content


def report_notes(message: str) -> str:
    """整理明确标注的字段，保留原单位及区间。"""
    fields = {}
    seen_labels = set()
    for match in _REPORT_FIELD.finditer(message):
        label = _REPORT_LABELS[match["label"]]
        if label in seen_labels:
            return "你提供的文字里有重复字段。请一次提供一个检查项目，并列出这个项目的结果、单位和参考区间。"
        seen_labels.add(label)
        value = match["value"].strip()
        if not value or _REPORT_PRIVACY.search(value):
            continue
        fields[label] = value
    if not fields:
        return ""
    notes = ["**你提供的报告字段（请与原报告核对）**"]
    notes += [f"- {label}：{value}" for label, value in fields.items()]
    missing = [label for label in ("检查项目", "结果", "单位", "参考区间") if label not in fields]
    if missing:
        notes.append(f"复诊时可再带上报告中的{'、'.join(missing)}。")
    return "\n".join(notes)

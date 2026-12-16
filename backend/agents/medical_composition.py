"""医疗汇总时的证据保护、覆盖检查及模型不可用时的合并。"""
import re
from core.medical import MEDICAL_LIMIT, DRUG_REFERENCES, normalize
from agents.medical_reply import _UNSAFE_GUIDANCE, _grounded_drug_answer

# 检查清单只匹配候选中已有的事实。医疗条件不同的语句不能互相替代。
_COVERAGE = (
    r"发热门诊|发热诊室", r"神经内科|头痛门诊", r"头痛|头疼", r"退热后|退烧后|已(?:经)?退[热烧]|热退|不再发热|体温(?:已经|已)?恢复正常|烧已退",
    r"急诊|急救|120", r"颈部僵硬|颈部强直|脖子僵硬", r"意识异常|意识不清|意识模糊|意识障碍",
    r"剧烈|剧痛|非常严重", r"肢体无力|手脚无力|一侧无力", r"说话不清|言语不清|口齿不清",
    r"儿科", r"口腔科", r"消化内科", r"皮肤科", r"呼吸内科", r"耳鼻喉",
    r"刻不容缓|立即|马上|尽快", r"预约|挂号", r"官网|官方|小程序|服务号|预约平台",
    r"签到|取号|报到", r"证件|身份证|身份证明", r"医保|健康凭证|健康码", r"时段|时间段|日期|时间|预约时点",
    r"报告|检验单|化验单", r"参考区间|参考范围|参考值", r"药师|医生|医师|医务人员|接诊人员",
)
_RISK = re.compile(r"急诊|急救|120|意识|剧烈|僵硬|过敏|禁用|肾病|出血|溃疡|孕妇|儿童|危急值")
_CONFLICTS = (
    (r"身份证|证件", "证件要求"), (r"签到|取号", "签到或取号要求"),
    (r"医保卡|医保凭证", "医保材料"), (r"预约|挂号", "预约要求"),
)
_NEG = r"(?:无需|不需(?:要)?|不用|不必|免于|无须|不要求)"
_POS = r"(?<!不)(?<!无)(?:必须|需(?:要)?|务必|应当|一定要|要求)"
_URGENT_DENIAL = re.compile(r"无需急救|不必急诊|不用急诊|不要就医|不用就医|无需就医|不必就医|无需去急诊|不用去急诊|等到明天再")


def _fingerprint(sentence: str) -> str:
    s = re.sub(r"[\s*#，,。！!；;：:「」“”]", "", normalize(sentence))
    return re.sub(r"^(?:您可以|你可以|可以先|请|建议|您可|你可|可以|可先)", "", s)


def _topics(sentence: str) -> set[str]:
    return {p for p in _COVERAGE if re.search(p, sentence)}


def _same_advice(left: str, right: str) -> bool:
    if _fingerprint(left) == _fingerprint(right) and left.strip() and right.strip():
        return True
    if _RISK.search(left + right) or re.search(r"\d|无|不|未|否|如果已经|已退|退烧后|退热后|儿童|成人|院区|[一二三]院|[市区县]医院", left + right):
        return False
    # 仅合并短小、同一条件下的分诊建议。时间、否定、行动细节和急症信号始终保留。
    topics = _topics(left)
    if bool(re.search(r"发烧|发热|高热", left)) != bool(re.search(r"发烧|发热|高热", right)):
        return False
    if any(re.search(r"(?<!咨询)(?<!去)(?<!到)(?<!向)(?<!在)医院", s) for s in (left, right)):
        return False
    return (max(len(left), len(right)) <= 34 and topics == _topics(right)
            and bool(topics & {r"发热门诊|发热诊室", r"神经内科|头痛门诊"})
            and not re.search(r"挂号|预约|携带|材料|电话|地址|时间|先后|复诊|复查|转诊|持续|仅限|只有|除外|改期", left + right))


def resolve_candidates(bodies: list[str]) -> tuple[list[str], list[str], int]:
    """先处理可判定的矛盾。条件化的两条路径交给模型说明条件，不以字面冲突删除。"""
    entries = []
    claims = {}
    notices = []
    for index, body in enumerate(bodies):
        for para in re.split(r"\n\s*\n", body):
            for sentence in re.split(r"(?<=[。！？；])|(?<=\n)", para.strip()):
                if not sentence.strip():
                    continue
                if _URGENT_DENIAL.search(sentence):
                    notices.append("就医紧迫性的说法不一致，请及时联系医务人员核实。")
                    continue
                pos = len(entries)
                entries.append((index, para, sentence))
                if re.search(r"如果|若|已预约|未预约|首次|复诊|儿童|成人|使用.*时|除非|否则", sentence):
                    continue
                for term, label in _CONFLICTS:
                    for polarity, prefix in enumerate((_NEG, _POS)):
                        if re.search(rf"{prefix}[^，,。；\n]{{0,9}}(?:{term})", sentence):
                            condition = "".join(re.findall(r"线上|线下|到院|现场|网上", sentence))
                            claims.setdefault((label, condition), {}).setdefault(polarity, []).append(pos)
    omit = set()
    for (label, _), polarities in claims.items():
        if len(polarities) == 2:
            affected = polarities[0] + polarities[1]
            if not any(_RISK.search(entries[i][2]) for i in affected):
                omit.update(affected)
                notices.append(f"{label}的资料不一致，请以目标医院官方通知为准，或向医院核实。")
    groups = [[] for _ in bodies]
    previous = None
    seen = []
    removed = 0
    for i, (index, para, sentence) in enumerate(entries):
        if i in omit:
            continue
        if any(_same_advice(sentence, prior) for prior in seen):
            removed += 1
            continue
        seen.append(sentence)
        if previous == (index, para):
            groups[index][-1] += sentence
        else:
            groups[index].append(sentence)
        previous = (index, para)
    return ["\n\n".join(p.strip() for p in group) for group in groups], list(dict.fromkeys(notices)), removed


def coverage_terms(bodies: list[str]) -> list[str]:
    evidence = "\n".join(bodies)
    return [match[0] for pattern in _COVERAGE if (match := re.search(pattern, evidence))]


def valid_merge(content: str, bodies: list[str], notices: list[str]) -> bool:
    """拦截缺项、伪造剂量、弱化紧急程度等明显问题。语义完整性仍需评测。"""
    evidence = "\n".join(bodies)
    if not content or len(content) > 2400 or re.search(r"[<>{}]|^\[|Agent|免责声明", content, re.I):
        return False
    if _UNSAFE_GUIDANCE.search(content) or _URGENT_DENIAL.search(content):
        return False
    if re.search(r"无需核对|不是急症|排除.*疾病|已经挂号|已经缴费|一定能挂|你可以用|可自行使用", content):
        return False
    for body in bodies:
        if not body:
            continue
        if not _topics(body) and not any(name in body for name in DRUG_REFERENCES):
            text = _fingerprint(body)
            # 无已知主题的候选至少保留一个特征词，避免整项被忽略。
            if text and not any(text[i:i+2] in normalize(content) for i in range(max(len(text) - 1, 1))):
                return False
    if any(re.search(p, evidence) and not re.search(p, content) for p in _COVERAGE):
        return False
    departments = r"发热门诊|发热诊室|神经内科|头痛门诊|儿科|口腔科|消化内科|皮肤科|呼吸内科|耳鼻喉科|全科门诊|急诊"
    if set(re.findall(departments, content)) - set(re.findall(departments, evidence)):
        return False
    for name in DRUG_REFERENCES:
        if (name in evidence) != (name in content):
            return False
        if name in evidence:
            source = next(body for body in bodies if name in body)
            if not _grounded_drug_answer(content, name, source):
                return False
    for notice in notices:
        if any(label in notice and re.search(rf"(?:{_NEG}|{_POS}).{{0,9}}(?:{term})", content)
               for term, label in _CONFLICTS):
            return False
    # 允许步骤编号，禁止合并阶段凭空加入数值、电话、时间或用量。
    plain = re.sub(r"(?m)^\s*(?:\*\*)?\d+[.、)]\s*", "", content)
    if set(re.findall(r"\d+(?:\.\d+)?", plain)) - set(re.findall(r"\d+(?:\.\d+)?", evidence)):
        return False
    return True


def finish_merge(body: str, fixed: list[str], notices: list[str]) -> str:
    parts = [body.strip(), *notices, *fixed, MEDICAL_LIMIT]
    return "\n\n".join(dict.fromkeys(p for p in parts if p))

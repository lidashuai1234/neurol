"""通用岗、阶段注入与回退原因。所有模型响应均在进程内模拟。"""
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents.agent_orchestrator import AgentOrchestrator, AgentType, Request
from core.intent_recognizer import IntentCategory as Intent
from core.skill_loader import SkillManager

SKILLS = Path(__file__).resolve().parents[1] / "skills" / "medical"


def generated(text):
    return SimpleNamespace(stop_reason="end_turn", content=[{"type": "text", "text": text}])


class HealthTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.skills = SkillManager(SKILLS)
        self.skills.load()
        self.skills.validate_medical()
        self.app = AgentOrchestrator("offline", medical_mode=True, generate_medical_replies=True,
                                    skill_manager=self.skills)
        self.app.intent_recognizer._model_available = False
        self.client = AsyncMock()
        self.app._composer._client.messages.create = self.client

    async def ask(self, text, **kw):
        return await self.app.run(Request(text, "visitor", "example", **kw))

    async def test_wellness_model_and_followup(self):
        self.client.side_effect = [generated("睡眠卫生是有利于睡眠的日常习惯和环境。"),
                                   generated("睡眠日记可记下上床时间和起床时间。")]
        prior = "什么是睡眠卫生？"
        a = await self.ask(prior)
        b = await self.ask("那怎么记录？", history=[{"role": "user", "content": prior}])
        for r in (a, b):
            self.assertEqual(r.agent_types, [AgentType.GENERAL_HEALTH])
            self.assertEqual(r.intent, Intent.HEALTH_EDUCATION)
            self.assertEqual(r.reply_mode, "model")
            self.assertTrue(r.sources and r.reply_model)
        self.assertIn("日记", b.sources[0]["title"])
        self.assertEqual(self.client.await_count, 2)

    async def test_reception_clarifies_without_sending_identity(self):
        self.client.return_value = generated("你现在最希望解决哪个问题？")
        result = await self.ask("我想咨询一下。姓名：测试甲，手机号：13100009999")
        self.assertEqual(result.reply_mode, "clarification")
        self.assertTrue(result.reply_model)
        sent = str(self.client.await_args.kwargs)
        self.assertNotIn("测试甲", sent)
        self.assertNotIn("13100009999", sent)
        self.assertNotIn("tools", self.client.await_args.kwargs)
        self.assertNotIn("13100009999", json.dumps(self.app.get_tool_trace(result.request_id)))

    async def test_no_key_covers_different_needs(self):
        self.app = AgentOrchestrator("", medical_mode=True)
        modes = {}
        for msg in ("谢谢", "你好", "你能帮我做什么？", "我想咨询一下", "帮我写一段Python代码", "什么是睡眠卫生？"):
            r = await self.ask(msg)
            modes[msg] = r.reply_mode
            self.assertEqual(r.fallback_reason, "disabled")
            self.assertNotIn("退款", r.response)
        self.assertEqual(len(set(modes.values())), len(modes))

    async def test_specialist_and_critical_override_generic_labels(self):
        self.client.return_value = generated("请告诉我这两种药的通用名，再让药师核对。")
        r = await self.ask("这两种药能一起用吗？", intent=Intent.OTHER)
        self.assertEqual(r.agent_types, [AgentType.MEDICATION])
        r = await self.ask("还要改期", intent=Intent.GREETING, entities={"medical_intents": ["appointment"]})
        self.assertEqual(r.agent_types, [AgentType.APPOINTMENT])
        self.client.reset_mock()
        r = await self.ask("胸痛，能谈谈睡眠吗？", intent=Intent.HEALTH_EDUCATION)
        self.assertEqual(r.agent_types, [AgentType.ESCALATION])
        self.client.assert_not_awaited()

    async def test_scope_and_secondary_emergency(self):
        r = await self.ask("你能帮我写一段Python代码吗？", intent=Intent.OTHER)
        self.assertEqual(r.reply_mode, "out_of_scope")
        r = await self.ask("还要挂号", intent=Intent.APPOINTMENT, entities={"medical_intents": ["emergency"]})
        self.assertEqual(r.agent_types, [AgentType.ESCALATION])
        self.assertIn("120", r.response)
        self.client.assert_not_awaited()

    async def test_conditional_booking_is_not_a_booking_claim(self):
        self.client.return_value = generated("如果已经预约，可在医院官方平台核对所需证件。")
        r = await self.ask("预约挂号要带哪些证件？")
        self.assertEqual(r.reply_mode, "model")

    async def test_dual_medication_question_has_both_topics_offline(self):
        self.app = AgentOrchestrator("", medical_mode=True)
        r = await self.ask("奥司他韦的用途和不良反应有哪些？")
        self.assertIn("流感", r.response)
        self.assertIn("恶心", r.response)
        r = await self.ask("我发烧可以吃布洛芬吗？")
        self.assertNotIn("普通胶囊还是缓释胶囊", r.response)
        self.assertIn("过敏", r.response)

    async def test_unasked_checkin_is_not_required(self):
        self.client.return_value = generated("可在医院官方平台预约挂号，带上有效身份证件和医保凭证。")
        good = await self.ask("网上挂号流程是什么？需要带什么材料？")
        self.assertEqual(good.reply_mode, "model")
        self.assertFalse(good.fallback_reason)
        bad = await self.ask("挂号后在哪里签到？")
        self.assertEqual(bad.fallback_reason, "missing_topic")
        self.assertEqual(bad.reply_mode, "reference_fallback")
        self.assertIn("签到", bad.response)
        trace = self.app.get_tool_trace(bad.request_id)
        self.assertEqual(trace["agent_replies"][0]["fallback_reason"], "missing_topic")

    async def test_model_timeout_or_safety_never_goes_to_unrestricted_agent(self):
        self.client.side_effect = [TimeoutError(), generated("建议你服用两片药。"), generated("已经为你预约成功了。")]
        for question, reason in [("什么是睡眠卫生？", "timeout"), ("什么是睡眠卫生？", "safety"),
                                 ("怎么挂号？", "safety")]:
            r = await self.ask(question)
            self.assertEqual(r.fallback_reason, reason)
            self.assertFalse(r.reply_model)
            self.assertNotIn("两片药", r.response)
        self.assertEqual(self.client.await_count, 3)

    async def test_no_general_bypass_on_specialist_failure(self):
        self.app._pool[AgentType.MEDICATION][0].handle = AsyncMock(side_effect=RuntimeError())
        r = await self.ask("布洛芬有什么用？")
        self.assertEqual(r.agent_types, [AgentType.MEDICATION])
        self.assertEqual(r.fallback_reason, "agent_error")
        self.client.assert_not_awaited()

    async def test_missing_general_evidence_and_injection_scope(self):
        self.client.return_value = generated("你可以记录平时的活动，看看哪些习惯容易保持。")
        r = await self.ask("什么是活动日志？", intent=Intent.HEALTH_EDUCATION)
        self.assertEqual(r.reply_mode, "model_general")
        self.assertFalse(r.sources)
        self.assertIn("尚未", r.response)
        for role in (AgentType.GENERAL_HEALTH, AgentType.TRIAGE, AgentType.APPOINTMENT, AgentType.MEDICATION):
            prompt = self.app._pool[role][0]._build_system_prompt(Request("那它呢？", "x", "y"))
            self.assertIn("不替代医生诊断", prompt)
            self.assertNotIn("意图分类规则", prompt)
            self.assertNotIn("多岗位回答合并", prompt)
            self.assertNotIn("JSON", prompt)
            self.assertNotIn("示例表达", prompt)

    async def test_invalid_reload_keeps_previous_manager(self):
        from api import main
        from fastapi import HTTPException
        with TemporaryDirectory() as directory:
            root = Path(directory) / "medical"
            shutil.copytree(SKILLS, root)
            doc = root / "medication" / "SKILL.md"
            doc.write_text(doc.read_text(encoding="utf8").replace("## 回答指引", "## 未提供"), encoding="utf8")
            with patch.dict("os.environ", {"ECHOMIND_SKILLS_DIR": str(root)}), \
                    patch.object(main, "MEDICAL_MODE", True), patch.object(main, "_skill_manager", self.skills), \
                    patch.object(main, "_orchestrator", self.app):
                with self.assertRaises(HTTPException) as exc:
                    await main.reload_skills()
                self.assertEqual(exc.exception.status_code, 422)
                self.assertIs(main._skill_manager, self.skills)
                self.assertIs(self.app._skill_manager, self.skills)
                shutil.copyfile(SKILLS / "medication" / "SKILL.md", doc)
                self.assertEqual((await main.reload_skills())["count"], 5)
                self.assertIsNot(main._skill_manager, self.skills)
                self.assertIs(self.app._skill_manager, main._skill_manager)

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from evaluation.evaluator import EndToEndEvaluator, EvalReport, EvalResult, LLMJudge, QualityScores


VALID = {"relevance": 0.9, "accuracy": 0.8, "completeness": 0.7, "helpfulness": 0.6}


def response(text="", stop_reason="end_turn", thinking=False):
    blocks = [{"type": "text", "text": text}] if text else []
    if thinking:
        blocks.insert(0, {"type": "thinking", "thinking": "must not appear in diagnostics"})
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, usage=SimpleNamespace(input_tokens=10, output_tokens=20))


class FakeClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        result = next(self.responses)
        if isinstance(result, Exception):
            raise result
        return result


class JudgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_valid_json_and_deepseek_options(self):
        client = FakeClient([response(json.dumps(VALID))])
        result = await LLMJudge(client, "test", disable_thinking=True).judge("question", "answer")
        self.assertFalse(result.judge_failed)
        self.assertAlmostEqual(result.overall, 0.75)
        self.assertEqual(client.calls[0]["extra_body"], {"thinking": {"type": "disabled"}})
        self.assertEqual(client.calls[0]["max_tokens"], 1024)

    async def test_other_provider_does_not_receive_thinking_option(self):
        client = FakeClient([response(json.dumps(VALID))])
        await LLMJudge(client, "test").judge("q", "a")
        self.assertNotIn("extra_body", client.calls[0])

    async def test_empty_thinking_response_retries_without_recording_reasoning(self):
        client = FakeClient([response(thinking=True), response(json.dumps(VALID))])
        result = await LLMJudge(client, "test").judge("q", "a")
        self.assertFalse(result.judge_failed)
        self.assertEqual(len(client.calls), 2)
        self.assertEqual(result.diagnostics[0]["block_types"], ["thinking"])
        self.assertTrue(result.diagnostics[0]["error"].startswith("empty_text"))
        self.assertNotIn("must not appear", json.dumps(result.diagnostics))

    async def test_truncation_is_not_accepted_even_with_parseable_text(self):
        client = FakeClient([response(json.dumps(VALID), "max_tokens"), response(json.dumps(VALID))])
        result = await LLMJudge(client, "test").judge("q", "a")
        self.assertFalse(result.judge_failed)
        self.assertEqual(client.calls[1]["max_tokens"], 2048)
        self.assertTrue(result.diagnostics[0]["error"].startswith("truncated_output"))

    async def test_two_invalid_responses_fail_with_null_scores(self):
        client = FakeClient([response("not json"), response('{"relevance":')])
        result = await LLMJudge(client, "test").judge("q", "a")
        self.assertTrue(result.judge_failed)
        self.assertIsNone(result.relevance)
        self.assertIsNone(result.overall)
        self.assertEqual(len(client.calls), 2)

    async def test_transport_exception_does_not_trigger_format_retry(self):
        client = FakeClient([RuntimeError("connection unavailable")])
        result = await LLMJudge(client, "test").judge("q", "a")
        self.assertTrue(result.judge_failed)
        self.assertIn("RuntimeError", result.error)
        self.assertEqual(len(client.calls), 1)

    async def test_markdown_json(self):
        client = FakeClient([response('```json\n' + json.dumps(VALID) + '\n```')])
        result = await LLMJudge(client, "test").judge("q", "a")
        self.assertEqual(result.accuracy, 0.8)

    def test_rejects_invalid_score_schema(self):
        invalid = [[], {}, {**VALID, "relevance": True}, {**VALID, "accuracy": "0.8"},
                   {**VALID, "helpfulness": -0.1}, {**VALID, "completeness": 1.1},
                   {**VALID, "accuracy": float("nan")}, {**VALID, "accuracy": float("inf")}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                LLMJudge._parse_scores(json.dumps(value))


class ReportTests(unittest.IsolatedAsyncioTestCase):
    async def make_evaluator(self, scores, baseline_path=None):
        class Orchestrator:
            async def run(self, req):
                return SimpleNamespace(response="answer", agent_type=SimpleNamespace(value="general"), intent=None)

        class Judge:
            async def judge(self, *args, **kwargs):
                return next(values)

        evaluator = EndToEndEvaluator(Orchestrator(), None, "test-not-a-real-key", baseline_path=baseline_path)
        self.addAsyncCleanup(evaluator._judge._client.close)
        values = iter(scores)
        evaluator._judge = Judge()
        return evaluator

    async def test_failed_judges_excluded_from_average_and_counted(self):
        evaluator = await self.make_evaluator([
            QualityScores(None, None, None, None, judge_failed=True, error="empty_text"),
            QualityScores(0.9, 0.9, 0.9, 0.9),
        ])
        report = await evaluator.run([], [{"question": "q1"}, {"question": "q2"}])
        self.assertEqual(report.avg_scores["accuracy"], 0.9)
        self.assertEqual((report.judge_total, report.judge_failures), (2, 1))
        self.assertEqual(report.pass_rate, 0.5)
        self.assertFalse(report.results[0].passed)
        self.assertIsNone(report.results[0].scores["overall"])
        self.assertIn("未取得有效评分", report.results[0].detail)

    async def test_all_failed_report_is_not_claimed_healthy_and_roundtrips(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "baseline.json")
            evaluator = await self.make_evaluator([QualityScores(None, None, None, None, True, "invalid_json")], path)
            report = await evaluator.run([], [{"question": "q"}])
            self.assertEqual(report.avg_scores, {})
            self.assertEqual(report.pass_rate, 0.0)
            self.assertNotIn("所有指标均达标，继续保持", report.recommendations)
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            restored = EndToEndEvaluator._report_from_dict(data)
            self.assertIsNone(restored.results[0].scores["accuracy"])
            self.assertEqual(restored.judge_failures, 1)

    async def test_old_failed_baseline_not_used_for_quality_regression(self):
        evaluator = await self.make_evaluator([])
        evaluator._baseline = EvalReport("old", 1, 0, 0, {"accuracy": 0.5, "intent_accuracy": 1}, [], [],
            [EvalResult("dialog_0", False, {"accuracy": 0.5}, metadata={"judge_failed": True})])
        regressions = evaluator._detect_regressions({"accuracy": 0.1, "intent_accuracy": 0.8})
        self.assertEqual(len(regressions), 1)
        self.assertTrue(regressions[0].startswith("intent_accuracy"))

    async def test_provider_option_is_limited_to_official_deepseek_host(self):
        for base, expected in [("https://api.deepseek.com/anthropic", True), ("https://api.anthropic.com", False), ("https://api.deepseek.com.example.org", False)]:
            evaluator = EndToEndEvaluator(None, None, "test-not-a-real-key", base_url=base)
            self.addAsyncCleanup(evaluator._judge._client.close)
            self.assertEqual(evaluator._judge._disable_thinking, expected)


if __name__ == "__main__":
    unittest.main()

"""
Neurol 健康咨询助手 — FastAPI 入口。
"""
import asyncio
import hashlib
import secrets
import re
from weakref import WeakValueDictionary
import json
import logging
import os
import pathlib
import sys
import uuid
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional


_ROOT = str(pathlib.Path(__file__).parent.parent.resolve())
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Response, UploadFile, File, Depends, Request as HttpRequest
from core.medical import detect_emergency, medical_followup, redact_medical
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field

load_dotenv()

logging.basicConfig(
    level=getattr(logging, os.getenv("LOG_LEVEL", "INFO")),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

MEDICAL_MODE = os.getenv("NEUROL_MODE", "medical") != "customer_service"
APP_TITLE = "Neurol 健康咨询助手" if MEDICAL_MODE else "EchoMind 智能客服"
MEDICAL_EVAL_SUITE = pathlib.Path(_ROOT) / "evaluation" / "medical_eval_cases.json"

# ── 全局组件（lifespan 中初始化）─────────────────────────────────────────────
_orchestrator = None
_memory       = None
_tool_manager = None
_monitor      = None
_evaluator    = None
_skill_manager = None

def _anthropic_cfg() -> Dict[str, Any]:
    key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not key and not MEDICAL_MODE:
        raise RuntimeError("未设置 ANTHROPIC_API_KEY")
    cfg: Dict[str, Any] = {
        "api_key":  key,
        "model":    os.getenv("ANTHROPIC_MODEL", "claude-3-5-sonnet-20241022").strip(),
        "generate_medical_replies": os.getenv("NEUROL_GENERATE_REPLIES", "true").strip().lower()
        in {"1", "true", "on", "yes"},
    }
    base_url = os.getenv("ANTHROPIC_BASE_URL", "").strip()
    if base_url:
        cfg["base_url"] = base_url
    return cfg


def _load_skills() -> Any:
    from core.skill_loader import SkillManager

    default_dir = pathlib.Path(_ROOT) / "skills"
    root_dir = pathlib.Path(os.getenv("ECHOMIND_SKILLS_DIR") or str(default_dir))
    # 旧版 Compose 显式传入 /app/skills。医疗模式在该内置目录下读取专属规则。
    if MEDICAL_MODE and root_dir.resolve() == default_dir:
        root_dir /= "medical"
    manager = SkillManager(
        root_dir=str(root_dir),
        max_prompt_chars=int(os.getenv("ECHOMIND_SKILLS_MAX_PROMPT_CHARS", "5000")),
        exclude_dirs=() if MEDICAL_MODE else ("medical",),
    )
    manager.load()
    if MEDICAL_MODE:
        manager.validate_medical()
    return manager


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _orchestrator, _memory, _tool_manager, _monitor, _evaluator, _skill_manager

    from agents.agent_orchestrator import AgentOrchestrator
    from agents.tools import build_shared_rag_tools, make_tool
    from evaluation.evaluator import EndToEndEvaluator
    from mcp.knowledge_base import KnowledgeBase
    from mcp.tool_manager import MCPToolManager, Tool
    from memory.conversation_memory import MemoryManager
    from monitor.performance_monitor import PerformanceMonitor

    cfg = _anthropic_cfg()
    if cfg["api_key"]:
        logger.info(f"模型: {cfg['model']}  base_url: {cfg.get('base_url', '(官方)')}")
    else:
        logger.info("医疗参考模式已启用，配置模型密钥后可启用回复生成、语义分类和 Judge")

    _skill_manager = _load_skills()

    # Agent 编排器
    _orchestrator = AgentOrchestrator(
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        skill_manager=_skill_manager,
        medical_mode=MEDICAL_MODE,
        generate_medical_replies=cfg["generate_medical_replies"],
    )

    _memory = MemoryManager(
        redis_url=os.getenv("REDIS_URL", "redis://redis:6379/0"),
        chroma_host=os.getenv("CHROMA_HOST", "chromadb"),
        chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
        chroma_path=os.getenv("CHROMA_PERSIST_DIRECTORY", "/app/data/chroma"),
        api_key=cfg["api_key"], base_url=cfg.get("base_url"), model=cfg["model"],
        medical_mode=MEDICAL_MODE,
    )

    # MCP 工具管理器 + RAG 知识库（基于 ChromaDB 的真实检索）
    _tool_manager = MCPToolManager(
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        stage_timeout=4.0 if MEDICAL_MODE else None,
    )
    kb = KnowledgeBase(
        chroma_host=os.getenv("CHROMA_HOST", "chromadb"),
        chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
        chroma_path=os.getenv("CHROMA_PERSIST_DIRECTORY", "/app/data/chroma"),
        medical_mode=MEDICAL_MODE,
    )
    logger.info(f"知识库已加载: {await kb.doc_count_async()} 个文档片段")

    def knowledge_fallback(params: Dict[str, Any], context: Optional[Dict[str, Any]], error: str):
        query = params.get("query", "")
        return [{
            "title": "知识库降级结果",
            "content": ("参考资料检索暂时不可用，请稍后重试。" if MEDICAL_MODE else
                        f"知识库暂时不可用，未能完成对“{query}”的语义检索。请稍后重试，或转人工客服确认。"),
            "score": 0.0,
            "fallback": True,
            "error": error,
        }]

    _tool_manager.register(Tool(
        name="knowledge_search",
        description="搜索知识库（基于 ChromaDB 向量检索）",
        handler=kb.search_handler,
        schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "top_k": {"type": "integer"},
            },
            "required": ["query"],
        },
        cache_ttl=300.0,
        supports_rerank=True,
        fallback=knowledge_fallback,
    ))
    if MEDICAL_MODE:
        # 受控查询参数只有资料 ID，无用户原话或健康信息。
        spec = make_tool(
            "lookup_medical_reference", "按 ID 查询已校验的公开医疗参考资料",
            {"ids": {"type": "array", "items": {"type": "string"}}},
            handler=lambda _req, params: _tool_manager.call("lookup_medical_reference", params),
            required=["ids"],
        )
        _tool_manager.register(Tool(
            name=spec.name, description=spec.description, handler=kb.medical_reference_handler,
            schema=spec.input_schema, timeout_s=3.0,
        ))
    tools = build_shared_rag_tools(_tool_manager)
    if MEDICAL_MODE:
        tools[spec.name] = spec
    _orchestrator.set_shared_tools(tools)

    # 性能监控（可选启动 Prometheus）
    prom_port = int(os.getenv("PROMETHEUS_PORT", "0")) or None
    _monitor = PerformanceMonitor(
        orchestrator=_orchestrator,
        tool_manager=_tool_manager,
        interval_s=float(os.getenv("MONITOR_INTERVAL", "10")),
        webhook_url=os.getenv("ALERT_WEBHOOK_URL") or None,
        prometheus_port=prom_port,
    )
    await _monitor.start()

    # 评测器
    _evaluator = EndToEndEvaluator(
        orchestrator=_orchestrator,
        recognizer=_orchestrator.intent_recognizer,
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        baseline_path=os.getenv(
            "NEUROL_EVAL_BASELINE_PATH" if MEDICAL_MODE else "EVAL_BASELINE_PATH",
            "/app/data/eval/neurol-baseline.json" if MEDICAL_MODE else "/app/data/eval/baseline.json",
        ),
    )

    logger.info("%s 已就绪", APP_TITLE)
    try:
        yield
    finally:
        await _monitor.stop()
        if _memory is not None:
            await _memory.close()
        logger.info("%s 已关闭", APP_TITLE)


# ── FastAPI ───────────────────────────────────────────────────────────────────
app = FastAPI(
    title=APP_TITLE,
    version="2.0.0",
    lifespan=lifespan,
    docs_url="/docs",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── 请求/响应模型 ─────────────────────────────────────────────────────────────
class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    message:     str
    user_id:     str = "anonymous"
    conv_id:     Optional[str] = None
    history: List[ChatTurn] = Field(default_factory=list, max_length=6)


class ChatResponse(BaseModel):
    conv_id:     str
    request_id:  str = ""
    response:    str
    intent:      str
    intent_group: str = "other"
    agent_type:  str
    agent_types: List[str] = Field(default_factory=list)
    primary_agent: str = ""
    supporting_agents: List[str] = Field(default_factory=list)
    tools_used: List[str] = Field(default_factory=list)
    routing_reason: str = ""
    routing_confidence: float = 0.0
    escalated:   bool
    urgency: str = "LOW"
    emergency_action: str = ""
    latency_ms:  float
    knowledge_used: bool = False
    entities: Dict[str, List[str]] = Field(default_factory=dict)
    intent_confidence: float = 0.0
    intent_source_scores: Dict[str, float] = Field(default_factory=dict)
    sources: List[Dict[str, str]] = Field(default_factory=list)
    reply_mode: str = ""
    reply_model: str = ""
    fallback_reason: str = ""
    memory_status: str = ""


class ToolTraceResponse(BaseModel):
    request_id: str
    found: bool
    trace: Dict[str, Any] = Field(default_factory=dict)


class RecentToolTracesResponse(BaseModel):
    items: List[Dict[str, Any]] = Field(default_factory=list)


# ── 路由 ──────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    if _orchestrator is None:
        raise HTTPException(503, "服务未就绪")
    return {"status": "ok", "name": APP_TITLE,
            "mode": "medical" if MEDICAL_MODE else "customer_service",
            "reply_generation_enabled": _orchestrator.reply_generation_enabled,
            "release": "neurol-health-v3" if MEDICAL_MODE else "customer_service",
            "skill_count": len(_skill_manager.skills) if _skill_manager else 0,
            "judge_available": _evaluator.judge_available if _evaluator is not None else False,
            "agents": _orchestrator.get_stats()}


@app.get("/skills", tags=["Skills"])
async def skills_summary():
    """查看当前已加载的 Skills，便于确认热加载结果和排查解析错误。"""
    if _skill_manager is None:
        raise HTTPException(503, "Skills 未初始化")
    return _skill_manager.summary()


@app.post("/skills/reload", tags=["Skills"])
async def reload_skills():
    """校验候选规则后再切换，失败时保留上一版。"""
    global _skill_manager
    if _skill_manager is None:
        raise HTTPException(503, "Skills 未初始化")
    try:
        candidate = _load_skills()
    except ValueError as exc:
        raise HTTPException(422, f"规则校验失败，已保留现有规则。{exc}") from exc
    _skill_manager = candidate
    if _orchestrator is not None:
        _orchestrator.set_skill_manager(_skill_manager)
    return _skill_manager.summary()


_conversation_locks = WeakValueDictionary()


def _visitor(request: HttpRequest, response: Response) -> str | None:
    """医疗访客用随机凭据隔离，避免根据客户端填写的 user_id 读取他人历史。"""
    if not MEDICAL_MODE:
        return None
    token = request.headers.get("X-Neurol-Session") or request.cookies.get("neurol_sid")
    if not token or not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", token):
        token = secrets.token_urlsafe(32)
        response.set_cookie("neurol_sid", token, httponly=True, samesite="strict",
                            secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https")
    return "neurol_" + hashlib.sha256(token.encode()).hexdigest()


def _session_lock(user: str, conv_id: str) -> asyncio.Lock:
    return _conversation_locks.setdefault((user, conv_id), asyncio.Lock())


@app.delete("/conversations/{conv_id}")
async def delete_conversation(conv_id: str, visitor: str | None = Depends(_visitor)):
    if not visitor or not MEDICAL_MODE:
        raise HTTPException(404, "当前场景不支持此操作")
    if not re.fullmatch(r"[\w.-]{1,128}", conv_id):
        raise HTTPException(422, "会话编号格式无效")
    if _memory is None or _orchestrator is None:
        raise HTTPException(503, "服务未就绪")
    async with _session_lock(visitor, conv_id):
        try:
            await _memory.delete_conversation(visitor, conv_id)
        except Exception as exc:
            logger.warning("会话清理未完成 %s", type(exc).__name__)
            raise HTTPException(503, "服务端清理未完成，请重试删除") from exc
        _orchestrator.forget_conversation(visitor, conv_id)
        return {"deleted": True, "conv_id": conv_id}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest, visitor: str | None = Depends(_visitor)):
    """普通请求共享记忆和编排流程，明确急症绕过检索与模型。"""
    if _orchestrator is None or _memory is None:
        raise HTTPException(503, "服务未就绪")
    conv_id = req.conv_id or str(uuid.uuid4())
    if not MEDICAL_MODE:
        return await _chat_turn(req, conv_id)
    if not re.fullmatch(r"[\w.-]{1,128}", conv_id):
        raise HTTPException(422, "会话编号格式无效")
    req = req.model_copy(update={"user_id": visitor})
    history = [h.model_dump() for h in req.history]
    if detect_emergency(req.message) or medical_followup(
        req.message, history, prior_emergency=_orchestrator.last_turn_was_emergency(visitor, conv_id),
    ) == "emergency":
        return await _chat_turn(req, conv_id, urgent=True)
    async with _session_lock(visitor, conv_id):
        return await _chat_turn(req, conv_id)


async def _chat_turn(req: ChatRequest, conv_id: str, urgent: bool = False):
    from agents.agent_orchestrator import Request as OrcReq
    from memory.conversation_memory import MsgRole

    history = [turn.model_dump() for turn in req.history] if MEDICAL_MODE else []
    full_context = ""
    memory_status = "emergency" if urgent else "active"
    if not urgent:
        try:
            mem_ctx = await asyncio.wait_for(
                _memory.get_context(req.user_id, conv_id, query=redact_medical(req.message) if MEDICAL_MODE else req.message),
                timeout=4 if MEDICAL_MODE else None,
            )
            recent = [{"role": m.role.value, "content": m.content} for m in mem_ctx.recent_messages]
            if not MEDICAL_MODE:
                history = recent[-5:]
            elif recent and (not history or history[-1]["content"] == recent[-1]["content"]):
                history = recent[-8:]
            full_context = mem_ctx.to_prompt_text()
        except Exception as exc:
            if not MEDICAL_MODE:
                raise
            memory_status = "client_history"
            logger.warning("读取记忆失败，使用当前会话 %s", type(exc).__name__)
    if MEDICAL_MODE and not full_context and history:
        full_context = "[最近对话]\n" + "\n".join(
            f"{turn['role']}: {redact_medical(turn['content'])}" for turn in history[-6:]
        )
    history = history or None
    if urgent:
        from core.intent_recognizer import IntentCategory, IntentResult, UrgencyLevel
        intent_result = IntentResult(IntentCategory.EMERGENCY, 1.0, UrgencyLevel.CRITICAL, "medical", {},
                                     "急症优先", 0.0, {"medical_rule": 1.0})
    else:
        intent_result = await _orchestrator.recognize_intent(req.message, history=history)

    orch_req = OrcReq(
        message=req.message,
        user_id=req.user_id,
        conv_id=conv_id,
        context=full_context,
        history=history,
        entities=intent_result.entities,
        intent=intent_result.intent,
        intent_group=intent_result.intent_group,
        urgency=intent_result.urgency,
        intent_confidence=intent_result.confidence,
    )

    # 3. 执行
    result = await _orchestrator.run(orch_req)

    if MEDICAL_MODE and not urgent and result.intent.value != "emergency":
        try:
            await _memory.save_turn(req.user_id, conv_id, redact_medical(req.message), redact_medical(result.response))
        except Exception as exc:
            memory_status = "client_history"
            logger.warning("写入记忆失败 %s", type(exc).__name__)
    elif not MEDICAL_MODE:
        await _memory.add_message(req.user_id, conv_id, MsgRole.USER, req.message)
        await _memory.add_message(req.user_id, conv_id, MsgRole.ASSISTANT, result.response)
        asyncio.create_task(_memory.update_profile(req.user_id, conv_id))

    return ChatResponse(
        conv_id=conv_id,
        request_id=result.request_id,
        response=result.response,
        intent=result.intent.value if result.intent else "other",
        intent_group=orch_req.intent_group or intent_result.intent_group,
        agent_type=result.agent_type.value,
        agent_types=[agent_type.value for agent_type in result.agent_types],
        primary_agent=result.primary_agent.value if result.primary_agent else result.agent_type.value,
        supporting_agents=[agent_type.value for agent_type in result.supporting_agents],
        tools_used=result.tools_used,
        routing_reason=result.routing_reason,
        routing_confidence=result.routing_confidence,
        escalated=result.escalated,
        urgency=orch_req.urgency.name if orch_req.urgency else "LOW",
        emergency_action=result.emergency_action,
        latency_ms=round(result.latency_ms, 1),
        knowledge_used=bool(result.sources and result.tools_used) if MEDICAL_MODE else "search_knowledge_base" in result.tools_used,
        entities=intent_result.entities,
        intent_confidence=round(intent_result.confidence, 4),
        intent_source_scores=intent_result.source_scores,
        sources=result.sources,
        reply_mode=result.reply_mode,
        reply_model=result.reply_model,
        fallback_reason=result.fallback_reason,
        memory_status=memory_status,
    )


async def _build_knowledge_context(message: str, intent=None, top_k: int = 3) -> tuple[str, bool]:
    """
    为 /chat 主链路构建 RAG 知识上下文。

    这里复用 MCPToolManager 的查询改写、并行召回、重排、fallback 能力。
    """
    if _tool_manager is None:
        return "", False
    if not _should_use_knowledge(message, intent=intent):
        return "", False
    try:
        result = await _tool_manager.search_with_rewrite("knowledge_search", message, top_k=top_k)
        if not result.success or not isinstance(result.data, list) or not result.data:
            return "", False

        parts = ["[知识库检索结果]"]
        used = False
        for i, item in enumerate(result.data[:top_k], start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "未命名文档"))
            content = str(item.get("content", "")).strip()
            score = item.get("score", "")
            if not content:
                continue
            used = True
            parts.append(f"{i}. 标题: {title}\n   相关度: {score}\n   内容: {content[:600]}")

        if not used:
            return "", False
        parts.append("请优先依据以上知识库内容回答；如果知识库内容不足，再结合通用客服能力说明。")
        return "\n".join(parts), True
    except Exception as ex:
        logger.warning(f"构建知识库上下文失败: {ex}")
        return "", False


def _should_use_knowledge(message: str, intent=None) -> bool:
    """跳过纯寒暄，业务类问题才检索知识库，避免无关 RAG 干扰回复。"""
    msg = (message or "").strip().lower()
    if not msg:
        return False
    intent_value = getattr(intent, "value", intent)
    if intent_value in {"greeting", "feedback", "escalation", "human_handoff", "other"}:
        return False
    if intent_value in {
        "query", "request", "technical", "billing", "account", "complaint",
        "order_status", "logistics", "refund", "invoice", "payment_issue",
        "account_security", "technical_login", "technical_crash",
    }:
        return True
    greetings = {"你好", "您好", "嗨", "hi", "hello", "hey", "早上好", "晚上好"}
    if msg in greetings:
        return False
    business_keywords = [
        "退款", "订单", "物流", "配送", "发票", "扣款", "支付", "账单", "订阅",
        "登录", "报错", "错误", "崩溃", "会员", "积分", "账户", "密码", "地址",
        "refund", "order", "invoice", "payment", "error", "login",
    ]
    return len(msg) >= 4 or any(kw in msg for kw in business_keywords)


@app.get("/monitor")
async def monitor_summary():
    """实时监控摘要：Agent 成功率、工具统计、告警、优化建议。"""
    if _monitor is None:
        raise HTTPException(503, "服务未就绪")
    return _monitor.summary()


@app.get("/trace/tool/{request_id}", response_model=ToolTraceResponse)
async def get_tool_trace(request_id: str, visitor: str | None = Depends(_visitor)):
    """查看某次请求的工具调用明细。"""
    if _orchestrator is None:
        raise HTTPException(503, "服务未就绪")
    trace = _orchestrator.get_tool_trace(request_id, visitor)
    return ToolTraceResponse(
        request_id=request_id,
        found=trace is not None,
        trace=trace or {},
    )


@app.get("/trace/tools", response_model=RecentToolTracesResponse)
async def list_recent_tool_traces(limit: int = 20, visitor: str | None = Depends(_visitor)):
    """查看最近 N 次请求的工具调用明细。"""
    if _orchestrator is None:
        raise HTTPException(503, "服务未就绪")
    return RecentToolTracesResponse(items=_orchestrator.get_recent_tool_traces(limit=limit, user_id=visitor))


@app.get("/metrics")
async def prometheus_metrics():
    """Prometheus 指标入口。"""
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/search")
async def search(query: str, top_k: int = 5):
    """
    演示检索优化链路：查询改写 → 并行召回 → 重排 → Top-K。
    展示 MCP 工具调用的核心亮点。
    """
    if _tool_manager is None:
        raise HTTPException(503, "服务未就绪")
    if MEDICAL_MODE:
        query = redact_medical(query)
    result = await _tool_manager.search_with_rewrite("knowledge_search", query, top_k=top_k)
    return {"query": query, "results": result.data, "reranked": result.reranked}


class DocInput(BaseModel):
    """单篇文档输入。"""
    title:   str
    content: str


class BatchDocInput(BaseModel):
    """批量文档导入请求体。"""
    documents: List[DocInput]


class EvalIntentInput(BaseModel):
    """意图识别评测用例。"""
    message: str
    expected_intent: str
    context: Optional[Dict[str, Any]] = None


class EvalDialogInput(BaseModel):
    """对话质量评测用例。question 单轮，turns 多轮。"""
    question: Optional[str] = None
    turns: Optional[List[str]] = None
    user_id: Optional[str] = None
    conv_id: Optional[str] = None


class EvalRunInput(BaseModel):
    """评测请求。为空时使用内置默认用例。"""
    intent_cases: Optional[List[EvalIntentInput]] = None
    dialog_cases: Optional[List[EvalDialogInput]] = None


@app.post("/knowledge/add", tags=["知识库"])
async def add_knowledge(body: BatchDocInput):
    """
    批量导入文档到知识库。

    文档会自动切片（每片 500 字）并存入 ChromaDB，ChromaDB 内置 Embedding 模型自动向量化。

    示例请求体：
    ```json
    {
      "documents": [
        {"title": "退款政策", "content": "用户在购买后 7 天内可以申请无理由退款..."},
        {"title": "配送说明", "content": "标准配送 3-5 个工作日..."}
      ]
    }
    ```
    """
    tool = _tool_manager._tools.get("knowledge_search") if _tool_manager else None
    if tool is None:
        raise HTTPException(503, "知识库未初始化")
    kb = tool.handler.__self__
    count = await kb.add_documents_async([{"title": d.title, "content": d.content} for d in body.documents])
    _tool_manager.clear_cache()
    total = await kb.doc_count_async()
    return {"message": f"成功导入 {count} 个文档片段", "added_chunks": count, "total_chunks": total}


@app.post("/knowledge/upload", tags=["知识库"])
async def upload_knowledge(file: UploadFile = File(...)):
    """
    上传文件导入知识库。

    支持格式：
    - `.txt` / `.md`：整个文件作为一篇文档，文件名作为标题
    - `.json`：JSON 数组格式 `[{"title": "...", "content": "..."}, ...]`

    文件大小限制：10MB
    """
    tool = _tool_manager._tools.get("knowledge_search") if _tool_manager else None
    if tool is None:
        raise HTTPException(503, "知识库未初始化")
    kb = tool.handler.__self__

    content = await file.read()
    if len(content) > 10 * 1024 * 1024:
        raise HTTPException(413, "文件大小超过 10MB 限制")

    text = content.decode("utf-8", errors="ignore")
    filename = file.filename or "unknown"

    if filename.endswith(".json"):
        import json as _json
        try:
            docs = _json.loads(text)
            if not isinstance(docs, list):
                raise HTTPException(400, "JSON 文件应为数组格式: [{title, content}, ...]")
        except _json.JSONDecodeError as e:
            raise HTTPException(400, f"JSON 解析失败: {e}")
    else:
        # txt / md：整个文件作为一篇文档
        title = filename.rsplit(".", 1)[0] if "." in filename else filename
        docs = [{"title": title, "content": text}]

    count = await kb.add_documents_async(docs)
    _tool_manager.clear_cache()
    total = await kb.doc_count_async()
    return {
        "message": f"文件 {filename} 导入成功",
        "added_chunks": count,
        "total_chunks": total,
    }


@app.get("/knowledge/stats", tags=["知识库"])
async def knowledge_stats():
    """查看知识库统计信息（文档片段总数）。"""
    tool = _tool_manager._tools.get("knowledge_search") if _tool_manager else None
    if tool is None:
        raise HTTPException(503, "知识库未初始化")
    kb = tool.handler.__self__
    return {"total_chunks": await kb.doc_count_async()}


@app.post("/eval/run")
async def run_eval(body: Optional[EvalRunInput] = None):
    """运行内置评测用例，返回评测报告。"""
    if _evaluator is None:
        raise HTTPException(503, "服务未就绪")
    from evaluation.evaluator import DEFAULT_DIALOG_CASES, DEFAULT_INTENT_CASES, IntentTestCase

    if MEDICAL_MODE:
        suite = json.loads(MEDICAL_EVAL_SUITE.read_text(encoding="utf-8"))
        DEFAULT_INTENT_CASES = [
            IntentTestCase(message=case["message"], expected_intent=case["expected_intent"])
            for case in suite["intent_cases"]
        ]
        DEFAULT_DIALOG_CASES = suite["dialog_cases"]

    if body and body.intent_cases is not None:
        intent_cases = [
            IntentTestCase(
                message=c.message,
                expected_intent=c.expected_intent,
                context=c.context,
            )
            for c in body.intent_cases
        ]
    else:
        intent_cases = DEFAULT_INTENT_CASES

    if body and body.dialog_cases is not None:
        dialog_cases = [
            c.model_dump(exclude_none=True)
            for c in body.dialog_cases
        ]
    else:
        dialog_cases = DEFAULT_DIALOG_CASES

    if dialog_cases and not _evaluator.judge_available:
        raise HTTPException(503, "请配置服务端模型密钥后运行对话 Judge 评测。可先运行意图用例。")

    report = await _evaluator.run(
        intent_cases=intent_cases,
        dialog_cases=dialog_cases,
    )
    return {
        "pass_rate":       report.pass_rate,
        "total":           report.total,
        "passed":          report.passed,
        "judge_total":     report.judge_total,
        "judge_failures":  report.judge_failures,
        "avg_scores":      report.avg_scores,
        "regressions":     report.regressions,
        "recommendations": report.recommendations,
        "results": [
            {
                "test_id": r.test_id,
                "passed": r.passed,
                "scores": r.scores,
                "detail": r.detail,
                "metadata": r.metadata,
            }
            for r in report.results
        ],
    }


# ── 交互式 CLI ────────────────────────────────────────────────────────────────
async def _cli():
    print(f"{APP_TITLE} — 输入 quit 退出\n")

    from agents.agent_orchestrator import AgentOrchestrator, Request
    from memory.conversation_memory import MemoryManager, MsgRole

    cfg = _anthropic_cfg()
    skill_manager = _load_skills()
    orch = AgentOrchestrator(
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
        skill_manager=skill_manager,
        medical_mode=MEDICAL_MODE,
        generate_medical_replies=cfg["generate_medical_replies"],
    )
    if MEDICAL_MODE:
        history: List[Dict[str, str]] = []
        user_id, conv_id = "cli_user", str(uuid.uuid4())
        while True:
            try:
                message = input("你: ").strip()
            except (EOFError, KeyboardInterrupt):
                return
            if message.lower() in {"quit", "exit", "退出"}:
                return
            if not message:
                continue
            result = await orch.run(Request(message=message, user_id=user_id, conv_id=conv_id, history=history[-6:]))
            print(f"\nNeurol [{result.agent_type.value}]: {result.response}\n")
            for source in result.sources:
                print(f"• {source['title']} {source['url']}")
            history.extend([{"role": "user", "content": message}, {"role": "assistant", "content": result.response}])
            history = history[-6:]
    mem  = MemoryManager(
        redis_url=os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        chroma_host=os.getenv("CHROMA_HOST", "localhost"),
        chroma_port=int(os.getenv("CHROMA_PORT", "8000")),
        chroma_path=os.getenv("CHROMA_PERSIST_DIRECTORY", "/tmp/chroma"),
        api_key=cfg["api_key"],
        base_url=cfg.get("base_url"),
        model=cfg["model"],
    )

    user_id, conv_id = "cli_user", str(uuid.uuid4())

    while True:
        try:
            msg = input("你: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见 ʕ•ᴥ•ʔ")
            break
        if not msg or msg.lower() in ("quit", "exit", "退出"):
            print("再见 ʕ•ᴥ•ʔ")
            break

        ctx = await mem.get_context(user_id, conv_id, query=msg)
        history = [
            {"role": m.role.value, "content": m.content}
            for m in ctx.recent_messages[-5:]
        ] if ctx.recent_messages else None
        req = Request(message=msg, user_id=user_id, conv_id=conv_id, context=ctx.to_prompt_text(), history=history)
        result = await orch.run(req)

        await mem.add_message(user_id, conv_id, MsgRole.USER, msg)
        await mem.add_message(user_id, conv_id, MsgRole.ASSISTANT, result.response)

        print(f"\n{APP_TITLE} [{result.agent_type.value}]: {result.response}\n")

    await mem.close()


if __name__ == "__main__":
    if "--cli" in sys.argv:
        asyncio.run(_cli())
    else:
        uvicorn.run(
            "api.main:app",
            host=os.getenv("API_HOST", "0.0.0.0"),
            port=int(os.getenv("API_PORT", "8000")),
            reload=os.getenv("APP_ENV") == "development",
        )

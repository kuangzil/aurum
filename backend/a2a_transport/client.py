import asyncio
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, ClientConfig, create_client
from a2a.types import Message, Part, Role, SendMessageRequest
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value

from backend.validation_agent.schemas import ValidationRequest
from backend.trace import Reporter, TraceEvent, no_report
from backend.validation_agent.schemas import ValidationResult


class ValidationClient:
    def __init__(self, url: str, timeout: float):
        self.url = url.rstrip("/")
        self.timeout = timeout

    async def validate(self, request_data: ValidationRequest, report: Reporter = no_report) -> ValidationResult:
        message_id = uuid4().hex

        async def emit(agent, stage, detail):
            await report(TraceEvent(agent=agent, stage=stage, detail=detail, message_id=message_id))

        async with asyncio.timeout(self.timeout):
            async with httpx.AsyncClient(timeout=self.timeout) as http:
                await emit("a2a", "discovering", "GET /.well-known/agent-card.json")
                card = await A2ACardResolver(httpx_client=http, base_url=self.url).get_agent_card()
                await emit("a2a", "discovered", "Validation Agent Card resolved; A2A 1.0 JSONRPC")
                config = ClientConfig(streaming=False, httpx_client=http, supported_protocol_bindings=["JSONRPC"])
                async with await create_client(card, client_config=config) as client:
                    request = SendMessageRequest(message=Message(
                        message_id=message_id, role=Role.ROLE_USER,
                        parts=[Part(data=ParseDict(request_data.model_dump(), Value()))],
                    ))
                    await emit("a2a", "sent", "SendMessage: archived result and hypothesis references")
                    await emit("validation", "waiting", "Awaiting independent hypothesis and evidence review")
                    results = []
                    async for chunk in client.send_message(request):
                        part, = [p for p in chunk.message.parts if p.HasField("data")]
                        results.append(ValidationResult.model_validate(MessageToDict(part.data)))
                    result, = results
                    await emit("a2a", "received", f"ValidationResult received: {result.suggested_verdict}")
                    return result

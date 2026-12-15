"""Dependency-free Physics JSON-RPC/MCP transport and tool registry."""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from ._mcp_schema import schema_for
from ._mcp_transport import serve_stdio

PROTOCOL_VERSION = "2024-11-05"
STRUCTURED_PROTOCOLS = ("2025-11-25", "2025-06-18")
SUPPORTED_PROTOCOLS = (*STRUCTURED_PROTOCOLS, "2025-03-26", PROTOCOL_VERSION)


class MCPError(Exception):
    """A JSON-RPC error with a stable numeric code."""

    code = -32603

    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(str(message))
        self.message = str(message)
        if code is not None:
            self.code = code


class InvalidParams(MCPError):
    code = -32602


class MethodNotFound(MCPError):
    code = -32601


class ToolNotFound(MethodNotFound):
    def __init__(self, name: Any) -> None:
        super().__init__(f"Unknown tool '{name}'")


def tool_result(
    payload: Any, *, is_error: bool = False, structured: bool = False
) -> dict[str, Any]:
    body = {
        "content": [
            {
                "type": "text",
                "text": json.dumps(
                    payload, indent=None if is_error else 2, default=str, allow_nan=False
                ),
            }
        ],
        "isError": is_error,
    }
    if structured and not is_error:
        body["structuredContent"] = payload if isinstance(payload, dict) else {"items": payload}
    return body


class ToolSpec:
    __slots__ = ("name", "description", "input_schema", "output_schema", "handler", "annotations")

    def __init__(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        output_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.handler = handler
        doc = (getattr(handler, "__doc__", "") or "").strip()
        self.description = description or (doc.splitlines()[0].strip() if doc else name)
        self.input_schema = dict(input_schema) if input_schema else schema_for(handler)
        self.output_schema = dict(output_schema) if output_schema else None
        self.annotations = dict(annotations) if annotations else None

    def as_dict(self, protocol: str = PROTOCOL_VERSION) -> dict[str, Any]:
        entry: dict[str, Any] = {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.annotations and protocol != PROTOCOL_VERSION:
            entry["annotations"] = dict(self.annotations)
        if self.output_schema and protocol in STRUCTURED_PROTOCOLS:
            entry["outputSchema"] = self.output_schema
        return entry

    def prepare_arguments(self, arguments: Mapping[str, Any]) -> dict[str, Any]:
        values = dict(arguments)
        if self.input_schema.get("additionalProperties") is False:
            allowed = self.input_schema.get("properties") or {}
            unexpected = sorted(set(values) - set(allowed))
            if unexpected:
                raise InvalidParams(
                    f"Unsupported arguments for '{self.name}': {unexpected}. "
                    f"Supported arguments: {sorted(allowed)}."
                )
            missing = [key for key in self.input_schema.get("required", ()) if key not in values]
            if missing:
                raise InvalidParams(f"Missing required arguments for '{self.name}': {missing}.")
        return values


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def tool(
        self,
        handler: Callable[..., Any] | None = None,
        *,
        name: str | None = None,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        output_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> Any:
        def register(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.add(
                name or fn.__name__,
                fn,
                description=description,
                input_schema=input_schema,
                output_schema=output_schema,
                annotations=annotations,
            )
            return fn

        return register if handler is None else register(handler)

    def add(
        self,
        name: str,
        handler: Callable[..., Any],
        *,
        description: str | None = None,
        input_schema: Mapping[str, Any] | None = None,
        output_schema: Mapping[str, Any] | None = None,
        annotations: Mapping[str, Any] | None = None,
    ) -> ToolSpec:
        if name in self._tools:
            raise ValueError(f"Duplicate MCP tool: {name}")
        spec = ToolSpec(
            name,
            handler,
            description=description,
            input_schema=input_schema,
            output_schema=output_schema,
            annotations=annotations,
        )
        self._tools[name] = spec
        return spec

    def names(self) -> list[str]:
        return list(self._tools)

    def list_tools(self, protocol: str = PROTOCOL_VERSION) -> list[dict[str, Any]]:
        return [spec.as_dict(protocol) for spec in self._tools.values()]

    def call_tool(
        self, name: Any, arguments: Any, protocol: str = PROTOCOL_VERSION
    ) -> dict[str, Any]:
        spec = self._tools.get(name) if isinstance(name, str) else None
        if spec is None:
            raise ToolNotFound(name)
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, Mapping):
            raise InvalidParams("tools/call arguments must be an object")
        values = spec.prepare_arguments(arguments)
        try:
            return tool_result(
                spec.handler(**values),
                structured=spec.output_schema is not None and protocol in STRUCTURED_PROTOCOLS,
            )
        except MCPError as exc:
            return tool_result({"error": exc.message, "code": exc.code}, is_error=True)
        except Exception as exc:
            code = getattr(exc, "code", None)
            if code is None:
                if isinstance(exc, KeyError) and name == "reference_example":
                    code = "unknown_reference"
                elif isinstance(exc, (ValueError, TypeError)):
                    code = "invalid_arguments"
                else:
                    code = "tool_execution_failed"
            return tool_result({"error": str(exc), "code": code}, is_error=True)


class Server:
    def __init__(
        self,
        name: str,
        *,
        version: str = "1.0.0",
        instructions: str | None = None,
        protocol_version: str = PROTOCOL_VERSION,
        capabilities: Mapping[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.version = version
        self.instructions = instructions
        self.default_protocol = protocol_version
        self.protocol_version = protocol_version
        self.capabilities = dict(capabilities) if capabilities else {"tools": {}}
        self.registry = ToolRegistry()

    def tool(self, handler: Callable[..., Any] | None = None, **options: Any) -> Any:
        return self.registry.tool(handler, **options)

    def add_tool(self, name: str, handler: Callable[..., Any], **options: Any) -> ToolSpec:
        return self.registry.add(name, handler, **options)

    def tool_names(self) -> list[str]:
        return self.registry.names()

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        if not isinstance(message, Mapping):
            raise InvalidParams("JSON-RPC message must be an object")
        method = message.get("method")
        request_id = message.get("id")
        if method is None or request_id is None:
            return None
        try:
            result = self.dispatch(str(method), message.get("params") or {})
        except MCPError as exc:
            return {
                "jsonrpc": "2.0",
                "id": request_id,
                "error": {"code": exc.code, "message": exc.message},
            }
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def dispatch(self, method: str, params: Any) -> Any:
        if method == "initialize":
            requested = params.get("protocolVersion") if isinstance(params, Mapping) else None
            if not requested:
                self.protocol_version = self.default_protocol
            else:
                self.protocol_version = (
                    requested if requested in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
                )
            result: dict[str, Any] = {
                "protocolVersion": self.protocol_version,
                "capabilities": self.capabilities,
                "serverInfo": {"name": self.name, "version": self.version},
            }
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.registry.list_tools(self.protocol_version)}
        if method == "tools/call":
            if not isinstance(params, Mapping):
                raise InvalidParams("tools/call params must be an object")
            return self.registry.call_tool(
                params.get("name"), params.get("arguments"), self.protocol_version
            )
        raise MethodNotFound(f"Method not found: {method}")

    def run(self, transport: str = "stdio") -> int:
        if transport != "stdio":
            raise ValueError(f"Unsupported transport {transport!r}; this server speaks stdio.")
        return serve_stdio(self)

    def run_stdio(self, stdin: Any = None, stdout: Any = None) -> int:
        return serve_stdio(self, stdin, stdout)

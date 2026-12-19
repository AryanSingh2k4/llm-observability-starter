"""Only emit allowlisted fields. Never serialize user input, output or exceptions."""
import json
import re
from contextvars import ContextVar
from time import perf_counter
from opentelemetry import trace
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import View, ExplicitBucketHistogramAggregation
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter

current = ContextVar("request_stats", default=None)
propagation = TraceContextTextMapPropagator()
tracer = trace.get_tracer("support")
counters, hist = {}, {}
tools = {"/mcp/tools/" + t for t in ("lookup_policy", "lookup_pricing", "create_ticket")}
routes = {"/agent", "/ask", "/rag"}
faults = ("silent", "poor", "loop", "slow", "expensive", "error")


def setup(endpoint, service="ops-assistant"):
    global logger, inspections, mcp_status, mcp_catalog, mcp_enabled, mcp_calls
    if counters:
        return
    resource = Resource({"service.name": service})
    reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(endpoint=endpoint, insecure=True), export_interval_millis=5000)
    buckets = ExplicitBucketHistogramAggregation(
        boundaries=[1, 5, 10, 50, 100, 125, 150, 200, 300, 375, 500, 750, 1000, 1500, 2000, 2500, 3000, 5000, 10000, 20000, 30000, 60000, 120000])
    provider = MeterProvider(resource=resource, metric_readers=[reader],
                             views=[View(instrument_name="ai_*_ms", aggregation=buckets)])
    meter = provider.get_meter("support")
    mcp_status = meter.create_gauge("relay_mcp_status")
    mcp_catalog = meter.create_gauge("relay_mcp_catalog")
    mcp_enabled = meter.create_gauge("relay_mcp_enabled")
    mcp_calls = meter.create_counter("relay_mcp_calls")
    inspections = meter.create_counter("relay_inspections")
    logs = LoggerProvider(resource=resource)
    logs.add_log_record_processor(BatchLogRecordProcessor(
        OTLPLogExporter(endpoint=endpoint, insecure=True), schedule_delay_millis=1000))
    logger = logs.get_logger("support")
    for key in ("embedding_tokens", "tool_errors", "requests", "input_tokens", "output_tokens", "usd", "inr", "tools", *faults):
        counters[key] = meter.create_counter("ai_" + key)
    for key in ("latency", "ttft", "retrieval"):
        hist[key] = meter.create_histogram("ai_" + key + "_ms")
    for route in routes:
        for version in ("v1", "v2"):
            for name, counter in counters.items():
                if service == "ops-assistant" and name in ("usd", "inr"):
                    continue
                counter.add(0, {"route": route, "prompt_version": version})


def finish(span, route, stats, code, duration):
    labels = {"route": route, "prompt_version": stats.get("version", "v1")}
    cost = stats.get("usd", 0)
    stats.update(requests=1, latency=duration, slow=int(duration >= 1500),
                 expensive=int(cost >= 0.00005), error=int(code >= 400),
                 loop=stats.get("retry_loop", int(stats.get("tools", 0) >= 3)), inr=cost * 85)
    if code != 200:
        stats["silent"] = 0
    if "tool_path" in stats:
        stats["tools"] = len(stats["tool_path"])
        stats["tool_errors"] = sum(step["status"]=="failed" for step in stats["tool_path"])
    flags = [key for key in faults if stats.get(key)]
    if code >= 400:
        span.set_status(trace.StatusCode.ERROR)
    for key, counter in counters.items():
        if key in ("usd", "inr") and stats.get("unpriced"):
            continue
        counter.add(stats.get(key, 0), labels)
    for key, histogram in hist.items():
        if key in stats:
            histogram.record(stats[key], labels)
    event = dict(labels, status=code, ms=round(duration, 1), usd=cost,
                 calls=stats.get("tools", 0), outcome=",".join(flags) or "ok")
    if stats.get("unpriced"):
        del event["usd"]
    if "tool_path" in stats:
        from .agent_tools import label
        steps = stats["tool_path"]
        event["summary"] = " → ".join(
            f"{label(step['tool'])} ({step['ms']} ms, {'done' if step['status']=='ok' else 'failed'})"
            for step in steps) or "No tools used"
        if stats.get("change_status"):
            event["summary"] += " → GitHub: "+stats["change_status"]
        event["calls"] = len(steps)
        event["tool_path"] = " → ".join(
            f"{step['server']}.{step['tool']} ({step['ms']} ms, {step['status']})"
            for step in steps) or "No tools"
    span.set_attributes(event)
    span.set_attribute("http.response.status_code", code)
    span.set_attribute("ai.keep", "yes" if flags or stats.get("retain") else "no")
    event["trace_id"] = format(span.get_span_context().trace_id, "032x")
    logger.emit(body=json.dumps(event), attributes={"event.name": "ai.request"})


async def monitor(request, call_next):
    route = request.url.path
    if route not in routes | tools:
        return await call_next(request)
    context = propagation.extract(request.headers)
    parent = trace.get_current_span(context).get_span_context()
    # Drop untrusted tracestate and baggage. Preserve the W3C parent identifiers.
    if parent.is_valid:
        context = trace.set_span_in_context(trace.NonRecordingSpan(
            trace.SpanContext(parent.trace_id, parent.span_id, True, trace.TraceFlags(1))))
    start = perf_counter()
    stats = {}
    token = current.set(stats)
    code = 500
    with tracer.start_as_current_span("POST " + route, context=context, kind=trace.SpanKind.SERVER,
                                      record_exception=False, set_status_on_exception=False) as span:
        span.set_attribute("http.route", route)
        try:
            response = await call_next(request)
            code = response.status_code
            return response
        finally:
            current.reset(token)
            if route in routes and counters:
                finish(span, route, stats, code, (perf_counter() - start) * 1000)
            elif code >= 400:
                span.set_status(trace.StatusCode.ERROR)


def stage(name, kind=trace.SpanKind.INTERNAL):
    return tracer.start_as_current_span(name, kind=kind, record_exception=False,
                                        set_status_on_exception=False)

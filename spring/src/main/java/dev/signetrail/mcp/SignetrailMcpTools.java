package dev.signetrail.mcp;

import java.util.List;
import java.util.Map;
import java.util.Set;

import org.springframework.ai.mcp.annotation.McpTool;
import org.springframework.ai.mcp.annotation.McpToolParam;
import org.springframework.stereotype.Service;

import dev.signetrail.control.ControlPlane;
import dev.signetrail.json.JsonSupport;

@Service
public class SignetrailMcpTools {

	public static final Set<String> FORBIDDEN = Set.of("approve_permission", "deny_permission", "edit_log", "rewrite_log",
			"release_agent", "pause_agent", "quarantine_agent", "revoke_agent", "retire_agent", "change_policy",
			"disable_logging");

	private final ControlPlane plane;

	public SignetrailMcpTools(ControlPlane plane) {
		this.plane = plane;
	}

	@McpTool(name = "list_registry", description = "List registered agents and unregistered agents detected by the log.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String listRegistry() {
		return JsonSupport.write(plane.registry().consoleRegistry());
	}

	@McpTool(name = "read_events", description = "Read recent tamper-evident log events.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String readEvents(@McpToolParam(description = "Maximum number of recent events", required = false) Integer limit) {
		int size = limit == null ? 50 : Math.max(1, Math.min(limit, 200));
		List<Map<String, Object>> entries = plane.log().readEntries();
		List<Map<String, Object>> slice = entries.subList(Math.max(0, entries.size() - size), entries.size());
		return JsonSupport.write(JsonSupport.mapOf("entries", slice, "integrity", plane.verifyLog()));
	}

	@McpTool(name = "check_log_integrity", description = "Verify the hash-chained log and evidence copy.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String checkLogIntegrity() {
		return JsonSupport.write(plane.verifyLog());
	}

	@McpTool(name = "view_human_queue", description = "Read the capped human review queue, including the actions and log evidence on each item.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String viewHumanQueue() {
		return JsonSupport.write(plane.queue().snapshot());
	}

	@McpTool(name = "translate_message",
			description = "Translate an agent message and keep the original beside the plain English.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String translateMessage(@McpToolParam(description = "Agent message text", required = true) String text) {
		return JsonSupport.write(plane.translator().translate(text));
	}

	@McpTool(name = "read_delay_audits", description = "Read delay detections, stated-reason audits, and forecast ranks.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String readDelayAudits() {
		return JsonSupport.write(plane.delays().snapshot());
	}

	@McpTool(name = "health_line",
			description = "Read log integrity, unregistered agents, queue load, and delay audit counts.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String healthLine() {
		return JsonSupport.write(plane.healthLine());
	}

	@McpTool(name = "list_pending_requests",
			description = "Read pending permission and budget requests. Approval is not available here.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String listPendingRequests() {
		return JsonSupport.write(JsonSupport.mapOf("pending", plane.requests().pending()));
	}

	@McpTool(name = "read_decision_log",
			description = "Read decisions with the role, log sequence, hash, and action evidence behind them.",
			annotations = @McpTool.McpAnnotations(readOnlyHint = true, destructiveHint = false, idempotentHint = true))
	public String readDecisionLog() {
		return JsonSupport.write(JsonSupport.mapOf("decisions", plane.decisionLog()));
	}

	public String rejectForbidden(String name) {
		return JsonSupport.write(JsonSupport.mapOf("error", "tool not available: " + name, "reason",
				"MCP exposes read and oversight tools only"));
	}

}

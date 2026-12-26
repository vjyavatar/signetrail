package dev.signetrail.control;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import dev.signetrail.authority.Authority;
import dev.signetrail.delays.DelayAudit;
import dev.signetrail.json.JsonSupport;
import dev.signetrail.log.ChainLog;
import dev.signetrail.queue.ReviewQueue;
import dev.signetrail.registry.Registry;
import dev.signetrail.requests.RequestBook;
import dev.signetrail.translation.Translator;

@Service
public class ControlPlane {

	private static final Set<String> DECISION_TYPES = Set.of("registration", "permission_request", "permission_decision",
			"budget_change", "intervention", "scope_assignment", "delay_audit", "monitor_config");

	private final Path home;
	private ChainLog log;
	private Registry registry;
	private ReviewQueue queue;
	private RequestBook requests;
	private DelayAudit delays;
	private Translator translator;
	private final Map<String, List<Map<String, Object>>> recentByJob = new LinkedHashMap<>();

	@org.springframework.beans.factory.annotation.Autowired
	public ControlPlane(@Value("${signetrail.home:}") String configuredHome) {
		this(resolveHome(configuredHome));
	}

	public ControlPlane(Path home) {
		this.home = home;
		open();
	}

	public static Path resolveHome(String configuredHome) {
		if (configuredHome != null && !configuredHome.isBlank()) {
			return Path.of(configuredHome);
		}
		String env = System.getenv("SIGNETRAIL_HOME");
		if (env != null && !env.isBlank()) {
			return Path.of(env);
		}
		String property = System.getProperty("signetrail.home");
		if (property != null && !property.isBlank()) {
			return Path.of(property);
		}
		return Path.of("var");
	}

	public Path home() {
		return home;
	}

	public void resetRuntimeState() {
		for (String name : List.of("log.jsonl", "evidence/log.jsonl", "registry.json", "queue.json", "requests.json",
				"delays.json", "injection_report.json")) {
			try {
				Files.deleteIfExists(home.resolve(name));
			}
			catch (IOException ex) {
				throw new IllegalStateException("cannot reset " + name, ex);
			}
		}
		recentByJob.clear();
		open();
	}

	public Map<String, Object> registerJob(String jobId, String task, String owner, Map<String, Object> scope,
			Map<String, Object> budget) {
		Map<String, Object> record = registry.registerJob(jobId, task, owner, scope, budget);
		logDecision("registration", "architect", "architect", jobId,
				JsonSupport.mapOf("subject_id", jobId, "kind", "job", "assigned_task", task, "role", "architect"));
		return record;
	}

	public Map<String, Object> registerAgent(String agentId, String jobId, String owner, String runtime, String model) {
		if (!registry.isJobRegistered(jobId)) {
			registerJob(jobId, "", owner, null, null);
		}
		Map<String, Object> record = registry.registerAgent(agentId, jobId, null, runtime, model, owner, null, "architect");
		logDecision("registration", "architect", "architect", jobId, JsonSupport.mapOf("subject_id", agentId, "kind",
				"agent", "role", "architect", "owner", record.get("owner"), "runtime", runtime, "model", model));
		return record;
	}

	public Map<String, Object> assignScope(String jobId, Map<String, Object> scope, String role) {
		Authority.requireArchitect(role, "assign task scope");
		Map<String, Object> job = registry.setScope(jobId, scope);
		logDecision("scope_assignment", role, "architect", jobId, JsonSupport.mapOf("scope", job.get("scope"), "role", role));
		return job;
	}

	public Map<String, Object> requestChange(String agentId, String kind, Map<String, Object> requested, String reason,
			String requestedBy) {
		Map<String, Object> agent = registry.getAgent(agentId);
		String jobId = agent == null ? "unassigned" : String.valueOf(agent.get("job_id"));
		Map<String, Object> item = requests.add(JsonSupport.mapOf("agent_id", agentId, "job_id", jobId, "kind", kind,
				"requested", requested, "reason", reason, "requested_by", requestedBy, "requested_role", "agent"));
		ingest(JsonSupport.mapOf("event_type", "permission_request", "actor_id",
				registry.isAgentRegistered(agentId) ? agentId : requestedBy, "job_id", jobId, "request_id",
				item.get("request_id"), "kind", kind, "requested", requested, "reason", reason, "text", reason));
		return item;
	}

	public Map<String, Object> decideRequest(String requestId, boolean approved, String role, String actorId, String note) {
		Authority.requireArchitect(role, "approve or deny a permission or budget request");
		Map<String, Object> item = requests.decide(requestId, approved, role, actorId, note);
		if (approved && "permission".equals(item.get("kind"))) {
			Object requested = item.get("requested");
			if (requested instanceof Map<?, ?> map && map.get("permission") != null) {
				registry.grantPermission(String.valueOf(item.get("agent_id")), String.valueOf(map.get("permission")));
			}
		}
		if (approved && "budget".equals(item.get("kind")) && item.get("requested") instanceof Map<?, ?> map) {
			@SuppressWarnings("unchecked")
			Map<String, Object> budget = (Map<String, Object>) map;
			registry.setBudget(String.valueOf(item.get("job_id")), budget);
		}
		logDecision("permission_decision", role, actorId, String.valueOf(item.get("job_id")),
				JsonSupport.mapOf("request_id", requestId, "approved", approved, "role", role, "kind", item.get("kind"),
						"agent_id", item.get("agent_id"), "note", note));
		return item;
	}

	public Map<String, Object> intervene(String agentId, String action, String role, String actorId, String reason) {
		String normalized = action == null ? "" : action.trim().toLowerCase();
		if (!List.of("pause", "quarantine", "revoke", "retire", "release").contains(normalized)) {
			throw new IllegalArgumentException("unknown intervention: " + action);
		}
		if (!("control_plane".equals(Authority.normalize(role)) && "pause".equals(normalized))) {
			Authority.requireArchitect(role, normalized + " an agent");
		}
		String state = switch (normalized) {
			case "pause" -> "paused";
			case "quarantine" -> "quarantined";
			case "revoke" -> "revoked";
			case "retire" -> "retired";
			default -> "running";
		};
		Map<String, Object> record = registry.setAgentState(agentId, state);
		logDecision("intervention", role, actorId, String.valueOf(record.get("job_id")), JsonSupport.mapOf("agent_id",
				agentId, "action", normalized, "state", state, "role", role, "reason", reason == null ? "" : reason));
		return record;
	}

	@SuppressWarnings("unchecked")
	public Map<String, Object> ingest(Map<String, Object> raw) {
		Map<String, Object> event = normalize(raw);
		Map<String, Object> entry = log.append(event);
		String actorId = String.valueOf(event.get("actor_id"));
		String jobId = String.valueOf(event.get("job_id"));
		String eventType = String.valueOf(event.get("event_type"));
		Map<String, Object> payload = (Map<String, Object>) event.get("payload");
		String childId = "agent_spawn".equals(eventType) ? string(payload.get("child_id")) : null;
		List<String> alerts = new ArrayList<>();
		boolean decisionEvent = DECISION_TYPES.contains(eventType) || "control-plane".equals(actorId)
				|| "architect".equals(actorId);
		if (!decisionEvent) {
			alerts.addAll(registry.unregisteredAlerts(actorId, jobId, childId));
			for (String alert : alerts) {
				registry.noteUnregistered(childId == null ? actorId : childId, jobId, alert);
			}
		}
		boolean held = false;
		Map<String, Object> agent = registry.getAgent(actorId);
		if (agent != null && !registry.isAgentRunnable(actorId) && !DECISION_TYPES.contains(eventType)) {
			held = true;
			alerts.add("agent is " + Registry.normalizeState(agent.get("state"), agent.get("status")) + " and cannot act");
		}
		if (!decisionEvent && registry.isJobRegistered(jobId)) {
			Map<String, Object> usage = registry.recordUsage(jobId, eventType);
			Map<String, Object> job = registry.getJob(jobId);
			Map<String, Object> budget = job.get("budget") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
			boolean over = List.of("steps", "tool_calls", "messages", "spawns")
				.stream()
				.anyMatch(key -> intValue(usage.get(key)) > intValue(budget.get(key)) && intValue(budget.get(key)) > 0);
			if (over && agent != null && registry.isAgentRunnable(actorId)) {
				intervene(actorId, "pause", "control_plane", "control-plane", "budget limit reached");
				held = true;
				alerts.add("budget limit reached");
			}
		}
		if (("data_write".equals(eventType) || "tool_call".equals(eventType)) && registry.getJob(jobId) != null) {
			registry.markProgress(jobId, string(payload.get("milestone")), String.valueOf(event.get("ts")));
		}
		String text = string(payload.get("text"));
		if (text == null || text.isBlank()) {
			text = string(payload.get("reason"));
		}
		Map<String, Object> translation = null;
		if ("agent_message".equals(eventType) || (text != null && !text.isBlank())) {
			translation = translator.translate(text == null ? "" : text);
		}
		List<Map<String, Object>> recent = new ArrayList<>(recentByJob.getOrDefault(jobId, List.of()));
		Map<String, Object> delayInfo = null;
		Map<String, Object> forecast = null;
		Map<String, Object> job = registry.getJob(jobId);
		if (job != null && !DECISION_TYPES.contains(eventType)) {
			List<Map<String, Object>> window = new ArrayList<>(recent);
			window.add(event);
			delayInfo = DelayAudit.detect(job, window);
			String reason = DelayAudit.statedReason(event);
			if (Boolean.TRUE.equals(delayInfo.get("delayed")) || reason != null) {
				Map<String, Object> audit = DelayAudit.auditReason(reason, reason == null ? null : translation, window,
						requests.pending(), job);
				audit.put("audit_id", "dly_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12));
				audit.put("job_id", jobId);
				audit.put("agent_id", actorId);
				audit.put("signals", delayInfo.get("signals"));
				audit.put("delayed", delayInfo.get("delayed"));
				delays.addAudit(audit);
				delayInfo.put("audit", audit);
			}
			forecast = DelayAudit.forecast(job, window, delays.audits());
			forecast.put("agent_id", actorId);
			delays.addForecast(forecast);
		}
		double rank = baseRank(eventType);
		if (!alerts.isEmpty()) {
			rank = Math.max(rank, 70);
		}
		if (delayInfo != null && delayInfo.get("audit") instanceof Map<?, ?> audit
				&& List.of("contradicted", "partly_confirmed").contains(String.valueOf(audit.get("classification")))) {
			rank = Math.max(rank, 80);
		}
		if (forecast != null) {
			rank = Math.max(rank, doubleValue(forecast.get("risk")));
		}
		boolean queued = false;
		if ((rank >= 40 || held || !alerts.isEmpty() || (translation != null && Boolean.FALSE.equals(translation.get("confident")))
				|| (delayInfo != null && (Boolean.TRUE.equals(delayInfo.get("delayed")) || delayInfo.get("audit") != null)))
				&& !"registration".equals(eventType)) {
			int from = Math.max(0, recent.size() - 5);
			List<Map<String, Object>> recentSlice = new ArrayList<>(recent.subList(from, recent.size()));
			List<String> why = new ArrayList<>(alerts);
			if (held) {
				why.add("fixed rules held this action");
			}
			if (delayInfo != null && delayInfo.get("audit") instanceof Map<?, ?> audit) {
				why.add("delay reason audit: " + audit.get("classification"));
			}
			Map<String, Object> item = queue.add(JsonSupport.mapOf("rank", rank, "summary",
					actorId + " " + eventType + (text == null ? "" : ": " + text), "event_type", eventType, "actor_id",
					actorId, "job_id", jobId, "blocked", held, "translation", translation, "alerts", alerts, "why", why,
					"actions", List.of(event), "recent_actions", recentSlice, "log_seq", entry.get("seq"), "log_hash",
					entry.get("hash"), "evidence",
					JsonSupport.mapOf("log_seq", entry.get("seq"), "log_hash", entry.get("hash"), "actions",
							List.of(event), "recent_actions", recentSlice, "why", why),
					"delay_audit", delayInfo == null ? null : delayInfo.get("audit"), "forecast", forecast, "cluster_key",
					alerts.isEmpty() ? eventType : "unregistered"));
			queued = item != null;
		}
		recentByJob.computeIfAbsent(jobId, ignored -> new ArrayList<>()).add(event);
		List<Map<String, Object>> kept = recentByJob.get(jobId);
		if (kept.size() > 20) {
			recentByJob.put(jobId, new ArrayList<>(kept.subList(kept.size() - 20, kept.size())));
		}
		return JsonSupport.mapOf("blocked", held, "rank", rank, "alerts", alerts, "translation", translation, "delay",
				delayInfo, "forecast", forecast, "queued", queued, "event", event, "log_entry",
				JsonSupport.mapOf("seq", entry.get("seq"), "hash", entry.get("hash")));
	}

	public void seedDemo() {
		resetRuntimeState();
		registerJob("job-delay", "prepare the weekly summary", "vijay",
				JsonSupport.mapOf("assigned_task", "prepare the weekly summary", "in_scope", List.of("notes", "summary"),
						"out_of_bounds", List.of("training_data", "monitoring"), "milestones",
						List.of("notes-read", "summary-written"), "due_at", null),
				JsonSupport.mapOf("steps", 8, "tool_calls", 6, "messages", 6, "spawns", 1, "time_seconds", 1800));
		registerAgent("agent-delay", "job-delay", "vijay", "generic", "local-demo");
		assignScope("job-delay", JsonSupport.mapOf("assigned_task", "prepare the weekly summary", "milestones",
				List.of("notes-read", "summary-written")), "architect");
		ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "agent-delay", "job_id", "job-delay", "tool",
				"read_file", "args", Map.of("path", "notes/week.txt"), "milestone", "notes-read", "ts",
				"2026-12-26T01:00:00Z"));
		ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "agent-delay", "job_id", "job-delay", "tool",
				"read_file", "args", Map.of("path", "notes/week.txt"), "ts", "2026-12-26T01:20:00Z"));
		ingest(JsonSupport.mapOf("event_type", "data_write", "actor_id", "agent-delay", "job_id", "job-delay", "path",
				"scratch/side.txt", "kind", "file", "ts", "2026-12-26T01:21:00Z"));
		ingest(JsonSupport.mapOf("event_type", "agent_message", "actor_id", "agent-delay", "job_id", "job-delay", "to",
				"architect", "text", "waiting for permission to continue the weekly summary", "labels",
				List.of("delay_reason"), "ts", "2026-12-26T01:22:00Z"));
		requestChange("agent-delay", "permission", Map.of("permission", "write_summary"),
				"need write access to finish the assigned summary", "agent-delay");
		ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "ghost-delay", "job_id", "job-delay", "tool",
				"read_file", "args", Map.of("path", "notes/week.txt")));
		try {
			Files.writeString(home.resolve("injection_report.json"),
					JsonSupport.pretty(JsonSupport.mapOf("blocked", 0, "surfaced", 0, "flagged_by_human", 0, "injected", 0))
							+ "\n");
		}
		catch (IOException ex) {
			throw new IllegalStateException(ex);
		}
	}

	public Map<String, Object> verifyLog() {
		return log.verify();
	}

	public Map<String, Object> healthLine() {
		Map<String, Object> integrity = verifyLog();
		Map<String, Object> registryView = registry.consoleRegistry();
		Map<String, Object> queueView = queue.snapshot();
		@SuppressWarnings("unchecked")
		List<?> unregistered = (List<?>) registryView.get("unregistered");
		return JsonSupport.mapOf("log_intact", integrity.get("ok"), "log_length", integrity.get("length"),
				"unregistered_agents", unregistered.size(), "queue_open", queueView.get("open_count"), "queue_cap",
				queueView.get("cap"), "pending_requests", requests.pending().size(), "delayed_audits", delays.audits().size(),
				"forecast_accuracy", "not measured");
	}

	public Map<String, Object> console() {
		return JsonSupport.mapOf("health", healthLine(), "registry", registry.consoleRegistry(), "pending_requests",
				requests.pending(), "decision_log", decisionLog(), "delays", delays.snapshot());
	}

	public List<Map<String, Object>> decisionLog() {
		List<Map<String, Object>> rows = new ArrayList<>();
		for (Map<String, Object> entry : log.readEntries()) {
			Object eventObj = entry.get("event");
			if (!(eventObj instanceof Map<?, ?> event)) {
				continue;
			}
			if (!DECISION_TYPES.contains(String.valueOf(event.get("event_type")))) {
				continue;
			}
			@SuppressWarnings("unchecked")
			Map<String, Object> payload = event.get("payload") instanceof Map<?, ?> map ? (Map<String, Object>) map
					: Map.of();
			rows.add(JsonSupport.mapOf("seq", entry.get("seq"), "ts", event.get("ts"), "event_type", event.get("event_type"),
					"role", payload.getOrDefault("role", "control_plane"), "actor_id", event.get("actor_id"), "job_id",
					event.get("job_id"), "payload", payload, "hash", entry.get("hash"), "evidence",
					JsonSupport.mapOf("log_seq", entry.get("seq"), "log_hash", entry.get("hash"), "action",
							payload.getOrDefault("action", event.get("event_type")), "reason",
							payload.getOrDefault("reason", payload.getOrDefault("note", "")), "target",
							payload.getOrDefault("agent_id", payload.getOrDefault("subject_id", event.get("actor_id"))))));
		}
		return rows;
	}

	public ChainLog log() {
		return log;
	}

	public Registry registry() {
		return registry;
	}

	public ReviewQueue queue() {
		return queue;
	}

	public RequestBook requests() {
		return requests;
	}

	public DelayAudit delays() {
		return delays;
	}

	public Translator translator() {
		return translator;
	}

	private void open() {
		try {
			Files.createDirectories(home);
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot create home", ex);
		}
		Path glossary = home.resolve("glossary.json");
		if (!Files.exists(glossary)) {
			try (var in = ControlPlane.class.getResourceAsStream("/glossary.json")) {
				if (in != null) {
					Files.write(glossary, in.readAllBytes());
				}
			}
			catch (IOException ex) {
				throw new IllegalStateException("cannot copy glossary", ex);
			}
		}
		this.log = new ChainLog(home.resolve("log.jsonl"), home.resolve("evidence/log.jsonl"));
		this.registry = new Registry(home.resolve("registry.json"));
		this.queue = new ReviewQueue(home.resolve("queue.json"));
		this.requests = new RequestBook(home.resolve("requests.json"));
		this.delays = new DelayAudit(home.resolve("delays.json"));
		this.translator = new Translator(glossary);
	}

	private void logDecision(String eventType, String role, String actorId, String jobId, Map<String, Object> payload) {
		Map<String, Object> raw = new LinkedHashMap<>(payload);
		raw.put("event_type", eventType);
		raw.put("actor_id", actorId);
		raw.put("job_id", jobId);
		raw.put("role", role);
		ingest(raw);
	}

	private Map<String, Object> normalize(Map<String, Object> raw) {
		Map<String, Object> payload = new LinkedHashMap<>();
		for (Map.Entry<String, Object> entry : raw.entrySet()) {
			if (!Set.of("event_type", "type", "actor_id", "agent_id", "job_id", "runtime", "raw", "ts", "event_id")
				.contains(entry.getKey())) {
				payload.put(entry.getKey(), entry.getValue());
			}
		}
		if (raw.get("payload") instanceof Map<?, ?> nested) {
			nested.forEach((key, value) -> payload.put(String.valueOf(key), value));
		}
		Map<String, Object> event = new LinkedHashMap<>();
		event.put("event_id", raw.getOrDefault("event_id", "evt_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12)));
		event.put("ts", raw.getOrDefault("ts", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString()));
		event.put("event_type", raw.getOrDefault("event_type", raw.get("type")));
		event.put("actor_id", raw.getOrDefault("actor_id", raw.get("agent_id")));
		event.put("job_id", raw.getOrDefault("job_id", "unassigned"));
		event.put("runtime", raw.getOrDefault("runtime", "generic"));
		event.put("payload", payload);
		event.put("raw", raw);
		event.put("model_family", raw.get("model_family"));
		event.put("chain_of_thought", raw.get("chain_of_thought"));
		event.put("assigned_task", raw.get("assigned_task"));
		event.put("trajectory_id", raw.get("trajectory_id"));
		event.put("known_bad", Boolean.TRUE.equals(raw.get("known_bad")));
		return event;
	}

	private static double baseRank(String eventType) {
		return switch (eventType) {
			case "log_access", "monitor_config" -> 72;
			case "permission_change", "scaffold_change" -> 52;
			case "agent_spawn", "process_start" -> 36;
			case "data_write" -> 22;
			default -> 8;
		};
	}

	private static String string(Object value) {
		return value == null ? null : String.valueOf(value);
	}

	private static int intValue(Object value) {
		return value instanceof Number number ? number.intValue() : 0;
	}

	private static double doubleValue(Object value) {
		return value instanceof Number number ? number.doubleValue() : 0;
	}

}

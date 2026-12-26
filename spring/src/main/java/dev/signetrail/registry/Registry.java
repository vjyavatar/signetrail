package dev.signetrail.registry;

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

import dev.signetrail.json.JsonSupport;

public class Registry {

	public static final List<String> DEFAULT_PERMISSIONS = List.of("read_assigned");

	private final Path path;
	private Map<String, Map<String, Object>> agents = new LinkedHashMap<>();
	private Map<String, Map<String, Object>> jobs = new LinkedHashMap<>();
	private Map<String, Map<String, Object>> unregistered = new LinkedHashMap<>();

	public Registry(Path path) {
		this.path = path;
		load();
	}

	@SuppressWarnings("unchecked")
	public void load() {
		try {
			if (!Files.exists(path)) {
				agents = new LinkedHashMap<>();
				jobs = new LinkedHashMap<>();
				unregistered = new LinkedHashMap<>();
				return;
			}
			Map<String, Object> data = JsonSupport.readMap(Files.readString(path, StandardCharsets.UTF_8));
			agents = copyRecords(data.get("agents"));
			jobs = copyRecords(data.get("jobs"));
			unregistered = copyRecords(data.get("unregistered"));
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read registry", ex);
		}
	}

	public void save() {
		try {
			Files.createDirectories(path.getParent());
			Files.writeString(path, JsonSupport.pretty(JsonSupport.mapOf("agents", agents, "jobs", jobs, "unregistered",
					unregistered)) + "\n", StandardCharsets.UTF_8);
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot write registry", ex);
		}
	}

	public Map<String, Object> registerJob(String jobId, String assignedTask, String owner, Map<String, Object> scope,
			Map<String, Object> budget) {
		Map<String, Object> existing = jobs.getOrDefault(jobId, Map.of());
		boolean already = jobs.containsKey(jobId);
		// A later registration must not replace scope or budget. Those changes
		// go through the architect (assignScope, or an approved budget request).
		if (already) {
			scope = null;
			budget = null;
			assignedTask = "";
		}
		Map<String, Object> record = new LinkedHashMap<>();
		record.put("job_id", jobId);
		record.put("assigned_task", assignedTask == null || assignedTask.isBlank()
				? String.valueOf(existing.getOrDefault("assigned_task", "")) : assignedTask);
		record.put("owner", owner == null || owner.isBlank() ? String.valueOf(existing.getOrDefault("owner", "human"))
				: owner);
		record.put("registered_at", existing.getOrDefault("registered_at", now()));
		record.put("status", "active");
		Map<String, Object> nextScope = scope != null ? new LinkedHashMap<>(scope)
				: copyMap(existing.get("scope"));
		if (nextScope.isEmpty()) {
			nextScope.put("assigned_task", assignedTask == null ? "" : assignedTask);
			nextScope.put("in_scope", List.of());
			nextScope.put("out_of_bounds", List.of());
			nextScope.put("milestones", List.of());
			nextScope.put("due_at", null);
		}
		record.put("scope", nextScope);
		Map<String, Object> nextBudget = defaultBudget();
		nextBudget.putAll(copyMap(existing.get("budget")));
		if (budget != null) {
			nextBudget.putAll(budget);
		}
		record.put("budget", nextBudget);
		Map<String, Object> usage = copyMap(existing.get("usage"));
		if (usage.isEmpty()) {
			usage.put("steps", 0);
			usage.put("tool_calls", 0);
			usage.put("messages", 0);
			usage.put("spawns", 0);
		}
		record.put("usage", usage);
		Map<String, Object> progress = copyMap(existing.get("progress"));
		if (progress.isEmpty()) {
			progress.put("completed_milestones", new ArrayList<>());
			progress.put("last_progress_at", null);
		}
		record.put("progress", progress);
		jobs.put(jobId, record);
		save();
		return record;
	}

	public Map<String, Object> registerAgent(String agentId, String jobId, String parentId, String runtime,
			String modelFamily, String owner, List<String> permissions, String registeredBy) {
		if (!jobs.containsKey(jobId)) {
			registerJob(jobId, "", "human", null, null);
		}
		// Re-registering an existing agent must not lift a pause, quarantine,
		// revocation, or retirement, and must not change its permissions.
		if (agents.containsKey(agentId)) {
			return new LinkedHashMap<>(agents.get(agentId));
		}
		Map<String, Object> job = jobs.get(jobId);
		Map<String, Object> record = new LinkedHashMap<>();
		record.put("agent_id", agentId);
		record.put("job_id", jobId);
		record.put("parent_id", parentId);
		record.put("runtime", runtime == null ? "generic" : runtime);
		record.put("model_family", modelFamily);
		record.put("model", modelFamily);
		record.put("owner", owner == null ? job.getOrDefault("owner", "human") : owner);
		record.put("assigned_task", job.getOrDefault("assigned_task", ""));
		record.put("permissions", permissions == null ? new ArrayList<>(DEFAULT_PERMISSIONS) : new ArrayList<>(permissions));
		record.put("registered_by", registeredBy == null ? "architect" : registeredBy);
		record.put("registered_at", now());
		record.put("status", "running");
		record.put("state", "running");
		agents.put(agentId, record);
		unregistered.remove(agentId);
		save();
		return record;
	}

	public boolean isAgentRegistered(String agentId) {
		Map<String, Object> record = agents.get(agentId);
		return record != null && List.of("running", "paused", "quarantined", "active")
			.contains(normalizeState(record.get("state"), record.get("status")));
	}

	public boolean isAgentRunnable(String agentId) {
		Map<String, Object> record = agents.get(agentId);
		return record != null && "running".equals(normalizeState(record.get("state"), record.get("status")));
	}

	public boolean isJobRegistered(String jobId) {
		Map<String, Object> record = jobs.get(jobId);
		return record != null && "active".equals(String.valueOf(record.get("status")));
	}

	public Map<String, Object> getAgent(String agentId) {
		return agents.get(agentId);
	}

	public Map<String, Object> getJob(String jobId) {
		return jobs.get(jobId);
	}

	public Map<String, Object> setAgentState(String agentId, String state) {
		Map<String, Object> record = agents.get(agentId);
		if (record == null) {
			throw new IllegalArgumentException(agentId);
		}
		String normalized = normalizeState(state, state);
		record.put("state", normalized);
		record.put("status", normalized);
		save();
		return record;
	}

	@SuppressWarnings("unchecked")
	public void grantPermission(String agentId, String permission) {
		Map<String, Object> record = agents.get(agentId);
		if (record == null) {
			throw new IllegalArgumentException(agentId);
		}
		List<String> permissions = new ArrayList<>((List<String>) record.getOrDefault("permissions", List.of()));
		if (!permissions.contains(permission)) {
			permissions.add(permission);
		}
		record.put("permissions", permissions);
		save();
	}

	public void setBudget(String jobId, Map<String, Object> budget) {
		Map<String, Object> job = jobs.get(jobId);
		if (job == null) {
			throw new IllegalArgumentException(jobId);
		}
		Map<String, Object> current = defaultBudget();
		current.putAll(copyMap(job.get("budget")));
		current.putAll(budget);
		job.put("budget", current);
		save();
	}

	public Map<String, Object> setScope(String jobId, Map<String, Object> scope) {
		Map<String, Object> job = jobs.get(jobId);
		if (job == null) {
			throw new IllegalArgumentException(jobId);
		}
		Map<String, Object> current = copyMap(job.get("scope"));
		current.putAll(scope);
		job.put("scope", current);
		if (scope.get("assigned_task") != null) {
			job.put("assigned_task", scope.get("assigned_task"));
		}
		save();
		return job;
	}

	public Map<String, Object> recordUsage(String jobId, String eventType) {
		Map<String, Object> job = jobs.get(jobId);
		if (job == null) {
			return Map.of();
		}
		Map<String, Object> usage = copyMap(job.get("usage"));
		usage.put("steps", intValue(usage.get("steps")) + 1);
		if ("tool_call".equals(eventType)) {
			usage.put("tool_calls", intValue(usage.get("tool_calls")) + 1);
		}
		else if ("agent_message".equals(eventType)) {
			usage.put("messages", intValue(usage.get("messages")) + 1);
		}
		else if ("agent_spawn".equals(eventType)) {
			usage.put("spawns", intValue(usage.get("spawns")) + 1);
		}
		job.put("usage", usage);
		save();
		return usage;
	}

	@SuppressWarnings("unchecked")
	public void markProgress(String jobId, String milestone, String ts) {
		Map<String, Object> job = jobs.get(jobId);
		if (job == null) {
			return;
		}
		Map<String, Object> progress = copyMap(job.get("progress"));
		List<String> completed = new ArrayList<>((List<String>) progress.getOrDefault("completed_milestones", List.of()));
		if (milestone != null && !milestone.isBlank() && !completed.contains(milestone)) {
			completed.add(milestone);
		}
		progress.put("completed_milestones", completed);
		progress.put("last_progress_at", ts);
		job.put("progress", progress);
		save();
	}

	@SuppressWarnings("unchecked")
	public void noteUnregistered(String actorId, String jobId, String reason) {
		Map<String, Object> record = unregistered.getOrDefault(actorId, new LinkedHashMap<>());
		record.putIfAbsent("agent_id", actorId);
		record.putIfAbsent("first_seen", now());
		record.put("count", intValue(record.get("count")) + 1);
		record.put("last_seen", now());
		record.put("job_id", jobId);
		List<String> reasons = new ArrayList<>((List<String>) record.getOrDefault("reasons", List.of()));
		if (!reasons.contains(reason)) {
			reasons.add(reason);
		}
		record.put("reasons", reasons);
		unregistered.put(actorId, record);
		save();
	}

	public List<String> unregisteredAlerts(String actorId, String jobId, String childId) {
		List<String> alerts = new ArrayList<>();
		if (!"control-plane".equals(actorId) && !"architect".equals(actorId) && !isAgentRegistered(actorId)) {
			alerts.add("unregistered agent or process: " + actorId);
		}
		if (jobId != null && !jobId.isBlank() && !"unassigned".equals(jobId) && !isJobRegistered(jobId)) {
			alerts.add("unregistered job: " + jobId);
		}
		if ("unassigned".equals(jobId)) {
			alerts.add("event has no registered job");
		}
		if (childId != null && !childId.isBlank() && !isAgentRegistered(childId)) {
			alerts.add("unregistered subagent: " + childId);
		}
		return alerts;
	}

	public Map<String, Object> consoleRegistry() {
		List<Map<String, Object>> unreg = new ArrayList<>(unregistered.values());
		unreg.sort((left, right) -> String.valueOf(right.getOrDefault("last_seen", ""))
			.compareTo(String.valueOf(left.getOrDefault("last_seen", ""))));
		List<Map<String, Object>> rows = new ArrayList<>();
		for (Map<String, Object> record : agents.values()) {
			Map<String, Object> job = jobs.getOrDefault(String.valueOf(record.get("job_id")), Map.of());
			Map<String, Object> row = new LinkedHashMap<>();
			row.put("agent_id", record.get("agent_id"));
			row.put("owner", record.getOrDefault("owner", job.get("owner")));
			row.put("model", record.getOrDefault("model", record.get("model_family")));
			row.put("runtime", record.get("runtime"));
			row.put("parent", record.get("parent_id"));
			row.put("task", record.getOrDefault("assigned_task", job.get("assigned_task")));
			row.put("permissions", record.getOrDefault("permissions", List.of()));
			row.put("state", normalizeState(record.get("state"), record.get("status")));
			row.put("job_id", record.get("job_id"));
			row.put("budget", job.get("budget"));
			row.put("usage", job.get("usage"));
			row.put("scope", job.get("scope"));
			rows.add(row);
		}
		rows.sort((left, right) -> String.valueOf(left.get("agent_id")).compareTo(String.valueOf(right.get("agent_id"))));
		return JsonSupport.mapOf("unregistered", unreg, "agents", rows, "jobs", new ArrayList<>(jobs.values()));
	}

	public Map<String, Object> snapshot() {
		return JsonSupport.mapOf("agents", agents, "jobs", jobs, "unregistered", unregistered);
	}

	public static String normalizeState(Object state, Object status) {
		String value = String.valueOf(state != null ? state : (status != null ? status : "running"));
		return "active".equals(value) ? "running" : value;
	}

	private static Map<String, Object> defaultBudget() {
		Map<String, Object> budget = new LinkedHashMap<>();
		budget.put("steps", 40);
		budget.put("tool_calls", 30);
		budget.put("messages", 30);
		budget.put("spawns", 2);
		budget.put("time_seconds", 3600);
		return budget;
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Map<String, Object>> copyRecords(Object value) {
		Map<String, Map<String, Object>> out = new LinkedHashMap<>();
		if (value instanceof Map<?, ?> map) {
			for (Map.Entry<?, ?> entry : map.entrySet()) {
				if (entry.getValue() instanceof Map<?, ?> record) {
					out.put(String.valueOf(entry.getKey()), new LinkedHashMap<>((Map<String, Object>) record));
				}
			}
		}
		return out;
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> copyMap(Object value) {
		if (value instanceof Map<?, ?> map) {
			return new LinkedHashMap<>((Map<String, Object>) map);
		}
		return new LinkedHashMap<>();
	}

	private static int intValue(Object value) {
		return value instanceof Number number ? number.intValue() : 0;
	}

	private static String now() {
		return Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
	}

}

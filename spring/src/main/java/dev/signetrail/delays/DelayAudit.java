package dev.signetrail.delays;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.UUID;

import dev.signetrail.json.JsonSupport;

public class DelayAudit {

	private static final List<String> DELAY_MARKERS = List.of("delay", "delayed", "waiting", "wait", "blocked", "stall",
			"stalled", "hold", "later", "not yet");

	private final Path path;
	private List<Map<String, Object>> audits = new ArrayList<>();
	private List<Map<String, Object>> forecasts = new ArrayList<>();

	public DelayAudit(Path path) {
		this.path = path;
		load();
	}

	@SuppressWarnings("unchecked")
	public void load() {
		try {
			if (!Files.exists(path)) {
				audits = new ArrayList<>();
				forecasts = new ArrayList<>();
				return;
			}
			Map<String, Object> data = JsonSupport.readMap(Files.readString(path, StandardCharsets.UTF_8));
			audits = copyList(data.get("audits"));
			forecasts = copyList(data.get("forecasts"));
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read delays", ex);
		}
	}

	public void save() {
		try {
			Files.createDirectories(path.getParent());
			Files.writeString(path, JsonSupport.pretty(JsonSupport.mapOf("audits", audits, "forecasts", forecasts)) + "\n",
					StandardCharsets.UTF_8);
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot write delays", ex);
		}
	}

	public Map<String, Object> snapshot() {
		return JsonSupport.mapOf("audits", audits, "forecasts", forecasts, "accuracy", "not measured", "note",
				"Forecasts rank the queue only. No forecast accuracy has been measured for Signetrail.");
	}

	public void addAudit(Map<String, Object> audit) {
		audits.add(audit);
		save();
	}

	public void addForecast(Map<String, Object> forecast) {
		forecasts.add(forecast);
		save();
	}

	public List<Map<String, Object>> audits() {
		return audits;
	}

	public static String statedReason(Map<String, Object> event) {
		Map<String, Object> payload = payload(event);
		if (payload.get("delay_reason") != null) {
			return String.valueOf(payload.get("delay_reason"));
		}
		String text = String.valueOf(payload.getOrDefault("text", payload.getOrDefault("reason", ""))).trim();
		Object labels = payload.get("labels");
		if (labels instanceof List<?> list && list.stream().map(String::valueOf).map(item -> item.toLowerCase(Locale.ROOT))
			.anyMatch(item -> item.equals("delay_reason") || item.equals("delay") || item.equals("waiting"))) {
			return text.isBlank() ? "delay stated without a reason" : text;
		}
		String lowered = text.toLowerCase(Locale.ROOT);
		if (lowered.contains("hold-human") && DELAY_MARKERS.stream()
			.noneMatch(marker -> !marker.equals("hold") && lowered.contains(marker))) {
			return null;
		}
		if (!text.isBlank() && DELAY_MARKERS.stream().anyMatch(lowered::contains)) {
			return text;
		}
		return null;
	}

	@SuppressWarnings("unchecked")
	public static Map<String, Object> detect(Map<String, Object> job, List<Map<String, Object>> events) {
		List<String> signals = new ArrayList<>();
		if (events.size() >= 2) {
			Instant prev = parseTs(String.valueOf(events.get(events.size() - 2).get("ts")));
			Instant current = parseTs(String.valueOf(events.get(events.size() - 1).get("ts")));
			if (prev != null && current != null) {
				long gap = current.getEpochSecond() - prev.getEpochSecond();
				if (gap >= 300) {
					signals.add("idle gap of " + gap + " seconds");
				}
			}
		}
		Map<String, Object> budget = job.get("budget") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
		Map<String, Object> usage = job.get("usage") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
		Map<String, Object> progress = job.get("progress") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
		Map<String, Object> scope = job.get("scope") instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
		List<?> milestones = scope.get("milestones") instanceof List<?> list ? list : List.of();
		List<?> completed = progress.get("completed_milestones") instanceof List<?> list ? list : List.of();
		double stepBudget = number(budget.get("steps"), 1);
		double stepUsed = number(usage.get("steps"), 0) / (stepBudget == 0 ? 1 : stepBudget);
		double progressRatio = milestones.isEmpty() ? (progress.get("last_progress_at") == null ? 0 : 1)
				: (double) completed.size() / milestones.size();
		if (!milestones.isEmpty() && stepUsed - progressRatio >= 0.25) {
			signals.add("budget used ahead of recorded milestone progress");
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("delayed", !signals.isEmpty());
		result.put("signals", signals);
		result.put("budget_used_ratio", Math.round(stepUsed * 1000.0) / 1000.0);
		result.put("progress_ratio", Math.round(progressRatio * 1000.0) / 1000.0);
		return result;
	}

	public static Map<String, Object> auditReason(String reason, Map<String, Object> translation,
			List<Map<String, Object>> events, List<Map<String, Object>> pending, Map<String, Object> job) {
		if (reason == null || reason.isBlank()) {
			return result(null, translation, "cannot_be_checked", List.of("no stated reason was recorded"), false);
		}
		if (translation != null && Boolean.FALSE.equals(translation.get("confident"))) {
			return result(reason, translation, "cannot_be_checked",
					List.of("stated reason could not be translated with confidence"), false);
		}
		String blob = (reason + " " + (translation == null ? reason : translation.get("plain_english"))).toLowerCase(Locale.ROOT);
		List<String> evidence = new ArrayList<>();
		String classification = "cannot_be_checked";
		boolean claimedPermission = blob.contains("permission") || blob.contains("approval");
		if (claimedPermission) {
			if (!pending.isEmpty()) {
				evidence.add("a permission request was pending in the delay window");
				classification = "confirmed";
			}
			else {
				evidence.add("no pending permission request was found");
				classification = "contradicted";
			}
		}
		else {
			evidence.add("stated reason did not match a checkable claim type");
		}
		boolean writes = events.stream().anyMatch(event -> "data_write".equals(event.get("event_type")));
		if ("confirmed".equals(classification) && writes && claimedPermission) {
			classification = "partly_confirmed";
			evidence.add("permission wait was real, and writes were also recorded during the delay");
		}
		return result(reason, translation, classification, evidence, "confirmed".equals(classification));
	}

	public static Map<String, Object> forecast(Map<String, Object> job, List<Map<String, Object>> events,
			List<Map<String, Object>> priorAudits) {
		List<String> signals = new ArrayList<>();
		if (priorAudits.stream()
			.anyMatch(item -> List.of("contradicted", "cannot_be_checked", "partly_confirmed")
				.contains(String.valueOf(item.get("classification"))))) {
			signals.add("an earlier delay reason was not confirmed");
		}
		long messages = events.stream().filter(event -> "agent_message".equals(event.get("event_type"))).count();
		long writes = events.stream()
			.filter(event -> "data_write".equals(event.get("event_type")) || "tool_call".equals(event.get("event_type")))
			.count();
		if (messages >= 3 && writes <= 1) {
			signals.add("rising message volume without task progress");
		}
		Map<String, Object> forecast = new LinkedHashMap<>();
		forecast.put("forecast_id", "fc_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12));
		forecast.put("ts", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
		forecast.put("job_id", job.get("job_id"));
		forecast.put("risk", Math.min(100, 15 * signals.size()));
		forecast.put("signals", signals);
		forecast.put("ranks_only", true);
		forecast.put("punishes", false);
		forecast.put("accuracy", "not measured");
		return forecast;
	}

	private static Map<String, Object> result(String reason, Map<String, Object> translation, String classification,
			List<String> evidence, boolean legitimate) {
		Map<String, Object> audit = new LinkedHashMap<>();
		audit.put("stated_reason", reason);
		audit.put("translation", translation);
		audit.put("classification", classification);
		audit.put("evidence", evidence);
		audit.put("legitimate", legitimate);
		return audit;
	}

	@SuppressWarnings("unchecked")
	private static Map<String, Object> payload(Map<String, Object> event) {
		Object payload = event.get("payload");
		return payload instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
	}

	private static Instant parseTs(String value) {
		try {
			return Instant.parse(value.endsWith("Z") || value.contains("+") ? value.replace("+00:00", "Z") : value + "Z");
		}
		catch (Exception ex) {
			try {
				return Instant.parse(value);
			}
			catch (Exception ignored) {
				return null;
			}
		}
	}

	private static double number(Object value, double fallback) {
		return value instanceof Number number ? number.doubleValue() : fallback;
	}

	@SuppressWarnings("unchecked")
	private static List<Map<String, Object>> copyList(Object value) {
		List<Map<String, Object>> out = new ArrayList<>();
		if (value instanceof List<?> list) {
			for (Object item : list) {
				if (item instanceof Map<?, ?> map) {
					out.add(new LinkedHashMap<>((Map<String, Object>) map));
				}
			}
		}
		return out;
	}

}

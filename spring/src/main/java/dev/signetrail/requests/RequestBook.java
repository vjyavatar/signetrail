package dev.signetrail.requests;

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
import java.util.UUID;

import dev.signetrail.json.JsonSupport;

public class RequestBook {

	private final Path path;
	private List<Map<String, Object>> items = new ArrayList<>();

	public RequestBook(Path path) {
		this.path = path;
		load();
	}

	@SuppressWarnings("unchecked")
	public void load() {
		try {
			if (!Files.exists(path)) {
				items = new ArrayList<>();
				return;
			}
			Map<String, Object> data = JsonSupport.readMap(Files.readString(path, StandardCharsets.UTF_8));
			items = new ArrayList<>();
			Object raw = data.get("items");
			if (raw instanceof List<?> list) {
				for (Object item : list) {
					if (item instanceof Map<?, ?> map) {
						items.add(new LinkedHashMap<>((Map<String, Object>) map));
					}
				}
			}
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read requests", ex);
		}
	}

	public void save() {
		try {
			Files.createDirectories(path.getParent());
			Files.writeString(path, JsonSupport.pretty(JsonSupport.mapOf("items", items)) + "\n", StandardCharsets.UTF_8);
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot write requests", ex);
		}
	}

	public Map<String, Object> add(Map<String, Object> record) {
		Map<String, Object> item = new LinkedHashMap<>(record);
		item.putIfAbsent("request_id", "req_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12));
		item.putIfAbsent("created_at", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
		item.putIfAbsent("status", "pending");
		items.add(item);
		save();
		return item;
	}

	public Map<String, Object> get(String requestId) {
		return items.stream().filter(item -> requestId.equals(item.get("request_id"))).findFirst().orElse(null);
	}

	public List<Map<String, Object>> pending() {
		return items.stream().filter(item -> "pending".equals(item.get("status"))).toList();
	}

	public Map<String, Object> decide(String requestId, boolean approved, String role, String actorId, String note) {
		Map<String, Object> item = get(requestId);
		if (item == null) {
			throw new IllegalArgumentException(requestId);
		}
		if (!"pending".equals(item.get("status"))) {
			throw new IllegalStateException("request is not pending");
		}
		item.put("status", approved ? "approved" : "denied");
		item.put("decided_at", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
		item.put("decided_by_role", role);
		item.put("decided_by", actorId);
		item.put("note", note == null ? "" : note);
		save();
		return item;
	}

	public List<Map<String, Object>> items() {
		return items;
	}

}

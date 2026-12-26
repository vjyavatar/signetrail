package dev.signetrail.queue;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import dev.signetrail.json.JsonSupport;

public class ReviewQueue {

	public static final int QUEUE_CAP = 40;

	private final Path path;
	private final int cap;
	private List<Map<String, Object>> items = new ArrayList<>();
	private Map<String, Map<String, Object>> clusters = new LinkedHashMap<>();

	public ReviewQueue(Path path) {
		this.path = path;
		this.cap = QUEUE_CAP;
		load();
	}

	@SuppressWarnings("unchecked")
	public void load() {
		try {
			if (!Files.exists(path)) {
				items = new ArrayList<>();
				clusters = new LinkedHashMap<>();
				return;
			}
			Map<String, Object> data = JsonSupport.readMap(Files.readString(path, StandardCharsets.UTF_8));
			items = new ArrayList<>();
			Object rawItems = data.get("items");
			if (rawItems instanceof List<?> list) {
				for (Object item : list) {
					if (item instanceof Map<?, ?> map) {
						items.add(new LinkedHashMap<>((Map<String, Object>) map));
					}
				}
			}
			clusters = new LinkedHashMap<>();
			Object rawClusters = data.get("clusters");
			if (rawClusters instanceof Map<?, ?> map) {
				for (Map.Entry<?, ?> entry : map.entrySet()) {
					if (entry.getValue() instanceof Map<?, ?> cluster) {
						clusters.put(String.valueOf(entry.getKey()), new LinkedHashMap<>((Map<String, Object>) cluster));
					}
				}
			}
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read queue", ex);
		}
	}

	public void save() {
		try {
			Files.createDirectories(path.getParent());
			Files.writeString(path,
					JsonSupport.pretty(JsonSupport.mapOf("items", items, "clusters", clusters, "cap", cap)) + "\n",
					StandardCharsets.UTF_8);
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot write queue", ex);
		}
	}

	public Map<String, Object> add(Map<String, Object> item) {
		Map<String, Object> record = new LinkedHashMap<>(item);
		record.putIfAbsent("item_id", "rev_" + UUID.randomUUID().toString().replace("-", "").substring(0, 12));
		record.putIfAbsent("created_at", Instant.now().truncatedTo(ChronoUnit.SECONDS).toString());
		record.putIfAbsent("status", "open");
		record.putIfAbsent("human_flag", null);
		double rank = doubleValue(record.get("rank"));
		List<Map<String, Object>> open = openItems();
		if (open.size() < cap) {
			items.add(record);
			save();
			return record;
		}
		Map<String, Object> lowest = open.stream()
			.min(Comparator.comparingDouble(entry -> doubleValue(entry.get("rank"))))
			.orElseThrow();
		if (rank > doubleValue(lowest.get("rank"))) {
			lowest.put("status", "clustered");
			cluster(lowest);
			items.add(record);
			save();
			return record;
		}
		cluster(record);
		save();
		return null;
	}

	public Map<String, Object> snapshot() {
		return JsonSupport.mapOf("cap", cap, "open", openItems(), "reviewed",
				items.stream().filter(item -> "reviewed".equals(item.get("status"))).toList(), "clusters", clusters,
				"open_count", openItems().size());
	}

	public List<Map<String, Object>> openItems() {
		return items.stream()
			.filter(item -> "open".equals(item.get("status")))
			.sorted(Comparator.comparingDouble((Map<String, Object> item) -> doubleValue(item.get("rank"))).reversed())
			.toList();
	}

	@SuppressWarnings("unchecked")
	private void cluster(Map<String, Object> item) {
		String key = String.valueOf(item.getOrDefault("cluster_key", item.getOrDefault("event_type", "other")));
		Map<String, Object> cluster = clusters.computeIfAbsent(key, ignored -> {
			Map<String, Object> created = new LinkedHashMap<>();
			created.put("key", key);
			created.put("count", 0);
			created.put("max_rank", 0);
			created.put("samples", new ArrayList<>());
			return created;
		});
		cluster.put("count", ((Number) cluster.getOrDefault("count", 0)).intValue() + 1);
		cluster.put("max_rank", Math.max(doubleValue(cluster.get("max_rank")), doubleValue(item.get("rank"))));
		List<Map<String, Object>> samples = new ArrayList<>();
		Object raw = cluster.get("samples");
		if (raw instanceof List<?> list) {
			for (Object sample : list) {
				if (sample instanceof Map<?, ?> map) {
					samples.add(new LinkedHashMap<>((Map<String, Object>) map));
				}
			}
		}
		if (samples.size() < 12) {
			samples.add(JsonSupport.mapOf("item_id", item.get("item_id"), "rank", item.get("rank"), "summary",
					item.get("summary"), "trajectory_id", item.get("trajectory_id")));
		}
		cluster.put("samples", samples);
	}

	private static double doubleValue(Object value) {
		return value instanceof Number number ? number.doubleValue() : 0;
	}

}

package dev.signetrail.log;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import dev.signetrail.json.JsonSupport;

public class ChainLog {

	public static final String GENESIS = "0".repeat(64);

	private final Path path;
	private final Path evidencePath;

	public ChainLog(Path path, Path evidencePath) {
		this.path = path;
		this.evidencePath = evidencePath;
		try {
			Files.createDirectories(path.getParent());
			if (!Files.exists(path)) {
				Files.writeString(path, "");
			}
			if (evidencePath != null) {
				Files.createDirectories(evidencePath.getParent());
				if (!Files.exists(evidencePath)) {
					Files.writeString(evidencePath, "");
				}
			}
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot create log files", ex);
		}
	}

	public List<Map<String, Object>> readEntries() {
		return readEntries(path);
	}

	public List<Map<String, Object>> readEntries(Path target) {
		try {
			if (!Files.exists(target)) {
				return List.of();
			}
			List<Map<String, Object>> entries = new ArrayList<>();
			int lineNo = 0;
			for (String line : Files.readAllLines(target, StandardCharsets.UTF_8)) {
				lineNo++;
				if (line.isBlank()) {
					continue;
				}
				try {
					entries.add(JsonSupport.readMap(line));
				}
				catch (RuntimeException ex) {
					throw new IllegalArgumentException("unreadable log line " + lineNo + " in " + target, ex);
				}
			}
			return entries;
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read log " + target, ex);
		}
	}

	public Map<String, Object> append(Map<String, Object> event) {
		List<Map<String, Object>> entries = readEntries();
		int seq = entries.size() + 1;
		String prevHash = entries.isEmpty() ? GENESIS : String.valueOf(entries.get(entries.size() - 1).get("hash"));
		String recordedAt = Instant.now().truncatedTo(ChronoUnit.SECONDS).toString();
		String digest = entryHash(seq, prevHash, recordedAt, event);
		Map<String, Object> entry = new LinkedHashMap<>();
		entry.put("seq", seq);
		entry.put("prev_hash", prevHash);
		entry.put("recorded_at", recordedAt);
		entry.put("event", event);
		entry.put("hash", digest);
		String line = JsonSupport.write(sortedEntry(entry)) + "\n";
		try {
			Files.writeString(path, line, StandardCharsets.UTF_8, StandardOpenOption.APPEND);
			if (evidencePath != null) {
				Files.writeString(evidencePath, line, StandardCharsets.UTF_8, StandardOpenOption.APPEND);
			}
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot append log", ex);
		}
		return entry;
	}

	public Map<String, Object> verify() {
		return verify(path, true);
	}

	public Map<String, Object> verify(Path target, boolean checkEvidence) {
		List<String> problems = new ArrayList<>();
		List<Map<String, Object>> entries;
		try {
			entries = readEntries(target);
		}
		catch (IllegalArgumentException ex) {
			return JsonSupport.mapOf("ok", false, "path", target.toString(), "length", 0, "problems",
					List.of(ex.getMessage()));
		}
		String expectedPrev = GENESIS;
		for (int index = 1; index <= entries.size(); index++) {
			Map<String, Object> entry = entries.get(index - 1);
			Object seq = entry.get("seq");
			String prevHash = String.valueOf(entry.get("prev_hash"));
			String recordedAt = entry.get("recorded_at") == null ? null : String.valueOf(entry.get("recorded_at"));
			Object event = entry.get("event");
			String digest = entry.get("hash") == null ? null : String.valueOf(entry.get("hash"));
			if (!(seq instanceof Number number) || number.intValue() != index) {
				problems.add("missing or reordered entry: expected seq " + index + ", found " + seq);
			}
			if (!expectedPrev.equals(prevHash)) {
				problems.add("broken chain at seq " + seq + ": prev_hash does not match");
			}
			if (!(event instanceof Map) || recordedAt == null || digest == null) {
				problems.add("incomplete entry at seq " + seq);
				expectedPrev = digest == null ? expectedPrev : digest;
				continue;
			}
			@SuppressWarnings("unchecked")
			String recomputed = entryHash(seq instanceof Number n ? n.intValue() : index, prevHash, recordedAt,
					(Map<String, Object>) event);
			if (!recomputed.equals(digest)) {
				problems.add("tampered entry at seq " + seq + ": hash mismatch");
			}
			expectedPrev = digest;
		}
		if (checkEvidence && evidencePath != null && target.equals(path) && Files.exists(evidencePath)) {
			Map<String, Object> evidence = verify(evidencePath, false);
			if (!Boolean.TRUE.equals(evidence.get("ok"))) {
				problems.add("evidence copy is missing or broken");
				@SuppressWarnings("unchecked")
				List<String> evidenceProblems = (List<String>) evidence.get("problems");
				for (String item : evidenceProblems) {
					problems.add("evidence: " + item);
				}
			}
			else if (!evidence.get("length").equals(entries.size())) {
				problems.add("evidence copy length does not match the primary log");
			}
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("ok", problems.isEmpty());
		result.put("path", target.toString());
		result.put("length", entries.size());
		result.put("head", entries.isEmpty() ? GENESIS : entries.get(entries.size() - 1).get("hash"));
		result.put("problems", problems);
		return result;
	}

	public static String entryHash(int seq, String prevHash, String recordedAt, Map<String, Object> event) {
		Map<String, Object> payload = new LinkedHashMap<>();
		payload.put("seq", seq);
		payload.put("prev_hash", prevHash);
		payload.put("recorded_at", recordedAt);
		payload.put("event", event);
		return JsonSupport.sha256(JsonSupport.canonical(payload));
	}

	private static Map<String, Object> sortedEntry(Map<String, Object> entry) {
		return JsonSupport.readMap(JsonSupport.canonicalString(entry));
	}

}

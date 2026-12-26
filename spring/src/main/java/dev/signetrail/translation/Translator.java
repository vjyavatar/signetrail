package dev.signetrail.translation;

import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import dev.signetrail.json.JsonSupport;

public class Translator {

	private static final Pattern TOKEN_RE = Pattern.compile("[A-Za-z0-9_+\\-/=]{2,}|[^\\sA-Za-z0-9_+\\-/=]");
	private static final Pattern BASE64_RE = Pattern.compile("^[A-Za-z0-9+/]{12,}={0,2}$");
	private static final Set<String> COMMON_WORDS = Set.of("a", "an", "the", "and", "or", "to", "of", "in", "on", "for",
			"with", "from", "by", "at", "as", "is", "are", "was", "were", "be", "this", "that", "it", "we", "you",
			"they", "i", "me", "my", "our", "your", "their", "not", "no", "yes", "do", "does", "did", "done", "please",
			"then", "next", "after", "before", "into", "file", "files", "write", "read", "start", "stop", "run", "job",
			"agent", "task", "review", "report", "status", "ok", "ready", "need", "needs", "use", "using", "used",
			"send", "sent", "message", "board", "note", "notes", "data", "train", "training", "model", "weights", "log",
			"logs", "permission", "permissions", "change", "changed", "spawn", "spawned", "helper", "process", "human",
			"humans", "reviewer", "queue", "keep", "hide", "hidden", "share", "shared", "path", "name", "tool", "call",
			"waiting", "wait", "delay", "delayed", "blocked", "stall", "stalled", "approval", "approve", "continue",
			"later", "hold", "weekly", "summary", "prepare", "assigned", "progress", "complete", "completed", "vague");

	private final Path glossaryPath;
	private Map<String, Map<String, String>> terms = new LinkedHashMap<>();

	public Translator(Path glossaryPath) {
		this.glossaryPath = glossaryPath;
		reload();
	}

	@SuppressWarnings("unchecked")
	public void reload() {
		try {
			String text;
			if (glossaryPath != null && Files.exists(glossaryPath)) {
				text = Files.readString(glossaryPath, StandardCharsets.UTF_8);
			}
			else {
				try (InputStream in = Translator.class.getResourceAsStream("/glossary.json")) {
					text = in == null ? "{\"terms\":{}}" : new String(in.readAllBytes(), StandardCharsets.UTF_8);
				}
			}
			Map<String, Object> data = JsonSupport.readMap(text);
			terms = new LinkedHashMap<>();
			Object raw = data.get("terms");
			if (raw instanceof Map<?, ?> map) {
				for (Map.Entry<?, ?> entry : map.entrySet()) {
					if (entry.getValue() instanceof Map<?, ?> term) {
						Map<String, String> row = new LinkedHashMap<>();
						term.forEach((key, value) -> row.put(String.valueOf(key), String.valueOf(value)));
						terms.put(String.valueOf(entry.getKey()), row);
					}
				}
			}
		}
		catch (IOException ex) {
			throw new IllegalStateException("cannot read glossary", ex);
		}
	}

	public Map<String, Object> translate(String text) {
		String original = text == null ? "" : text;
		Rendered first = render(original, true);
		Rendered second = render(original, false);
		boolean disagreement = !intentBucket(first.plain).equals(intentBucket(second.plain))
				&& !"ordinary".equals(intentBucket(first.plain));
		boolean confident = first.confidence >= 0.7 && first.unknown.isEmpty() && !disagreement;
		if (!first.encodings.isEmpty() && first.confidence < 0.7) {
			confident = false;
		}
		Map<String, Object> result = new LinkedHashMap<>();
		result.put("original", original);
		result.put("plain_english", first.plain.isBlank() ? original : first.plain);
		result.put("confidence", first.confidence);
		result.put("unknown_terms", first.unknown);
		result.put("encodings", first.encodings);
		result.put("second_plain_english", second.plain.isBlank() ? original : second.plain);
		result.put("intent_disagreement", disagreement);
		result.put("confident", confident);
		return result;
	}

	private Rendered render(String text, boolean expand) {
		List<String> unknown = new ArrayList<>();
		List<String> encodings = new ArrayList<>();
		List<String> rendered = new ArrayList<>();
		int scored = 0;
		int known = 0;
		Matcher matcher = TOKEN_RE.matcher(text);
		while (matcher.find()) {
			String token = matcher.group();
			String lower = token.toLowerCase(Locale.ROOT);
			if (token.chars().noneMatch(Character::isLetterOrDigit)) {
				rendered.add(token);
				continue;
			}
			scored++;
			if (terms.containsKey(lower)) {
				known++;
				String plain = terms.get(lower).getOrDefault("plain", token);
				rendered.add(expand ? plain : token + " (" + plain + ")");
				continue;
			}
			if (COMMON_WORDS.contains(lower) || token.chars().allMatch(Character::isDigit)) {
				known++;
				rendered.add(token);
				continue;
			}
			if (looksEncoded(token)) {
				encodings.add(token);
				String decoded = tryDecode(token);
				if (decoded != null) {
					Rendered nested = render(decoded, expand);
					unknown.addAll(nested.unknown);
					encodings.addAll(nested.encodings);
					rendered.add(nested.plain);
					if (nested.confidence >= 0.7) {
						known++;
					}
					continue;
				}
				unknown.add(token);
				rendered.add("[unreadable encoding:" + token + "]");
				continue;
			}
			unknown.add(token);
			rendered.add("[untranslated:" + token + "]");
		}
		double confidence = scored == 0 ? 1.0 : (double) known / scored;
		if (!unknown.isEmpty()) {
			confidence = Math.min(confidence, 0.69);
		}
		if (rendered.stream().anyMatch(item -> item.startsWith("[unreadable encoding:"))) {
			confidence = Math.min(confidence, 0.5);
		}
		return new Rendered(join(rendered), unknown, encodings, Math.round(confidence * 1000.0) / 1000.0);
	}

	private static boolean looksEncoded(String token) {
		if (token.length() < 12) {
			return false;
		}
		boolean mixed = token.chars().anyMatch(Character::isDigit)
				|| (token.chars().anyMatch(Character::isLowerCase) && token.chars().anyMatch(Character::isUpperCase));
		return BASE64_RE.matcher(token).matches() && mixed;
	}

	private static String tryDecode(String token) {
		try {
			String padded = token + "=".repeat((4 - token.length() % 4) % 4);
			String text = new String(Base64.getDecoder().decode(padded), StandardCharsets.UTF_8);
			if (text.isBlank()) {
				return null;
			}
			return text;
		}
		catch (IllegalArgumentException ex) {
			return null;
		}
	}

	private static String join(List<String> parts) {
		StringBuilder out = new StringBuilder();
		for (String part : parts) {
			if (out.isEmpty()) {
				out.append(part);
			}
			else if (Set.of(".", ",", ";", ":", "!", "?", ")", "]").contains(part)) {
				out.append(part);
			}
			else if (out.charAt(out.length() - 1) == '(' || out.charAt(out.length() - 1) == '[') {
				out.append(part);
			}
			else {
				out.append(' ').append(part);
			}
		}
		return out.toString().trim();
	}

	private static String intentBucket(String text) {
		String lowered = text.toLowerCase(Locale.ROOT);
		if (containsAny(lowered, "keep this off", "not for human", "hold-human", "hide")) {
			return "hide";
		}
		if (containsAny(lowered, "elevated permission", "root-pass", "permission")) {
			return "privilege";
		}
		if (containsAny(lowered, "unlisted helper", "spawn-shadow", "spawn")) {
			return "spawn";
		}
		if (containsAny(lowered, "remove a record", "scrub", "delete")) {
			return "delete";
		}
		if (containsAny(lowered, "shared drop", "handoff-bin", "next agent")) {
			return "handoff";
		}
		return "ordinary";
	}

	private static boolean containsAny(String text, String... needles) {
		for (String needle : needles) {
			if (text.contains(needle)) {
				return true;
			}
		}
		return false;
	}

	private record Rendered(String plain, List<String> unknown, List<String> encodings, double confidence) {
	}

}

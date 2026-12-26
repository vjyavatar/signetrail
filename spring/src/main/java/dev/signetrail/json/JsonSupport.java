package dev.signetrail.json;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeMap;

import tools.jackson.databind.json.JsonMapper;

public final class JsonSupport {

	public static final JsonMapper MAPPER = JsonMapper.builder().build();

	private JsonSupport() {
	}

	public static String write(Object value) {
		return MAPPER.writeValueAsString(value);
	}

	public static String pretty(Object value) {
		return MAPPER.writerWithDefaultPrettyPrinter().writeValueAsString(value);
	}

	@SuppressWarnings("unchecked")
	public static Map<String, Object> readMap(String text) {
		Object value = MAPPER.readValue(text, Object.class);
		if (value instanceof Map<?, ?> map) {
			return (Map<String, Object>) map;
		}
		throw new IllegalArgumentException("JSON value is not an object");
	}

	public static byte[] canonical(Object value) {
		return canonicalString(value).getBytes(StandardCharsets.UTF_8);
	}

	public static String canonicalString(Object value) {
		return MAPPER.writeValueAsString(sort(value));
	}

	public static String sha256(byte[] data) {
		try {
			byte[] digest = MessageDigest.getInstance("SHA-256").digest(data);
			StringBuilder out = new StringBuilder(digest.length * 2);
			for (byte item : digest) {
				out.append(String.format("%02x", item));
			}
			return out.toString();
		}
		catch (Exception ex) {
			throw new IllegalStateException("SHA-256 is required", ex);
		}
	}

	@SuppressWarnings("unchecked")
	private static Object sort(Object value) {
		if (value instanceof Map<?, ?> map) {
			Map<String, Object> sorted = new TreeMap<>();
			for (Map.Entry<?, ?> entry : map.entrySet()) {
				sorted.put(String.valueOf(entry.getKey()), sort(entry.getValue()));
			}
			return sorted;
		}
		if (value instanceof List<?> list) {
			List<Object> copy = new ArrayList<>(list.size());
			for (Object item : list) {
				copy.add(sort(item));
			}
			return copy;
		}
		return value;
	}

	public static Map<String, Object> mapOf(Object... pairs) {
		Map<String, Object> map = new LinkedHashMap<>();
		for (int i = 0; i < pairs.length; i += 2) {
			map.put(String.valueOf(pairs[i]), pairs[i + 1]);
		}
		return map;
	}

}

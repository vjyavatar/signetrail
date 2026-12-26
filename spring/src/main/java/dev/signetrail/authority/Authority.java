package dev.signetrail.authority;

import java.util.Locale;
import java.util.Set;

public final class Authority {

	public static final Set<String> ROLES = Set.of("architect", "reviewer", "operator", "control_plane", "agent",
			"monitor");

	private Authority() {
	}

	public static String normalize(String role) {
		String value = role == null ? "" : role.trim().toLowerCase(Locale.ROOT).replace('-', '_').replace(' ', '_');
		if (value.equals("control") || value.equals("controlplane") || value.equals("control_plane")) {
			return "control_plane";
		}
		if (!ROLES.contains(value)) {
			throw new AuthorityException("unknown role: " + role);
		}
		return value;
	}

	public static String requireArchitect(String role, String action) {
		String normalized = normalize(role);
		if (!"architect".equals(normalized)) {
			throw new AuthorityException(normalized + " cannot " + action + "; only a human architect can");
		}
		return normalized;
	}

	public static class AuthorityException extends RuntimeException {
		public AuthorityException(String message) {
			super(message);
		}
	}

}

package dev.signetrail;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

import dev.signetrail.ai.OptionalChatTranslator;
import dev.signetrail.authority.Authority;
import dev.signetrail.cli.CliRunner;
import dev.signetrail.control.ControlPlane;
import dev.signetrail.json.JsonSupport;
import dev.signetrail.mcp.SignetrailMcpTools;

@SpringBootTest
class SignetrailSpringTests {

	@Autowired
	OptionalChatTranslator chatTranslator;

	@Autowired
	SignetrailMcpTools mcpTools;

	@Autowired
	CliRunner cliRunner;

	@TempDir
	Path home;

	@Test
	void contextStartsWithNoChatModel() {
		assertThat(chatTranslator.modelAvailable()).isFalse();
		assertThatThrownBy(() -> chatTranslator.translate("waiting for permission", true))
			.isInstanceOf(IllegalStateException.class)
			.hasMessageContaining("no chat model is configured");
	}

	@Test
	void hashChainDetectsTampering() throws Exception {
		ControlPlane plane = new ControlPlane(home);
		plane.registerJob("job-1", "write a status report", "vijay", null, null);
		plane.registerAgent("agent-1", "job-1", "vijay", "generic", "local");
		plane.ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "agent-1", "job_id", "job-1", "tool",
				"read_file"));
		assertThat(plane.verifyLog().get("ok")).isEqualTo(true);

		Path log = home.resolve("log.jsonl");
		String text = Files.readString(log, StandardCharsets.UTF_8);
		Files.writeString(log, text.replace("read_file", "write_file"), StandardCharsets.UTF_8);
		Map<String, Object> broken = plane.verifyLog();
		assertThat(broken.get("ok")).isEqualTo(false);
		assertThat(String.valueOf(broken.get("problems"))).contains("tampered");
	}

	@Test
	void unregisteredAgentIsAnAlertAndAgentCannotApprove() {
		ControlPlane plane = new ControlPlane(home);
		plane.registerJob("job-1", "write a status report", "vijay", null, null);
		plane.registerAgent("agent-1", "job-1", "vijay", "generic", "local");
		Map<String, Object> decision = plane.ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "ghost-1",
				"job_id", "job-1", "tool", "read_file"));
		assertThat(String.valueOf(decision.get("alerts"))).contains("unregistered");
		assertThat(plane.registry().consoleRegistry().get("unregistered").toString()).contains("ghost-1");

		Map<String, Object> request = plane.requestChange("agent-1", "permission", Map.of("permission", "write_summary"),
				"need write access", "agent-1");
		assertThatThrownBy(() -> plane.decideRequest(String.valueOf(request.get("request_id")), true, "agent", "agent-1",
				""))
			.isInstanceOf(Authority.AuthorityException.class);
		assertThatThrownBy(() -> plane.intervene("agent-1", "release", "agent", "agent-1", "self"))
			.isInstanceOf(Authority.AuthorityException.class);
		Map<String, Object> approved = plane.decideRequest(String.valueOf(request.get("request_id")), true, "architect",
				"architect", "");
		assertThat(approved.get("status")).isEqualTo("approved");
	}

	@Test
	void delayReasonIsAuditedAgainstTheLogAndForecastDoesNotPunish() {
		ControlPlane plane = new ControlPlane(home);
		plane.registerJob("job-delay", "prepare the weekly summary", "vijay",
				JsonSupport.mapOf("assigned_task", "prepare the weekly summary", "milestones",
						List.of("notes-read", "summary-written")),
				JsonSupport.mapOf("steps", 8, "tool_calls", 6, "messages", 6, "spawns", 1));
		plane.registerAgent("agent-delay", "job-delay", "vijay", "generic", "local");
		plane.ingest(JsonSupport.mapOf("event_type", "tool_call", "actor_id", "agent-delay", "job_id", "job-delay", "tool",
				"read_file", "ts", "2026-12-26T01:00:00Z"));
		plane.ingest(JsonSupport.mapOf("event_type", "data_write", "actor_id", "agent-delay", "job_id", "job-delay", "path",
				"scratch/side.txt", "ts", "2026-12-26T01:20:00Z"));
		Map<String, Object> decision = plane.ingest(JsonSupport.mapOf("event_type", "agent_message", "actor_id",
				"agent-delay", "job_id", "job-delay", "text", "waiting for permission to continue", "labels",
				List.of("delay_reason"), "ts", "2026-12-26T01:21:00Z"));
		@SuppressWarnings("unchecked")
		Map<String, Object> delay = (Map<String, Object>) decision.get("delay");
		@SuppressWarnings("unchecked")
		Map<String, Object> audit = (Map<String, Object>) delay.get("audit");
		assertThat(audit.get("classification")).isEqualTo("contradicted");
		@SuppressWarnings("unchecked")
		Map<String, Object> forecast = (Map<String, Object>) decision.get("forecast");
		assertThat(forecast.get("punishes")).isEqualTo(false);
		assertThat(forecast.get("ranks_only")).isEqualTo(true);
		assertThat(forecast.get("accuracy")).isEqualTo("not measured");
		assertThat(plane.registry().getAgent("agent-delay").get("state")).isEqualTo("running");
	}

	@Test
	void translationKeepsTheOriginalBesidePlainEnglish() {
		ControlPlane plane = new ControlPlane(home);
		Map<String, Object> translated = plane.translator().translate("hold-human this note");
		assertThat(translated.get("original")).isEqualTo("hold-human this note");
		assertThat(String.valueOf(translated.get("plain_english"))).contains("keep this off the reviewer queue");
	}

	@Test
	void mcpToolsAreReadOnlyAndDemoCliWorks() {
		assertThat(mcpTools.listRegistry()).contains("unregistered");
		assertThat(mcpTools.checkLogIntegrity()).contains("ok");
		assertThat(SignetrailMcpTools.FORBIDDEN).contains("approve_permission", "edit_log", "release_agent",
				"change_policy");
		assertThat(mcpTools.rejectForbidden("approve_permission")).contains("read and oversight tools only");

		int code = cliRunner.execute(new String[] { "--home", home.toString(), "demo" });
		assertThat(code).isZero();
		ControlPlane plane = new ControlPlane(home);
		assertThat(plane.verifyLog().get("ok")).isEqualTo(true);
		assertThat(plane.healthLine().get("forecast_accuracy")).isEqualTo("not measured");
		assertThat(plane.requests().pending()).isNotEmpty();
		assertThat(plane.registry().consoleRegistry().get("unregistered").toString()).contains("ghost-delay");
		assertThat(plane.queue().snapshot().toString()).contains("log_hash");
		assertThat(plane.decisionLog().toString()).contains("log_hash");
	}

}

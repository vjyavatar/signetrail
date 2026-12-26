package dev.signetrail;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Path;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIf;

import dev.signetrail.control.ControlPlane;

class PythonLogCompatibilityTests {

	static boolean pythonDemoExists() {
		return Path.of("..", "var", "log.jsonl").toFile().isFile();
	}

	@Test
	@EnabledIf("pythonDemoExists")
	void springCanVerifyAPythonHashChain() {
		ControlPlane plane = new ControlPlane(Path.of("..", "var"));
		assertThat(plane.verifyLog().get("ok")).isEqualTo(true);
		assertThat(plane.registry().consoleRegistry().get("unregistered").toString()).contains("ghost-delay");
	}

}

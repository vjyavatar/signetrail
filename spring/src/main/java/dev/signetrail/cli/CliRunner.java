package dev.signetrail.cli;

import java.util.ArrayList;
import java.util.List;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.boot.ExitCodeGenerator;
import org.springframework.stereotype.Component;

import dev.signetrail.control.ControlPlane;
import dev.signetrail.json.JsonSupport;

@Component
public class CliRunner implements ApplicationRunner, ExitCodeGenerator {

	private final ControlPlane plane;
	private final boolean cliEnabled;
	private int exitCode;

	public CliRunner(ControlPlane plane, @Value("${signetrail.cli.enabled:true}") boolean cliEnabled) {
		this.plane = plane;
		this.cliEnabled = cliEnabled;
	}

	@Override
	public void run(ApplicationArguments args) {
		if (!cliEnabled) {
			return;
		}
		exitCode = execute(args.getSourceArgs());
	}

	@Override
	public int getExitCode() {
		return exitCode;
	}

	public int execute(String[] rawArgs) {
		try {
			return executeCommand(rawArgs);
		}
		catch (Exception ex) {
			System.err.println("Signetrail error: " + ex.getMessage());
			return 1;
		}
	}

	private int executeCommand(String[] rawArgs) {
		List<String> args = new ArrayList<>(List.of(rawArgs));
		args.removeIf(arg -> arg.startsWith("--spring.") || arg.startsWith("--signetrail."));
		String home = null;
		for (int i = 0; i < args.size(); i++) {
			if (("--home".equals(args.get(i)) || "-C".equals(args.get(i))) && i + 1 < args.size()) {
				home = args.get(i + 1);
				args.remove(i + 1);
				args.remove(i);
				break;
			}
		}
		ControlPlane active = home == null ? plane : new ControlPlane(java.nio.file.Path.of(home));
		String command = args.isEmpty() ? "help" : args.get(0);
		return switch (command) {
			case "help", "-h", "--help" -> {
				System.out.println(help());
				yield 0;
			}
			case "demo" -> {
				active.seedDemo();
				System.out.println("Signetrail Spring demo loaded.");
				System.out.println(JsonSupport.pretty(active.healthLine()));
				yield 0;
			}
			case "console", "status" -> {
				System.out.println(JsonSupport.pretty(command.equals("console") ? active.console() : active.healthLine()));
				yield 0;
			}
			case "verify" -> {
				var result = active.verifyLog();
				System.out.println(JsonSupport.pretty(result));
				yield Boolean.TRUE.equals(result.get("ok")) ? 0 : 2;
			}
			case "queue" -> {
				System.out.println(JsonSupport.pretty(active.queue().snapshot()));
				yield 0;
			}
			case "mcp" -> 0;
			default -> {
				System.err.println("Unknown command: " + command);
				System.out.println(help());
				yield 1;
			}
		};
	}

	private static String help() {
		return """
				Signetrail Spring 0.2.0
				Local Spring Boot CLI for AI agent oversight. Spring AI chat is optional and off by default.

				Usage:
				  java -jar signetrail-spring.jar [--home DIR] <command>
				  java -jar signetrail-spring.jar [--home DIR] mcp

				Commands:
				  demo       Reset local state and load the synthetic architect demo
				  console    Print the architect console snapshot
				  status     Print the health line
				  verify     Verify the hash-chained log
				  queue      Print the human review queue
				  mcp        Start the local read-only MCP server on stdio

				The MCP server exposes read and oversight tools only. It cannot approve permissions,
				edit the log, release an agent, or change policy.
				""";
	}

}

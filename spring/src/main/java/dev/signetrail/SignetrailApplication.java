package dev.signetrail;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.ConfigurableApplicationContext;

@SpringBootApplication
public class SignetrailApplication {

	public static void main(String[] args) {
		boolean mcp = false;
		for (int i = 0; i < args.length; i++) {
			if ("mcp".equals(args[i])) {
				mcp = true;
			}
			if (("--home".equals(args[i]) || "-C".equals(args[i])) && i + 1 < args.length) {
				System.setProperty("signetrail.home", args[i + 1]);
			}
		}
		if (mcp) {
			System.setProperty("signetrail.cli.enabled", "false");
			System.setProperty("spring.ai.mcp.server.enabled", "true");
			System.setProperty("spring.ai.mcp.server.stdio", "true");
			System.setProperty("spring.ai.mcp.server.name", "signetrail");
			System.setProperty("spring.ai.mcp.server.version", "0.2.0");
			System.setProperty("spring.main.banner-mode", "off");
			System.setProperty("logging.pattern.console", "");
			ConfigurableApplicationContext context = SpringApplication.run(SignetrailApplication.class, args);
			Runtime.getRuntime().addShutdownHook(new Thread(context::close));
			return;
		}
		System.exit(SpringApplication.exit(SpringApplication.run(SignetrailApplication.class, args)));
	}

}

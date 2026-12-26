package dev.signetrail;

import java.nio.file.Path;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

import dev.signetrail.control.ControlPlane;
import dev.signetrail.translation.Translator;

@Configuration
public class SignetrailConfig {

	@Bean
	Translator translator(@Value("${signetrail.home:}") String home) {
		Path resolved = ControlPlane.resolveHome(home);
		return new Translator(resolved.resolve("glossary.json"));
	}

}

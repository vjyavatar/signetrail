package dev.signetrail.ai;

import org.springframework.ai.chat.client.ChatClient;
import org.springframework.ai.chat.model.ChatModel;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Service;

import dev.signetrail.translation.Translator;

@Service
public class OptionalChatTranslator {

	private final Translator translator;
	private final ObjectProvider<ChatModel> chatModels;

	public OptionalChatTranslator(Translator translator, ObjectProvider<ChatModel> chatModels) {
		this.translator = translator;
		this.chatModels = chatModels;
	}

	public boolean modelAvailable() {
		return chatModels.getIfAvailable() != null;
	}

	public java.util.Map<String, Object> translate(String text, boolean enrich) {
		java.util.Map<String, Object> local = translator.translate(text);
		if (!enrich) {
			return local;
		}
		ChatModel model = chatModels.getIfAvailable();
		if (model == null) {
			throw new IllegalStateException("no chat model is configured");
		}
		String plain = ChatClient.create(model)
			.prompt()
			.system("Translate the agent message into plain English. Keep facts. Do not add advice.")
			.user(text == null ? "" : text)
			.call()
			.content();
		local.put("plain_english", plain);
		local.put("spring_ai_enriched", true);
		return local;
	}

}

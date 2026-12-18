package org.allma.runtime;

import com.google.ai.edge.litertlm.Backend;
import com.google.ai.edge.litertlm.BenchmarkInfo;
import com.google.ai.edge.litertlm.Content;
import com.google.ai.edge.litertlm.Contents;
import com.google.ai.edge.litertlm.Conversation;
import com.google.ai.edge.litertlm.ConversationConfig;
import com.google.ai.edge.litertlm.Engine;
import com.google.ai.edge.litertlm.EngineConfig;
import com.google.ai.edge.litertlm.ExperimentalFlags;
import com.google.ai.edge.litertlm.LogSeverity;
import com.google.ai.edge.litertlm.Message;
import com.google.ai.edge.litertlm.MessageCallback;
import com.google.ai.edge.litertlm.SamplerConfig;
import com.google.ai.edge.litertlm.ThinkingConfig;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.concurrent.ConcurrentLinkedQueue;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/** Text inference only. ALLMA supplies the prompt history and owns all storage. */
public final class LiteRTModel implements AutoCloseable {
    private final EngineConfig engineConfig;
    private Engine engine;

    public LiteRTModel(String path, String cacheDir, String accelerator, int context) {
        final Backend backend;
        switch (accelerator) {
            case "cpu": backend = new Backend.CPU(4, null); break;
            case "gpu": backend = new Backend.GPU(); break;
            default: throw new IllegalArgumentException("Unsupported LiteRT backend");
        }

        Engine.Companion.setNativeMinLogSeverity(LogSeverity.ERROR);
        ExperimentalFlags.INSTANCE.setEnableBenchmark(true);
        engineConfig = new EngineConfig(path, backend, null, null, context, null, cacheDir, null, null);
        engine = openEngine();
    }

    private Engine openEngine() {
        Engine fresh = new Engine(engineConfig);
        try {
            fresh.initialize();
            return fresh;
        } catch (RuntimeException error) {
            if (fresh.isInitialized()) fresh.close();
            throw error;
        }
    }

    public Run start(String prompt, int budget, int topK, double topP, double temperature, int seed)
            throws JSONException {
        JSONArray messages = new JSONArray(prompt);
        Contents instruction = null;
        List<Message> history = new ArrayList<>();
        for (int i = 0; i < messages.length() - 1; i++) {
            JSONObject message = messages.getJSONObject(i);
            String text = message.getString("content");
            switch (message.getString("role")) {
                case "system":
                    if (i != 0) throw new IllegalArgumentException("Misplaced system instruction");
                    instruction = Contents.Companion.of(text);
                    break;
                case "user": history.add(Message.Companion.user(text)); break;
                case "assistant": history.add(Message.Companion.model(text)); break;
                default: throw new IllegalArgumentException("Unsupported role");
            }
        }
        JSONObject last = messages.getJSONObject(messages.length() - 1);
        if (!"user".equals(last.getString("role"))) throw new IllegalArgumentException("Missing user turn");
        ThinkingConfig thinking = new ThinkingConfig(false);
        ConversationConfig configuration = new ConversationConfig(instruction, history,
                Collections.emptyList(), new SamplerConfig(topK, topP, temperature, seed),
                false, Collections.emptyList(), Collections.emptyMap(),
                null, false, budget, thinking, false, null, null, null);
        // LiteRT-LM 0.19.1 can retain LFM3's convolution state between
        // conversations on one engine. Start each turn with a fresh engine.
        if (engine == null) engine = openEngine();
        Conversation conversation = null;
        try {
            conversation = engine.createConversation(configuration);
            Run run = new Run(this, conversation);
            conversation.sendMessageAsync(Contents.Companion.of(last.getString("content")),
                    run, Collections.emptyMap(), null, null, null, budget, thinking, null);
            return run;
        } catch (RuntimeException error) {
            try {
                if (conversation != null) conversation.close();
            } finally {
                close();
            }
            throw error;
        }
    }

    @Override public void close() {
        if (engine != null) {
            Engine current = engine;
            engine = null;
            current.close();
        }
    }

    public static final class Run implements AutoCloseable, MessageCallback {
        private final LiteRTModel owner;
        private final Conversation conversation;
        private final ConcurrentLinkedQueue<String> chunks = new ConcurrentLinkedQueue<>();
        private volatile boolean done;
        private volatile String error;

        private Run(LiteRTModel owner, Conversation conversation) {
            this.owner = owner;
            this.conversation = conversation;
        }

        @Override public void onMessage(Message message) {
            for (Content content : message.getContents().getContents()) {
                if (content instanceof Content.Text) {
                    String text = ((Content.Text) content).getText();
                    if (!text.isEmpty()) chunks.add(text);
                }
            }
        }

        @Override public void onDone() { done = true; }

        @Override public void onError(Throwable failure) {
            error = failure.getClass().getSimpleName();
            done = true;
        }

        public boolean isDone() { return done; }
        public String take() { return chunks.poll(); }
        public String error() { return error; }
        public void cancel() { if (!done) conversation.cancelProcess(); }
        public BenchmarkInfo benchmark() { return conversation.getBenchmarkInfo(); }

        @Override public void close() {
            try {
                conversation.close();
            } finally {
                owner.close();
            }
        }
    }
}

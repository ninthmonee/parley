package com.ninthmonee.parley;

import android.Manifest;
import android.content.res.AssetManager;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.util.Base64;
import com.getcapacitor.JSObject;
import com.getcapacitor.PermissionState;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;
import org.vosk.Model;
import org.vosk.Recognizer;

/**
 * English speech recognition that runs entirely on the phone (Vosk), so
 * speaking practice works on phones without Google's speech service, offline
 * too. While it listens it also keeps the audio of the turn as a WAV clip,
 * which the app stores for playback and speaking-pace statistics.
 *
 * Events: "partial" {text}, "level" {level}. stop() resolves with
 * {text, audio (base64 WAV), mime, durationMs, pauses}.
 */
@CapacitorPlugin(
    name = "OfflineSpeech",
    permissions = { @Permission(alias = "microphone", strings = { Manifest.permission.RECORD_AUDIO }) }
)
public class OfflineSpeechPlugin extends Plugin {

    private static final String MODEL_ASSET = "vosk-en-us";
    private static final String MODEL_VERSION = "small-en-us-0.15";
    private static final int RATE = 16000;
    private static final int MAX_SECONDS = 180;

    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private volatile Model model;
    private volatile boolean running;
    private volatile Thread worker;
    private Recognizer recognizer;
    private AudioRecord audio;
    private ByteArrayOutputStream pcm;
    private final StringBuilder text = new StringBuilder();
    private long startedAt;
    private int pauses;

    @PluginMethod
    public void prepare(PluginCall call) {
        executor.execute(() -> {
            try {
                ensureModel();
                JSObject out = new JSObject();
                out.put("ready", true);
                out.put("permission", getPermissionState("microphone").toString());
                call.resolve(out);
            } catch (Exception e) {
                call.reject("离线语音模型加载失败：" + e.getMessage(), "model");
            }
        });
    }

    @PluginMethod
    public void start(PluginCall call) {
        if (getPermissionState("microphone") != PermissionState.GRANTED) {
            requestPermissionForAlias("microphone", call, "microphoneResult");
            return;
        }
        begin(call);
    }

    @PermissionCallback
    private void microphoneResult(PluginCall call) {
        if (getPermissionState("microphone") == PermissionState.GRANTED) {
            begin(call);
        } else {
            call.reject("需要允许使用麦克风", "permission");
        }
    }

    private void begin(PluginCall call) {
        executor.execute(() -> {
            try {
                finish(false);
                ensureModel();
                recognizer = new Recognizer(model, RATE);
                int min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
                audio = new AudioRecord(
                    MediaRecorder.AudioSource.VOICE_RECOGNITION,
                    RATE,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    Math.max(min, RATE * 2)
                );
                if (audio.getState() != AudioRecord.STATE_INITIALIZED) {
                    throw new IllegalStateException("麦克风被其他应用占用");
                }
                pcm = new ByteArrayOutputStream(RATE * 2 * 20);
                text.setLength(0);
                pauses = 0;
                audio.startRecording();
                startedAt = System.currentTimeMillis();
                running = true;
                worker = new Thread(this::loop, "parley-offline-speech");
                worker.start();
                call.resolve();
            } catch (Exception e) {
                release();
                call.reject(String.valueOf(e.getMessage()), "audio");
            }
        });
    }

    private void loop() {
        byte[] buffer = new byte[3200]; // 100 ms
        String lastPartial = "";
        int silentMs = 0;
        boolean spoke = false;
        long limit = (long) MAX_SECONDS * RATE * 2;
        while (running) {
            int n = audio.read(buffer, 0, buffer.length);
            if (n <= 0) continue;
            if (pcm.size() < limit) pcm.write(buffer, 0, n);
            double level = rms(buffer, n);
            notify("level", "level", Math.min(1.0, level * 6));
            // Pauses: half a second or more of quiet after the speaker started.
            if (level < 0.015) {
                silentMs += 100;
                if (spoke && silentMs == 500) pauses += 1;
            } else {
                silentMs = 0;
                spoke = true;
            }
            if (recognizer.acceptWaveForm(buffer, n)) {
                append(field(recognizer.getResult(), "text"));
                lastPartial = "";
                notify("partial", "text", text.toString().trim());
            } else {
                String partial = field(recognizer.getPartialResult(), "partial");
                if (!partial.equals(lastPartial)) {
                    lastPartial = partial;
                    notify("partial", "text", (text + " " + partial).trim());
                }
            }
        }
    }

    @PluginMethod
    public void stop(PluginCall call) {
        executor.execute(() -> {
            try {
                if (recognizer == null) {
                    call.resolve(new JSObject().put("text", ""));
                    return;
                }
                halt();
                append(field(recognizer.getFinalResult(), "text"));
                byte[] samples = pcm.toByteArray();
                JSObject out = new JSObject();
                out.put("text", text.toString().trim());
                out.put("mime", "audio/wav");
                out.put("durationMs", samples.length / 2 * 1000L / RATE);
                out.put("pauses", pauses);
                out.put("audio", samples.length > RATE / 5 ? Base64.encodeToString(wav(samples), Base64.NO_WRAP) : "");
                release();
                call.resolve(out);
            } catch (Exception e) {
                release();
                call.reject(String.valueOf(e.getMessage()), "audio");
            }
        });
    }

    /** Transcribe a 16 kHz mono 16-bit WAV given as base64 (self-test, re-transcribing a clip). */
    @PluginMethod
    public void transcribe(PluginCall call) {
        String b64 = call.getString("audio");
        if (b64 == null) {
            call.reject("audio is required");
            return;
        }
        executor.execute(() -> {
            try {
                ensureModel();
                byte[] wav = Base64.decode(b64, Base64.DEFAULT);
                int offset = wav.length > 44 && new String(wav, 0, 4).equals("RIFF") ? 44 : 0;
                try (Recognizer r = new Recognizer(model, RATE)) {
                    StringBuilder out = new StringBuilder();
                    for (int i = offset; i < wav.length; i += 3200) {
                        int n = Math.min(3200, wav.length - i);
                        byte[] chunk = new byte[n];
                        System.arraycopy(wav, i, chunk, 0, n);
                        if (r.acceptWaveForm(chunk, n)) out.append(' ').append(field(r.getResult(), "text"));
                    }
                    out.append(' ').append(field(r.getFinalResult(), "text"));
                    call.resolve(new JSObject().put("text", out.toString().trim().replaceAll("\\s+", " ")));
                }
            } catch (Exception e) {
                call.reject(String.valueOf(e.getMessage()), "model");
            }
        });
    }

    @PluginMethod
    public void cancel(PluginCall call) {
        executor.execute(() -> {
            finish(false);
            call.resolve();
        });
    }

    @Override
    protected void handleOnPause() {
        super.handleOnPause();
        executor.execute(() -> finish(false));
    }

    @Override
    protected void handleOnDestroy() {
        finish(false);
        executor.shutdown();
        super.handleOnDestroy();
    }

    private void finish(boolean keep) {
        halt();
        if (!keep) release();
    }

    private void halt() {
        running = false;
        Thread t = worker;
        worker = null;
        if (t != null) {
            try {
                t.join(1500);
            } catch (InterruptedException ignored) {
                Thread.currentThread().interrupt();
            }
        }
        if (audio != null) {
            try {
                audio.stop();
            } catch (IllegalStateException ignored) {}
        }
    }

    private void release() {
        if (audio != null) {
            audio.release();
            audio = null;
        }
        if (recognizer != null) {
            recognizer.close();
            recognizer = null;
        }
        pcm = null;
    }

    private void append(String part) {
        part = part == null ? "" : part.trim();
        if (part.isEmpty()) return;
        if (text.length() > 0) text.append(' ');
        text.append(part);
    }

    private void notify(String event, String key, Object value) {
        JSObject data = new JSObject();
        data.put(key, value);
        notifyListeners(event, data);
    }

    private static String field(String json, String key) {
        try {
            return new JSONObject(json).optString(key, "");
        } catch (Exception e) {
            return "";
        }
    }

    private static double rms(byte[] buffer, int n) {
        ByteBuffer bb = ByteBuffer.wrap(buffer, 0, n).order(ByteOrder.LITTLE_ENDIAN);
        double sum = 0;
        int count = n / 2;
        for (int i = 0; i < count; i++) {
            double s = bb.getShort() / 32768.0;
            sum += s * s;
        }
        return count == 0 ? 0 : Math.sqrt(sum / count);
    }

    private static byte[] wav(byte[] samples) {
        ByteBuffer header = ByteBuffer.allocate(44).order(ByteOrder.LITTLE_ENDIAN);
        header.put("RIFF".getBytes()).putInt(36 + samples.length).put("WAVE".getBytes());
        header.put("fmt ".getBytes()).putInt(16).putShort((short) 1).putShort((short) 1);
        header.putInt(RATE).putInt(RATE * 2).putShort((short) 2).putShort((short) 16);
        header.put("data".getBytes()).putInt(samples.length);
        byte[] out = new byte[44 + samples.length];
        System.arraycopy(header.array(), 0, out, 0, 44);
        System.arraycopy(samples, 0, out, 44, samples.length);
        return out;
    }

    /** The model ships in the APK's assets; unpack it once to app storage, where Vosk can open it. */
    private synchronized void ensureModel() throws IOException {
        if (model != null) return;
        File dir = new File(getContext().getFilesDir(), MODEL_ASSET);
        File marker = new File(dir, ".version");
        if (!marker.exists() || !MODEL_VERSION.equals(read(marker))) {
            deleteTree(dir);
            copyAssets(getContext().getAssets(), MODEL_ASSET, dir);
            try (OutputStream o = new FileOutputStream(marker)) {
                o.write(MODEL_VERSION.getBytes());
            }
        }
        model = new Model(dir.getAbsolutePath());
    }

    private static void copyAssets(AssetManager assets, String path, File target) throws IOException {
        String[] children = assets.list(path);
        if (children == null || children.length == 0) {
            target.getParentFile().mkdirs();
            try (InputStream in = assets.open(path); OutputStream out = new FileOutputStream(target)) {
                byte[] buf = new byte[65536];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
            return;
        }
        target.mkdirs();
        for (String child : children) copyAssets(assets, path + "/" + child, new File(target, child));
    }

    private static String read(File f) {
        try (InputStream in = new java.io.FileInputStream(f)) {
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] buf = new byte[256];
            int n;
            while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            return out.toString().trim();
        } catch (IOException e) {
            return "";
        }
    }

    private static void deleteTree(File f) {
        File[] children = f.listFiles();
        if (children != null) for (File c : children) deleteTree(c);
        f.delete();
    }
}

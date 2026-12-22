package org.allma.voice;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;

/** Android playback focus for both platform and natural ALLMA voices. */
public final class VoiceFocus {
    public interface Events { void onLoss(int generation); }
    private final AudioManager manager;
    private final Events events;
    private AudioFocusRequest modern;
    private AudioManager.OnAudioFocusChangeListener listener;

    public VoiceFocus(Context context, Events events) {
        manager = context.getSystemService(AudioManager.class);
        this.events = events;
    }

    public synchronized boolean acquire(int generation) {
        release();
        if (manager == null) return false;
        listener = change -> { if (change < 0) events.onLoss(generation); };
        int result;
        if (Build.VERSION.SDK_INT >= 26) {
            AudioAttributes attributes = new AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build();
            modern = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
                    .setAudioAttributes(attributes).setWillPauseWhenDucked(true)
                    .setOnAudioFocusChangeListener(listener, new Handler(Looper.getMainLooper())).build();
            result = manager.requestAudioFocus(modern);
        } else {
            result = manager.requestAudioFocus(listener, AudioManager.STREAM_MUSIC,
                    AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK);
        }
        if (result != AudioManager.AUDIOFOCUS_REQUEST_GRANTED) {
            listener = null;
            modern = null;
            return false;
        }
        return true;
    }

    public synchronized void release() {
        if (listener == null || manager == null) return;
        if (Build.VERSION.SDK_INT >= 26 && modern != null) manager.abandonAudioFocusRequest(modern);
        else manager.abandonAudioFocus(listener);
        listener = null;
        modern = null;
    }
}

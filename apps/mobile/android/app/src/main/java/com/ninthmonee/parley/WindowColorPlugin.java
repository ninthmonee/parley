package com.ninthmonee.parley;

import android.graphics.Color;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

/**
 * Paints the window behind the status and navigation bars in the page colour.
 * On WebViews older than 140 Capacitor pads the page natively, so those strips
 * show the window background; without this they stay light in a dark theme.
 */
@CapacitorPlugin(name = "WindowColor")
public class WindowColorPlugin extends Plugin {

    @PluginMethod
    public void set(PluginCall call) {
        String color = call.getString("color");
        if (color == null) {
            call.reject("color is required");
            return;
        }
        final int value;
        try {
            value = Color.parseColor(color);
        } catch (IllegalArgumentException e) {
            call.reject("invalid color " + color);
            return;
        }
        getActivity().runOnUiThread(() -> {
            getActivity().getWindow().getDecorView().setBackgroundColor(value);
            call.resolve();
        });
    }
}

package local.realrun.sessionprobe;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.widget.TextView;

/** Offline fixture. Only one local boolean persists across Android restarts. */
public final class SessionProbe extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        SharedPreferences prefs = getSharedPreferences("session", MODE_PRIVATE);
        if (getIntent().hasExtra("ready")) {
            prefs.edit().putBoolean("ready", getIntent().getBooleanExtra("ready", false)).commit();
        }
        if (!prefs.getBoolean("ready", false)) {
            startActivity(new Intent(this, LoginActivity.class));
            finish();
            return;
        }
        TextView view = new TextView(this);
        view.setText("Test session ready");
        setContentView(view);
    }

    public static final class LoginActivity extends Activity {
        @Override public void onCreate(Bundle state) {
            super.onCreate(state);
            TextView view = new TextView(this);
            view.setText("Test session expired");
            setContentView(view);
        }
    }
}

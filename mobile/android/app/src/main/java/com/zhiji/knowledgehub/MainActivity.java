package com.zhiji.knowledgehub;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override public void onCreate(Bundle state) {
        registerPlugin(KnowledgeStore.class);
        super.onCreate(state);
        if (getBridge() == null) return;
        android.view.View content = findViewById(android.R.id.content);
        androidx.core.view.WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        androidx.core.view.ViewCompat.setOnApplyWindowInsetsListener(content, (view, insets) -> {
            int types = androidx.core.view.WindowInsetsCompat.Type.systemBars()
                | androidx.core.view.WindowInsetsCompat.Type.displayCutout()
                | androidx.core.view.WindowInsetsCompat.Type.ime();
            androidx.core.graphics.Insets space = insets.getInsets(types);
            view.setPadding(space.left, space.top, space.right, space.bottom);
            return androidx.core.view.WindowInsetsCompat.CONSUMED;
        });
        androidx.core.view.ViewCompat.requestApplyInsets(content);
        getOnBackPressedDispatcher().addCallback(this, new androidx.activity.OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() {
                getBridge().getWebView().evaluateJavascript(
                    "Boolean(window.zhijiBack && window.zhijiBack())",
                    handled -> { if (!"true".equals(handled)) finish(); });
            }
        });
    }
}


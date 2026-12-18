package com.zhiji.knowledgehub;

import android.os.Bundle;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override public void onCreate(Bundle state) {
        if(protectedLibrary())getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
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
                if(cover!=null){finish();return;}
                getBridge().getWebView().evaluateJavascript(
                    "Boolean(window.zhijiBack && window.zhijiBack())",
                    handled -> { if (!"true".equals(handled)) finish(); });
            }
        });
    }
    private final java.util.ArrayList<Runnable> afterUnlock=new java.util.ArrayList<>();
    private final java.util.ArrayList<Runnable> afterCancel=new java.util.ArrayList<>();
    private final java.util.ArrayList<Runnable> coldReads=new java.util.ArrayList<>();
    boolean accessible(){return !isFinishing()&&!isDestroyed()&&(!protectedLibrary()||unlocked);}
    void readWhenUnlocked(Runnable action){
        runOnUiThread(()->{
            if(accessible())action.run();
            else if(!isFinishing()&&!isDestroyed()){
                coldReads.add(action);
                shield();
            }
        });
    }
    private void settle(boolean success){
        java.util.ArrayList<Runnable> callbacks=new java.util.ArrayList<>(success?afterUnlock:afterCancel);
        afterUnlock.clear();afterCancel.clear();
        if(success){callbacks.addAll(coldReads);coldReads.clear();}
        for(Runnable callback:callbacks)callback.run();
    }
    void whenAccessible(Runnable action,Runnable cancelled){
        runOnUiThread(()->{
            if(accessible()){action.run();return;}
            if(isFinishing()||isDestroyed()){cancelled.run();return;}
            afterUnlock.add(action);afterCancel.add(cancelled);shield();if(!checking)authenticate();
        });
    }
    private android.widget.FrameLayout cover;
    private boolean checking=false;
    private volatile boolean unlocked=false;
    private com.getcapacitor.PluginCall pending;
    private static final int CREDENTIAL=7312;
    boolean protectedLibrary(){return getSharedPreferences("privacy",MODE_PRIVATE).getBoolean("lock",false);}
    @Override public void onStart(){
        super.onStart();
        if(protectedLibrary() && !unlocked){shield();if(!checking)authenticate();}
    }
    @Override public void onStop(){
        if(protectedLibrary()){unlocked=false;shield();}
        super.onStop();
    }
    private void shield(){
        getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        if(cover!=null)return;
        cover=new android.widget.FrameLayout(this);
        cover.setBackgroundColor(android.graphics.Color.rgb(35,53,45));cover.setClickable(true);
        android.widget.Button button=new android.widget.Button(this);button.setText("解锁知己");button.setOnClickListener(v->authenticate());
        cover.addView(button,new android.widget.FrameLayout.LayoutParams(-2,-2,android.view.Gravity.CENTER));
        addContentView(cover,new android.view.ViewGroup.LayoutParams(-1,-1));
        if(getBridge()!=null)getBridge().getWebView().setVisibility(android.view.View.INVISIBLE);
    }
    void changeProtection(com.getcapacitor.PluginCall call){
        if(checking){call.reject("正在验证身份");return;}
        pending=call;authenticate();
    }
    android.content.Intent credentialIntent(){
        android.app.KeyguardManager manager=(android.app.KeyguardManager)getSystemService(KEYGUARD_SERVICE);
        return manager.createConfirmDeviceCredentialIntent("知己","验证系统锁屏凭据后访问本机资料");
    }
    private void authenticate(){
        if(checking)return;
        android.content.Intent intent=credentialIntent();
        if(intent==null){
            if(pending!=null)pending.reject("请先设置系统锁屏密码");
            pending=null;
            if(protectedLibrary())settle(false);
            return;
        }
        checking=true;startActivityForResult(intent,CREDENTIAL);
    }
    @Override protected void onActivityResult(int request,int result,android.content.Intent data){
        if(request!=CREDENTIAL){super.onActivityResult(request,result,data);return;}
        checking=false;
        if(result==RESULT_OK){
            unlocked=true;
            if(pending!=null){
                boolean enabled=pending.getBoolean("enabled",false);
                getSharedPreferences("privacy",MODE_PRIVATE).edit().putBoolean("lock",enabled).apply();
                com.getcapacitor.JSObject r=new com.getcapacitor.JSObject();r.put("enabled",enabled);pending.resolve(r);
            }
            if(cover!=null){((android.view.ViewGroup)cover.getParent()).removeView(cover);cover=null;}
            if(getBridge()!=null)getBridge().getWebView().setVisibility(android.view.View.VISIBLE);
            if(protectedLibrary())getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
            else getWindow().clearFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
            settle(true);
        }else{
            if(pending!=null)pending.reject("已取消身份验证");
            settle(false);
        }
        pending=null;
    }
}

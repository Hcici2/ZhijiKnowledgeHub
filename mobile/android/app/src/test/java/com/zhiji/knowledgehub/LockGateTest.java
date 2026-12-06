package com.zhiji.knowledgehub;

import android.app.Activity;
import android.content.Context;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.FrameLayout;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.Robolectric;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
public class LockGateTest {
    // Host test of the Activity gate only. The physical keyguard and recents UI are device checks.
    public static class Host extends MainActivity {
        FrameLayout overlay;
        @Override public void addContentView(View view,ViewGroup.LayoutParams params){
            if(overlay==null)overlay=new FrameLayout(this);
            overlay.addView(view,params);
        }
    }
    @Test public void pickerCallbackRequiresAuthenticationAndCancelDoesNotWrite(){
        Host activity=Robolectric.buildActivity(Host.class).get();
        activity.getSharedPreferences("privacy",Context.MODE_PRIVATE).edit().putBoolean("lock",true).commit();
        int[] calls={0,0};
        activity.whenAccessible(()->calls[0]++,()->calls[1]++);
        assertArrayEquals(new int[]{0,0},calls);
        assertTrue((activity.getWindow().getAttributes().flags&WindowManager.LayoutParams.FLAG_SECURE)!=0);
        activity.onActivityResult(7312,Activity.RESULT_CANCELED,null);
        assertArrayEquals(new int[]{0,1},calls);
        activity.whenAccessible(()->calls[0]++,()->calls[1]++);
        activity.onActivityResult(7312,Activity.RESULT_OK,null);
        assertArrayEquals(new int[]{1,1},calls);
        activity.whenAccessible(()->calls[0]++,()->calls[1]++);
        assertArrayEquals(new int[]{2,1},calls);
    }
}

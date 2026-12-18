package com.zhiji.knowledgehub;

import android.content.Context;
import android.database.sqlite.SQLiteOpenHelper;
import com.getcapacitor.*;
import org.json.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.*;
import java.util.UUID;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class SaveGuardTest {
    static class Call extends PluginCall {
        boolean saved;
        String error;
        Call(JSObject args){ super(null,"KnowledgeStore","test","write",args); }
        @Override public void resolve(JSObject response){ saved=true; }
        @Override public void reject(String message, String code, Exception ex, JSObject data){ error=message; }
    }
    static Call save(KnowledgeStore store,JSONObject row,Object expected) throws Exception {
        JSObject data=new JSObject();
        data.put("notes",new JSONArray().put(row));
        data.put("expectedNote",expected);
        Call call=new Call(data);
        store.write(call);
        return call;
    }
    @Test public void rejectStaleDraftInsideWriteTransaction() throws Exception {
        Context ctx=RuntimeEnvironment.getApplication();
        LockGateTest.Host ui=Robolectric.buildActivity(LockGateTest.Host.class).get();
        KnowledgeStore store=new KnowledgeStore(){
            @Override public Context getContext(){return ctx;}
            @Override public MainActivity getActivity(){return ui;}
        };
        try(SQLiteOpenHelper db=Desk.database(ctx)){
            java.lang.reflect.Field field=KnowledgeStore.class.getDeclaredField("helper");
            field.setAccessible(true);field.set(store,db);
            String id=UUID.randomUUID().toString();
            JSONObject orig=LanTest.note(id,"原文");
            JSONObject remote=LanTest.note(id,"异端同秒修改");
            JSONObject mine=LanTest.note(id,"本地未提交");
            ui.getSharedPreferences("privacy",Context.MODE_PRIVATE).edit().putBoolean("lock",true).commit();
            assertFalse(save(store,orig,JSONObject.NULL).saved);
            assertNull(Vault.previous(db.getReadableDatabase(),id));
            ui.onActivityResult(7312,android.app.Activity.RESULT_OK,null);
            assertTrue(save(store,orig,JSONObject.NULL).saved);
            assertTrue(save(store,remote,orig).saved);
            assertFalse(save(store,mine,orig).saved);
            assertFalse(save(store,mine,JSONObject.NULL).saved);
            assertEquals("异端同秒修改",new JSONObject(Vault.previous(db.getReadableDatabase(),id)).getString("body"));
            assertEquals(1,Vault.revisions(db.getReadableDatabase(),id).length());
            JSONObject second=LanTest.note(UUID.randomUUID().toString(),"第二条");
            JSObject batch=new JSObject();
            batch.put("notes",new JSONArray().put(second).put(mine));
            batch.put("expectedNotes",new JSONArray().put(JSONObject.NULL).put(orig));
            Call failed=new Call(batch);
            store.write(failed);
            assertFalse(failed.saved);
            assertNull(Vault.previous(db.getReadableDatabase(),second.getString("id")));
            assertTrue(save(store,mine,remote).saved);
            assertEquals(2,Vault.revisions(db.getReadableDatabase(),id).length());
        }
    }
}

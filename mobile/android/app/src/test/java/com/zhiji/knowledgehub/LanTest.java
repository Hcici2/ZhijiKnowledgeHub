package com.zhiji.knowledgehub;

import android.content.Context;
import android.database.sqlite.SQLiteDatabase;
import java.io.*;
import java.nio.file.*;
import java.util.*;
import org.json.*;
import org.junit.*;
import org.junit.runner.RunWith;
import org.robolectric.*;
import org.robolectric.annotation.*;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class LanTest {
    static JSONObject note(String id,String body)throws Exception{
        return new JSONObject().put("id",id).put("body",body).put("title","同步演练").put("category","学习").put("tags","合成").put("created",100000).put("updated",200000).put("deleted",0);
    }
    @Test public void queueAndBusinessWriteRollbackTogether()throws Exception{
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.install(db);String id=UUID.randomUUID().toString();
            db.beginTransaction();try{db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,note(id,"离线").toString()});assertTrue(LanSync.prepare(db).has("push"));}finally{db.endTransaction();}
            assertFalse(LanSync.prepare(db).has("push"));
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,note(id,"离线").toString()});
            assertEquals(LanSync.prepare(db).toString(),LanSync.prepare(db).toString());
        }
    }
    @Test public void windowsTlsRoundTrip()throws Exception{
        String path=System.getenv("ZH_LAN_FIXTURE");Assume.assumeNotNull(path);
        String invite=new String(Files.readAllBytes(Paths.get(path,"invite")),"UTF-8").trim();
        Context ctx=RuntimeEnvironment.getApplication();
        try(SQLiteDatabase db=VaultTest.library()){
            JSONObject pair=new JSONObject().put("op","pair").put("invite",invite);
            LanSync.action(ctx,db,pair);
            String id=UUID.randomUUID().toString();JSONObject n=note(id,"手机离线写入");
            byte[] media=new byte[153001];new Random(14).nextBytes(media);
            String hash=Vault.ingest(db,new ByteArrayInputStream(media));
            n.put("files",new JSONArray().put(new JSONObject().put("hash",hash).put("name","synthetic.bin").put("id",UUID.randomUUID().toString())));
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,n.toString()});
            Desk.command(db,"task",new JSONObject().put("title","合成任务").put("note",id),new Desk.Clock(123456,50,1));
            Desk.command(db,"review",new JSONObject().put("day","2026-12-07").put("body","合成回顾"),new Desk.Clock(123460,54,1));
            JSONObject sync=new JSONObject().put("op","exchange");
            LanSync.action(ctx,db,sync);
            JSONObject fromPc=new JSONObject(Vault.previous(db,"12345678-1234-4123-a123-123456789012"));
            assertEquals("电脑写入",fromPc.getString("body"));
            String pcHash=fromPc.getJSONArray("files").getJSONObject(0).getString("hash");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();Vault.stream(db,pcHash,bytes);assertEquals(140000,bytes.size());
            LanSync.action(ctx,db,sync);
            assertEquals(0,LanSync.action(ctx,db,new JSONObject()).getInt("pending"));
        }
    }
}

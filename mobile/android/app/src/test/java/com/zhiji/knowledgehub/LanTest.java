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
@Config(sdk=28,manifest=Config.NONE,shadows=LanCredentialsTest.KeyFixture.class,instrumentedPackages="com.zhiji.knowledgehub")
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class LanTest {
    @Before public void installTestKey(){LanCredentialsTest.KeyFixture.reset();}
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
    @Test public void localUnpairWorksOfflineAndPreservesLibraryData()throws Exception{
        Context ctx=RuntimeEnvironment.getApplication();
        ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE).edit().clear().commit();
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.install(db);LanObjects.install(db);
            String id=UUID.randomUUID().toString();
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,note(id,"保留离线正文").toString()});
            Vault.remember(db,id,note(id,"历史版本正文").toString());
            Desk.command(db,"task",new JSONObject().put("title","保留任务").put("note",id),new Desk.Clock(10000,10,1));
            LanSync.set(db,"library","11111111-1111-4111-a111-111111111111");
            ctx.getSharedPreferences("lan-identity",Context.MODE_PRIVATE).edit().putString("key","3".repeat(64)).commit();
            // Simulate existing pairing pointing to an unreachable private LAN port
            ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE).edit()
                .putString("host","192.168.254.254").putInt("port",1).putString("pin","0".repeat(64))
                .putString("device","dev-1").putString("token","tok-1").putBoolean("auto",true).commit();
            // Remote forget must fail clearly without silently dropping credentials
            try{
                LanSync.action(ctx,db,new JSONObject().put("op","forget"));
                fail("expected unreachable host failure");
            }catch(IOException expected){
                assertTrue(expected.getMessage().contains("未能撤销电脑端授权"));
            }
            assertEquals("192.168.254.254",LanSync.action(ctx,db,new JSONObject().put("op","status")).getString("peer"));
            // Explicit local-only unpair succeeds offline and keeps all notes, history, tasks, and library binding
            JSONObject local=LanSync.action(ctx,db,new JSONObject().put("op","forgetLocal"));
            assertEquals("local_only",local.getString("unpairMode"));
            assertFalse(local.getBoolean("remoteRevoked"));
            assertTrue(local.getBoolean("localCleared"));
            assertEquals("",local.getString("peer"));
            assertEquals("11111111-1111-4111-a111-111111111111",LanSync.get(db,"library",""));
            assertEquals("保留离线正文",new JSONObject(Vault.previous(db,id)).getString("body"));
            assertEquals(1,Vault.revisions(db,id).length());
            assertEquals(1,Desk.all(db).length());
            assertTrue(local.getLong("pending")>=2);
        }
    }
    @Test public void rejectsIncompatibleProtocolAndUnsafeAddresses()throws Exception{
        Context ctx=RuntimeEnvironment.getApplication();
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.install(db);
            String id=UUID.randomUUID().toString();
            JSONObject req=new JSONObject().put("protocol",1).put("checkpoint",0);
            JSONObject badReply=new JSONObject().put("protocol",2).put("changes",new JSONArray().put(new JSONObject().put("seq",1).put("doc",note(id,"不应写入"))));
            try{LanSync.receive(db,req,badReply);fail("expected protocol rejection");}
            catch(IOException expected){assertTrue(expected.getMessage().contains("协议"));}
            assertNull(Vault.previous(db,id));
            assertEquals("0",LanSync.get(db,"checkpoint","0"));
            // Reject public IP, loopback, invalid port, bad fingerprint, malformed invite
            for(String[] bad:new String[][]{
                {"8.8.8.8","38463","a".repeat(64)},
                {"127.0.0.1","38463","a".repeat(64)},
                {"192.168.1.2","0","a".repeat(64)},
                {"192.168.1.2","38463","not-a-sha256"}
            }){
                try{LanSync.request(bad[0],Integer.parseInt(bad[1]),bad[2],"/pair","",new JSONObject());fail();}
                catch(IOException expected){}
            }
            try{LanSync.action(ctx,db,new JSONObject().put("op","pair").put("invite","ZH1|192.168.1.2|38463|"+"a".repeat(64)+"|"));fail();}
            catch(IOException expected){}
            // Verify shared objects synced into lan_meta are exposed to mobile UI
            LanSync.set(db,"shared/cat-1",new JSONObject().put("id","cat-1").put("kind","category").put("deleted",0).put("value",new JSONObject().put("name","项目研究")).toString());
            LanSync.set(db,"shared/tpl-1",new JSONObject().put("id","tpl-1").put("kind","template").put("deleted",0).put("value",new JSONObject().put("name","周报模板").put("content","本周进展")).toString());
            JSONArray shared=LanObjects.shared(db);
            assertEquals(2,shared.length());
        }
    }
    @Test public void historyOnlyFileIsDeferredWhenNetworkUnknown() throws Exception {
        Context app=RuntimeEnvironment.getApplication();
        Context unknown=new android.content.ContextWrapper(app){
            @Override public Object getSystemService(String name){
                if(Context.CONNECTIVITY_SERVICE.equals(name))return null;
                return super.getSystemService(name);
            }
        };
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.install(db);LanObjects.install(db);
            String id=UUID.randomUUID().toString();
            String hash=Vault.ingest(db,new ByteArrayInputStream(new byte[90000]));
            JSONObject file=new JSONObject().put("id",UUID.randomUUID().toString()).put("hash",hash).put("name","archive.bin");
            Vault.remember(db,id,note(id,"历史").put("files",new JSONArray().put(file)).toString());
            String op=LanObjects.prepare(db).getJSONObject("push").getString("op");
            try{
                LanObjects.sync(unknown,db,app.getSharedPreferences("only-history",Context.MODE_PRIVATE));
                fail("must defer before connecting");
            }catch(LanSync.WifiRequiredException expected){ }
            assertFalse(LanSync.isOnWifi(unknown));
            assertEquals(op,LanObjects.prepare(db).getJSONObject("push").getString("op"));
        }
    }
    @Test public void windowsTlsRoundTrip()throws Exception{
        String path=System.getenv("ZH_LAN_FIXTURE");Assume.assumeNotNull(path);
        String invite=new String(Files.readAllBytes(Paths.get(path,"invite")),"UTF-8").trim();
        String[] parts=invite.split("\\|",-1);
        Context ctx=RuntimeEnvironment.getApplication();
        ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE).edit().clear().commit();
        try(SQLiteDatabase db=VaultTest.library()){
            // Negative TLS pin & wrong code checks against live Windows HTTPS listener
            String wrongPin=(parts[3].startsWith("a")?"b":"a")+parts[3].substring(1);
            try{
                LanSync.action(ctx,db,new JSONObject().put("op","pair").put("invite","ZH1|"+parts[1]+"|"+parts[2]+"|"+wrongPin+"|"+parts[4]));
                fail("expected TLS pin rejection");
            }catch(Exception expected){}
            try{
                LanSync.action(ctx,db,new JSONObject().put("op","pair").put("invite","ZH1|"+parts[1]+"|"+parts[2]+"|"+parts[3]+"|wrong-code"));
                fail("expected wrong code rejection");
            }catch(IOException expected){assertTrue(expected.getMessage().contains("403"));}
            JSONObject pair=new JSONObject().put("op","pair").put("invite",invite);
            // A mismatched local library must not consume the valid invitation.
            try(SQLiteDatabase other=VaultTest.library()){
                LanSync.install(other);
                LanSync.set(other,"library",UUID.randomUUID().toString());
                try{LanSync.action(ctx,other,pair);fail("expected different library rejection");}
                catch(IOException rejected){assertTrue(rejected.getMessage().contains("资料库"));}
                assertFalse(ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE).contains("host"));
            }
            JSONObject connected=LanSync.action(ctx,db,pair);
            assertEquals("0",connected.getString("last"));
            android.content.SharedPreferences prefs=ctx.getSharedPreferences("lan-peer-v1",Context.MODE_PRIVATE);
            String originalLibrary=LanSync.get(db,"library","");
            assertTrue(prefs.edit().putInt("port",0).commit());
            LanSync.set(db,"library","another-library");
            assertFalse(LanSync.verifyAndRelocate(db,prefs,parts[1],Integer.parseInt(parts[2])));
            assertEquals(0,prefs.getInt("port",-1));
            LanSync.set(db,"library",originalLibrary);
            assertTrue(LanSync.verifyAndRelocate(db,prefs,parts[1],Integer.parseInt(parts[2])));
            assertEquals(Integer.parseInt(parts[2]),prefs.getInt("port",-1));
            assertEquals("0",LanSync.get(db,"last","0"));
            String id=UUID.randomUUID().toString();JSONObject n=note(id,"手机离线写入");
            byte[] media=new byte[153001];new Random(14).nextBytes(media);
            String hash=Vault.ingest(db,new ByteArrayInputStream(media));
            n.put("files",new JSONArray().put(new JSONObject().put("hash",hash).put("name","synthetic.bin").put("id",UUID.randomUUID().toString())));
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,n.toString()});
            Desk.command(db,"task",new JSONObject().put("title","合成任务").put("note",id),new Desk.Clock(123456,50,1));
            Desk.command(db,"review",new JSONObject().put("day","2026-12-07").put("body","合成回顾"),new Desk.Clock(123460,54,1));
            JSONObject sync=new JSONObject().put("op","exchange");
            if(!LanSync.isOnWifi(ctx)){
                try { LanSync.action(ctx,db,sync); fail("expected Wi-Fi deferral"); }
                catch(LanSync.WifiRequiredException expected){ }
                LanSync.action(ctx,db,new JSONObject().put("op","settings").put("wifiOnlyAttachments",false));
            }
            LanSync.action(ctx,db,sync);
            JSONObject fromPc=new JSONObject(Vault.previous(db,"12345678-1234-4123-a123-123456789012"));
            assertEquals("电脑写入",fromPc.getString("body"));
            String pcHash=fromPc.getJSONArray("files").getJSONObject(0).getString("hash");
            ByteArrayOutputStream bytes=new ByteArrayOutputStream();Vault.stream(db,pcHash,bytes);assertEquals(140000,bytes.size());
            LanSync.action(ctx,db,sync);
            assertEquals(0,LanSync.action(ctx,db,new JSONObject()).getInt("pending"));
            // Verify remote unpair clears both ends and preserves local notes
            JSONObject unpair=LanSync.action(ctx,db,new JSONObject().put("op","forget"));
            assertEquals("remote_and_local",unpair.getString("unpairMode"));
            assertTrue(unpair.getBoolean("remoteRevoked"));
            assertEquals("",unpair.getString("peer"));
            assertEquals("电脑写入",new JSONObject(Vault.previous(db,"12345678-1234-4123-a123-123456789012")).getString("body"));
        }
    }
}

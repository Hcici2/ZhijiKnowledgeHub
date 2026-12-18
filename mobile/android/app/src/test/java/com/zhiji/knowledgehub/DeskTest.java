package com.zhiji.knowledgehub;

import android.database.sqlite.SQLiteDatabase;
import org.json.*;
import java.io.*;
import java.util.Arrays;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.SQLiteMode;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class DeskTest {
    @Test public void timerProjectionKeepsRejectedIntervalsButUsesOnlyAcceptedTime()throws Exception{
        try(SQLiteDatabase db=VaultTest.library()){
            LanSync.install(db);
            LanObjects.install(db);
            Desk.Clock clock=new Desk.Clock(30000,5000,1);
            Desk.command(db,"task",new JSONObject().put("title","合成任务"),clock);
            String task=Desk.all(db).getJSONObject(0).getString("id");
            JSONObject args=new JSONObject().put("id",task);
            Desk.command(db,"start",args,clock);
            String id=Desk.active(db).getString("id");
            args.put("run",id);
            clock.wall+=4500;clock.elapsed+=4500;
            Desk.command(db,"end",args,clock);
            JSONObject original=Desk.find(db,id);
            db.delete("obj_queue",null,null);
            LanSync.set(db,"applying","1");
            // A conflicting upload has already been acknowledged and dequeued.
            LanObjects.acknowledge(db,new JSONObject().put("doc",original).put("op","a").put("base",0),
                    new JSONObject().put("op","a").put("conflict",true).put("seq",0));
            assertTrue(Desk.find(db,id).optBoolean("statisticsHeld"));
            assertEquals(4500,Desk.find(db,id).getLong("worked"));
            JSONObject accepted=new JSONObject(original.toString()).put("adjudicated","manual");
            accepted.getJSONArray("intervals").getJSONObject(0).put("duration",1500).put("end",31500);
            accepted.put("worked",1500).put("ended",31500);
            LanObjects.applyTimer(db,accepted,"samePhone","samePhone");
            assertFalse(Desk.find(db,id).optBoolean("statisticsHeld"));
            assertEquals(1500,Desk.find(db,id).getLong("worked"));
            assertNull(Desk.active(db));
            assertFalse(LanObjects.prepare(db).has("push"));
        }
    }
    @Test public void reviewCompareAndSetRejectsStaleDraftAndAcceptsMatchingBody()throws Exception{
        try(SQLiteDatabase db=VaultTest.library()){
            Desk.Clock clock=new Desk.Clock(1000,500,1);
            JSONObject incoming=new JSONObject().put("day","2030-02-01").put("body","第一版").put("expectedBody","");
            Desk.command(db,"review",incoming,clock);
            // Same wall time. Simulate the existing compatibility path without expectedBody.
            Desk.command(db,"review",new JSONObject().put("day","2030-02-01").put("body","来自电脑"),clock);
            incoming.put("expectedBody","第一版").put("body","未保存的手稿");
            try{
                Desk.command(db,"review",incoming,clock);
                fail("stale draft overwrote remote review");
            }catch(IOException expected){assertEquals("回顾已更新，请先比较再保存", expected.getMessage());}
            assertEquals("来自电脑",Desk.all(db).getJSONObject(0).getString("body"));
            Desk.command(db,"review",incoming.put("expectedBody","来自电脑").put("body","合并后"),clock);
            assertEquals("合并后",Desk.all(db).getJSONObject(0).getString("body"));
        }
    }

    @Test public void pauseReopenExpiryAtomicBackup()throws Exception{
        try(SQLiteDatabase db=VaultTest.library();SQLiteDatabase other=VaultTest.library()){
            Desk.Clock t=new Desk.Clock(10000000,5000,2);
            Desk.command(db,"task",new JSONObject().put("title","学习"),t);
            String id=Desk.all(db).getJSONObject(0).getString("id");
            JSONObject arg=new JSONObject().put("id",id).put("target",300000).put("policy","complete");
            Desk.command(db,"start",arg,t);arg.put("run",Desk.active(db).getString("id"));
            t.wall+=120000;t.elapsed+=120000;Desk.command(db,"pause",arg,t);
            t.wall+=600000;t.elapsed+=600000;
            assertFalse(Desk.reconcile(db,t));assertEquals(120000,Desk.worked(Desk.active(db),t));
            try{Desk.command(db,"start",arg,t);fail();}catch(IOException expected){}
            Desk.command(db,"resume",arg,t);t.wall+=240000;t.elapsed+=240000;
            assertTrue(Desk.reconcile(db,t));assertFalse(Desk.reconcile(db,t));assertNull(Desk.active(db));
            assertEquals(t.wall-60000,Desk.find(db,id).getLong("completed"));
            assertEquals(300000,Desk.find(db,arg.getString("run")).getLong("worked"));
            Desk.command(db,"review",new JSONObject().put("day","2026-12-06").put("body","完成复盘"),t);
            Desk.command(db,"delete",arg,t);Desk.command(db,"restore",arg,t);
            ByteArrayOutputStream out=new ByteArrayOutputStream();Vault.exportAll(db,out,"");
            Vault.restore(other,new ByteArrayInputStream(out.toByteArray()));
            assertEquals(Desk.all(db).toString(),Desk.all(other).toString());
        }
    }
    @Test public void historicalAttachmentIsRetainedAndLargeArchiveRoundTrips()throws Exception{
        try(SQLiteDatabase db=VaultTest.library();SQLiteDatabase dest=VaultTest.library()){
            byte[] media=new byte[8*1024*1024];new java.util.Random(108).nextBytes(media);
            long t=System.nanoTime();String h=Vault.ingest(db,new ByteArrayInputStream(media));
            String id=java.util.UUID.randomUUID().toString();
            JSONObject note=new JSONObject().put("id",id).put("title","合成样本").put("body","演练").put("category","").put("tags","").put("created",1).put("updated",2).put("deleted",0);
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,note.toString()});
            note.put("files",new JSONArray().put(new JSONObject().put("name","sample").put("hash",h)));
            Vault.remember(db,id,note.toString());
            Vault.ingest(db,new ByteArrayInputStream(new byte[]{5}));assertEquals(1,Vault.collectUnused(db));
            ByteArrayOutputStream zip=new ByteArrayOutputStream();Vault.exportAll(db,zip,"");
            long exported=System.nanoTime();Vault.restore(dest,new ByteArrayInputStream(zip.toByteArray()));
            ByteArrayOutputStream out=new ByteArrayOutputStream();Vault.stream(dest,h,out);assertArrayEquals(media,out.toByteArray());
            System.out.println("8 MiB sample ZIP bytes="+zip.size()+" ingest+export ms="+(exported-t)/1000000+" restore+verify ms="+(System.nanoTime()-exported)/1000000);
        }
    }
    @Test public void schemaTwoMigrationAndRestart()throws Exception{
        android.content.Context ctx=org.robolectric.RuntimeEnvironment.getApplication();
        ctx.deleteDatabase("knowledge.sqlite");
        String id=java.util.UUID.randomUUID().toString();String original="{\"title\":\"迁移样本\"}";
        try(android.database.sqlite.SQLiteOpenHelper old=new android.database.sqlite.SQLiteOpenHelper(ctx,"knowledge.sqlite",null,2){
            public void onCreate(SQLiteDatabase db){db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY,document TEXT NOT NULL)");db.execSQL("CREATE TABLE meta(name TEXT PRIMARY KEY,value TEXT)");Vault.upgrade(db);}
            public void onUpgrade(SQLiteDatabase db,int a,int b){throw new AssertionError();}
        }){old.getWritableDatabase().execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,original});}
        try(android.database.sqlite.SQLiteOpenHelper next=Desk.database(ctx)){
            assertEquals(3,next.getWritableDatabase().getVersion());assertEquals(original,Vault.previous(next.getReadableDatabase(),id));
            Desk.Clock t=new Desk.Clock(100,10,1);Desk.command(next.getWritableDatabase(),"task",new JSONObject().put("title","测试"),t);
            String task=Desk.all(next.getReadableDatabase()).getJSONObject(0).getString("id");
            Desk.command(next.getWritableDatabase(),"start",new JSONObject().put("id",task),t);
        }
        try(android.database.sqlite.SQLiteOpenHelper again=Desk.database(ctx)){
            assertEquals(2000,Desk.worked(Desk.active(again.getReadableDatabase()),new Desk.Clock(2100,2010,1)));
        }finally{ctx.deleteDatabase("knowledge.sqlite");}
    }
    @Test public void largeAttachmentDiskGrowthAndRecovery()throws Exception{
        android.content.Context ctx=org.robolectric.RuntimeEnvironment.getApplication();
        ctx.deleteDatabase("knowledge.sqlite");
        File dir=ctx.getCacheDir(),zip=File.createTempFile("large",".zip",dir);
        int size=32*1024*1024;byte[] block=new byte[65536];
        java.util.Random rng=new java.util.Random(77);
        java.security.MessageDigest digest=java.security.MessageDigest.getInstance("SHA-256");
        File sample=File.createTempFile("synthetic",".bin",dir);
        try{
            try(OutputStream out=new FileOutputStream(sample)){for(int n=0;n<size;n+=block.length){rng.nextBytes(block);digest.update(block);out.write(block);}}
            String hash=Vault.hex(digest.digest());long bytesAfter,bytesBefore,write,backup,restore;
            try(android.database.sqlite.SQLiteOpenHelper h=Desk.database(ctx)){
                SQLiteDatabase db=h.getWritableDatabase();bytesBefore=new File(db.getPath()).length();
                long start=System.nanoTime();db.beginTransaction();
                try(InputStream in=new FileInputStream(sample)){assertEquals(hash,Vault.ingest(db,in));db.setTransactionSuccessful();}
                finally{db.endTransaction();}
                write=(System.nanoTime()-start)/1000000;bytesAfter=new File(db.getPath()).length();
                start=System.nanoTime();try(OutputStream out=new FileOutputStream(zip)){Vault.exportAll(db,out,"");}
                backup=(System.nanoTime()-start)/1000000;
            }
            // Dedicated Robolectric sandbox. Recreate a blank receiving library.
            ctx.deleteDatabase("knowledge.sqlite");
            try(android.database.sqlite.SQLiteOpenHelper h=Desk.database(ctx)){
                SQLiteDatabase db=h.getWritableDatabase();long start=System.nanoTime();
                Vault.preflight(db,zip);
                db.beginTransaction();try(InputStream in=new FileInputStream(zip)){Vault.restore(db,in);db.setTransactionSuccessful();}
                finally{db.endTransaction();}
                restore=(System.nanoTime()-start)/1000000;
                java.security.MessageDigest recheck=java.security.MessageDigest.getInstance("SHA-256");
                Vault.stream(db,hash,new java.security.DigestOutputStream(new OutputStream(){public void write(int b){}public void write(byte[] b,int o,int n){}},recheck));
                assertEquals(hash,Vault.hex(recheck.digest()));
            }
            System.out.println("32 MiB disk bytes before="+bytesBefore+" after="+bytesAfter+" zip="+zip.length()+" ingest ms="+write+" backup ms="+backup+" restore ms="+restore);
        }finally{ctx.deleteDatabase("knowledge.sqlite");zip.delete();sample.delete();}
    }
    @Test public void archivePreflightRejectsUnexpectedEntries()throws Exception{
        File tmp=File.createTempFile("invalid","zip");
        try(SQLiteDatabase db=VaultTest.library()){
            try(java.util.zip.ZipOutputStream out=new java.util.zip.ZipOutputStream(new FileOutputStream(tmp))){
                out.putNextEntry(new java.util.zip.ZipEntry("../foreign"));out.write(1);out.closeEntry();
            }
            try{Vault.preflight(db,tmp);fail();}catch(IOException expected){}
            assertEquals(0,Desk.all(db).length());
        }finally{tmp.delete();}
    }
    @Test public void bothNonCompletingPolicies()throws Exception{
        for(String policy:new String[]{"stop","continue"}){
            try(SQLiteDatabase db=VaultTest.library()){
                Desk.Clock t=new Desk.Clock(1000,0,1);
                Desk.command(db,"task",new JSONObject().put("title","提醒"),t);
                String id=Desk.all(db).getJSONObject(0).getString("id");
                Desk.command(db,"start",new JSONObject().put("id",id).put("policy",policy).put("target",1000),t);
                t.wall+=1200;t.elapsed+=1200;
                assertTrue(Desk.reconcile(db,t));assertFalse(Desk.reconcile(db,t));assertEquals(0,Desk.find(db,id).optLong("completed"));
                if(policy.equals("stop"))assertNull(Desk.active(db));else assertEquals(1200,Desk.worked(Desk.active(db),t));
            }
        }
    }
    @Test public void monotonicAndRebootFallback()throws Exception{
        JSONObject s=new JSONObject().put("start",10000).put("elapsed",200).put("boot",4);
        assertEquals(800,Desk.length(s,new Desk.Clock(2000,1000,4)));
        assertEquals(1000,Desk.length(s,new Desk.Clock(11000,100,5)));
        assertEquals(0,Desk.length(s,new Desk.Clock(9000,100,5)));
        Desk.Clock other=new Desk.Clock(11000,99000,4);other.device="other-device";
        assertEquals(1000,Desk.length(s,other));
    }
    @Test public void streamingAndLegacyBackupRoundTrip()throws Exception{
        File src=File.createTempFile("source","zip"),enc=File.createTempFile("sealed","bin"),dst=File.createTempFile("restore","zip");
        try{
            java.nio.file.Files.write(src.toPath(),new byte[]{7,5,3});
            try(OutputStream out=new FileOutputStream(enc)){SealedBackup.encryptLegacy(src,out,"synthetic-password");}
            try(InputStream in=new FileInputStream(enc)){SealedBackup.decrypt(in,dst,"synthetic-password");}
            assertArrayEquals(java.nio.file.Files.readAllBytes(src.toPath()),java.nio.file.Files.readAllBytes(dst.toPath()));
            try(RandomAccessFile f=new RandomAccessFile(src,"rw")){f.setLength(26L*1024*1024);f.seek(f.length()-1);f.write(94);}
            try(OutputStream out=new FileOutputStream(enc)){SealedBackup.encrypt(src,out,"synthetic-password");}
            try(InputStream in=new FileInputStream(enc)){SealedBackup.decrypt(in,dst,"synthetic-password");}
            assertArrayEquals(java.nio.file.Files.readAllBytes(src.toPath()),java.nio.file.Files.readAllBytes(dst.toPath()));
        }finally{src.delete();enc.delete();dst.delete();}
    }
    @Test public void authenticatedRecoveryRejectsTamper()throws Exception{
        File src=File.createTempFile("source","zip"),dst=File.createTempFile("restore","zip");
        try{try(FileOutputStream f=new FileOutputStream(src)){f.write(new byte[32000]);}
            ByteArrayOutputStream out=new ByteArrayOutputStream();SealedBackup.encrypt(src,out,"synthetic-password");
            byte[] bytes=out.toByteArray();SealedBackup.decrypt(new ByteArrayInputStream(bytes),dst,"synthetic-password");assertEquals(src.length(),dst.length());
            bytes[bytes.length-1]^=1;
            try{SealedBackup.decrypt(new ByteArrayInputStream(bytes),dst,"synthetic-password");fail();}catch(java.security.GeneralSecurityException|IOException expected){}
        }finally{src.delete();dst.delete();}
    }
}

package com.zhiji.knowledgehub;

import android.database.sqlite.SQLiteDatabase;
import java.io.*;
import java.util.*;
import java.util.zip.*;
import org.json.*;
import org.junit.Test;
import org.junit.runner.RunWith;
import org.robolectric.RobolectricTestRunner;
import org.robolectric.annotation.Config;
import org.robolectric.annotation.SQLiteMode;
import static org.junit.Assert.*;

@RunWith(RobolectricTestRunner.class)
@Config(sdk=28,manifest=Config.NONE)
@SQLiteMode(SQLiteMode.Mode.LEGACY)
public class VaultTest {
    static SQLiteDatabase library() {
        SQLiteDatabase db=SQLiteDatabase.create(null);
        db.execSQL("CREATE TABLE notes(id TEXT PRIMARY KEY NOT NULL,document TEXT NOT NULL)");
        Vault.upgrade(db);Desk.upgrade(db);
        return db;
    }
    static String sample(String id,String body)throws Exception{
        return new JSONObject().put("id",id).put("body",body).put("title","临时演练")
                .put("created",1).put("updated",2).put("deleted",0).put("tags","测试").put("category","工作").toString();
    }

    @Test public void manifestStopsOnFirstWriteFailureBeforeReadingLateHistory()throws Exception{
        try(SQLiteDatabase db=library()){
            String id=UUID.randomUUID().toString();
            String doc=sample(id,"合成内容");
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,doc});
            // Missing media in the last section would be reached by the old full materialization.
            Vault.remember(db,id,new JSONObject(doc).put("files",new JSONArray().put(
                    new JSONObject().put("name","x").put("hash",Vault.hex(new byte[32])))).toString());
            try{
                Vault.exportAll(db,new OutputStream(){public void write(int n)throws IOException{throw new IOException("target unavailable");}},"");
                fail();
            }catch(IOException e){assertEquals("target unavailable",e.getMessage());}
            ByteArrayOutputStream broken=new ByteArrayOutputStream();
            try{Vault.exportAll(db,broken,"");fail();}catch(IOException e){assertTrue(e.getMessage().contains("缺少关联附件"));}
            try(ZipInputStream zip=new ZipInputStream(new ByteArrayInputStream(broken.toByteArray()))){
                ZipEntry item;
                while((item=zip.getNextEntry())!=null)assertNotEquals("complete.txt",item.getName());
            }
        }
    }

    @Test public void streamManyRevisionsWithEscapesAndReopen()throws Exception{
        try(SQLiteDatabase db=library();SQLiteDatabase dst=library()){
            String id=UUID.randomUUID().toString();
            char[] text=new char[8192];Arrays.fill(text,'汉');
            String body=new String(text)+"\\\n\"/🍵\t";
            String doc=sample(id,body);
            db.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,doc});
            for(int j=0;j<160;j++)Vault.remember(db,id,doc);
            ByteArrayOutputStream backup=new ByteArrayOutputStream();
            long begin=System.nanoTime();
            Vault.exportAll(db,backup,doc);
            long writeMillis=(System.nanoTime()-begin)/1_000_000;
            System.out.println("Synthetic revisions=160 zip="+backup.size()+" writeMs="+writeMillis);
            assertEquals(doc,Vault.restore(dst,new ByteArrayInputStream(backup.toByteArray())));
            assertEquals(doc,Vault.previous(dst,id));
            try(android.database.Cursor c=dst.rawQuery("SELECT COUNT(*) FROM history WHERE document=?",new String[]{doc})){
                assertTrue(c.moveToFirst());
                assertEquals(160,c.getInt(0));
            }
        }
    }

    @Test public void streamingLimitsIncludeUtf8ManifestAndMediaBytes()throws Exception{
        byte[] block=new byte[64*1024];
        OutputStream sink=new OutputStream(){
            @Override public void write(int b){}
            @Override public void write(byte[] bytes,int off,int size){}
        };
        java.security.MessageDigest sha=java.security.MessageDigest.getInstance("SHA-256");
        Vault.ManifestOutput stream=new Vault.ManifestOutput(sink,sha,0);
        for(int n=0;n<1024;n++)stream.write(block);
        try{stream.write(1);fail();}catch(IOException e){assertTrue(e.getMessage().contains("64 MiB"));}
        ByteArrayOutputStream bytes=new ByteArrayOutputStream();
        stream=new Vault.ManifestOutput(bytes,sha,Vault.ARCHIVE_LIMIT-3);
        stream.write("知".getBytes("UTF-8"));
        try{stream.write(1);fail();}catch(IOException e){assertTrue(e.getMessage().contains("完整备份限制"));}
        assertEquals(3,bytes.size());
    }

    @Test public void archiveRoundTripAndConflictRollback() throws Exception {
        try(SQLiteDatabase a=library();SQLiteDatabase b=library()){
            byte[] media=new byte[175001];new Random(821).nextBytes(media);
            String hash=Vault.ingest(a,new ByteArrayInputStream(media));
            assertEquals(hash,Vault.ingest(a,new ByteArrayInputStream(media)));
            String id=UUID.randomUUID().toString();
            JSONObject doc=new JSONObject().put("id",id).put("body","中文笔记").put("title","恢复演练")
                .put("created",1).put("updated",2).put("deleted",0).put("tags","测试").put("category","工作")
                .put("files",new JSONArray().put(new JSONObject().put("name","样本.bin").put("hash",hash)));
            a.execSQL("INSERT INTO notes VALUES(?,?)",new Object[]{id,doc.toString()});
            Vault.remember(a,id,doc.toString());
            ByteArrayOutputStream out=new ByteArrayOutputStream();
            Vault.exportAll(a,out,doc.toString());
            byte[] archived=out.toByteArray();
            for(int i=0;i<2;i++){
                b.beginTransaction();
                try{
                    assertEquals(doc.toString(),Vault.restore(b,new ByteArrayInputStream(archived)));
                    b.setTransactionSuccessful();
                }finally{b.endTransaction();}
            }
            assertEquals(doc.toString(),Vault.previous(b,id));
            assertEquals(1,Vault.revisions(b,id).length());
            out.reset();Vault.stream(b,hash,out);assertArrayEquals(media,out.toByteArray());
            JSONObject changed=new JSONObject(doc.toString()).put("body","本地新内容");
            b.execSQL("UPDATE notes SET document=? WHERE id=?",new Object[]{changed.toString(),id});
            b.beginTransaction();
            try{
                try{Vault.restore(b,new ByteArrayInputStream(archived));fail("expected conflict");}
                catch(IOException expected){assertTrue(expected.getMessage().contains("不同版本"));}
            }finally{b.endTransaction();}
            assertEquals(changed.toString(),Vault.previous(b,id));
        }
    }
}
